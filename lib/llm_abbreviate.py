# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests",
# ]
# ///

# llm_abbr - LLM abbreviation generator via llama.cpp server or DeepSeek
# Authors: GLM-5.1🧙, scillidan🤡
#
# Tested models: https://huggingface.co/unsloth/gemma-3-4b-it-qat-GGUF, deepseek-flash
# Model names starting with deepseek- use the DeepSeek API (DEEPSEEK_API_KEY required).
#
# Usage:
#   # Get abbreviation for a word or phrase
#   uv run llm_abbreviate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --message "abbreviation"
#   uv run llm_abbreviate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --message "application programming interface"
#
#   # Read from stdin (pipe input, one word/phrase per line)
#   echo "configuration" | uv run llm_abbreviate.py
#   cat terms.txt | uv run llm_abbreviate.py --host http://localhost:8080
#
#   # Read the latest clipboard text
#   uv run llm_abbreviate.py --clipboard
#
#   # With cache (persist LLM results for reuse, also read as the user table)
#   uv run llm_abbreviate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --save-cache --message "abbreviation"
#
#   # With user abbreviation table (replaces the default cache-as-table, no caching)
#   uv run llm_abbreviate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --include my_abbr.txt --message "provider"


import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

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


DEFAULT_ABBR_PROMPT = (
    "Return the common English abbreviation for the given word or phrase. "
    "Output ONLY the abbreviation in lowercase. "
    "No explanations. No punctuation. No extra words."
)

CACHE_DIR = Path(__file__).parent.parent / "cache"
CACHE_FILE = "llm_abbreviate.txt"
# Shipped seed for the cache file; not read once that file exists.
DEFAULT_INCLUDE = Path(__file__).parent / "data" / "abbreviation.txt"


def parse_pipe_table(filepath: str) -> dict:
    table = {}
    resolved = os.path.expanduser(os.path.expandvars(filepath))
    if not os.path.isabs(resolved):
        resolved = os.path.join(os.getcwd(), resolved)
    if not os.path.exists(resolved):
        print(f"Warning: Include file not found: {filepath}", file=sys.stderr)
        return table
    with open(resolved, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" in line:
                parts = line.split("|", 1)
                key = parts[0].strip().lower()
                value = parts[1].strip().lower()
                if key and value:
                    table[key] = value
    return table


def save_to_cache(filepath: str, key: str, value: str):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "a", encoding="utf-8") as f:
        f.write(f"{key} | {value}\n")


def write_default_cache(template: Path, cache_path: str):
    # First run: the cache starts as a copy of the shipped seed and is the
    # user's file to edit from then on.
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template, cache_path)


