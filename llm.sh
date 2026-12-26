#!/bin/bash
# llm.sh --prompt <name> [--model <model>] [--host <host>] [--include <file>]... [options...] [-- args...]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

print_help() {
	cat <<'EOF'
usage: llm.sh --prompt <name> [--model <model>] [--host <host>] [--include <file>]... [options...] [-- args...]
       Text input: --message <text>, --clipboard, or piped stdin (use --stdin for git-based prompts).
       Output: --copy also copies the result to the clipboard.
       -- ends llm.sh option parsing; remaining arguments go to the prompt script.

prompts:
EOF
	local f name
	for f in "$SCRIPT_DIR"/lib/llm_*.py; do
		name="${f##*/}"
		name="${name#llm_}"
		name="${name%.py}"
		echo "  ${name//_/-}"
	done
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
	print_help
	exit 0
fi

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
		# Absolute, ~ and env-var paths are left for Python to expand.
		case "$2" in
		[A-Za-z]:* | /* | '~'* | '$'* | '%'*)
			include_args+=(--include "$2")
			;;
		*)
			include_args+=(--include "$(realpath -m -- "$SCRIPT_DIR/$2")")
			;;
		esac
		shift 2
		;;
	--)
		shift
		input+=("$@")
		break
		;;
	*)
		input+=("$1"); shift
		;;
	esac
done

[[ -n "$prompt" ]] || {
	print_help >&2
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
