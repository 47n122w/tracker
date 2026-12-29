#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

VENV_DIR="${TRACKER_VENV:-${ROOT_DIR}/.venv}"
REQ_FILE="${ROOT_DIR}/backend/requirements.txt"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is not installed or not on PATH." >&2
    exit 1
fi

PYTHON_BIN="$(command -v python3)"
echo "Using $(${PYTHON_BIN} --version) (${PYTHON_BIN})"

if [[ ! -f "${REQ_FILE}" ]]; then
    echo "Error: requirements file not found at ${REQ_FILE}" >&2
    exit 1
fi

if [[ ! -x "${VENV_DIR}/bin/python3" ]]; then
    echo "Creating virtual environment at ${VENV_DIR}..."
    if ! "${PYTHON_BIN}" -m venv "${VENV_DIR}"; then
        echo "" >&2
        echo "Error: Failed to create virtual environment." >&2
        echo "On Debian/Ubuntu, install python3-venv and re-run this script:" >&2
        echo "  sudo apt-get update && sudo apt-get install -y python3-venv" >&2
        exit 1
    fi
else
    echo "Using existing virtual environment at ${VENV_DIR}"
fi

echo "Upgrading pip..."
"${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null

echo "Installing backend dependencies from ${REQ_FILE}..."
"${VENV_DIR}/bin/pip" install -r "${REQ_FILE}"

echo "Verifying installed packages..."
"${VENV_DIR}/bin/python3" - <<'PY'
import importlib.metadata as md
import sqlite3
import flask

print(f"  - flask {md.version('flask')}")
print(f"  - sqlite3 {sqlite3.sqlite_version} (stdlib)")
PY

echo ""
echo "Done! Start the backend with:"
echo "  ./scripts/start.sh"