def main():
    parser = argparse.ArgumentParser(
        description="Get abbreviation for words/phrases using local LLM with optional table caching."
    )
    add_common_cli(parser, text_input=True, message_help="Word or phrase to abbreviate")
    parser.add_argument(
        "--model", type=str, default=None, help="Model name sent to server (optional)"
    )
    parser.add_argument(
        "--original-text", action="store_true", help="Append original text"
    )
    parser.add_argument("--html", action="store_true", help="Output in HTML format")
    parser.add_argument(
        "--save-cache",
        action="store_true",
        help="Save LLM results to cache file for reuse",
    )
    parser.add_argument(
        "--include",
        type=str,
        action="append",
        default=None,
        help="User abbreviation table file, repeatable (pipe-delimited, priority over LLM); replaces the default cache-as-table and disables the cache",
    )
    parser.add_argument(
        "--cache-file",
        type=str,
        default=None,
        help=f"Cache file path (default: <script_dir>/{CACHE_DIR.name}/{CACHE_FILE})",
    )
    parser.add_argument(
        "--character-length",
        "-len",
        type=int,
        default=None,
        metavar="N",
        help="Exact abbreviation length in characters (e.g. -len 3)",
    )

    args = parser.parse_args()
    if args.character_length is not None and args.character_length < 1:
        parser.error("--character-length must be a positive integer")

    host = args.host

    raw_input = resolve_input(args, silent=args.silent)
    inputs = [line for line in raw_input.split("\n") if line.strip()]
    if not inputs:
        if not args.silent:
            print("Error: No input provided", file=sys.stderr)
        sys.exit(1)

    cache_path = args.cache_file or str(CACHE_DIR / CACHE_FILE)

    include_table = {}
    for fpath in args.include or [str(DEFAULT_INCLUDE)]:
        if not args.include and Path(fpath) == DEFAULT_INCLUDE:
            # No --include given: the cache file is also the user's table.
            if not os.path.exists(cache_path):
                write_default_cache(DEFAULT_INCLUDE, cache_path)
            fpath = cache_path
        include_table.update(parse_pipe_table(fpath))

    cache_table = {}
    if args.save_cache:
        cache_table = parse_pipe_table(cache_path)

    if args.debug:
        print(f"Include files: {args.include}", file=sys.stderr)
        print(f"Include entries: {len(include_table)}", file=sys.stderr)
        print(f"Save cache: {args.save_cache}", file=sys.stderr)
        if args.save_cache:
            print(f"Cache file: {cache_path}", file=sys.stderr)
            print(f"Cache entries: {len(cache_table)}", file=sys.stderr)

    system_prompt = DEFAULT_ABBR_PROMPT
    if args.character_length:
        system_prompt = (
            DEFAULT_ABBR_PROMPT
            + f" The abbreviation must be {args.character_length} characters long."
        )

    abbreviations = []
    originals = []

    for input_text in inputs:
        normalized = normalize_text(input_text, casefold=True)
        if not normalized:
            continue

        abbr = None
        length = args.character_length

        def matches_length(value: str) -> bool:
            return not length or len(value) == length

        if normalized in include_table and matches_length(include_table[normalized]):
            abbr = include_table[normalized]
        elif (
            args.save_cache
            and normalized in cache_table
            and matches_length(cache_table[normalized])
        ):
            abbr = cache_table[normalized]

        if not abbr:
            if args.debug:
                print(f"Asking LLM: '{normalized}'", file=sys.stderr)
            for attempt in range(3 if length else 1):
                prompt = system_prompt
                if attempt:
                    prompt += (
                        f" Your previous answer '{abbr}' was {len(abbr)} characters;"
                        f" reply with exactly {length} characters."
                    )
                try:
                    abbr = call_llm_retry(
                        normalized,
                        args.model,
                        host,
                        args.timeout,
                        system_prompt=prompt,
                        temperature=0.1,
                        max_tokens=50,
                    )
                except Exception as e:
                    handle_llm_error(e, args.silent, host=host)
                    sys.exit(1)

                abbr = abbr.strip("\"'.,;: ").lower()
                if matches_length(abbr):
                    break

            if abbr and matches_length(abbr) and args.save_cache:
                save_to_cache(cache_path, normalized, abbr)
                cache_table[normalized] = abbr

        if abbr and length and len(abbr) > length:
            abbr = abbr[:length]
        if abbr and length and len(abbr) < length:
            if not args.silent:
                print(
                    f"Warning: Could not produce a {length}-character abbreviation"
                    f" for '{input_text}' (got '{abbr}')",
                    file=sys.stderr,
                )
            abbr = None

        if abbr:
            abbreviations.append(abbr)
            originals.append(input_text)
        else:
            if not args.silent:
                print(
                    f"Warning: No abbreviation generated for '{input_text}'",
                    file=sys.stderr,
                )

    if not abbreviations:
        sys.exit(1)

    abbr_text = "\n".join(abbreviations)
    orig_text = "\n".join(originals)

    if args.html:
        output = format_html(
            abbr_text, original=orig_text if args.original_text else None
        )
    else:
        output = abbr_text
        if args.original_text:
            output += f"\n{orig_text}"

    emit(output, copy=args.copy)


if __name__ == "__main__":
    main()
