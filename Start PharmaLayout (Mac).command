#!/bin/bash
# Double-click this file in Finder to open PharmaLayout.
#
# It checks the four things it needs, fixes what it can, and tells you plainly
# what it cannot. Nothing is installed without asking you first: this script
# runs on your machine, and a program that changes your machine while you watch
# a progress bar is not one you should have to trust.
#
# If macOS refuses to open it the first time, right-click the file and choose
# Open, then confirm. That is Gatekeeper asking about a downloaded script; it
# only asks once.

set -uo pipefail
cd "$(dirname "$0")"

readonly NEEDS_MAJOR=3
readonly NEEDS_MINOR=12
readonly PYTHON_PKG_URL="https://www.python.org/ftp/python/3.12.8/python-3.12.8-macos11.pkg"
readonly VENV=".venv"

bold=$'\033[1m'; dim=$'\033[2m'; red=$'\033[31m'; green=$'\033[32m'; off=$'\033[0m'

say()   { printf '%s\n' "$*"; }
step()  { printf '\n%s==>%s %s%s\n' "$bold" "$off" "$bold" "$1$off"; }
info()  { printf '    %s%s%s\n' "$dim" "$1" "$off"; }
good()  { printf '    %s✓%s %s\n' "$green" "$off" "$1"; }
fail()  { printf '\n    %s✗ %s%s\n' "$red" "$1" "$off"; }

# Every exit goes through here, so the window never closes on an unread message.
finish() {
    local code=$1
    printf '\n'
    read -r -p "  Press Return to close this window. " _ || true
    exit "$code"
}

banner() {
    clear 2>/dev/null || true
    say ""
    say "  ${bold}PharmaLayout${off}"
    say "  ${dim}Equipment Matrix in, conceptual facility floor plan out.${off}"
    say "  ${dim}Everything runs on this Mac. Nothing is uploaded anywhere.${off}"
    say ""
}

