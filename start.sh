#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  if command -v pyenv >/dev/null && pyenv versions --bare | grep -qx 3.12.5; then
    PYENV_VERSION=3.12.5 pyenv exec python -m venv .venv
  else
    python3.12 -m venv .venv
  fi
fi
.venv/bin/python -m pip install -r requirements.txt
exec .venv/bin/python -m uvicorn main:app --port 8000
