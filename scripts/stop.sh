#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PID_FILE="${TRACKER_PID_FILE:-${ROOT_DIR}/tracker.pid}"

if [[ ! -f "${PID_FILE}" ]]; then
    echo "Tracker is not running (no PID file at ${PID_FILE})."
    exit 0
fi

PID="$(cat "${PID_FILE}")"
if [[ -z "${PID}" ]] || ! kill -0 "${PID}" 2>/dev/null; then
    echo "Tracker is not running (stale PID file removed)."
    rm -f "${PID_FILE}"
    exit 0
fi

echo "Stopping Tracker (pid ${PID})..."
kill "${PID}" 2>/dev/null || true

for _ in $(seq 1 20); do
    if ! kill -0 "${PID}" 2>/dev/null; then
        rm -f "${PID_FILE}"
        echo "Tracker stopped."
        exit 0
    fi
    sleep 0.25
done

echo "Process did not exit cleanly; sending SIGKILL..."
kill -9 "${PID}" 2>/dev/null || true
rm -f "${PID_FILE}"
echo "Tracker killed."
