# Antigravity Linux Auto-Updater Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a zero-dependency Python 3 auto-updater for the Linux `.tar.gz` Antigravity App (`/home/alim/Antigravity-x64`) with daily `systemd --user` scheduling, running-process safety, and atomic directory swaps with rollback.

**Architecture:** A single self-contained Python 3 script (`antigravity_updater.py`) parses the local version from `resources/app.asar`, resolves the latest official `linux-x64/Antigravity.tar.gz` URL from `https://antigravity.google/download`, verifies the app is not running via `/proc/*/exe`, stages extraction on the same filesystem, and swaps directories atomically with `.bak` rollback. `install.sh` and `uninstall.sh` manage `~/.local/bin/antigravity-updater` and `systemd --user` timer/service units.

**Tech Stack:** Python 3.14 (standard library only), `unittest`, Bash, `systemd --user`.

**Spec:** `docs/superpowers/specs/2026-12-08-antigravity-auto-updater-design.md`

## Global Constraints
- Default target installation directory: `/home/alim/Antigravity-x64` (user-owned, `x86_64`, no `sudo`).
- Zero third-party Python dependencies (standard library only; tests use `python3 -m unittest`).
- Never modify `<install_dir>` if `<install_dir>/antigravity` is currently running; inspect `/proc/*/exe` rather than `pgrep -f`.
- Stage extraction on the same filesystem as `<install_dir>` so swaps via `os.rename`/`Path.rename` are atomic.
- Roll back `<install_dir>.bak` to `<install_dir>` if the swap fails; never leave a broken installation.
- Schedule via `systemd --user` timer with `OnCalendar=daily`, `RandomizedDelaySec=15m`, `Persistent=true`.

## Review Focus
1. **Multi-digit semver ordering:** `2.10.0` must be treated as newer than `2.9.0` (lexicographical string comparison would fail). Pinned in Task 1.
2. **Mixed download page links:** `antigravity.google/download` lists both `Antigravity IDE.tar.gz` and `linux-arm/Antigravity.tar.gz` alongside `linux-x64/Antigravity.tar.gz`; parser must select only the `antigravity-hub` `linux-x64/Antigravity.tar.gz` URL. Pinned in Task 1.
3. **Path traversal / unexpected tarball layout:** Malicious or malformed tarballs with `../` entries must be rejected (`filter="data"`), and both nested (`Antigravity-x64/antigravity`) and flat (`antigravity`) tarballs must be handled. Pinned in Task 2.
4. **Running process with deleted binary suffix:** Linux appends ` (deleted)` to `/proc/<pid>/exe` if an executable was unlinked while running; `is_app_running` must still detect it as running and ignore permission errors on other users' PIDs. Pinned in Task 2.
5. **Stale `.bak` directory or failed swap:** If a previous interrupted run left `<install_dir>.bak` behind, swap must clean it before moving `<install_dir>`, and if moving the staged dir into place fails, `<install_dir>.bak` must be restored cleanly. Pinned in Task 2.

---

### File Structure
- Create: `antigravity_updater.py` — Self-contained CLI & updater library (stdlib only).
- Create: `tests/test_antigravity_updater.py` — `unittest` suite covering all components and Review Focus cases.
- Create: `systemd/antigravity-updater.service` — `systemd --user` oneshot service unit template.
- Create: `systemd/antigravity-updater.timer` — `systemd --user` daily persistent timer unit.
- Create: `install.sh` — Installs binary and enables `systemd --user` timer (supports `--install-dir`, `--no-enable`).
- Create: `uninstall.sh` — Disables and removes timer, service, and installed binary without touching `/home/alim/Antigravity-x64`.
- Create: `README.md` — Installation, manual commands, `journalctl` logs, and uninstall documentation.

---

### Task 1: Version Reading & Remote Release Discovery

**Files:**
- Create: `antigravity_updater.py`
- Create: `tests/test_antigravity_updater.py`

**Interfaces:**
- Consumes: none (first task)
- Produces:
  - `DOWNLOAD_PAGE_URL: str = "https://antigravity.google/download"`
  - `DEFAULT_INSTALL_DIR: Path = Path.home() / "Antigravity-x64"`
  - `UpdaterError(Exception)`
  - `ReleaseInfo(version: str, release_id: str, url: str)` (frozen dataclass)
  - `read_installed_version(install_dir: Path) -> str`
  - `parse_semver(version: str) -> tuple[int, ...]`
  - `is_newer_version(remote: str, local: str) -> bool`
  - `parse_download_page(html: str) -> ReleaseInfo`
  - `fetch_latest_release(download_url: str = DOWNLOAD_PAGE_URL, timeout: int = 30) -> ReleaseInfo`

