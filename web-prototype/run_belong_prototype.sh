#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "Python 3.10 or newer is required, but python3 was not found." >&2
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "Creating local virtual environment..."
  "$PYTHON_BIN" -m venv .venv
fi

. ".venv/bin/activate"

python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "Python 3.10 or newer is required." >&2
  exit 1
}

python -m pip install --upgrade pip >/dev/null
if [ -f "requirements.txt" ]; then
  python -m pip install -r requirements.txt
fi

export BELONG_OPEN_BROWSER="${BELONG_OPEN_BROWSER:-1}"
export BELONG_PORT="${BELONG_PORT:-8790}"

python belong_app.py
