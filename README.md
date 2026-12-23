# llm-scripts

Small LLM prompt tasks behind one dispatcher. Each task talks to a local llama.cpp server, or for `deepseek-*` / Kimi model names the DeepSeek API / Kimi Code (OpenAI-compatible) API. The Kimi default model is `kimi-k3.2-flash` (sent to Kimi Code as `k3.2-flash`). Kimi K3.2 Flash always runs with thinking enabled and `high` reasoning effort; temperature/max_tokens are left to server defaults.

## Requirements

- [uv](https://docs.astral.sh/uv/) — runs the PEP 723 scripts and installs `requests` per script on first use
- Python 3.12+ (managed by uv)
- A local llama.cpp server, `DEEPSEEK_API_KEY` for DeepSeek models, and/or `KIMI_API_KEY` for Kimi models

## Usage

```sh
llm.sh --prompt <name> [--model <model>] [--host <url>] [--message <text> | --clipboard | --stdin] [--copy] [options...]
```

Text input for prompts comes from `--message <text>`, `--clipboard` (the latest clipboard text), or piped stdin (detected automatically for text prompts). `--stdin` is still accepted explicitly and is required for prompts whose default input is git (`commit`, `changelog`, `pr-desc`, `similar-commit`). `--copy` also copies the output to the clipboard. `--` stops `llm.sh` from consuming its own flags; everything after it is passed to the prompt script.

| prompt | does |
| :- | :- |
| abbreviate | expand or shorten abbreviations, optional cache |
| changelog | turn a git log range into changelog bullets |
| comment | add line-by-line comments to code |
| commit | write a commit message from a staged diff |
| commit-fix | repair an existing commit message |
| explain | explain a concept in simple terms |
| grammar | correct grammar and spelling |
| lambda-replace | turn replace examples into Python lambdas |
| mds-trans | translate Markdown/TXT files (placeholder-preserving) |
| pr-desc | PR title plus up to three bullets from a branch |
| similar-commit | find the most similar existing commit subjects |
| summarize | key points and a short summary |
| translate | translate text, with auto-detected direction modes |

```sh
llm.sh --prompt translate --style serious --message "text"
llm.sh --prompt grammar --clipboard --copy
llm.sh --prompt changelog --range v1.2.0..HEAD --one-line
git add -p && llm.sh --host http://localhost:8010 --prompt commit --model commit-splitter-4b
git diff --cached | llm.sh --prompt commit --stdin
```

```sh
# translate Markdown/TXT files
mds_trans.sh
# translate SRT/VTT subtitles
subs_trans.sh
```

## Notes

- Text prompts take `--message <text>`, `--clipboard`, or piped stdin; bare trailing text arguments are no longer accepted. Use `--` before flags meant for the prompt script itself (for example `--prompt` for a custom `grammar` system prompt). Run `llm.sh --help` for usage and the prompt list.
- `abbreviate` caches in `cache/llm_abbreviate.txt` (whole `cache/` is gitignored), created on first run from `lib/data/abbreviation.txt`. That file is also your table: edit it directly (`phrase | abbr`, one per line). `--include <file>` replaces it with your own table(s) and turns off cache use; relative paths are relative to `llm.sh`.
- `similar-commit` uses the embedding server, not the chat server; a plain `--host` is remapped to `--embed-host` for it.
