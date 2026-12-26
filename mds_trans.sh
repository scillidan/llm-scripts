#!/usr/bin/env bash
# Translate Markdown/TXT files using llama.cpp, DeepSeek, or Kimi (preserving formatting)
#
# Markdown placeholder/tokenization strategy adapted from:
#   https://github.com/rockbenben/md-translator
#
# Model language support (see lib/llm_mds_trans.py for full list):
#   gemma-3-12b-it        https://ai.google.dev/gemma/core/cards/gemma-3  (140+)
#   translategemma-12b-it-i1  https://ai.google.dev/gemma/core/translate-gemma (~30)
#
# Requires:
#   uv (https://docs.astral.sh/uv/)
#   llama.cpp server running, DEEPSEEK_API_KEY for DeepSeek, or KIMI_API_KEY for Kimi
#
# Usage:
#   Windows:
#     Create a .lnk shortcut to this script in the SendTo folder, then:
#     Select .md/.txt files > Right-click > Send To > mds_trans
#
#   Linux (Thunar):
#     Edit > Configure custom actions > Add action with command: /path/to/script.sh %F
#
#   Command line:
#     ./script.sh <file1.md> <file2.txt> ...
#
#   Non-interactive (skip menu):
#     ./script.sh --model=gemma-3-12b-it --source=en --target=zh <file1.md>
#     ./script.sh --backend=deepseek --source=en --target=zh <file1.md>
#     ./script.sh --backend=kimi --source=en --target=zh <file1.md>
#     LLM_TRANS_MODEL=gemma-3-12b-it LLM_TRANS_SRC=en LLM_TRANS_TGT=zh ./script.sh <file1.md>
#
# ── Built-in ENV defaults ─────────────────────────────────────────────────────
# Set externally to skip the interactive menu. Precedence: --args > ENV > menu.
#   LLM_BACKEND=llamacpp|deepseek|kimi
#   LLM_TRANS_MODEL=gemma-3-12b-it
#   LLM_TRANS_SRC=en
#   LLM_TRANS_TGT=zh

# ── Parse --args ─────────────────────────────────────────────────────────────

arg_backend=""
arg_model=""
arg_source=""
arg_target=""

while [ $# -gt 0 ]; do
	case "$1" in
	--backend=*)
		arg_backend="${1#--backend=}"
		shift
		;;
	--model=*)
		arg_model="${1#--model=}"
		shift
		;;
	--source=*)
		arg_source="${1#--source=}"
		shift
		;;
	--target=*)
		arg_target="${1#--target=}"
		shift
		;;
	*)
		break
		;;
	esac
done

# ── File checks ──────────────────────────────────────────────────────────────

if [ $# -eq 0 ]; then
	echo "Error: No files selected"
	echo "Press Enter to exit..."
	read -r _
	exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
	echo "Error: uv not found (https://docs.astral.sh/uv/)"
	echo "Press Enter to exit..."
	read -r _
	exit 1
fi

# ── Model selection ──────────────────────────────────────────────────────────

# Available models (display-name:model-tag)
MODELS="Gemma-3-12b:gemma-3-12b-it TranslateGemma-12b:translategemma-12b-it-i1 DeepSeek-Flash:deepseek-flash Kimi-K3.2-Flash:kimi-k3.2-flash"
BACKEND="${arg_backend:-${LLM_BACKEND:-}}"

if [ -n "$arg_model" ]; then
	MODEL="$arg_model"
elif [ -n "$LLM_TRANS_MODEL" ]; then
	MODEL="$LLM_TRANS_MODEL"
elif [ "$BACKEND" = "deepseek" ]; then
	MODEL="deepseek-flash"
elif [ "$BACKEND" = "kimi" ]; then
	MODEL="kimi-k3.2-flash"
else
	echo "Select model:"
	mnum=0
	for entry in $MODELS; do
		name="${entry%%:*}"
		code="${entry#*:}"
		mnum=$((mnum + 1))
		printf "  %d) %-22s %s\n" "$mnum" "$name" "$code"
	done
	printf "Choice [1]: "
	read -r mchoice
	mchoice=${mchoice:-1}

	if echo "$mchoice" | grep -qE '^[0-9]+$'; then
		MODEL=$(echo "$MODELS" | tr ' ' '\n' | sed -n "${mchoice}p" | cut -d: -f2)
		if [ -z "$MODEL" ]; then
			echo "Error: Invalid selection"
			echo "Press Enter to exit..."
			read -r _
			exit 1
		fi
	else
		MODEL="$mchoice"
	fi
fi

if [ -z "$BACKEND" ]; then
	case "$MODEL" in
	deepseek-*) BACKEND="deepseek" ;;
	kimi* | k3*) BACKEND="kimi" ;;
	*) BACKEND="llamacpp" ;;
	esac
fi
if [ "$BACKEND" != "llamacpp" ] && [ "$BACKEND" != "deepseek" ] && [ "$BACKEND" != "kimi" ]; then
	echo "Error: Invalid backend: $BACKEND"
	echo "Press Enter to exit..."
	read -r _
	exit 1
