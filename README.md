# llm-scripts

Small LLM prompt tasks behind one dispatcher. Each task talks to a local llama.cpp server or, for `deepseek-*` model names, the DeepSeek API.

## Requirements

- [uv](https://docs.astral.sh/uv/) — runs the PEP 723 scripts and installs `requests` per script on first use
- Python 3.12+ (managed by uv)
- A local llama.cpp server, and/or `DEEPSEEK_API_KEY` for DeepSeek models

`llm.sh` resolves its own directory, so it works from any working directory.

## Usage

```sh
llm.sh --prompt <name> [--model <model>] [--host <url>] <text | --stdin>
```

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

Arguments after `--prompt` are passed to the task script, so task options work:

```sh
llm.sh --prompt translate --style serious "text"
llm.sh --prompt changelog --range v1.2.0..HEAD --one-line
git add -p && llm.sh --host http://localhost:8010 --prompt commit --model commit-splitter-4b
```

## Standalone script

`mds_trans.sh` takes files instead of text: it picks the language pair
interactively and writes the result next to each input. Run it directly, or point
a SendTo shortcut / Thunar custom action at it.

```sh
mds_trans.sh                              # menu: source and target language
mds_trans.sh --source=en --target=zh a.md b.txt
```

It calls `llm.sh --prompt mds-trans`, which writes `a.zh.md` next to each input,
keeps Markdown structure (code blocks, links, frontmatter, placeholders) intact and
cleans up CJK punctuation and spacing. `DEEPSEEK_API_KEY` is required.

## Notes

- `abbreviate` caches in `cache/llm_abbreviate.txt` (whole `cache/` is gitignored), created on first run from `lib/data/abbreviation.txt`. That file is also your table: edit it directly (`phrase | abbr`, one per line). `--include <file>` replaces it with your own table(s) and turns off cache use; relative paths are relative to `llm.sh`.
- `similar-commit` uses the embedding server, not the chat server; a plain `--host` is remapped to `--embed-host` for it.
