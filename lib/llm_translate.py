# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests",
#     "langdetect",
#     "iso639-lang"
# ]
# ///

# llm_trans - LLM translator via llama.cpp server or DeepSeek
# Inspired by https://ollama.com/zongwei/gemma3-translator:4b
# Authors: GLM-5.1🧙‍♂️, scillidan🤡
#
# Tested models:
#   https://huggingface.co/unsloth/gemma-3-4b-it-qat-GGUF
#   https://huggingface.co/unsloth/gemma-3-12b-it-GGUF
#   deepseek-flash (DeepSeek API, DEEPSEEK_API_KEY required)
# Model names starting with deepseek- use the DeepSeek API instead of llama.cpp.
#
# Usage:
#   # Auto mode (detect language, match direction rules)
#   uv run llm_translate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --input English --output Chinese --style quick --original-text "Alice was beginning to get very tired..."
#   uv run llm_translate.py --host http://127.0.0.1:8080 --model gemma-3-12b-it --input English --output Chinese --style serious --original-text "Alice was beginning to get very tired..."
#   uv run llm_translate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --auto-mode all2zh-cn --auto-mode zh-cn2en "The quick brown fox jumps over the lazy dog."
#   uv run llm_translate.py --host http://127.0.0.1:8080 --model gemma-3-4b-it-qat --auto-mode all2zh-cn --auto-mode zh-cn2en "敏捷的棕色狐狸跳过懒惰的狗。"
#   echo "..." | uv run llm_translate.py ... --stdin
#   cat file.txt | uv run llm_translate.py ... --stdin
#
# Changelog:
# - v7: Support the DeepSeek backend via deepseek-* model names.
# - v6: Extract common utilities to llm_utils.llm_common.
# - v5: Replace --input-out with --auto-mode (no defaults) and --input/--output
#   for explicit direction. Mutually exclusive.
# - v4: Parameterize translation direction via --auto-mode (e.g. all2zh-cn zh-cn2en).
#   Remove hardcoded zh↔en logic. Use iso639-lang for language labels.
# - v3: Inline two prompt presets (quick/serious), remove external prompts/ dir.
# - v2: Remove Ollama support. Ollama's native API (/api/generate, /api/chat) is
#   unstable across versions — models that worked with /api/generate suddenly break
#   on newer Ollama, and /api/chat fails for some models too. llama.cpp server
#   provides a stable OpenAI-compatible /v1/chat/completions endpoint, making it
#   the only supported backend now. If you need Ollama, use the legacy
#   ollama_trans_zh.py / ollama_trans_gemma3_zh.py.
# - v1: Initial unified translator (Ollama + llama.cpp).


import json
import os
import re
import argparse
import sys

from langdetect import detect, DetectorFactory
from iso639 import Lang

from llm_utils.llm_common import (
    DEFAULT_DEEPSEEK_HOST,
    DEFAULT_HOST,
    add_common_cli,
    call_llm_retry,
    emit,
    format_html,
    handle_llm_error,
    normalize_text,
    read_stdin,
)


DetectorFactory.seed = 0


# Environment default for the direction rules; --auto-mode overrides it.
LLM_AUTO_MODES_ENV = "LLM_AUTO_MODE"
DEFAULT_AUTO_MODES = [
    m.strip()
    for m in os.environ.get(LLM_AUTO_MODES_ENV, "all2zh-cn,zh-cn2en").split(",")
    if m.strip()
]


_NAME_OVERRIDES = {
    "simplified chinese": "zh",
    "simplified-chinese": "zh",
    "traditional chinese": "zh-tw",
    "traditional-chinese": "zh-tw",
}

_ZH_TRADITIONAL_REGIONS = {"tw", "hk", "mo", "hant"}
_ZH_SIMPLIFIED_REGIONS = {"cn", "hans", "sg"}


