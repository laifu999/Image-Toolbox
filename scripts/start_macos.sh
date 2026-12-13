#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo "Run this launcher on Apple Silicon macOS in a native ARM64 terminal." >&2
    exit 1
fi
python="$root/.venv-macos/bin/python"
if [ ! -x "$python" ]; then
    echo "Install first with: sh scripts/install_macos.sh" >&2
    exit 1
fi
# Keep the caller's working directory so relative CLI image paths still work.
exec "$python" "$root/main.py" "$@"
