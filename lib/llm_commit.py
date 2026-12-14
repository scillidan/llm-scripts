# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_commit - Print a Conventional Commits message from a git diff. Never commits.
#   llm.sh --prompt commit --model commit --copy
#   git diff --cached | uv run llm_commit.py --stdin
#   uv run llm_commit.py --from head --exclude '*.lock'
#   uv run llm_commit.py --clipboard

import argparse
import subprocess
import sys

from llm_utils.llm_common import (
    BAD_CHARS,
    COMMIT_REPAIR_HINT,
    DEFAULT_HOST,
    NO_THINK_EXTRA,
    add_common_cli,
    call_llm_validated,
    clean_surrogates,
    emit,
    handle_llm_error,
    resolve_override_input,
    validate_commit_message,
)

SYSTEM_PROMPT = (
    "You write git commit messages from a unified diff.\n"
    "Follow Conventional Commits: `type(scope): imperative summary` <= 80 chars,\n"
    "blank line, then 0-3 short bullets for non-trivial changes.\n"
    "type is one of feat/fix/refactor/docs/test/chore/perf/build/ci/style/revert.\n"
    "Describe WHAT changed and WHY. No fences, no preamble, no explanation.\n"
    "Output ONLY the commit message."
)

MAX_TOKENS = 256
MAX_DIFF_CHARS = 12000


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
    # Exclude-only pathspecs implicitly match everything else, and stay
    # correct from any subdirectory of the repo (unlike a trailing ".").
    if args.exclude:
        cmd += ["--"] + [f":(exclude){p}" for p in args.exclude]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or "git diff failed (not a git repo?)"
        )
    return p.stdout.decode("utf-8", "replace")


def prepare(text: str) -> str:
    # Intentionally NOT normalize_text(): NFKC rewrites full-width comments and
    # strip() damages diff structure. Only kill surrogates/control chars here.
    text = clean_surrogates(text).replace("\r\n", "\n").replace("\r", "\n")
    for ch in BAD_CHARS:
        text = text.replace(ch, "")
    if len(text) > MAX_DIFF_CHARS:
        text = f"[diff truncated to {MAX_DIFF_CHARS} chars]\n" + text[:MAX_DIFF_CHARS]
    return text


def main():
    parser = argparse.ArgumentParser(
        description="Print a Conventional Commits message from staged changes."
    )
    add_common_cli(parser)
    parser.add_argument("--model", default="commit", help="llama-swap alias")
    parser.add_argument(
        "--from",
        dest="source",
        choices=("cached", "head"),
        default="cached",
        help="Which diff to read (default: cached)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        help="Git pathspec to exclude, repeatable (e.g. '*.lock')",
    )
    # No positional args on purpose: a typed sentence must not be mistaken for a diff.
    args = parser.parse_args()
    args.exclude = args.exclude or []
    host = args.host or DEFAULT_HOST

    try:
        diff = prepare(get_diff(args))
    except Exception as e:
        handle_llm_error(e, args.silent)
        sys.exit(1)
    if not diff.strip():
        if not args.silent:
            print("Error: No changes in diff", file=sys.stderr)
        sys.exit(1)

    if args.debug:
        print(
            f"Host: {host}\nModel: {args.model}\nDiff chars: {len(diff)}",
            file=sys.stderr,
        )

    try:
        msg = call_llm_validated(
            diff,
            args.model,
            host,
            args.timeout,
            validator=validate_commit_message,
            attempts=3,
            repair_hint=COMMIT_REPAIR_HINT,
            system_prompt=SYSTEM_PROMPT,
            temperature=0.2,
            max_tokens=MAX_TOKENS,
            extra=NO_THINK_EXTRA,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    emit(msg, trailing_newline=False, copy=args.copy)


if __name__ == "__main__":
    main()
