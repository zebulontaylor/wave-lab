#!/usr/bin/env bash
# Export matching committed sources without switching any working tree.
set -euo pipefail
if (( $# )); then
    echo "Usage: $0" >&2
    exit 2
fi

lab=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
# Use the lab commit that recorded the pins, even if HEAD has moved on.
revision=$(git -C "$lab" log -1 --format=%H -- checkpoint.txt)
if [[ -z $revision ]]; then
    echo "Missing committed checkpoint.txt in $lab" >&2
    exit 1
fi
pins=$(git -C "$lab" show "$revision:checkpoint.txt")
declare -A commits=([wave-lab]="$revision")
while read -r name hash; do
    case "$name" in
        wave-array|wave-eda|wave-physical|wave-rv32) ;;
        *) echo "Unexpected repository in checkpoint.txt: $name" >&2; exit 1 ;;
    esac
    if [[ ! $hash =~ ^[0-9a-f]{40}$ || -n ${commits[$name]:-} ]]; then
        echo "Invalid or duplicate checkpoint entry for $name" >&2
        exit 1
    fi
    commits[$name]=$hash
done <<< "$pins"

repos=(wave-lab wave-array wave-eda wave-physical wave-rv32)
for name in "${repos[@]}"; do
    hash=${commits[$name]:-}
    if [[ -z $hash ]] || ! git -C "$lab/../$name" cat-file -e "$hash^{commit}" 2>/dev/null; then
        echo "Missing $name commit $hash. Check the sibling checkout and its history." >&2
        exit 1
    fi
done

out=$(mktemp -d "${TMPDIR:-/tmp}/wavepipe.XXXXXXXX")
for name in "${repos[@]}"; do
    git -C "$lab/../$name" archive --prefix="$name/" "${commits[$name]}" | tar -xf - -C "$out"
done
printf '%s\n' "$out"
