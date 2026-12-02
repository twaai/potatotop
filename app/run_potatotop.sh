#!/usr/bin/env sh
# Potatotop - the best AI for your potato (macOS / Linux). Opens your browser. Stop with Quit in the page or Ctrl+C.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" potatotop_app.py