- [ ] **Step 1: Initialize git repo and commit the design doc & plan**

```bash
git init
git add docs/superpowers/specs/2026-12-08-antigravity-auto-updater-design.md docs/superpowers/plans/2026-12-08-antigravity-auto-updater.md
git commit -m "docs: add design spec and implementation plan"
```

- [ ] **Step 2: Write failing unit tests for Task 1 in `tests/test_antigravity_updater.py`**

Include a helper `build_fake_asar(path: Path, package_json: dict) -> None` that constructs a valid Electron `.asar` archive (16-byte header + padded JSON header + `package.json` payload), and tests:
- `test_read_installed_version_from_asar`: verifies `read_installed_version(install_dir) == "2.38.0"`.
- `test_read_installed_version_missing_asar_raises`: verifies `UpdaterError` when `resources/app.asar` is missing.
- `test_semver_comparison_multi_digit`: verifies `is_newer_version("2.10.0", "2.9.0") is True`, `is_newer_version("2.38.0", "2.38.0") is False`, `is_newer_version("2.37.9", "2.38.0") is False`.
- `test_parse_download_page_selects_linux_x64_hub`: passes HTML containing `Antigravity IDE.tar.gz`, `linux-arm/Antigravity.tar.gz`, and `https://storage.googleapis.com/antigravity-public/antigravity-hub/2.39.0-9999999/linux-x64/Antigravity.tar.gz`; asserts `ReleaseInfo(version="2.39.0", release_id="2.39.0-9999999", url=...)`.
- `test_parse_download_page_missing_url_raises`: asserts `UpdaterError` when no matching URL exists.

- [ ] **Step 3: Run tests to verify they fail**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'antigravity_updater'`.

- [ ] **Step 4: Implement Task 1 interfaces in `antigravity_updater.py`**

Implement `DOWNLOAD_PAGE_URL`, `DEFAULT_INSTALL_DIR`, `UpdaterError`, `ReleaseInfo`, `read_installed_version`, `parse_semver`, `is_newer_version`, `parse_download_page`, and `fetch_latest_release`.
- In `read_installed_version`: unpack `<IIII` from the first 16 bytes of `resources/app.asar` (`_, total_size, _, string_size`), parse header JSON of length `string_size`, seek to `8 + total_size + int(pkg["offset"])`, read `int(pkg["size"])` bytes, and return `package.json["version"]`.
- In `parse_download_page`: match `https://storage\.googleapis\.com/antigravity-public/antigravity-hub/([0-9]+(?:\.[0-9]+)+)-([^/"'\s<>]+)/linux-x64/Antigravity\.tar\.gz`.

- [ ] **Step 5: Run tests to verify Task 1 passes**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: All Task 1 tests PASS.

- [ ] **Step 6: Commit Task 1**

```bash
git add antigravity_updater.py tests/test_antigravity_updater.py
git commit -m "feat: add asar version reader and release discovery"
```

---

### Task 2: Process Detection, File Locking & Safe Atomic Installation

**Files:**
- Modify: `antigravity_updater.py`
- Modify: `tests/test_antigravity_updater.py`

**Interfaces:**
- Consumes from Task 1: `UpdaterError`, `read_installed_version`
- Produces:
  - `LockError(UpdaterError)`
  - `is_app_running(install_dir: Path, proc_root: Path = Path("/proc")) -> bool`
  - `acquire_lock(lock_path: Path) -> Iterator[None]` (context manager)
  - `extract_and_verify(tarball_path: Path, staging_dir: Path, expected_version: str) -> Path`
  - `atomic_swap_install(install_dir: Path, new_dir: Path) -> None`
  - `send_notification(title: str, body: str, enabled: bool = True) -> None`

- [ ] **Step 1: Add failing unit tests for Task 2 in `tests/test_antigravity_updater.py`**