def lang_label(code):
    """Convert any language code to a human-readable name for the prompt."""
    base = code.split("-")[0].lower()
    try:
        name = Lang(base).name
    except Exception:
        return code
    if base == "zh" and "-" in code:
        region = code.split("-", 1)[1].lower()
        if region in _ZH_TRADITIONAL_REGIONS:
            return "Traditional Chinese"
    return name


def lang_to_code(token):
    """Normalize user input (zh, zho, Chinese, chinese, zh-tw) to an ISO code.

    For zh variants: zh-tw/hk/mo/hant -> zh-tw (Traditional), zh-cn/hans/sg -> zh (Simplified).
    """
    if token is None:
        return token
    t = token.strip()
    if not t:
        return t
    tl = t.lower()
    if tl in _NAME_OVERRIDES:
        return _NAME_OVERRIDES[tl]

    has_dash = "-" in tl
    if has_dash:
        base = tl.split("-")[0]
        region = tl.split("-", 1)[1]
    else:
        base = tl
        region = None

    try:
        pt1 = Lang(base).pt1
    except Exception:
        try:
            pt1 = Lang(t.title()).pt1
        except Exception:
            return base

    if pt1 == "zh" and has_dash and region:
        if region in _ZH_TRADITIONAL_REGIONS:
            return "zh-tw"
        if region in _ZH_SIMPLIFIED_REGIONS:
            return "zh"
    return pt1


PROMPTS = {
    "quick": (
        "Translate from {src_lang} to {tgt_lang}.\n"
        "Output ONLY the translated text. No explanation. No formatting.\n"
        "\n{src_lang}: {text}\n{tgt_lang}:"
    ),
    "serious": (
        "Translate from {src_lang} to {tgt_lang}.\n"
        "Output ONLY the translated text. No explanations. No notes. No conversation.\n"
        "\n{text}"
    ),
}


def base_lang(code):
    return code.split("-")[0].lower()


def detect_lang(text):
    try:
        detected = detect(text)
    except Exception:
        detected = "en"
    # langdetect misreads short CJK-only strings as ko/ja; the script only
    # targets Chinese, so any CJK-heavy text is treated as Chinese.
    cjk = sum("\u4e00" <= c <= "\u9fff" for c in text)
    if cjk and cjk >= len(text) / 2:
        return "zh-cn" if detected not in ("zh-cn", "zh-tw") else detected
    return detected


