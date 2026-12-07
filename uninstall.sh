#!/usr/bin/env bash
set -euo pipefail

DISABLE_TIMER=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-disable)
      DISABLE_TIMER=0
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--no-disable]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

BIN_PATH="${HOME}/.local/bin/antigravity-updater"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
SERVICE_PATH="${SYSTEMD_DIR}/antigravity-updater.service"
TIMER_PATH="${SYSTEMD_DIR}/antigravity-updater.timer"

if [[ "${DISABLE_TIMER}" -eq 1 ]]; then
  systemctl --user disable --now antigravity-updater.timer 2>/dev/null || true
  systemctl --user stop antigravity-updater.service 2>/dev/null || true
fi

rm -f "${SERVICE_PATH}" "${TIMER_PATH}" "${BIN_PATH}"

if [[ "${DISABLE_TIMER}" -eq 1 ]]; then
  systemctl --user daemon-reload 2>/dev/null || true
fi

echo "Removed antigravity-updater binary and systemd user units."
