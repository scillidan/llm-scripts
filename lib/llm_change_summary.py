# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_change_summary - Natural-language summary of each changed file.
# Uses the <change> block format native to commit-splitter-Qwen3-4B.
#   llm.sh --host http://localhost:8010 --prompt change-summary
#   git diff --cached | uv run llm_change_summary.py --stdin

import argparse
import re
import subprocess
import sys

from llm_utils.llm_common import (
    DEFAULT_HOST,
    NO_THINK_EXTRA,
    add_common_cli,
    call_llm_validated,
    emit,
    handle_llm_error,
    resolve_override_input,
    strip_fences,
)

# No system prompt on purpose: the model was probed with a bare user message
# and produced <change>...</change>. Adding one changes the distribution.
CHANGE_SUMMARY_REPAIR_HINT = (
    "Your previous output was REJECTED. Output ONLY one <change> block "
    "containing a short natural-language summary of the diff. "
    "No commit subject, no code fences, no explanation outside the block."
)

MAX_CHUNKS = 20


def validate_change_summary(raw: str) -> str | None:
    """Accept `<change>...</change>` (closed or not), return one clean line."""
    t = strip_fences(raw).strip()
    blocks = re.findall(r"<change>\s*(.*?)\s*</change>", t, re.DOTALL)
    if blocks:
        text = " ".join(b.strip() for b in blocks if b.strip())
    else:
        text = re.sub(r"</?change>", "", t).strip()
    text = " ".join(text.split())
    if not text:
        return None
    if len(text) > 2000:
        text = text[:2000].rsplit(" ", 1)[0]
    return text


def get_diff(args) -> str:
    override = resolve_override_input(args, silent=args.silent)
    if override is not None:
        return override
    cmd = [
        "git",
        "-c",
        "core.quotepath=false",
        "diff",
        "--no-color",
        "--no-ext-diff",
        "--unified=3",
    ]
    cmd += ["--cached"] if args.source == "cached" else ["HEAD"]
    p = subprocess.run(cmd, capture_output=True, check=False)
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or "git diff failed (not a git repo?)"
        )
    return p.stdout.decode("utf-8", "replace")


def split_chunks(diff: str) -> list[tuple[str, str]]:
    """Split on `^diff --git`; return [(path, chunk), ...]."""
    chunks, path, cur = [], "", []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            if cur:
                chunks.append((path, "\n".join(cur) + "\n"))
            cur = [line]
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            path = m.group(2) if m else "?"
        else:
            cur.append(line)
    if cur:
        chunks.append((path, "\n".join(cur) + "\n"))
    return chunks[:MAX_CHUNKS]


def main():
    parser = argparse.ArgumentParser(
        description="Summarize each changed file with commit-splitter-4b."
    )
    add_common_cli(parser)
    parser.add_argument(
        "--model", default="commit-splitter-4b", help="llama-swap alias"
    )
    parser.add_argument(
        "--from",
        dest="source",
        choices=("cached", "head"),
        default="cached",
        help="Which diff to read (default: cached)",
    )
    args = parser.parse_args()
    host = args.host or DEFAULT_HOST

    try:
        diff = get_diff(args)
    except Exception as e:
        handle_llm_error(e, args.silent)
        sys.exit(1)
    chunks = split_chunks(diff)
    if not chunks:
        if not args.silent:
            print("Error: No changes in diff", file=sys.stderr)
        sys.exit(1)

    if args.debug:
        print(
            f"Host: {host}\nModel: {args.model}\nChunks: {len(chunks)}", file=sys.stderr
        )

    out = []
    try:
        for path, chunk in chunks:
            summary = call_llm_validated(
                chunk,  # bare diff, no prefix, no system
                args.model,
                host,
                args.timeout,
                validator=validate_change_summary,
                attempts=3,
                repair_hint=CHANGE_SUMMARY_REPAIR_HINT,
                temperature=0,  # greedy, matches the probe
                max_tokens=256,
                extra=NO_THINK_EXTRA,  # NO stop here
            )
            if args.debug:
                print(f"[chunk {path}] summary chars: {len(summary)}", file=sys.stderr)
            out.append(f"{path}: {summary}")
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    emit("\n".join(out), trailing_newline=False, copy=args.copy)


if __name__ == "__main__":
    main()
