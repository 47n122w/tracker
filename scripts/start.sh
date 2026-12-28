#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

DB_PATH="${TRACKER_DB:-${ROOT_DIR}/data/tracker.db}"
HOST="${TRACKER_HOST:-127.0.0.1}"
PORT="${TRACKER_PORT:-8080}"
LOG_DIR="${TRACKER_LOG_DIR:-${ROOT_DIR}/logs}"
LOG_LEVEL="${TRACKER_LOG_LEVEL:-INFO}"
URL_PREFIX="${TRACKER_URL_PREFIX:-/tracker}"
PID_FILE="${TRACKER_PID_FILE:-${ROOT_DIR}/tracker.pid}"

if [[ -x "${ROOT_DIR}/.venv/bin/python3" ]]; then
    PYTHON_BIN="${ROOT_DIR}/.venv/bin/python3"
else
    PYTHON_BIN="$(command -v python3)"
fi

if [[ -f "${PID_FILE}" ]]; then
    OLD_PID="$(cat "${PID_FILE}")"
    if [[ -n "${OLD_PID}" ]] && kill -0 "${OLD_PID}" 2>/dev/null; then
        echo "Tracker is already running (pid ${OLD_PID})."
        exit 0
    fi
    rm -f "${PID_FILE}"
fi

mkdir -p "${LOG_DIR}" "$(dirname "${DB_PATH}")"

setsid "${PYTHON_BIN}" "${ROOT_DIR}/backend/app.py" \
    --db "${DB_PATH}" \
    --host "${HOST}" \
    --port "${PORT}" \
    --log-dir "${LOG_DIR}" \
    --log-level "${LOG_LEVEL}" \
    --url-prefix "${URL_PREFIX}" \
    </dev/null >>"${LOG_DIR}/tracker-stdout.log" 2>&1 &

NEW_PID=$!
echo "${NEW_PID}" > "${PID_FILE}"

sleep 0.4
if kill -0 "${NEW_PID}" 2>/dev/null; then
    echo "Tracker started (pid ${NEW_PID}) on http://${HOST}:${PORT}${URL_PREFIX}/"
else
    echo "Tracker failed to start. Check ${LOG_DIR}/tracker-stdout.log and ${LOG_DIR}/tracker.log" >&2
    rm -f "${PID_FILE}"
    exit 1
fi
