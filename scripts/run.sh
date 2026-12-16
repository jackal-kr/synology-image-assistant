#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
: "${ASSISTANT_ORIGIN:?Set the exact Firefox extension origin (moz-extension://UUID)}"
python3 -c 'from PIL import Image,ImageCms'
/usr/bin/python3 -c 'import socketio, aiohttp'
command -v ffmpeg >/dev/null
command -v ffprobe >/dev/null
umask 077
runtime_base=${XDG_RUNTIME_DIR:-/tmp}
[[ -d "$runtime_base" && -w "$runtime_base" ]] || runtime_base=/tmp
runtime=$(mktemp -d "$runtime_base/ia-preview.XXXXXXXX")
spool=""
corepid=''; gatewaypid=''
cleanup(){ if [[ -n "$gatewaypid" ]]; then kill "$gatewaypid" 2>/dev/null || true; wait "$gatewaypid" 2>/dev/null || true; fi; if [[ -n "$corepid" ]]; then kill "$corepid" 2>/dev/null || true; wait "$corepid" 2>/dev/null || true; fi; rm -rf -- "$runtime"; if [[ -n "$spool" ]]; then rm -rf -- "$spool"; fi; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cache="${XDG_CACHE_HOME:-$HOME/.cache}/synology-image-assistant"
mkdir -p "$cache"
spool=$(mktemp -d "$cache/preview.XXXXXXXX")
ASSISTANT_MODE="${ASSISTANT_MODE:-preview}" TMPDIR="$spool" /usr/bin/python3 core/application.py "$runtime/core.sock" --spool "$spool" & corepid=$!
for ((i=0;i<100;i++)); do [[ -S "$runtime/core.sock" ]] && break; kill -0 "$corepid"; sleep .05; done
[[ -S "$runtime/core.sock" ]]
export PORT=18766 ASSISTANT_CORE_SOCKET="$runtime/core.sock" ASSISTANT_MODE="${ASSISTANT_MODE:-preview}"
/usr/bin/python3 core/python_gateway.py & gatewaypid=$!
wait -n "$corepid" "$gatewaypid"
# Either child exiting without a stop signal is unexpected.
exit 1
