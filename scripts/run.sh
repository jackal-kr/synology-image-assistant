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
# Systemd sends TERM to the supervisor. Drain is performed by lifecycle.py
# before an ordinary UI Exit. Stop the gateway first, then the private core.
report_failure() {
    /usr/bin/python3 -c 'import sys; sys.path.insert(0,"core"); from diagnostics import event; event("service_failed",reason=sys.argv[1],code=int(sys.argv[2]))' "$1" "$2" || true
}
cleanup(){
    local rc=$? child_status=0 pid
    trap - EXIT
    trap '' TERM INT
    for pid in "$gatewaypid" "$corepid"; do
        [[ -n "$pid" ]] || continue
        kill -TERM "$pid" 2>/dev/null || true
        child_status=0
        wait "$pid" || child_status=$?
        if [[ "$rc" == 0 && "$child_status" != 0 && "$child_status" != 143 ]]; then
            report_failure child_shutdown_failed "$child_status"
            rc=1
        fi
    done
    rm -rf -- "$runtime"
    if [[ -n "$spool" ]]; then rm -rf -- "$spool"; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 0' INT TERM
cache="${XDG_CACHE_HOME:-$HOME/.cache}/synology-image-assistant"
mkdir -p "$cache"
spool=$(mktemp -d "$cache/preview.XXXXXXXX")
ASSISTANT_MODE="${ASSISTANT_MODE:-preview}" TMPDIR="$spool" /usr/bin/python3 core/application.py "$runtime/core.sock" --spool "$spool" & corepid=$!
for ((i=0;i<100;i++)); do [[ -S "$runtime/core.sock" ]] && break; kill -0 "$corepid"; sleep .05; done
[[ -S "$runtime/core.sock" ]]
export PORT=18766 ASSISTANT_CORE_SOCKET="$runtime/core.sock" ASSISTANT_MODE="${ASSISTANT_MODE:-preview}"
/usr/bin/python3 core/python_gateway.py & gatewaypid=$!
status=0
wait -n "$corepid" "$gatewaypid" || status=$?
# Either child exiting without an explicit supervisor stop is unexpected.
report_failure child_exited "$status"
exit 1
