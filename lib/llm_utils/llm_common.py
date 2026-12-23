import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import io
import os
import time
import unicodedata
from typing import Callable, Optional

import requests


sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


DEFAULT_HOST = "http://127.0.0.1:8080"
DEFAULT_EMBED_HOST = "http://127.0.0.1:8081"
DEFAULT_RERANK_HOST = "http://127.0.0.1:8082"
DEFAULT_DEEPSEEK_HOST = "https://api.deepseek.com"
DEEPSEEK_MODEL_PREFIX = "deepseek-"
DEFAULT_KIMI_HOST = "https://api.kimi.com/coding/v1"
KIMI_MODEL_PREFIX = "kimi-"
KIMI_DEFAULT_MODEL = "kimi-k3.2-flash"
# Kimi Code's model ID for the default model is k3.2-flash.
KIMI_API_MODEL_ALIASES = {"kimi-k3.2-flash": "k3.2-flash"}
RETRY_DELAYS = (2, 4, 8)
# DeepSeek expects bounded output; a too small value surfaces as truncation errors.
DEEPSEEK_DEFAULT_MAX_TOKENS = 4096


BAD_CHARS = [
    "\x00",
    "\x01",
    "\x02",
    "\x03",
    "\x04",
    "\x05",
    "\x06",
    "\x07",
    "\x08",
    "\x0b",
    "\x0c",
    "\x0e",
    "\x0f",
    "\u200b",
    "\u200c",
    "\u200d",
    "\ufeff",
]


def clean_surrogates(text: str) -> str:
    if not text:
        return ""
    return "".join(c for c in text if not ("\ud800" <= c <= "\udfff"))


def normalize_text(text: str, *, casefold: bool = False) -> str:
    if not text:
        return ""
    text = clean_surrogates(text)
    try:
        text = unicodedata.normalize("NFKC", text)
    except Exception:
        pass
    for ch in BAD_CHARS:
        text = text.replace(ch, "")
    text = text.strip()
    if casefold:
        text = text.lower()
    return text


def safe_json_dumps(obj: dict, ensure_ascii: bool = False) -> str:
    try:
        s = json.dumps(obj, ensure_ascii=ensure_ascii)
    except UnicodeEncodeError:
        s = json.dumps(obj, ensure_ascii=True)
    return clean_surrogates(s)


