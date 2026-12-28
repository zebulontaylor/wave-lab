#!/usr/bin/env bash
# Send only the test's inputs. A failed master must never reopen on another CAE backend.
set -euo pipefail
lab=$(cd "$(dirname "$0")/.." && pwd)
case "${1-}" in
    wave-rv32|wave-array|wave-physical) project=$1 ;;
    *) echo "Usage: $0 {wave-array|wave-rv32|wave-physical}" >&2; exit 2 ;;
esac
[[ $# == 1 ]] || exit 2
design="$lab/../$project"
files=$(python3 "$lab/scripts/vcs.py" "$project" --sources)
mapfile -t sources <<< "$files"
for source in "${sources[@]}"; do
    [[ -f "$design/$source" ]] || { echo "Missing $design/$source" >&2; exit 2; }
done
mkdir -p "$design/build/vcs"
logs=$(mktemp -d "$design/build/vcs/run.XXXXXXXX")
echo "Local results in $logs"
host=ztaylor6@best-linux.cae.wisc.edu
local_dir=$(mktemp -d)
socket=$local_dir/ssh
remote=
cae_session() {
    ssh -o BatchMode=yes -o ControlMaster=no -o ProxyCommand=false -S "$socket" "$host" "$@"
}
cleanup() {
    if [[ "$remote" =~ ^/tmp/wavepipe\.[[:alnum:]]{8}$ ]]; then
        cae_session "rm -rf -- '$remote'" >/dev/null 2>&1 || true
    fi
    ssh -S "$socket" -O exit "$host" >/dev/null 2>&1 || true
    rm -rf -- "$local_dir"
}
trap cleanup EXIT
timeout 190s ssh -MNf -o BatchMode=yes -o ConnectTimeout=25 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 \
    -o ControlPersist=30m -S "$socket" "$host" 2>"$logs/connect.log" || {
    code=$?
    { cat "$logs/connect.log"; echo "SSH master failed before staging. Exit code $code"; } >"$logs/summary.log"
    cat "$logs/summary.log" >&2
    exit "$code"
}
remote=$(cae_session 'mktemp -d /tmp/wavepipe.XXXXXXXX')
[[ "$remote" =~ ^/tmp/wavepipe\.[[:alnum:]]{8}$ ]] || exit 1
tar -cf - -C "$lab" scripts/vcs.py -C "$design" "${sources[@]}" |
    cae_session "tar -C '$remote' -xf -"
status=0
cae_session "cd '$remote' && mkdir -p build/vcs && hostname && module load synopsys/vcs-mx/2026.03 && python3 scripts/vcs.py '$project'" \
    >"$logs/summary.log" 2>&1 || status=$?
echo "Regression exit code $status" >>"$logs/summary.log"
cat "$logs/summary.log"
# Keep compiler logs on failure and propagate the regression's exit code first.
transfer=0
cae_session "cd '$remote/build/vcs' && tar -cf - -- *.log" | tar -C "$logs" -xf - || transfer=$?
if ((status)); then exit "$status"; fi
if ((transfer)); then exit "$transfer"; fi
if [[ $project == wave-physical ]]; then
    python3 -B "$lab/scripts/verify_trace.py" "$logs" 2>&1 | tee -a "$logs/summary.log"
fi
