#!/bin/bash
# PythonAnywhere redeploy script
# Run this in your PythonAnywhere Bash console.

set -euo pipefail

APP_DIR="${HOME}/balleceronaldo.pythonanywhere.com"
WSGI_FILE="/var/www/balleceronaldo_pythonanywhere_com_wsgi.py"

echo "Starting redeploy..."
cd "${APP_DIR}"

if [ -d .git ]; then
  echo "Pulling latest code..."
  git pull --ff-only
fi

if [ -f ".venv/bin/activate" ]; then
  echo "Using project virtualenv (.venv)..."
  # shellcheck disable=SC1091
  source .venv/bin/activate
elif [ -n "${VIRTUAL_ENV:-}" ]; then
  echo "Using active virtualenv: ${VIRTUAL_ENV}"
else
  echo "No virtualenv auto-detected, using PythonAnywhere user site-packages."
fi

echo "Installing dependencies from requirements.txt..."
python -m pip install -r requirements.txt

echo "Running database migrations..."
python migrate.py

if [ -f "${WSGI_FILE}" ]; then
  echo "Touching WSGI file to reload app..."
  touch "${WSGI_FILE}"
  echo "Reload triggered."
else
  echo "WSGI file not found at ${WSGI_FILE}."
  echo "Reload manually from the PythonAnywhere Web tab."
fi

echo "Redeploy complete."
