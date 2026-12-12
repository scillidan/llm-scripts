#!/bin/bash
# llm.sh --prompt <name> [--model <model>] [--host <host>] [--include <file>]... <input...>

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

host="${LLM_HOST:-}"
host_explicit=0
prompt=""
model=""
input=()
include_args=()

while (($#)); do
	case "$1" in
	--host)
		[[ $# -ge 2 ]] || {
			echo "llm.sh: --host needs a value" >&2; exit 2
		}
		host="$2"
		host_explicit=1; shift 2
		;;
	--prompt)
		[[ $# -ge 2 ]] || {
			echo "llm.sh: --prompt needs a value" >&2; exit 2
		}
		prompt="$2"; shift 2
		;;
	--model)
		[[ $# -ge 2 ]] || {
			echo "llm.sh: --model needs a value" >&2; exit 2
		}
		model="$2"; shift 2
		;;
	--include)
		[[ $# -ge 2 ]] || {
			echo "llm.sh: --include needs a value" >&2; exit 2
		}
		# Relative to this script, so it works from any cwd. Prepend
		# SCRIPT_DIR (a Windows path) rather than cd into it: realpath
		# there yields /c/... which Python cannot open.
		include_args+=(--include "$(realpath -m -- "$SCRIPT_DIR/$2")"); shift 2
		;;
	*)
		input+=("$1"); shift
		;;
	esac
done

[[ -n "$prompt" ]] || {
	echo "usage: llm.sh --prompt <name> [--model <model>] [--host <host>] [--include <file>]... <input...>" >&2
	exit 2
}

host_args=()
[[ -n "$host" ]] && host_args=(--host "$host")

model_args=()
[[ -n "$model" ]] && model_args=(--model "$model")

case "$prompt" in
translate) set -- --style quick "${input[@]}" ;;
abbreviate) set -- --save-cache "${include_args[@]}" "${input[@]}" ;;
# similar-commit talks to the embedding server, not the 8080 chat server.
# Only an explicit --host is remapped; LLM_HOST stays a chat-only default,
# so LLM_EMBED_HOST / port 8081 still win.
similar-commit)
	host_args=()
	((host_explicit)) && host_args=(--embed-host "$host")
	set -- "${input[@]}"
	;;
*) set -- "${include_args[@]}" "${input[@]}" ;;
esac

exec uv run "$SCRIPT_DIR/lib/llm_${prompt//-/_}.py" "${host_args[@]}" "${model_args[@]}" "$@"