Add a helper `build_fake_tarball(tar_path: Path, version: str, top_dir: str | None = "Antigravity-x64", extra_members: list[tuple[str, bytes]] | None = None) -> None` and tests:
- `test_is_app_running_detects_matching_exe_and_deleted_suffix`: creates a fake `/proc/<pid>/exe` symlink pointing to `<install_dir>/antigravity` and another pointing to `<install_dir>/antigravity (deleted)`, plus an unrelated `/proc/999/exe`; asserts `True` for matching/deleted and `False` when only unrelated PIDs exist.
- `test_acquire_lock_prevents_concurrent_runs`: holds lock in outer `with acquire_lock(lock_path):` and asserts inner `acquire_lock(lock_path)` raises `LockError`.
- `test_extract_and_verify_nested_and_flat_tarballs`: verifies both `top_dir="Antigravity-x64"` and `top_dir=None` return a directory containing executable `antigravity` and matching `resources/app.asar`.
- `test_extract_and_verify_rejects_version_mismatch`: asserts `UpdaterError` when tarball contains `2.38.0` but `expected_version="2.39.0"`.
- `test_extract_and_verify_rejects_path_traversal`: tarball with `../evil.txt` member raises `UpdaterError` and does not write outside `staging_dir`.
- `test_atomic_swap_replaces_and_cleans_stale_bak`: creates `<install_dir>` (v2.38.0), stale `<install_dir>.bak`, and `<new_dir>` (v2.39.0); asserts `<install_dir>` becomes v2.39.0 and `.bak` is removed.
- `test_atomic_swap_rolls_back_on_failure`: mocks second `rename` to raise `OSError`; asserts `UpdaterError` is raised and `<install_dir>` still has original v2.38.0 contents with no leftover `.bak`.

- [ ] **Step 2: Run tests to verify new tests fail**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: FAIL with `ImportError` / `AttributeError` for new Task 2 symbols.

- [ ] **Step 3: Implement Task 2 functions in `antigravity_updater.py`**

- `is_app_running`: iterate numeric entries in `proc_root`, read `os.readlink(entry / "exe")` (ignoring `OSError`), strip trailing `" (deleted)"`, resolve and compare against `(install_dir / "antigravity").resolve()`.
- `acquire_lock`: create parent dir, open lock file, call `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` raising `LockError` on `BlockingIOError`, unlock and close in `finally`.
- `extract_and_verify`: extract using `tar.extractall(extract_dir, filter="data")` wrapping `tarfile.TarError`/`OSError` into `UpdaterError`; detect whether `extract_dir / "antigravity"` exists (flat) or a single child directory contains `antigravity` (nested); verify `antigravity` exists and `read_installed_version(candidate) == expected_version`.
- `atomic_swap_install`: remove stale `<install_dir>.bak` if present; rename `install_dir` -> `backup_dir`; try renaming `new_dir` -> `install_dir`; on exception restore `backup_dir` -> `install_dir` and re-raise `UpdaterError`; on success `shutil.rmtree(backup_dir)`.
- `send_notification`: if `enabled` and `shutil.which("notify-send")`, run `["notify-send", title, body]` with short timeout, ignoring errors.

- [ ] **Step 4: Run tests to verify Task 2 passes**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: All Task 1 and Task 2 tests PASS.

- [ ] **Step 5: Commit Task 2**

```bash
git add antigravity_updater.py tests/test_antigravity_updater.py
git commit -m "feat: add process detection, locking, and atomic swap with rollback"
```

---

### Task 3: CLI Entrypoint & End-to-End Update Orchestration

**Files:**
- Modify: `antigravity_updater.py`
- Modify: `tests/test_antigravity_updater.py`

**Interfaces:**
- Consumes from Tasks 1–2: all functions and exceptions above
- Produces:
  - `DEFAULT_STATE_DIR: Path = Path.home() / ".local" / "state" / "antigravity-updater"`
  - `download_file(url: str, dest: Path, timeout: int = 300) -> None`
  - `parse_args(argv: list[str] | None = None) -> argparse.Namespace`
  - `run_update(install_dir: Path, *, check_only: bool = False, dry_run: bool = False, force: bool = False, notify: bool = True, state_dir: Path = DEFAULT_STATE_DIR, download_url: str = DOWNLOAD_PAGE_URL) -> int`
  - `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Add failing unit tests for Task 3 in `tests/test_antigravity_updater.py`**

Mock `fetch_latest_release`, `download_file` (copying a synthetic tarball), `is_app_running`, and `send_notification` to test:
- `test_run_update_up_to_date_skips_download`: local `2.38.0`, remote `2.38.0` -> returns `0`, `download_file` not called.
- `test_run_update_check_only_does_not_download`: local `2.38.0`, remote `2.39.0`, `check_only=True` -> returns `0`, `download_file` not called.
- `test_run_update_dry_run_does_not_download`: local `2.38.0`, remote `2.39.0`, `dry_run=True` -> returns `0`, `download_file` not called.
- `test_run_update_skips_when_app_is_running`: local `2.38.0`, remote `2.39.0`, `is_app_running=True` -> returns `0`, `download_file` not called, `send_notification` called once, installed version remains `2.38.0`.
- `test_run_update_full_success_replaces_install_dir`: local `2.38.0`, remote `2.39.0`, `is_app_running=False` -> returns `0`, installed version becomes `2.39.0`, staging directory is cleaned up, `send_notification` called once.
- `test_run_update_force_reinstalls_same_version`: local `2.38.0`, remote `2.38.0`, `force=True` -> downloads and swaps cleanly, returns `0`.

- [ ] **Step 2: Run tests to verify new tests fail**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: FAIL with missing `run_update` / `parse_args`.

- [ ] **Step 3: Implement Task 3 functions and `#!/usr/bin/env python3` entrypoint in `antigravity_updater.py`**