def decode_input_bytes(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if data.count(b"\x00") > len(data) // 4:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
    for enc in ("cp936", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def read_input_with_encoding(fileobj) -> str:
    return decode_input_bytes(fileobj.buffer.read())


def normalize_input_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")


def read_stdin(silent: bool = False) -> str:
    if sys.stdin.isatty():
        if not silent:
            print("Error: No input piped to stdin", file=sys.stderr)
        sys.exit(1)
    return normalize_input_text(read_input_with_encoding(sys.stdin))


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _win_clipboard_api():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return ctypes, user32, kernel32


def _win_open_clipboard(user32):
    import ctypes

    # Other apps can hold the clipboard open briefly; retry instead of failing.
    for _ in range(30):
        if user32.OpenClipboard(None):
            return
        time.sleep(0.1)
    raise RuntimeError(f"Could not open clipboard (error {ctypes.get_last_error()})")


def _read_clipboard_windows() -> str:
    ctypes, user32, kernel32 = _win_clipboard_api()
    _win_open_clipboard(user32)
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            raise RuntimeError("Clipboard has no text")
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            raise RuntimeError("Could not access clipboard data")
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _write_clipboard_windows(text: str) -> None:
    ctypes, user32, kernel32 = _win_clipboard_api()
    data = text.encode("utf-16-le") + b"\x00\x00"
    hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hglobal:
        raise RuntimeError("Could not allocate clipboard memory")
    try:
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            raise RuntimeError("Could not lock clipboard memory")
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hglobal)
        _win_open_clipboard(user32)
        try:
            if not user32.EmptyClipboard():
                raise RuntimeError(
                    f"Could not clear clipboard (error {ctypes.get_last_error()})"
                )
            if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
                raise RuntimeError(
                    f"Could not write clipboard (error {ctypes.get_last_error()})"
                )
            hglobal = None  # clipboard now owns the handle
        finally:
            user32.CloseClipboard()
    finally:
        if hglobal:
            kernel32.GlobalFree(hglobal)


def _clipboard_commands():
    if sys.platform == "darwin":
        return ["pbpaste"], ["pbcopy"]
    candidates = (
        (["wl-paste", "--no-newline"], ["wl-copy"]),
        (
            ["xclip", "-o", "-selection", "clipboard"],
            ["xclip", "-i", "-selection", "clipboard"],
        ),
        (
            ["xsel", "--clipboard", "--output"],
            ["xsel", "--clipboard", "--input"],
        ),
    )
    for read_cmd, write_cmd in candidates:
        if shutil.which(read_cmd[0]) and shutil.which(write_cmd[0]):
            return read_cmd, write_cmd
    raise RuntimeError("No clipboard tool found (need wl-clipboard, xclip, or xsel)")


def _run_clipboard_command(cmd, input_bytes=None) -> bytes:
    p = subprocess.run(cmd, input=input_bytes, capture_output=True)
    if p.returncode:
        err = p.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(err or f"{cmd[0]} failed")
    return p.stdout


def _read_clipboard_os() -> str:
    if sys.platform == "win32":
        return _read_clipboard_windows()
    read_cmd, _ = _clipboard_commands()
    return decode_input_bytes(_run_clipboard_command(read_cmd))


def read_clipboard(silent: bool = False) -> str:
    try:
        return normalize_input_text(_read_clipboard_os())
    except Exception as e:
        if not silent:
            print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def copy_to_clipboard(text: str) -> None:
    try:
        if sys.platform == "win32":
            _write_clipboard_windows(text)
        else:
            _, write_cmd = _clipboard_commands()
            _run_clipboard_command(write_cmd, text.encode("utf-8"))
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def _fail_input(msg: str, silent: bool, code: int = 1):
    if not silent:
        print(f"Error: {msg}", file=sys.stderr)
    sys.exit(code)


def resolve_input(args, *, silent: bool = False, auto_stdin: bool = True) -> str:
    sources = []
    if getattr(args, "message", None) is not None:
        sources.append("--message")
    if args.clipboard:
        sources.append("--clipboard")
    if args.stdin:
        sources.append("--stdin")
    if len(sources) > 1:
        _fail_input(f"Cannot combine {' and '.join(sources)}", silent, 2)
    if args.clipboard:
        return read_clipboard(silent)
    if args.stdin:
        return read_stdin(silent)
    if getattr(args, "message", None) is not None:
        return normalize_input_text(args.message)
    if auto_stdin and not sys.stdin.isatty():
        return read_stdin(silent)
    _fail_input(
        "No input provided (use --message, --clipboard, or pipe stdin)", silent, 1
    )


def resolve_override_input(args, *, silent: bool = False) -> Optional[str]:
    if args.clipboard and args.stdin:
        _fail_input("Cannot combine --clipboard and --stdin", silent, 2)
    if args.clipboard:
        return read_clipboard(silent)
    if args.stdin:
        return read_stdin(silent)
    return None


def call_llamacpp(
    prompt: str,
    model: Optional[str],
    host: str,
    timeout: int,
    *,
    system_prompt: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 512,
    extra: Optional[dict] = None,
) -> str:
    url = f"{host.rstrip('/')}/v1/chat/completions"
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if model:
        payload["model"] = model
    # Request-level extras: stop / response_format / chat_template_kwargs ...
    if extra:
        payload.update(extra)

    body = safe_json_dumps(payload).encode("utf-8", errors="replace")
    resp = requests.post(
        url,
        headers={"Content-Type": "application/json; charset=utf-8"},
        data=body,
        timeout=timeout,
    )
    resp.raise_for_status()
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    choice = choices[0]
    # A thinking-enabled model can burn the whole budget on reasoning and
    # return empty content. Fail loudly instead of emitting half a result.
    if choice.get("finish_reason") == "length":
        raise RuntimeError("llama.cpp response was truncated by max_tokens")
    content = (choice.get("message") or {}).get("content", "").strip()
    if not content:
        raise RuntimeError("llama.cpp returned empty content")
    return content


def _call_openai_compatible(
    provider: str,
    base_url: str,
    api_key_env: str,
    prompt: str,
    model: Optional[str],
    timeout: int,
    *,
    system_prompt: Optional[str] = None,
    temperature: Optional[float] = 0.3,
    max_tokens: Optional[int] = None,
    extra_payload: Optional[dict] = None,
) -> str:
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise RuntimeError(f"{api_key_env} is not set")

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    payload = {
        "messages": messages,
        "stream": False,
        **(extra_payload or {}),
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if model:
        payload["model"] = model
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens

    resp = requests.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json; charset=utf-8",
        },
        data=safe_json_dumps(payload).encode("utf-8", errors="replace"),
        timeout=timeout,
    )
    resp.raise_for_status()
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError(f"{provider} returned no choices")
    choice = choices[0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError(f"{provider} response was truncated by max_tokens")
    content = choice.get("message", {}).get("content")
    if not content or not content.strip():
        raise RuntimeError(f"{provider} returned empty content")
    return content.strip()


def call_deepseek(
    prompt: str,
    model: Optional[str],
    host: Optional[str],
    timeout: int,
    *,
    system_prompt: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: Optional[int] = DEEPSEEK_DEFAULT_MAX_TOKENS,
) -> str:
    base_url = os.environ.get("DEEPSEEK_BASE_URL") or DEFAULT_DEEPSEEK_HOST
    return _call_openai_compatible(
        "DeepSeek",
        base_url,
        "DEEPSEEK_API_KEY",
        prompt,
        model,
        timeout,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        extra_payload={"thinking": {"type": "disabled"}},
    )


def call_kimi(
    prompt: str,
    model: Optional[str],
    host: Optional[str],
    timeout: int,
    *,
    system_prompt: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> str:
    base_url = os.environ.get("KIMI_BASE_URL") or DEFAULT_KIMI_HOST
    if not model or model == "kimi":
        model = KIMI_DEFAULT_MODEL
    model = KIMI_API_MODEL_ALIASES.get(model, model)
    # K3.2 Flash always thinks and rejects thinking-disabled; temperature is fixed server-side.
    return _call_openai_compatible(
        "Kimi",
        base_url,
        "KIMI_API_KEY",
        prompt,
        model,
        timeout,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def llm_backend(model: Optional[str]) -> str:
    """Pick the backend from the model name: deepseek-* / kimi-* use hosted APIs."""
    if model:
        if model.startswith(DEEPSEEK_MODEL_PREFIX):
            return "deepseek"
        if model.startswith("kimi") or model.startswith("k3"):
            return "kimi"
    return "llamacpp"


def call_llm(
    prompt: str,
    model: Optional[str],
    host: Optional[str],
    timeout: int,
    *,
    system_prompt: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 512,
    backend: Optional[str] = None,
    extra: Optional[dict] = None,
) -> str:
    """Call the backend implied by model, or the explicit backend.

    `extra` is llama.cpp only; DeepSeek/Kimi keep their own fixed payloads.
    """
    selected = backend or llm_backend(model)
    if selected == "deepseek":
        return call_deepseek(
            prompt,
            model,
            host,
            timeout,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    if selected == "kimi":
        return call_kimi(
            prompt,
            model,
            host,
            timeout,
            system_prompt=system_prompt,
        )
    return call_llamacpp(
        prompt,
        model,
        host or DEFAULT_HOST,
        timeout,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        extra=extra,
    )


def call_llm_retry(
    prompt: str, model: Optional[str], host: Optional[str], timeout: int, **kwargs
) -> str:
    """call_llm with retries; client errors other than 429 are raised immediately."""
    last_err = None
    for attempt, delay_s in enumerate(RETRY_DELAYS, 1):
        try:
            return call_llm(prompt, model, host, timeout, **kwargs)
        except Exception as e:
            last_err = e
            # Auth/config errors will not fix themselves.
            if isinstance(e, RuntimeError) and any(
                key in str(e) for key in ("DEEPSEEK_API_KEY", "KIMI_API_KEY")
            ):
                raise
            # Backend-level truncation/empty output won't fix itself by waiting.
            if isinstance(e, RuntimeError) and any(
                tag in str(e)
                for tag in (
                    "truncated by max_tokens",
                    "returned empty content",
                    "returned no choices",
                )
            ):
                raise
            if isinstance(e, requests.exceptions.HTTPError):
                status = e.response.status_code if e.response is not None else None
                if status and 400 <= status < 500 and status != 429:
                    raise
            if attempt < len(RETRY_DELAYS):
                time.sleep(delay_s)
    raise RuntimeError(
        f"{llm_backend(model)} error after {len(RETRY_DELAYS)} retries: {last_err}"
    )


def format_html(main_text: str, original: Optional[str] = None) -> str:
    lines = main_text.split("\n")
    parts = ['<div style="margin: 0; padding: 0;">']
    for i, line in enumerate(lines):
        if line.strip():
            parts.append(f'<p style="margin: 0; padding: 0">{line}</p>')
        elif i < len(lines) - 1:
            parts.append('<p style="margin: 0; padding: 0">&nbsp;</p>')
    parts.append("</div>")
    if original:
        orig_lines = original.split("\n")
        parts.append('<div style="margin: 0; padding: 0;">')
        for i, line in enumerate(orig_lines):
            if line.strip():
                parts.append(
                    f'<p style="margin: 0; padding: 0; color: #666">{line}</p>'
                )
            elif i < len(orig_lines) - 1:
                parts.append('<p style="margin: 0; padding: 0">&nbsp;</p>')
        parts.append("</div>")
    return "".join(parts)


def emit(
    text: str, utf16: bool = False, trailing_newline: bool = True, copy: bool = False
):
    """Print text. trailing_newline=False gives strictly zero trailing bytes (for | clip)."""
    if utf16:
        sys.stdout.buffer.write(text.encode("utf-16", errors="replace"))
        sys.stdout.buffer.flush()
    else:
        sys.stdout.write(text + ("\n" if trailing_newline else ""))
        sys.stdout.flush()
    if copy:
        copy_to_clipboard(text)


def add_common_cli(
    parser,
    host: Optional[str] = None,
    *,
    text_input: bool = False,
    message_help: str = "Input text",
):
    parser.add_argument(
        "--host",
        type=str,
        default=host,
        help=f"llama.cpp server host or DeepSeek/Kimi base URL (default: {host or DEFAULT_HOST})",
    )
    parser.add_argument(
        "--timeout", type=int, default=60, help="Request timeout in seconds"
    )
    if text_input:
        parser.add_argument(
            "--message", metavar="TEXT", default=None, help=message_help
        )
        parser.add_argument("--stdin", action="store_true", help=argparse.SUPPRESS)
    else:
        parser.add_argument(
            "--stdin", action="store_true", help="Read input from stdin"
        )
    parser.add_argument(
        "--clipboard", action="store_true", help="Read input from the clipboard"
    )
    parser.add_argument(
        "--copy", action="store_true", help="Copy output to the clipboard"
    )
    parser.add_argument(
        "--debug", action="store_true", help="Show debug info on stderr"
    )
    parser.add_argument("--silent", action="store_true", help="Suppress error messages")


def handle_llm_error(e: Exception, silent: bool = False, host: str = ""):
    if silent:
        return
    if isinstance(e, requests.exceptions.ConnectionError):
        msg = "Error: Could not connect to llama.cpp server"
        if host:
            msg += f" at {host}"
        print(msg, file=sys.stderr)
    elif isinstance(e, requests.exceptions.HTTPError):
        print(f"HTTP Error: {e}", file=sys.stderr)
    elif isinstance(e, (KeyError, IndexError)):
        print("Error: Unexpected response format from server", file=sys.stderr)
    else:
        print(f"Error: {e}", file=sys.stderr)


# Output validation & repair
# --------------------------
# llama-server reads chat_template_kwargs on /v1/chat/completions and hands it
# to the model's Jinja template; Qwen3 uses enable_thinking, other templates
# ignore the unused variable. Set to None on builds that reject the field.
NO_THINK_EXTRA = {"chat_template_kwargs": {"enable_thinking": False}}


def strip_fences(text: str) -> str:
    """Drop markdown fence lines; keep everything else verbatim."""
    lines = [
        ln.rstrip()
        for ln in (text or "").strip().splitlines()
        if not ln.strip().startswith("```")
    ]
    return "\n".join(lines).strip()


Validator = Callable[[str], Optional[str]]
# A validator returns the cleaned/normalized text (pass) or None (reject).


def call_llm_validated(
    prompt: str,
    model: Optional[str],
    host: Optional[str],
    timeout: int,
    *,
    validator: Validator,
    attempts: int = 3,
    repair_hint: str = (
        "Your previous output did not satisfy the required format. "
        "Output ONLY the result."
    ),
    **kwargs,
) -> str:
    """call_llm_retry + output validation; re-ask with the rejected output on failure.

    Network/backend errors still propagate through call_llm_retry unchanged.
    """
    base = prompt
    last = ""
    for attempt in range(1, max(1, attempts) + 1):
        this = (
            base
            if attempt == 1
            else (
                f"{base}\n\n[Previous output was REJECTED by the format check]\n"
                f"{last}\n\n{repair_hint}"
            )
        )
        raw = call_llm_retry(this, model, host, timeout, **kwargs)
        cleaned = validator(raw)
        if cleaned is not None:
            return cleaned
        last = raw.strip()
    raise RuntimeError(
        f"{llm_backend(model)} returned invalid output after {attempts} "
        f"attempts: {last[:200]!r}"
    )


_NOISE_PREFIXES = (
    "here is",
    "here's",
    "commit message:",
    "suggested commit",
    "changelog:",
    "pr description",
    "pull request",
    "title:",
)

_COMMIT_TYPES = "feat|fix|refactor|docs|test|chore|perf|build|ci|style|revert"
_COMMIT_SUBJECT_RE = re.compile(rf"^({_COMMIT_TYPES})(\([A-Za-z0-9_./-]+\))?!?: \S.*$")

COMMIT_REPAIR_HINT = (
    "Your previous output was REJECTED. Output ONLY one Conventional Commits "
    "subject line, <= 80 chars, exactly like `fix(parser): handle empty input`. "
    "It MUST start with one of feat/fix/refactor/docs/test/chore/perf/build/ci/style/revert, "
    "an optional (scope), then ': '. No preamble, no code fences, no quotes."
)


def validate_commit_message(raw: str) -> Optional[str]:
    """Conventional Commits validator: normalized message, or None.

    Only the subject is strictly enforced (type whitelist, optional scope,
    <= 80 chars). Body lines are kept but capped at 3, so a 0.5B model isn't
    retried forever for writing prose instead of bullets.
    """
    lines = [ln.rstrip() for ln in strip_fences(raw).splitlines()]
    while lines and (
        not lines[0].strip() or lines[0].strip().lower().startswith(_NOISE_PREFIXES)
    ):
        lines.pop(0)
    if not lines:
        return None
    subject = lines[0].strip()
    if len(subject) > 80 or not _COMMIT_SUBJECT_RE.fullmatch(subject):
        return None
    body = [ln.rstrip() for ln in lines[1:] if ln.strip().startswith("- ")][:3]
    return "\n".join([subject, "", *body]).rstrip() if body else subject


CHANGELOG_REPAIR_HINT = (
    "Your previous output was REJECTED. Output ONLY changelog bullet lines, "
    "each starting with '- ', each <= 100 chars, in English, one per input commit. "
    "No headers, no dates, no code fences, no preamble."
)


def validate_changelog(raw: str, *, one_line: bool = False) -> Optional[str]:
    """Keep-a-Changelog bullets: normalized text, or None."""
    lines = [
        ln.strip()
        for ln in strip_fences(raw).splitlines()
        if ln.strip() and not ln.strip().lower().startswith(_NOISE_PREFIXES)
    ]
    if not lines:
        return None
    if one_line:
        s = lines[0].lstrip("-").strip()
        return "- " + s if s and len(s) <= 100 else None
    out = []
    for ln in lines[:20]:
        if not ln.startswith("-"):
            return None
        s = ln.lstrip("-").strip()
        if not s or len(s) > 100:
            return None
        out.append("- " + s)
    return "\n".join(out) if out else None


PR_REPAIR_HINT = (
    "Your previous output was REJECTED. Output ONLY a PR title line (<= 80 chars), "
    "a blank line, then 0-3 bullet lines starting with '- '. "
    "No code fences, no preamble, no explanation."
)


def validate_pr_desc(raw: str) -> Optional[str]:
    """PR title + <=3 bullets: normalized text, or None."""
    lines = [ln.rstrip() for ln in strip_fences(raw).splitlines()]
    while lines and (
        not lines[0].strip() or lines[0].strip().lower().startswith(_NOISE_PREFIXES)
    ):
        lines.pop(0)
    if not lines:
        return None
    title = lines[0].strip().lstrip("#").strip()
    if not title or len(title) > 80:
        return None
    body = [ln.strip() for ln in lines[1:] if ln.strip()][:3]
    return "\n".join([title, "", *body]).rstrip() if body else title


def make_enum_validator(choices, *, casefold: bool = True) -> Validator:
    """classify: return the canonical choice, or None."""
    table = {(c.casefold() if casefold else c): c for c in choices}

    def _v(raw):
        t = strip_fences(raw).strip().strip("\"'` .,;:")
        return table.get(t.casefold() if casefold else t)

    return _v


def make_json_validator(required_keys=()) -> Validator:
    """fix-json / extract: return canonical JSON text, or None."""

    def _v(raw):
        m = re.search(r"\{.*\}|\[.*\]", strip_fences(raw), re.DOTALL)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
        except (json.JSONDecodeError, TypeError):
            return None
        if isinstance(obj, dict) and not all(k in obj for k in required_keys):
            return None
        if isinstance(obj, list) and required_keys:
            return None
        if not isinstance(obj, (dict, list)):
            return None
        return json.dumps(obj, ensure_ascii=False)

    return _v


# Embedding / rerank (non-chat endpoints, typically port 8081 / 8082)
# -------------------------------------------------------------------
def cosine_similarity(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _embed_chunk(texts, host, model, timeout, endpoint):
    payload = {"input": texts}
    if model:
        payload["model"] = model
    resp = requests.post(
        f"{host.rstrip('/')}{endpoint}",
        headers={"Content-Type": "application/json; charset=utf-8"},
        data=safe_json_dumps(payload).encode("utf-8", errors="replace"),
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json().get("data", [])
    out = [None] * len(texts)
    for item in data:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        emb = item.get("embedding")
        if isinstance(idx, int) and 0 <= idx < len(texts) and emb:
            out[idx] = emb
    if any(v is None for v in out):
        # Some builds return embeddings in input order without `index`.
        ordered = [
            d.get("embedding")
            for d in data
            if isinstance(d, dict) and d.get("embedding")
        ]
        if len(ordered) == len(texts):
            out = ordered
        else:
            raise RuntimeError("Unexpected /v1/embeddings response shape")
    return out


def call_embed(
    texts,
    host: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 60,
    endpoint: str = "/v1/embeddings",
    batch_size: int = 64,
) -> list:
    """Return one vector per input text. Batches keep requests small."""
    host = host or os.environ.get("LLM_EMBED_HOST") or DEFAULT_EMBED_HOST
    vectors = []
    texts = list(texts)
    for i in range(0, len(texts), batch_size):
        vectors.extend(
            _embed_chunk(texts[i : i + batch_size], host, model, timeout, endpoint)
        )
    return vectors


def call_rerank(
    query: str,
    documents,
    host: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 60,
    endpoint: str = "/v1/rerank",
    debug: bool = False,
) -> Optional[list]:
    """Optional reranker: return document indices by relevance, or None on any failure.

    llama.cpp's rerank endpoint/flags vary by build. None means the caller
    should silently fall back to cosine similarity.
    """
    host = host or os.environ.get("LLM_RERANK_HOST") or DEFAULT_RERANK_HOST
    payload = {"query": query, "documents": list(documents)}
    if model:
        payload["model"] = model
    try:
        resp = requests.post(
            f"{host.rstrip('/')}{endpoint}",
            headers={"Content-Type": "application/json; charset=utf-8"},
            data=safe_json_dumps(payload).encode("utf-8", errors="replace"),
            timeout=timeout,
        )
        if resp.status_code >= 400:
            if debug:
                print(f"rerank: HTTP {resp.status_code}, falling back", file=sys.stderr)
            return None
        data = resp.json()
    except Exception as e:
        if debug:
            print(f"rerank: {e}, falling back", file=sys.stderr)
        return None

    items = (
        data.get("results")
        or data.get("data")
        or (data if isinstance(data, list) else [])
    )
    scored = []
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        idx = item.get("index", pos)
        score = item.get("relevance_score", item.get("score"))
        if (
            isinstance(idx, int)
            and isinstance(score, (int, float))
            and 0 <= idx < len(documents)
        ):
            scored.append((idx, float(score)))
    if not scored:
        if debug:
            print("rerank: unexpected response shape, falling back", file=sys.stderr)
        return None
    return [i for i, _ in sorted(scored, key=lambda x: -x[1])]
