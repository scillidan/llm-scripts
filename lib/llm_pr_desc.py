# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_pr_desc - Print a PR title + up to 3 bullets from a branch's commits.
#   llm.sh --prompt pr-desc --model commit
#   llm.sh --prompt pr-desc --model commit --base origin/main
#   git log main..HEAD --format=%s%n%b | uv run llm_pr_desc.py --stdin

import argparse
import subprocess
import sys

from llm_utils.llm_common import (
    DEFAULT_HOST,
    NO_THINK_EXTRA,
    PR_REPAIR_HINT,
    add_common_cli,
    call_llm_validated,
    emit,
    handle_llm_error,
    resolve_override_input,
    validate_pr_desc,
)

SYSTEM_PROMPT = (
    "You write a pull request description from a list of git commits.\n"
    "Output ONLY: one title line <= 80 chars (plain, no Conventional Commits prefix),\n"
    "a blank line, then 0-3 short bullet lines starting with '- '.\n"
    "Cover WHAT changed and WHY a reviewer should care. Merge related commits.\n"
    "No code fences, no preamble, no explanation."
)


def get_log(args) -> str:
    override = resolve_override_input(args, silent=args.silent)
    if override is not None:
        return override
    cmd = [
        "git",
        "log",
        "--no-merges",
        "--format=%s%n%b%n---",
        f"{args.base}..HEAD",
    ]
    p = subprocess.run(cmd, capture_output=True, check=False)
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or f"git log failed (branch '{args.base}' exists?)"
        )
    return p.stdout.decode("utf-8", "replace")


def main():
    parser = argparse.ArgumentParser(
        description="Print a PR title + bullets from branch commits (print only)."
    )
    add_common_cli(parser)
    parser.add_argument("--model", default="commit", help="llama-swap alias")
    parser.add_argument(
        "--base", default="main", help="Base branch/ref to diff against (default: main)"
    )
    args = parser.parse_args()
    host = args.host or DEFAULT_HOST

    try:
        log = get_log(args)
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)
    if not log.strip().strip("-").strip():
        if not args.silent:
            print(f"Error: No commits in {args.base}..HEAD", file=sys.stderr)
        sys.exit(1)

    if args.debug:
        print(
            f"Host: {host}\nModel: {args.model}\nLog chars: {len(log)}", file=sys.stderr
        )

    try:
        out = call_llm_validated(
            log,
            args.model,
            host,
            args.timeout,
            validator=validate_pr_desc,
            attempts=3,
            repair_hint=PR_REPAIR_HINT,
            system_prompt=SYSTEM_PROMPT,
            temperature=0.25,
            max_tokens=384,
            extra=NO_THINK_EXTRA,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    emit(out, trailing_newline=False, copy=args.copy)


if __name__ == "__main__":
    main()
