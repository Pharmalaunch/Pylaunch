#!/bin/bash
# Double-click this file in Finder to open PharmaLayout.
#
# The first run takes a couple of minutes: it builds a private Python
# environment inside this folder so nothing on the rest of the machine is
# touched. Every run after that starts in a second or two.
#
# If macOS refuses to open it the first time, right-click the file and choose
# Open, then confirm. That is Gatekeeper asking about a downloaded script; it
# only asks once.

set -euo pipefail
cd "$(dirname "$0")"

VENV=".venv"
PYTHON=""

for candidate in python3.12 python3.13 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
            PYTHON="$candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON" ]; then
    echo
    echo "  PharmaLayout needs Python 3.12 or newer, and this Mac does not have it."
    echo
    echo "  Install it once from https://www.python.org/downloads/macos/"
    echo "  then double-click this file again."
    echo
    read -r -p "  Press Return to close. "
    exit 1
fi

if [ ! -d "$VENV" ]; then
    echo "  First run: setting up. This takes a couple of minutes."
    "$PYTHON" -m venv "$VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

if ! python -c "import pharma_layout" >/dev/null 2>&1; then
    echo "  Installing PharmaLayout..."
    python -m pip install --quiet --upgrade pip
    python -m pip install --quiet -e .
fi

echo
python -m pharma_layout.launch
echo
read -r -p "  PharmaLayout has stopped. Press Return to close this window. "