- Configure `logging` (`INFO` by default, `DEBUG` with `--verbose`) writing clean lines suitable for `journalctl --user`.
- `run_update` flow:
  1. Acquire lock at `state_dir / "update.lock"`.
  2. Read local version via `read_installed_version(install_dir)`.
  3. Fetch latest release via `fetch_latest_release(download_url)`.
  4. If not `force` and not `is_newer_version(release.version, local_version)`: log up-to-date and return `0`.
  5. If `check_only` or `dry_run`: log available update and return `0`.
  6. If `is_app_running(install_dir)`: log deferred, call `send_notification`, return `0`.
  7. Create staging dir on same parent as `install_dir` (`install_dir.parent / f".{install_dir.name}.update-staging"`), clean it up in `finally`.
  8. Download tarball, call `extract_and_verify`, re-check `is_app_running(install_dir)` right before swap (aborting cleanly if app was opened during download), call `atomic_swap_install`.
  9. Log success and call `send_notification`.
- Make `antigravity_updater.py` executable (`chmod +x`).

- [ ] **Step 4: Run tests to verify Task 3 passes**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit Task 3**

```bash
git add antigravity_updater.py tests/test_antigravity_updater.py
git commit -m "feat: add CLI flags and end-to-end update orchestration"
```

---

### Task 4: `systemd --user` Units, `install.sh`, `uninstall.sh`, and `README.md`

**Files:**
- Create: `systemd/antigravity-updater.service`
- Create: `systemd/antigravity-updater.timer`
- Create: `install.sh`
- Create: `uninstall.sh`
- Create: `README.md`
- Modify: `tests/test_antigravity_updater.py`

**Interfaces:**
- Consumes: `antigravity_updater.py` CLI (`--install-dir <path>`)
- Produces:
  - `./install.sh [--install-dir PATH] [--no-enable]`
  - `./uninstall.sh [--no-disable]`

- [ ] **Step 1: Add failing test for `install.sh` and `uninstall.sh` in `tests/test_antigravity_updater.py`**

Add `test_install_and_uninstall_scripts_in_temp_home`: runs `./install.sh --install-dir /tmp/custom-agy --no-enable` with `HOME` set to a temp directory; asserts `~/.local/bin/antigravity-updater` is executable, `~/.config/systemd/user/antigravity-updater.service` contains `--install-dir /tmp/custom-agy`, `~/.config/systemd/user/antigravity-updater.timer` contains `OnCalendar=daily` and `Persistent=true`; then runs `./uninstall.sh --no-disable` and asserts all three installed files are removed.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: FAIL with `FileNotFoundError` for `install.sh`.

- [ ] **Step 3: Create `systemd/` unit templates, `install.sh`, `uninstall.sh`, and `README.md`**

- `systemd/antigravity-updater.service`: `Type=oneshot`, `ExecStart=@BIN_PATH@ --install-dir @INSTALL_DIR@`, `Nice=10`, `IOSchedulingClass=idle`.
- `systemd/antigravity-updater.timer`: `OnCalendar=daily`, `RandomizedDelaySec=15m`, `Persistent=true`, `WantedBy=timers.target`.
- `install.sh`: `set -euo pipefail`, supports `--install-dir` (default `$HOME/Antigravity-x64`) and `--no-enable`, copies `antigravity_updater.py` to `$HOME/.local/bin/antigravity-updater` (`chmod 755`), renders service & timer into `$HOME/.config/systemd/user/`, and unless `--no-enable`, runs `systemctl --user daemon-reload && systemctl --user enable --now antigravity-updater.timer`.
- `uninstall.sh`: `set -euo pipefail`, supports `--no-disable`, disables/stops timer unless `--no-disable`, removes service, timer, and `$HOME/.local/bin/antigravity-updater`, runs `systemctl --user daemon-reload` unless `--no-disable`.
- `README.md`: concise usage, installation, manual check/update, `journalctl --user -u antigravity-updater`, and uninstall instructions.
- `chmod +x install.sh uninstall.sh`.

- [ ] **Step 4: Run full test suite and verify all pass**

Run: `python3 -m unittest tests/test_antigravity_updater.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit Task 4**

```bash
git add systemd/ install.sh uninstall.sh README.md tests/test_antigravity_updater.py
git commit -m "feat: add systemd user timer, install/uninstall scripts, and README"
```
