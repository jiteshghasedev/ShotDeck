#!/usr/bin/env bash
# Build the standalone Flow.exe. Run this ON WINDOWS, in Git Bash --
# PyInstaller does not cross-compile; build_rocky9.sh makes the Linux binary.
#
#   cd /d/dev/5and8/GIT/ShotDeck && ./tools/build/build_windows.sh
#   FLOW_BUILD_PYTHON="C:/Python311/python.exe" ./tools/build/build_windows.sh
#
# Output:
#   dist/Flow_windows/Flow.exe        the binary
#   dist/Flow-<ver>-win64.zip         the same folder, ready to copy out
#
# The build venv lives in build/venv-win and is reused; delete it to start clean.
# Deploy: unzip to S:\pipeline\Flow (or install locally by SCCM / Intune).
# Credentials come from C:\ProgramData\Flow\sgdesk.env, or from machine
# environment variables set by GPO. Sign Flow.exe with the studio certificate
# before rollout, or Defender / SmartScreen may block it.
set -euo pipefail

APP_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$APP_ROOT"

case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) ;;
    *) echo "build: this produces a Windows exe and must run on Windows (Git Bash), not $(uname -s)." >&2
       exit 1 ;;
esac
[ -f main.py ] || { echo "build: no application at $APP_ROOT/main.py" >&2; exit 1; }

# 3.11 first, the release version; 3.12 still builds a working exe.
if [ -n "${FLOW_BUILD_PYTHON:-}" ]; then
    PYTHON="$FLOW_BUILD_PYTHON"
elif py -3.11 -V >/dev/null 2>&1; then
    PYTHON="$(py -3.11 -c 'import sys; print(sys.executable)')"
elif py -3.12 -V >/dev/null 2>&1; then
    PYTHON="$(py -3.12 -c 'import sys; print(sys.executable)')"
else
    echo "build: no Python 3.11 or 3.12 -- install one, or set FLOW_BUILD_PYTHON." >&2
    exit 1
fi
# An activated venv's python wins the lookup above. Build from the
# interpreter it was made from, not from another venv's copy.
PYTHON="$("$PYTHON" -c 'import sys; print(getattr(sys, "_base_executable", "") or sys.executable)')"
PYTHON="${PYTHON%$'\r'}"
echo "python : $PYTHON ($("$PYTHON" -V))"

VENV="$APP_ROOT/build/venv-win"
VPY="$VENV/Scripts/python.exe"
# Rebuild the venv when it is broken or was made from a different interpreter.
# pyvenv.cfg's "home" is the folder of the interpreter that made it.
VENV_HOME="$(sed -n 's/^home *= *//p' "$VENV/pyvenv.cfg" 2>/dev/null | tr -d '\r' || true)"
PY_HOME="$("$PYTHON" -c 'import os, sys; print(os.path.dirname(sys.executable))' | tr -d '\r')"
if ! "$VPY" -V >/dev/null 2>&1 || [ "${VENV_HOME,,}" != "${PY_HOME,,}" ]; then
    rm -rf "$VENV"
    echo "creating build venv at $VENV"
    "$PYTHON" -m venv "$VENV"
fi
"$VPY" -m pip install --quiet --upgrade pip
"$VPY" -m pip install --quiet -r requirements.txt pyinstaller

# --clean, so a stale Analysis cache never silently ships an old module.
# FLOW_DIST_NAME names the output folder (flow.spec); the exe stays Flow.exe.
FLOW_DIST_NAME=Flow_windows "$VPY" -m PyInstaller --clean --noconfirm \
    --distpath dist --workpath build/pyinstaller-win \
    tools/build/flow.spec

BIN="$APP_ROOT/dist/Flow_windows/Flow.exe"
[ -f "$BIN" ] || { echo "build: PyInstaller reported success but $BIN is missing." >&2; exit 1; }

# Smoke test: argparse exits before QApplication, so this proves the bundle
# imports and starts. Windowed exe: no console output, only the exit code.
"$BIN" --help >/dev/null || { echo "build: $BIN cannot start (exit $?)." >&2; exit 1; }

VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' config.py | tr -d '\r')"
[ -n "$VERSION" ] || { echo "build: no APP_VERSION in config.py" >&2; exit 1; }
ZIP="$APP_ROOT/dist/Flow-${VERSION}-win64.zip"
rm -f "$ZIP"
"$VPY" -c 'import shutil, sys; shutil.make_archive(sys.argv[1], "zip", "dist", "Flow_windows")' \
    "${ZIP%.zip}"

echo
echo "binary : $BIN"
echo "zip    : $ZIP"
echo
echo "Deploy: unzip to S:\\pipeline\\Flow, then run Flow_windows\\Flow.exe."
echo "Credentials come from C:\\ProgramData\\Flow\\sgdesk.env."
