#!/bin/zsh
cd "${0:A:h}"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPYCACHEPREFIX="$PWD/.cache/python"
export TMPDIR="$PWD/.cache/tmp"
mkdir -p "$TMPDIR"
exec /usr/bin/python3 -B app.py