fi
if [ "$BACKEND" = "deepseek" ] && [ -z "$DEEPSEEK_API_KEY" ]; then
	echo "Error: DEEPSEEK_API_KEY is required for the DeepSeek backend"
	echo "Press Enter to exit..."
	read -r _
	exit 1
fi
if [ "$BACKEND" = "kimi" ] && [ -z "$KIMI_API_KEY" ]; then
	echo "Error: KIMI_API_KEY is required for the Kimi backend"
	echo "Press Enter to exit..."
	read -r _
	exit 1
fi

# Languages: Name:code (alphabetical by name, 2-column layout)
LANGUAGES="Arabic:ar Czech:cs Danish:da Dutch:nl English:en Finnish:fi French:fr German:de Greek:el Hebrew:he Hindi:hi Hungarian:hu Indonesian:id Italian:it Japanese:ja Korean:ko Norwegian:no Polish:pl Portuguese:pt Romanian:ro Russian:ru Simplified-Chinese:zh Spanish:es Swedish:sv Thai:th Traditional-Chinese:zh-tw Turkish:tr Ukrainian:uk Vietnamese:vi Auto-detect:auto"

# ── Source language selection ────────────────────────────────────────────────

if [ -n "$arg_source" ]; then
	SRC_LANG="$arg_source"
elif [ -n "$LLM_TRANS_SRC" ]; then
	SRC_LANG="$LLM_TRANS_SRC"
else
	echo "Source language:"
	cols=0
	num=1
	for entry in $LANGUAGES; do
		name="${entry%%:*}"
		code="${entry#*:}"
		printf "  %2d) %-22s %s" "$num" "$name" "$code"
		cols=$((cols + 1))
		if [ $((cols % 2)) -eq 0 ]; then
			printf "\n"
		fi
		num=$((num + 1))
	done
	if [ $((cols % 2)) -ne 0 ]; then
		printf "\n"
	fi
	printf "Enter number or code [30]: "
	read -r choice
	choice=${choice:-30}

	if echo "$choice" | grep -qE '^[0-9]+$'; then
		SRC_LANG=$(echo "$LANGUAGES" | tr ' ' '\n' | sed -n "${choice}p" | cut -d: -f2)
		if [ -z "$SRC_LANG" ]; then
			echo "Error: Invalid selection"
			echo "Press Enter to exit..."
			read -r _
			exit 1
		fi
	else
		SRC_LANG="$choice"
	fi
fi

# ── Target language selection ────────────────────────────────────────────────

if [ -n "$arg_target" ]; then
	TGT_LANG="$arg_target"
elif [ -n "$LLM_TRANS_TGT" ]; then
	TGT_LANG="$LLM_TRANS_TGT"
else
	echo ""
	echo "Target language:"
	cols=0
	tnum=0
	for entry in $LANGUAGES; do
		name="${entry%%:*}"
		code="${entry#*:}"
		# Skip "Auto-detect" for target
		if [ "$code" = "auto" ]; then
			continue
		fi
		tnum=$((tnum + 1))
		printf "  %2d) %-22s %s" "$tnum" "$name" "$code"
		cols=$((cols + 1))
		if [ $((cols % 2)) -eq 0 ]; then
			printf "\n"
		fi
	done
	if [ $((cols % 2)) -ne 0 ]; then
		printf "\n"
	fi
	printf "Enter number or code [22]: "
	read -r choice
	choice=${choice:-22}

	if echo "$choice" | grep -qE '^[0-9]+$'; then
		# Build target list (without auto)
		TGT_LANGUAGES=$(echo "$LANGUAGES" | tr ' ' '\n' | grep -v ':auto$')
		TGT_LANG=$(echo "$TGT_LANGUAGES" | sed -n "${choice}p" | cut -d: -f2)
		if [ -z "$TGT_LANG" ]; then
			echo "Error: Invalid selection"
			echo "Press Enter to exit..."
			read -r _
			exit 1
		fi
	else
		TGT_LANG="$choice"
	fi
fi

echo ""
echo "Backend: $BACKEND"
echo "Model:   $MODEL"
echo "Source:  $SRC_LANG"
echo "Target:  $TGT_LANG"
echo ""

script_dir="$(cd "$(dirname "$0")" && pwd)"
if [ "$BACKEND" = "deepseek" ]; then
	HOST="${DEEPSEEK_BASE_URL:-https://api.deepseek.com}"
elif [ "$BACKEND" = "kimi" ]; then
	HOST="${KIMI_BASE_URL:-https://api.kimi.com/coding/v1}"
else
	HOST="http://127.0.0.1:8010"
fi

error=0

if ! LLM_BACKEND="$BACKEND" "$script_dir/llm.sh" --prompt mds-trans \
	--host "$HOST" \
	--model "$MODEL" \
	--src-lang "$SRC_LANG" \
	--tgt-lang "$TGT_LANG" \
	"$@"; then
	echo "Error: translation failed"
	error=1
fi

if [ $error -ne 0 ]; then
	echo "Press Enter to exit..."
	read -r _
fi

exit $error
