#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${HOME}/Antigravity-x64"
ENABLE_TIMER=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-dir)
      if [[ $# -lt 2 || -z "$2" ]]; then
        echo "Error: --install-dir requires a non-empty PATH argument" >&2
        exit 1
      fi
      INSTALL_DIR="$2"
      shift 2
      ;;
    --no-enable)
      ENABLE_TIMER=0
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--install-dir PATH] [--no-enable]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

BIN_DIR="${HOME}/.local/bin"
BIN_PATH="${BIN_DIR}/antigravity-updater"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
SERVICE_PATH="${SYSTEMD_DIR}/antigravity-updater.service"
TIMER_PATH="${SYSTEMD_DIR}/antigravity-updater.timer"

mkdir -p "${BIN_DIR}" "${SYSTEMD_DIR}"
install -m 755 "${SCRIPT_DIR}/antigravity_updater.py" "${BIN_PATH}"

python3 - "${SCRIPT_DIR}/systemd/antigravity-updater.service" "${SERVICE_PATH}" "${BIN_PATH}" "${INSTALL_DIR}" <<'PY'
import os
import sys
from pathlib import Path

def systemd_escape(value: str) -> str:
    if any(ch in value for ch in ("\n", "\r", "\0")):
        raise SystemExit("Error: path contains forbidden control characters (newline/NUL)")
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("%", "%%")
        .replace("$", "$$")
    )

src, dst, bin_path, install_dir = sys.argv[1:5]
abs_bin = os.path.abspath(os.path.expanduser(bin_path))
abs_install = os.path.abspath(os.path.expanduser(install_dir))
text = Path(src).read_text(encoding="utf-8")
text = text.replace("@BIN_PATH@", systemd_escape(abs_bin)).replace(
    "@INSTALL_DIR@", systemd_escape(abs_install)
)
Path(dst).write_text(text, encoding="utf-8")
PY

install -m 644 "${SCRIPT_DIR}/systemd/antigravity-updater.timer" "${TIMER_PATH}"

if [[ "${ENABLE_TIMER}" -eq 1 ]]; then
  systemctl --user daemon-reload
  systemctl --user enable --now antigravity-updater.timer
  echo "Installed and enabled antigravity-updater.timer (target: ${INSTALL_DIR})"
  systemctl --user status antigravity-updater.timer --no-pager || true
else
  echo "Installed files without enabling systemd timer (target: ${INSTALL_DIR})"
fi
