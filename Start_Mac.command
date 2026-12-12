#!/bin/sh
set -eu
root=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd)
python="$root/runtime/macos-arm64/python/bin/python3.13"
if [ ! -x "$python" ]; then
    echo "Apple Silicon PocketAgent runtime missing or volume does not allow execution." >&2
    exit 2
fi
exec /usr/bin/sandbox-exec -f "$root/scripts/macos-offline.sb" "$python" -I -S -B -X utf8 "$root/scripts/portable_entry.py" "$@"
