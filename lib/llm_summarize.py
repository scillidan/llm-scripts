# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests",
# ]
# ///

# llm_summarize - Extract key points and create a concise summary via llama.cpp server or DeepSeek
# Refer to https://hub.anythingllm.com/i/slash-command/9GDmgLeq0kggTpj6K38U
# Authors: GLM-5.1🧙‍♂️, scillidan🤡
#
# Tested models: gemma-3-12b-it, deepseek-flash
# Model names starting with deepseek- use the DeepSeek API (DEEPSEEK_API_KEY required).
#
# Usage:
#   uv run llm_summarize.py --host http://127.0.0.1:8080 --model gemma-3-12b-it --message "Long text here..."
#   uv run llm_summarize.py --model deepseek-flash --message "Long text here..."
#   cat article.txt | uv run llm_summarize.py
#   uv run llm_summarize.py --clipboard --copy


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
    "Summarize the following text in bullet points. "
    "Capture the main argument, 3-5 key points, and any conclusions. "
    "Do not add your own interpretation. Be brief. "
    "Output ONLY the summary."
)

DEFAULT_MODEL = "gemma-3-12b-it"


def main():
    parser = argparse.ArgumentParser(description="Summarize text using local LLM.")
    add_common_cli(
        parser,
        host=DEFAULT_HOST,
        text_input=True,
        message_help="Input text to summarize",
    )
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
        print(f"Input length: {len(text)}", file=sys.stderr)

    try:
        result = call_llm_retry(
            text,
            args.model,
            host,
            args.timeout,
            system_prompt=DEFAULT_PROMPT,
            temperature=0.3,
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