def parse_direction(spec):
    parts = spec.split("2", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError(
            f"Invalid direction: {spec} (expected SRC2TGT, e.g. all2zh-cn)"
        )
    return parts[0].lower(), parts[1].lower()


def resolve_direction(text, directions):
    detected = detect_lang(text)
    detected_base = base_lang(detected)
    # Exact source rules win over `all`; otherwise a misdetected short Chinese
    # sentence would hit all2zh-cn and come back untranslated.
    for src_spec, tgt in directions:
        if src_spec != "all" and base_lang(src_spec) == detected_base:
            return detected, tgt
    for src_spec, tgt in directions:
        if src_spec == "all" and detected_base != base_lang(tgt):
            return detected, tgt
    return None


JSON_TRANS_KEYS = ("translation", "chinese", "english", "trans")


def postprocess(raw):
    text = raw.strip().rstrip("\n").strip()
    json_match = re.search(r"\{.*\}", text, re.DOTALL)
    if json_match:
        try:
            obj = json.loads(json_match.group(0))
            for k in JSON_TRANS_KEYS:
                if k in obj and isinstance(obj[k], str):
                    return obj[k].strip()
        except json.JSONDecodeError:
            pass
    return text


def build_prompt(text, src, tgt, template):
    return (
        template.replace("{src_lang}", lang_label(src))
        .replace("{tgt_lang}", lang_label(tgt))
        .replace("{text}", text)
    )


def translate_line(text, model, host, prompt_template, src, tgt, timeout):
    norm = normalize_text(text)
    if not norm:
        return text
    prompt = build_prompt(norm, src, tgt, prompt_template)
    raw = call_llm_retry(prompt, model, host, timeout, temperature=0.2)
    translated = postprocess(raw)
    return normalize_text(translated) if translated else norm


def translate_multiline(text, model, host, prompt_template, src, tgt, timeout):
    if not text:
        return ""
    lines = text.split("\n")
    results = []
    for line in lines:
        if line.strip():
            results.append(
                translate_line(line, model, host, prompt_template, src, tgt, timeout)
            )
        else:
            results.append("")
    return "\n".join(results)


def main():
    parser = argparse.ArgumentParser(
        description="Translate text using local LLM (llama.cpp server)."
    )
    add_common_cli(parser)
    grp = parser.add_mutually_exclusive_group()
    grp.add_argument(
        "--auto-mode",
        type=str,
        action="append",
        default=None,
        help=f"Auto-detect direction rule, repeatable, e.g. --auto-mode all2zh-cn --auto-mode zh-cn2en (default: ${LLM_AUTO_MODES_ENV} or {' '.join(DEFAULT_AUTO_MODES)})",
    )
    grp.add_argument(
        "--input",
        type=str,
        default=None,
        help="Source language (ISO code or English name, e.g. en or English)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Target language (ISO code or English name, e.g. zh or Chinese); required with --input",
    )
    parser.add_argument(
        "--model", type=str, required=True, help="Model name sent to server"
    )
    parser.add_argument(
        "--style",
        type=str,
        default="quick",
        choices=list(PROMPTS.keys()),
        help="Prompt style preset (default: quick)",
    )

    parser.add_argument("--html", action="store_true", help="Output in HTML format")
    parser.add_argument(
        "--original-text", action="store_true", help="Append original text"
    )
    parser.add_argument("text", nargs="*", default="", help="Input text")

    args = parser.parse_args()

    if args.input and not args.output:
        if not args.silent:
            print(
                "Error: --output is required when --input is specified", file=sys.stderr
            )
        sys.exit(1)

    input_text = ""
    if args.stdin:
        input_text = read_stdin(args.silent)
    elif args.text:
        input_text = " ".join(args.text)

    if not input_text:
        if not args.silent:
            print("Error: No input text provided", file=sys.stderr)
        sys.exit(1)

    prompt_template = PROMPTS[args.style]

    auto_modes = args.auto_mode or DEFAULT_AUTO_MODES
    if auto_modes:
        try:
            directions = [parse_direction(d) for d in auto_modes]
        except ValueError as e:
            if not args.silent:
                print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        result = resolve_direction(input_text, directions)
        if not result:
            if not args.silent:
                detected = detect_lang(input_text)
                print(
                    f"Error: No matching auto-mode direction for detected language '{detected}'. "
                    f"Add a rule such as --auto-mode {detected}2zh-cn or --auto-mode all2zh-cn",
                    file=sys.stderr,
                )
            sys.exit(1)
        src, tgt = result
    elif args.input:
        src = lang_to_code(args.input)
        tgt = lang_to_code(args.output)
    else:
        if not args.silent:
            print("Error: Specify --auto-mode or --input/--output", file=sys.stderr)
        sys.exit(1)

    host = args.host

    if args.debug:
        print(f"Host: {host}", file=sys.stderr)
        print(f"Model: {args.model}", file=sys.stderr)
        print(f"Style: {args.style}", file=sys.stderr)
        print(f"Direction: {lang_label(src)} -> {lang_label(tgt)}", file=sys.stderr)
        print(f"Input length: {len(input_text)}", file=sys.stderr)

    try:
        translated = translate_multiline(
            input_text,
            args.model,
            host,
            prompt_template,
            src,
            tgt,
            args.timeout,
        )
    except Exception as e:
        handle_llm_error(e, args.silent, host=host)
        sys.exit(1)

    if args.html:
        orig = input_text if args.original_text else None
        output = format_html(translated, orig)
    else:
        output = translated
        if args.original_text:
            output += f"\n{input_text}"

    emit(output)


if __name__ == "__main__":
    main()
