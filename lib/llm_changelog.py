# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_changelog - Turn a range of git subjects into changelog bullets. Print only.
#   llm.sh --prompt changelog --model commit
#   llm.sh --prompt changelog --model commit --range v1.2.0..HEAD --one-line
#   git log -n 20 --format=%s | uv run llm_changelog.py --stdin

import argparse
import subprocess
import sys
from functools import partial

from llm_utils.llm_common import (
    CHANGELOG_REPAIR_HINT,
    DEFAULT_HOST,
    NO_THINK_EXTRA,
    add_common_cli,
    call_llm_validated,
    emit,
    handle_llm_error,
    resolve_override_input,
    validate_changelog,
)

SYSTEM_PROMPT = (
    "You write Keep a Changelog entries from git commit subjects.\n"
    "For each input subject, output ONE bullet line starting with '- '.\n"
    "Merge duplicate/overlapping subjects. Drop pure chore/merge noise.\n"
    "Keep each line <= 100 chars, English, imperative, user-facing wording.\n"
    "No headers, no dates, no code fences, no preamble, no explanation."
)


def get_log(args) -> str:
    override = resolve_override_input(args, silent=args.silent)
    if override is not None:
        return override
    cmd = ["git", "log", "--no-merges", "--format=%s"]
    cmd += [args.range] if args.range else ["-n", str(args.limit)]
    p = subprocess.run(cmd, capture_output=True, check=False)
    if p.returncode:
        raise RuntimeError(
            p.stderr.decode("utf-8", "replace").strip()
            or "git log failed (not a git repo?)"
        )
    return p.stdout.decode("utf-8", "replace")


def main():
    parser = argparse.ArgumentParser(
        description="Generate changelog bullets from git subjects (print only)."
    )
    add_common_cli(parser)
    parser.add_argument("--model", default="commit", help="llama-swap alias")
    parser.add_argument(
        "--range",
        default=None,
        help="Git revision range, e.g. v1.2.0..HEAD (default: last N commits)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Number of commits when --range is absent (default: 20)",
    )
    parser.add_argument(
        "--one-line",
        action="store_true",
        help="Collapse into a single changelog bullet",
    )
    args = parser.parse_args()
    host = args.host or DEFAULT_HOST

    try:
        log = get_log(args)
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)
    if not log.strip():
        if not args.silent:
            print("Error: No commits in range", file=sys.stderr)
        sys.exit(1)

    if args.debug:
        print(
            f"Host: {host}\nModel: {args.model}\nSubjects: {len(log.splitlines())}",
            file=sys.stderr,
        )

    validator = partial(validate_changelog, one_line=args.one_line)
    try:
        out = call_llm_validated(
            log,
            args.model,
            host,
            args.timeout,
            validator=validator,
            attempts=3,
            repair_hint=CHANGELOG_REPAIR_HINT,
            system_prompt=SYSTEM_PROMPT,
            temperature=0.2,
            max_tokens=512,
            extra=NO_THINK_EXTRA,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    emit(out, trailing_newline=False, copy=args.copy)


if __name__ == "__main__":
    main()
