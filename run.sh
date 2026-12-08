#!/usr/bin/env sh
set -e
cd "$(dirname "$0")"

# --- find Python ------------------------------------------------------------
PY=python3
if ! command -v "$PY" >/dev/null 2>&1; then
  PY=python
fi
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "Python 3 was not found. Install it with your package manager (python3)."
  exit 1
fi

# --- private environment (keeps your system Python clean) -------------------
if [ ! -x ".venv/bin/python" ]; then
  echo "Creating local environment..."
  "$PY" -m venv .venv 2>/dev/null || true
fi

VPY=.venv/bin/python
if [ ! -x "$VPY" ]; then
  VPY="$PY"
fi

# --- install requirements only when something is missing -------------------
if ! "$VPY" -c "import flask, requests, bs4, tldextract, langdetect, ddgs, lxml, charset_normalizer, socks" >/dev/null 2>&1; then
  echo "Installing requirements..."
  if ! "$VPY" -m pip install --disable-pip-version-check -q -r requirements.txt; then
    echo "Could not install the requirements. Check your internet connection."
    exit 1
  fi
fi

echo
echo " Researcher panel starting..."
echo " http://127.0.0.1:5000"
echo
(
  sleep 2
  xdg-open http://127.0.0.1:5000 >/dev/null 2>&1 || open http://127.0.0.1:5000 >/dev/null 2>&1 || true
) &
exec "$VPY" app.py
