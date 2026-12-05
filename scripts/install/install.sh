#!/bin/sh
# OpenBookTranslation installer for Linux and macOS.
#
#   curl -LsSf https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.sh | sh
#
# Options (after `sh -s --` when piped):
#   --with EXTRAS   optional features, comma-separated: pdf (PDF import), qa (language check)
#   --no-launch     do not open the app at the end
#   --no-desktop    no icon on the desktop (the app menu entry is always added)
#
# What it does:
#   1. installs uv (https://docs.astral.sh/uv/) with Astral's installer when it is missing;
#   2. installs the app with `uv tool install --python 3.12` (uv downloads its own Python);
#   3. records the installation in the data folder (install.json), so the app may update
#      itself when you allow it;
#   4. adds the app to the app menu (`obt shortcuts install`), then opens it.
#
# Running it again upgrades the app in place; your books stay where they are.
# OBT_INSTALL_SPEC overrides what is installed (e.g. a wheel file, for testing).
set -eu

REPO_URL="https://github.com/AlvaroVeloso070/openbooktranslation"
UV_INSTALLER="https://astral.sh/uv/install.sh"
PYTHON_VERSION="3.12"

extras=""
launch=1
desktop=1

say() {
    printf '%s\n' "$*"
}

fail() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
Usage: install.sh [--with pdf,qa] [--no-launch] [--no-desktop]

Installs OpenBookTranslation (and uv, if missing), adds it to the app menu and opens it.
  --with EXTRAS   optional features, comma-separated: pdf (PDF import), qa (language check)
  --no-launch     do not open the app at the end
  --no-desktop    no icon on the desktop (the app menu entry is always added)
Running it again upgrades the app; your books stay where they are.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --with)
            [ "$#" -ge 2 ] || fail "--with needs a value, e.g. --with pdf"
            extras="$2"
            shift 2
            ;;
        --with=*)
            extras="${1#--with=}"
            shift
            ;;
        --no-launch)
            launch=0
            shift
            ;;
        --no-desktop)
            desktop=0
            shift
            ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            fail "unknown option: $1 (see --help)"
            ;;
    esac
done

case "$(uname -s)" in
    Linux | Darwin) ;;
    *) fail "this installer is for Linux and macOS; on Windows use install.ps1 (see $REPO_URL)" ;;
esac

case "$extras" in
    *[!a-z,]*) fail "--with takes names such as pdf,qa (got: $extras)" ;;
esac

download() {
    # download URL: print the file at URL
    if command -v curl >/dev/null 2>&1; then
        curl --proto '=https' --tlsv1.2 -LsSf "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget --https-only -qO- "$1"
    else
        fail "neither curl nor wget is installed; install one of them and try again"
    fi
}

find_uv() {
    if command -v uv >/dev/null 2>&1; then
        command -v uv
        return 0
    fi
    for candidate in \
        "${XDG_BIN_HOME:-}/uv" \
        "$HOME/.local/bin/uv" \
        "$HOME/.cargo/bin/uv"; do
        if [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

if ! uv="$(find_uv)"; then
    say "Installing uv, the tool that installs and updates OpenBookTranslation..."
    download "$UV_INSTALLER" | sh
    uv="$(find_uv)" || fail "uv was installed but cannot be found; open a new terminal and run this again"
fi
say "Using uv at $uv"

if [ -n "${OBT_INSTALL_SPEC:-}" ]; then
    spec="$OBT_INSTALL_SPEC"
elif [ -n "$extras" ]; then
    spec="openbooktranslation[$extras]"
else
    spec="openbooktranslation"
fi

say "Installing $spec (this can take a few minutes the first time)..."
"$uv" tool install --python "$PYTHON_VERSION" --upgrade "$spec"

bin_dir="$("$uv" tool dir --bin)"
tool_dir="$("$uv" tool dir)"
obt="$bin_dir/obt"
[ -x "$obt" ] || fail "the installation finished but $obt is missing"

"$obt" record-install --uv-path "$uv" --tool-dir "$tool_dir" >/dev/null
if [ "$desktop" -eq 1 ]; then
    "$obt" shortcuts install --desktop
else
    "$obt" shortcuts install --no-desktop
fi

say ""
say "OpenBookTranslation $("$obt" --version | cut -d' ' -f2) is installed."
say "Start it from your app menu, or with: $obt launch"
say "Remove it with: $obt uninstall"

if [ "$launch" -eq 1 ]; then
    say "Opening it in your browser..."
    nohup "$obt" launch >/dev/null 2>&1 &
fi