# Ask a yes/no question. Anything but an explicit yes is a no, because the
# default for "shall I change your machine" is not yes.
confirm() {
    local answer=""
    printf '\n    %s [y/N] ' "$1"
    read -r answer || true
    [[ "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]
}

# ---------------------------------------------------------------- 1. Python

is_new_enough() {
    "$1" -c "import sys; raise SystemExit(0 if sys.version_info >= ($NEEDS_MAJOR, $NEEDS_MINOR) else 1)" \
        >/dev/null 2>&1
}

find_python() {
    local candidate
    for candidate in python3.13 python3.12 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 && is_new_enough "$candidate"; then
            command -v "$candidate"
            return 0
        fi
    done
    # A Homebrew or python.org install that is not on this shell's PATH yet.
    # Newly installed interpreters routinely are not, and telling somebody to
    # open a new terminal is telling them the program does not work.
    for candidate in \
        /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
        /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 \
        /usr/local/bin/python3.13 /usr/local/bin/python3.12
    do
        if [ -x "$candidate" ] && is_new_enough "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

install_python() {
    local pkg="$TMPDIR/pharmalayout-python.pkg"

    if command -v brew >/dev/null 2>&1; then
        info "Homebrew is already here, so this uses it."
        info "You may be asked for your password."
        brew install "python@${NEEDS_MAJOR}.${NEEDS_MINOR}" || return 1
        return 0
    fi

    info "Downloading the official installer from python.org (about 45 MB)."
    curl --fail --location --progress-bar --output "$pkg" "$PYTHON_PKG_URL" || return 1

    say ""
    info "macOS will now ask for your password. That is the system installer,"
    info "not this script -- installing Python needs administrator rights."
    say ""
    sudo installer -pkg "$pkg" -target / || return 1
    rm -f "$pkg"
    return 0
}

ensure_python() {
    step "Checking for Python ${NEEDS_MAJOR}.${NEEDS_MINOR} or newer"

    if PYTHON="$(find_python)"; then
        good "Found $("$PYTHON" -c 'import sys; print("Python %d.%d.%d" % sys.version_info[:3])')"
        return 0
    fi

    info "PharmaLayout is written in Python, and this Mac does not have a new"
    info "enough version. Python is free, made by the Python Software"
    info "Foundation, and installing it changes nothing else on your Mac."

    if ! confirm "Install Python ${NEEDS_MAJOR}.${NEEDS_MINOR} now?"; then
        fail "Nothing was installed."
        say ""
        info "To do it yourself: https://www.python.org/downloads/macos/"
        info "Then double-click this file again."
        return 1
    fi

    if ! install_python; then
        fail "The install did not finish."
        say ""
        info "Install it by hand from https://www.python.org/downloads/macos/"
        info "then double-click this file again."
        return 1
    fi

    if ! PYTHON="$(find_python)"; then
        fail "Python installed, but this window cannot see it yet."
        say ""
        info "Close this window and double-click the file again -- the new"
        info "install will be on the path by then."
        return 1
    fi
    good "Installed $("$PYTHON" -c 'import sys; print("Python %d.%d.%d" % sys.version_info[:3])')"
    return 0
}

# ------------------------------------------------------- 2. the environment

ensure_venv() {
    step "Preparing a private environment for PharmaLayout"

    # A virtual environment built by a different interpreter than the one we
    # just found is the commonest way this breaks after a Python upgrade: it
    # keeps pointing at an interpreter that is gone.
    if [ -d "$VENV" ] && ! "$VENV/bin/python" -c "" >/dev/null 2>&1; then
        info "The existing environment is stale. Rebuilding it."
        rm -rf "$VENV"
    fi

    if [ ! -d "$VENV" ]; then
        info "First run: this takes a minute or two."
        "$PYTHON" -m venv "$VENV" || { fail "Could not create the environment."; return 1; }
    fi
    good "Environment ready, inside this folder only."
    return 0
}

# Whether every library is *importable*, not merely recorded as installed.
# `import pharma_layout` is a version string and nothing else: it succeeds on
# an environment where pandas never finished downloading, which is how a
# half-installed machine gets told it is ready and fails minutes later.
libraries_ready() {
    "$VENV/bin/pharmalayout" selfcheck >/dev/null 2>&1
}

ensure_package() {
    step "Checking PharmaLayout and the libraries it needs"

    if libraries_ready; then
        "$VENV/bin/pharmalayout" selfcheck
        good "Nothing to install."
        return 0
    fi

    info "Installing PharmaLayout and its libraries: pandas, numpy, scipy,"
    info "openpyxl and jsonschema. This needs the internet, once -- after"
    info "this it works with the internet switched off."
    "$VENV/bin/python" -m ensurepip --upgrade >/dev/null 2>&1
    "$VENV/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1
    if ! "$VENV/bin/python" -m pip install --quiet -e . ; then
        fail "The install did not finish."
        say ""
        info "The usual cause is no internet connection. Check, then"
        info "double-click this file again."
        return 1
    fi

    # pip exiting zero is not the same as every library being usable. It is
    # the last moment this can be caught before a person is looking at a
    # traceback instead of a floor plan.
    if ! libraries_ready; then
        fail "The install finished, but not everything works."
        say ""
        "$VENV/bin/pharmalayout" selfcheck || true
        say ""
        info "Delete the .venv folder beside this file and try again."
        return 1
    fi
    "$VENV/bin/pharmalayout" selfcheck
    good "Installed."
    return 0
}

# --------------------------------------------------------------------- run

banner
ensure_python  || finish 1
ensure_venv    || finish 1
ensure_package || finish 1

step "Starting"
info "Your browser opens in a moment. Leave this window open while you use it."
info "To stop: close the browser tab, then press Control-C here."
say ""

"$VENV/bin/python" -m pharma_layout.launch
status=$?

say ""
if [ "$status" -eq 0 ]; then
    good "PharmaLayout has stopped. Your drawings are in Documents/PharmaLayout."
else
    fail "PharmaLayout stopped unexpectedly (code $status)."
    info "The message above says why."
fi
finish "$status"
