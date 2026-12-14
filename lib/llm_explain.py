# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests",
# ]
# ///

# llm_explain - Explain concepts in simple terms via llama.cpp server or DeepSeek
# Refer to https://hub.anythingllm.com/i/slash-command/FeHxRthrf5kmUaS6ZzZg
# Authors: GLM-5.1🧙‍♂️, scillidan🤡
#
# Tested models: gemma-3-4b-it-qat, deepseek-flash
# Model names starting with deepseek- use the DeepSeek API (DEEPSEEK_API_KEY required).
#
# Usage:
#   uv run llm_explain.py --host http://127.0.0.1:8080 --message "recursion"
#   uv run llm_explain.py --model deepseek-flash --message "recursion"
#   echo "closures in JavaScript" | uv run llm_explain.py
#   uv run llm_explain.py --clipboard --copy


import argparse
import sys

from llm_utils.llm_common import (
    DEFAULT_DEEPSEEK_HOST,
    DEFAULT_HOST,
    add_common_cli,
    call_llm_retry,
    emit,
    format_html,
    handle_llm_error,
    normalize_text,
    resolve_input,
)


DEFAULT_PROMPT = (
    "Explain the following concept in very simple terms for a beginner who is not a native English speaker. "
    "Use short sentences and everyday words. Give a real-world example or analogy. "
    "Avoid technical jargon. Output ONLY the explanation."
)

DEFAULT_MODEL = "gemma-3-4b-it-qat"


def main():
    parser = argparse.ArgumentParser(
        description="Explain concepts in simple terms using local LLM."
    )
    add_common_cli(parser, text_input=True, message_help="Concept to explain")
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"Model name (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--original-text", action="store_true", help="Append original text"
    )
    parser.add_argument("--html", action="store_true", help="Output in HTML format")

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
            temperature=0.4,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    if args.html:
        output = format_html(result, original=text if args.original_text else None)
    else:
        output = result
        if args.original_text:
            output += f"\n{text}"

    emit(output, copy=args.copy)


if __name__ == "__main__":
    main()
