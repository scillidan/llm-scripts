# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

# llm_commit_fix - Normalize a hand-written commit message. Print only, never commits.
#   echo "fixed the bug" | uv run llm_commit_fix.py --stdin
#   llm.sh --prompt commit-fix --model commit "update readme"

import argparse
import sys

from llm_utils.llm_common import (
    COMMIT_REPAIR_HINT,
    DEFAULT_HOST,
    NO_THINK_EXTRA,
    add_common_cli,
    call_llm_validated,
    emit,
    handle_llm_error,
    normalize_text,
    read_stdin,
    validate_commit_message,
)

SYSTEM_PROMPT = (
    "You normalize a hand-written git commit message into Conventional Commits.\n"
    "Keep the original meaning and language. Output ONLY the normalized message:\n"
    "one subject <= 72 chars `type(scope): imperative summary`, optional blank\n"
    "line and 0-3 short bullets.\n"
    "type is one of feat/fix/refactor/docs/test/chore/perf/build/ci/style/revert.\n"
    "If the input is already valid, output it unchanged.\n"
    "No fences, no preamble, no explanation."
)


def main():
    parser = argparse.ArgumentParser(
        description="Normalize a commit message into Conventional Commits (print only)."
    )
    add_common_cli(parser)
    parser.add_argument("--model", default="commit", help="llama-swap alias")
    parser.add_argument("text", nargs="*", default="", help="Hand-written message")
    args = parser.parse_args()

    if args.stdin and args.text:
        if not args.silent:
            print("Error: Cannot use both stdin and text argument", file=sys.stderr)
        sys.exit(1)
    raw = read_stdin(args.silent) if args.stdin else " ".join(args.text)
    text = normalize_text(raw)
    if not text:
        if not args.silent:
            print("Error: No input provided", file=sys.stderr)
        sys.exit(1)

    host = args.host or DEFAULT_HOST
    if args.debug:
        print(f"Host: {host}\nModel: {args.model}\nInput: {text}", file=sys.stderr)

    try:
        msg = call_llm_validated(
            text,
            args.model,
            host,
            args.timeout,
            validator=validate_commit_message,
            attempts=3,
            repair_hint=COMMIT_REPAIR_HINT,
            system_prompt=SYSTEM_PROMPT,
            temperature=0.2,
            max_tokens=256,
            extra=NO_THINK_EXTRA,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    emit(msg, trailing_newline=False)


if __name__ == "__main__":
    main()
