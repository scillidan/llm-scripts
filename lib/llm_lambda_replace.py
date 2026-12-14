# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests",
# ]
# ///

# llm_lambda_replace - Convert string replacement examples into Python lambda expressions via llama.cpp server or DeepSeek
# Authors: GLM-5.1🧙‍♂️, scillidan🤡
#
# Tested models: gemma-3-4b-it-qat, deepseek-flash
# Model names starting with deepseek- use the DeepSeek API (DEEPSEEK_API_KEY required).
#
# Usage:
#   uv run llm_lambda_replace.py --host http://127.0.0.1:8080 --message "change 'foo' to 'bar'"
#   uv run llm_lambda_replace.py --model deepseek-flash --message "change 'foo' to 'bar'"
#   echo "replace hello with world" | uv run llm_lambda_replace.py
#   uv run llm_lambda_replace.py --clipboard --copy


import argparse
import sys

from llm_utils.llm_common import (
    DEFAULT_DEEPSEEK_HOST,
    DEFAULT_HOST,
    add_common_cli,
    call_llm_retry,
    emit,
    handle_llm_error,
    normalize_text,
    resolve_input,
)


DEFAULT_PROMPT = (
    "You convert string replacement examples into Python lambda expressions.\n"
    "\n"
    "Input: an EXAMPLE string containing `<var>` placeholders — not literal text; infer the pattern.\n"
    "Output: ONLY a single `lambda x: x.replace(...)` expression. No explanation. No backticks.\n"
    "\n"
    "Example input: -change 'foo' to 'bar'\n"
    "Example output: lambda x: x.replace('foo', 'bar')\n"
    "\n"
    "Input:"
)

DEFAULT_MODEL = "gemma-3-4b-it-qat"


def main():
    parser = argparse.ArgumentParser(
        description="Convert string replacement examples into lambda replace expressions."
    )
    add_common_cli(parser, text_input=True, message_help="Input example string")
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"Model name (default: {DEFAULT_MODEL})",
    )

    args = parser.parse_args()

    input_text = resolve_input(args, silent=args.silent)
    text = normalize_text(input_text)
    if not text:
        if not args.silent:
            print("Error: Input cannot be empty", file=sys.stderr)
        sys.exit(1)

    host = args.host

    if args.debug:
        print(f"Host: {host}", file=sys.stderr)
        print(f"Model: {args.model}", file=sys.stderr)
        print(f"Input: {text}", file=sys.stderr)

    try:
        result = call_llm_retry(
            text,
            args.model,
            host,
            args.timeout,
            system_prompt=DEFAULT_PROMPT,
            temperature=0.1,
            max_tokens=100,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    result = result.strip().strip("` ")
    emit(result, copy=args.copy)


if __name__ == "__main__":
    main()
