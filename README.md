# llm-prompts

Small LLM prompt tasks behind one dispatcher. Each task talks to a local
llama.cpp server or, for `deepseek-*` model names, the DeepSeek API.

## Requirements

- [uv](https://docs.astral.sh/uv/) — runs the PEP 723 scripts and installs
  `requests` per script on first use
- Python 3.12+ (managed by uv)
- A llama.cpp server on `http://127.0.0.1:8080`, and/or `DEEPSEEK_API_KEY` for
  DeepSeek models

## Install

No package install is needed. Put the directory on PATH and write aliases:

```sh
export PATH="$HOME/Share/projs/llm-prompts:$PATH"

alias transd='llm.sh --prompt translate --model deepseek-flash'
alias sumd='llm.sh --prompt summarize --model deepseek-flash'
```

`llm.sh` resolves its own directory, so it works from any working directory.

## Usage

```sh
llm.sh --prompt <name> [--model <model>] [--host <url>] <text | --stdin>
```

`--prompt` names the task; it maps to `lib/llm_<name>.py` with `-` replaced by
`_` (`lambda-replace` runs `llm_lambda_replace.py`).

| --prompt | does |
| --- | --- |
| abbreviate | expand or shorten abbreviations, optional cache |
| changelog | turn a git log range into changelog bullets |
| comment | add line-by-line comments to code |
| commit | write a commit message from a staged diff |
| commit-fix | repair an existing commit message |
| explain | explain a concept in simple terms |
| grammar | correct grammar and spelling |
| lambda-replace | turn replace examples into Python lambdas |
| pr-desc | PR title plus up to three bullets from a branch |
| similar-commit | find the most similar existing commit subjects |
| summarize | key points and a short summary |
| translate | translate text, with auto-detected direction modes |

Arguments after `--prompt` are passed to the task script, so task options work:

```sh
llm.sh --prompt translate --style serious "text"
llm.sh --prompt changelog --range v1.2.0..HEAD --one-line
```

`translate`'s preset flag is `--style` here; it was `--prompt` before, which
would collide with the dispatcher.

## Environment

- `LLM_HOST` — default chat host (a plain `--host` overrides it)
- `LLM_EMBED_HOST`, `LLM_RERANK_HOST` — `similar-commit` servers
- `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL` — DeepSeek backend
- `LLM_AUTO_MODE` — `translate` direction list

## Notes

- `abbreviate` caches in `./.llm_abbreviate/cache.txt` (gitignored).
- `similar-commit` uses the embedding server, not the chat server; a plain
  `--host` is remapped to `--embed-host` for it.
- `context/lib/md_llm_trans.py` in the scripts repo still imports
  `lib/llm_utils` from its own tree. Point its `sys.path` here before deleting
  the old copy.

## License

MIT
