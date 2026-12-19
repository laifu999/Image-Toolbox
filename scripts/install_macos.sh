#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo "Run this installer on Apple Silicon macOS in a native ARM64 terminal." >&2
    exit 1
fi
macos=$(sw_vers -productVersion)
if [ "${macos%%.*}" -lt 13 ]; then
    echo "Image Toolbox requires macOS 13 or newer with its current Qt version." >&2
    exit 1
fi

python=${PYTHON311:-python3.11}
check_python='import platform, sys; sys.exit(0 if sys.version_info[:2] == (3, 11) and platform.machine() == "arm64" else 1)'
if ! "$python" -I -c "$check_python"; then
    echo "Install native ARM64 Python 3.11 or set PYTHON311 to its executable." >&2
    exit 1
fi
venv="$root/.venv-macos"
if [ ! -x "$venv/bin/python" ]; then
    "$python" -I -m venv "$venv"
fi
if ! "$venv/bin/python" -I -c "$check_python"; then
    echo "The existing .venv-macos uses the wrong Python version or architecture. Move it aside and retry." >&2
    exit 1
fi
"$venv/bin/python" -I -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: -r "$root/requirements.txt"
"$venv/bin/python" -I -m pip check
