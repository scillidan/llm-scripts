# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_similar_commit - Print the most similar EXISTING commit subjects for the
# current staged diff. Pure retrieval (embedding, optional rerank): no generation,
# so the output is always verbatim from your own git history. Never commits.
#
#   llm.sh --prompt similar-commit
#   llm.sh --prompt similar-commit --top-k 3 --score
#   git diff --cached | uv run llm_similar_commit.py --stdin --top-k 3
#   LLM_EMBED_HOST=http://127.0.0.1:8081 uv run llm_similar_commit.py --rerank --debug

import argparse
import os
import subprocess
import sys

from llm_utils.llm_common import (
    DEFAULT_EMBED_HOST,
    DEFAULT_RERANK_HOST,
    add_common_cli,
    call_embed,
    call_rerank,
    cosine_similarity,
    emit,
    handle_llm_error,
    resolve_override_input,
)

DIFF_KEEP_PREFIXES = (
    "diff --git ",
    "+++ b/",
    "--- a/",
    "@@ ",
    "new file mode ",
    "deleted file mode ",
    "rename from ",
    "rename to ",
)


def summarize_diff(text: str, limit: int = 2000) -> str:
    """Keep file names, hunk headers and +/- lines; drop context and metadata."""
    picked = []
    for line in text.splitlines():
        s = line.rstrip()
        if (
            s.startswith(DIFF_KEEP_PREFIXES)
            or s[:1] in "+-"
            and not s.startswith(("+++", "---"))
        ):
            picked.append(s)
    return "\n".join(picked)[:limit]


def get_query(args) -> str:
    override = resolve_override_input(args, silent=args.silent)
    if override is not None:
        return (
            summarize_diff(override)
            if ("diff --git " in override or "@@ " in override)
            else override
        )
    p = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "diff",
            "--cached",
            "--no-color",
            "--no-ext-diff",
            "--unified=3",
        ],
        capture_output=True,
        check=False,
    )
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or "git diff failed (not a git repo?)"
        )
    return summarize_diff(p.stdout.decode("utf-8", "replace"))


def get_history(limit: int):
    p = subprocess.run(
        ["git", "log", "--no-merges", "-n", str(limit), "--format=%s"],
        capture_output=True,
        check=False,
    )
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or "git log failed (not a git repo?)"
        )
    seen, out = set(), []
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        s = line.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def main():
    parser = argparse.ArgumentParser(
        description="Print existing commit subjects most similar to the staged diff."
    )
    add_common_cli(parser)
    parser.add_argument(
        "--model",
        default=None,
        help="Model name sent to the embedding server (usually optional)",
    )
    parser.add_argument(
        "--embed-host",
        default=None,
        help=f"Embedding server (default: $LLM_EMBED_HOST or {DEFAULT_EMBED_HOST})",
    )
    parser.add_argument(
        "--rerank-host",
        default=None,
        help=f"Rerank server (default: $LLM_RERANK_HOST or {DEFAULT_RERANK_HOST})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=300,
        help="How many history subjects to index (default: 300)",
    )
    parser.add_argument(
        "--top-k", type=int, default=3, help="How many subjects to print (default: 3)"
    )
    parser.add_argument(
        "--score",
        action="store_true",
        help="Prefix each line with its cosine similarity",
    )
    parser.add_argument(
        "--rerank",
        action="store_true",
        help="Try a rerank endpoint; silently fall back to cosine on failure",
    )
    args = parser.parse_args()

    # --embed-host wins; LLM_EMBED_HOST next; a plain --host (direct invocation)
    # is accepted as a last-resort fallback so `--host X` is never silently ignored.
    embed_host = (
        args.embed_host
        or os.environ.get("LLM_EMBED_HOST")
        or args.host
        or DEFAULT_EMBED_HOST
    )
    rerank_host = (
        args.rerank_host or os.environ.get("LLM_RERANK_HOST") or DEFAULT_RERANK_HOST
    )

    try:
        query = get_query(args)
        history = get_history(max(args.limit, args.top_k))
    except Exception as e:
        handle_llm_error(e, args.silent, host=embed_host)
        sys.exit(1)
    if not query.strip():
        if not args.silent:
            print(
                "Error: No staged changes. Stage something or use --stdin/--clipboard.",
                file=sys.stderr,
            )
        sys.exit(1)
    if len(history) < 2:
        if not args.silent:
            print("Error: Not enough commit history to compare", file=sys.stderr)
        sys.exit(1)

    if args.debug:
        print(
            f"Embed host: {embed_host}\nQuery chars: {len(query)}\nHistory: {len(history)}",
            file=sys.stderr,
        )

    try:
        vectors = call_embed(
            [query, *history], host=embed_host, model=args.model, timeout=args.timeout
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=embed_host)
        sys.exit(1)
    qvec, dvecs = vectors[0], vectors[1:]
    ranked = sorted(
        range(len(history)),
        key=lambda i: -cosine_similarity(qvec, dvecs[i]),
    )
    scores = [cosine_similarity(qvec, dvecs[i]) for i in range(len(history))]

    if args.rerank:
        candidates = [history[i] for i in ranked[: min(30, len(ranked))]]
        order = call_rerank(
            query,
            candidates,
            host=rerank_host,
            model=args.model,
            timeout=args.timeout,
            debug=args.debug,
        )
        if order:
            ranked = [ranked[j] for j in order if j < len(candidates)]
            if args.debug:
                print("rerank: applied", file=sys.stderr)

    lines = []
    for i in ranked[: max(1, args.top_k)]:
        lines.append(f"[{scores[i]:.3f}] {history[i]}" if args.score else history[i])
    emit("\n".join(lines), trailing_newline=False, copy=args.copy)


if __name__ == "__main__":
    main()
