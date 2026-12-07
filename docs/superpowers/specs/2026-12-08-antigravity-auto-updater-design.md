# Antigravity Linux Auto-Updater Design

Date: 2026-12-08
Scope: Small standalone utility

## Intent & Why
The Linux `.tar.gz` distribution of Google Antigravity App (`antigravity-hub`) has no working native auto-updater (its `resources/app-update.yml` manifest endpoint returns `404` for `latest-linux.yml`). This utility checks once per day for a newer official `linux-x64/Antigravity.tar.gz` release and safely replaces the local installation when the app is not running.

## Goals, Non-Goals, Anti-Goals
- **Goals:**
  - Automatically check once per day via `systemd --user` timer (`OnCalendar=daily`, `Persistent=true`).
  - Accurately read the currently installed version from `/home/alim/Antigravity-x64/resources/app.asar` (`package.json`).
  - Dynamically discover the latest official `linux-x64/Antigravity.tar.gz` URL and version from `https://antigravity.google/download`.
  - Skip installation if Antigravity is currently running; notify the user optionally and retry on the next run.
  - Perform an atomic directory swap with automatic rollback if anything fails.
  - Support manual invocation (`--check`, `--dry-run`, `--force`, `--install-dir`).
- **Non-Goals:**
  - Supporting Antigravity IDE (`Antigravity IDE.tar.gz`), macOS, Windows, or root-owned `/opt` installations (though `--install-dir` keeps the path configurable).
  - Killing or restarting a running Antigravity instance.
  - Managing `.desktop` shortcuts or `agy` CLI updates.
- **Anti-Goals:**
  - Overwriting files of a running Electron instance.
  - Leaving a broken or half-extracted `/home/alim/Antigravity-x64` directory on download/extraction failure.
  - Requiring `sudo` or third-party Python packages (`pip`).

## Constraints
- Target installation directory: `/home/alim/Antigravity-x64` (user-owned, `x86_64`).
- Python 3 standard library only (zero external dependencies).
- Running-process detection must inspect `/proc/*/exe` (matching `<install_dir>/antigravity`) rather than naive `pgrep -f` so the updater never false-positives on itself or unrelated paths.
- Staging extraction must happen on the same filesystem as `/home/alim/Antigravity-x64` (e.g., `/home/alim/.antigravity-updater-staging`) so directory swaps via `os.replace` / `os.rename` are atomic.

## Approaches Considered
1. **Approach A — Pure Python 3 script + `systemd --user` timer (Selected):**
   - Single self-contained Python 3 script (`antigravity_updater.py`) using only stdlib (`urllib`, `tarfile`, `struct`, `json`, `pathlib`, `subprocess`, `shutil`), installed via `install.sh` to `~/.local/bin/antigravity-updater` with `systemd --user` service + timer.
   - Trade-offs: Clean binary `app.asar` parsing, reliable semver comparison, structured error handling/rollback, easy unit testing, zero external dependencies.
2. **Approach B — Bash script (`curl`/`tar`) + Python one-liner + `systemd --user` timer:**
   - Trade-offs: Familiar shell style, but still requires Python for `app.asar` parsing, while HTML/URL parsing, version comparison, rollback, and unit testing are significantly more fragile in Bash.

## Architecture & Behavior (Decided)
- **Version Detection:**
  - Local version: parse `package.json` directly from `<install_dir>/resources/app.asar` (header JSON + offset read).
  - Remote version & URL: fetch `https://antigravity.google/download`, extract the `https://storage.googleapis.com/antigravity-public/antigravity-hub/<version>-<build>/linux-x64/Antigravity.tar.gz` URL, and parse `<version>` (e.g., `2.38.0`) and full release ID (`2.38.0-4725664708952064`).
  - Comparison: numeric tuple semver comparison (`remote > local`).
- **Running Check:**
  - Inspect `/proc/<pid>/exe` resolved paths; if any process executes `<install_dir>/antigravity`, do not modify files, log a clear message, optionally send a desktop notification via `notify-send` (if available), and exit cleanly (`0`).
- **Safe Update Flow:**
  1. Acquire a file lock (`~/.local/state/antigravity-updater/update.lock`) to prevent concurrent runs.
  2. Download tarball to staging dir on the same filesystem as `<install_dir>`.
  3. Extract tarball safely (preventing path traversal) and verify extracted directory contains `antigravity` executable and `resources/app.asar` matching the expected remote version.
  4. Re-check running processes right before swap.
  5. Move `<install_dir>` -> `<install_dir>.bak`, move extracted dir -> `<install_dir>`. On any error during swap, restore `.bak` back to `<install_dir>`.
  6. Remove `.bak` and staging directory on success; send optional desktop notification (`Antigravity updated: X -> Y`).
- **Scheduling & Installation:**
  - `install.sh` installs `~/.local/bin/antigravity-updater`, writes `~/.config/systemd/user/antigravity-updater.service` and `antigravity-updater.timer` (`OnCalendar=daily`, `RandomizedDelaySec=15m`, `Persistent=true`), and enables/starts the timer.
  - `uninstall.sh` cleanly disables/removes the timer, service, and installed binary without touching `/home/alim/Antigravity-x64`.

## Left to the Builder
- Exact CLI flag ergonomics (`--check`, `--dry-run`, `--force`, `--no-notify`, `--install-dir`, `--verbose`).
- Tarball top-level directory handling (whether the archive contains `Antigravity-x64/` or flat files).
- Unit test suite covering `app.asar` parsing, download page HTML parsing, semver comparison, running-process detection, atomic swap + rollback, and lock handling.
- Concise `README.md` with install, manual run, log inspection (`journalctl --user -u antigravity-updater`), and uninstall instructions.
