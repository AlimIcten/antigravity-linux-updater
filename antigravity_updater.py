#!/usr/bin/env python3
"""Auto-updater for the Linux tar.gz distribution of Google Antigravity App."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import http.client
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

DOWNLOAD_PAGE_URL = "https://antigravity.google/download"
DEFAULT_INSTALL_DIR = Path.home() / "Antigravity-x64"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "antigravity-updater"
USER_AGENT = "antigravity-linux-updater/1.0"
APP_BINARY_NAMES = ("antigravity-app", "antigravity")

logger = logging.getLogger("antigravity-updater")

_LINUX_X64_HUB_URL_RE = re.compile(
    r"https://storage\.googleapis\.com/antigravity-public/antigravity-hub/"
    r"([0-9]+(?:\.[0-9]+)+)-([^/\"'\s<>]+)/linux-x64/Antigravity\.tar\.gz"
)


class UpdaterError(Exception):
    """Raised when version discovery, verification, or installation fails."""


class LockError(UpdaterError):
    """Raised when another updater instance already holds the lock."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    release_id: str
    url: str


def read_installed_version(install_dir: Path) -> str:
    """Read the installed Antigravity version from resources/app.asar."""
    asar_path = install_dir / "resources" / "app.asar"
    if not asar_path.is_file():
        raise UpdaterError(f"Missing app.asar at {asar_path}")

    try:
        with asar_path.open("rb") as f:
            prefix = f.read(16)
            if len(prefix) < 16:
                raise UpdaterError(f"Truncated asar header in {asar_path}")
            _, total_size, _, string_size = struct.unpack("<IIII", prefix)
            header_raw = f.read(string_size)
            if len(header_raw) < string_size:
                raise UpdaterError(f"Truncated asar JSON header in {asar_path}")
            header = json.loads(header_raw.decode("utf-8"))
            pkg = header.get("files", {}).get("package.json")
            if not isinstance(pkg, dict) or "offset" not in pkg or "size" not in pkg:
                raise UpdaterError(f"package.json entry missing from {asar_path}")
            f.seek(8 + total_size + int(pkg["offset"]))
            pkg_raw = f.read(int(pkg["size"]))
            pkg_data = json.loads(pkg_raw.decode("utf-8"))
    except UpdaterError:
        raise
    except (OSError, ValueError, KeyError, struct.error, UnicodeDecodeError) as exc:
        raise UpdaterError(f"Failed to read version from {asar_path}: {exc}") from exc

    version = pkg_data.get("version")
    if not isinstance(version, str) or not version.strip():
        raise UpdaterError(f"Invalid version in {asar_path} package.json")
    return version.strip()


def parse_semver(version: str) -> tuple[int, ...]:
    """Parse a dot-separated numeric version string into a tuple of ints."""
    parts = version.strip().split(".")
    if not parts:
        raise UpdaterError(f"Invalid version string: {version!r}")
    try:
        return tuple(int(part) for part in parts)
    except ValueError as exc:
        raise UpdaterError(f"Invalid version string: {version!r}") from exc


def is_newer_version(remote: str, local: str) -> bool:
    """Return True if remote semver is strictly newer than local semver."""
    return parse_semver(remote) > parse_semver(local)


def parse_download_page(html: str) -> ReleaseInfo:
    """Extract the latest Linux x64 Antigravity App tarball URL and version."""
    match = _LINUX_X64_HUB_URL_RE.search(html)
    if not match:
        raise UpdaterError(
            "Could not find linux-x64 Antigravity.tar.gz URL on download page"
        )
    version = match.group(1)
    build_id = match.group(2)
    return ReleaseInfo(
        version=version,
        release_id=f"{version}-{build_id}",
        url=match.group(0),
    )


def fetch_latest_release(
    download_url: str = DOWNLOAD_PAGE_URL, timeout: int = 30
) -> ReleaseInfo:
    """Fetch the download page and return the latest Linux x64 ReleaseInfo."""
    req = urllib.request.Request(download_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        OSError,
        TimeoutError,
    ) as exc:
        raise UpdaterError(
            f"Failed to fetch download page {download_url}: {exc}"
        ) from exc
    return parse_download_page(html)


def find_app_binary(directory: Path) -> Path | None:
    """Return the Antigravity executable inside directory if present."""
    for name in APP_BINARY_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def is_app_running(install_dir: Path, proc_root: Path = Path("/proc")) -> bool:
    """Return True if any process is executing an Antigravity binary in install_dir."""
    target_exes = {(install_dir / name).resolve() for name in APP_BINARY_NAMES}
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return False

    for entry in entries:
        if not entry.name.isdigit():
            continue
        exe_link = entry / "exe"
        try:
            link_target = os.readlink(exe_link)
        except OSError:
            continue
        if link_target.endswith(" (deleted)"):
            link_target = link_target[: -len(" (deleted)")]
        try:
            if Path(link_target).resolve() in target_exes:
                return True
        except OSError:
            continue
    return False


@contextlib.contextmanager
def acquire_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive non-blocking advisory lock."""
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = lock_path.open("a+")
    except OSError as exc:
        raise UpdaterError(f"Failed to open lock file {lock_path}: {exc}") from exc
    try:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LockError(f"Another updater instance holds {lock_path}") from exc
        except OSError as exc:
            raise UpdaterError(f"Failed to lock {lock_path}: {exc}") from exc
        yield
    finally:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lock_file.close()


def _remove_path(path: Path) -> None:
    """Remove a file, symlink (including dangling), or directory."""
    if not os.path.lexists(path):
        return
    try:
        if path.is_symlink() or not path.is_dir():
            path.unlink()
        else:
            shutil.rmtree(path)
    except OSError as exc:
        raise UpdaterError(f"Failed to remove {path}: {exc}") from exc


def extract_and_verify(
    tarball_path: Path, staging_dir: Path, expected_version: str
) -> Path:
    """Extract tarball safely into staging_dir and verify binary & version."""
    extract_dir = staging_dir / "extracted"
    _remove_path(extract_dir)
    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UpdaterError(f"Failed to create staging directory {extract_dir}: {exc}") from exc

    try:
        with tarfile.open(tarball_path, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
    except (tarfile.TarError, EOFError, zlib.error, OSError) as exc:
        raise UpdaterError(f"Failed to extract {tarball_path}: {exc}") from exc

    binary_path = find_app_binary(extract_dir)
    if binary_path is not None:
        candidate = extract_dir
    else:
        subdirs = [p for p in extract_dir.iterdir() if p.is_dir()]
        matching = [
            (p, b) for p in subdirs if (b := find_app_binary(p)) is not None
        ]
        if len(matching) != 1:
            raise UpdaterError(
                f"Extracted archive at {extract_dir} does not contain antigravity binary"
            )
        candidate, binary_path = matching[0]

    if not os.access(binary_path, os.X_OK):
        raise UpdaterError(f"Extracted binary is not executable: {binary_path}")

    extracted_version = read_installed_version(candidate)
    if extracted_version != expected_version:
        raise UpdaterError(
            f"Version mismatch in archive: expected {expected_version}, got {extracted_version}"
        )
    return candidate


def atomic_swap_install(install_dir: Path, new_dir: Path) -> None:
    """Atomically replace install_dir with new_dir, rolling back on failure."""
    backup_dir = install_dir.with_name(f"{install_dir.name}.bak")
    _remove_path(backup_dir)

    try:
        install_dir.rename(backup_dir)
    except OSError as exc:
        raise UpdaterError(
            f"Failed to move {install_dir} to {backup_dir}: {exc}"
        ) from exc

    try:
        new_dir.rename(install_dir)
    except OSError as exc:
        try:
            if not install_dir.exists() and backup_dir.exists():
                backup_dir.rename(install_dir)
        except OSError as rollback_exc:
            raise UpdaterError(
                f"Swap failed ({exc}) and rollback failed ({rollback_exc})"
            ) from rollback_exc
        raise UpdaterError(
            f"Swap failed and was rolled back cleanly: {exc}"
        ) from exc

    shutil.rmtree(backup_dir, ignore_errors=True)


def send_notification(title: str, body: str, enabled: bool = True) -> None:
    """Send a best-effort desktop notification via notify-send."""
    if not enabled:
        return
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return
    try:
        subprocess.run(
            [notify_bin, title, body],
            check=False,
            timeout=5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def download_file(url: str, dest: Path, timeout: int = 300) -> None:
    """Download a remote URL to dest in streaming chunks."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out, length=1024 * 1024)
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        OSError,
        TimeoutError,
    ) as exc:
        raise UpdaterError(f"Failed to download {url}: {exc}") from exc


def load_state(state_path: Path) -> dict[str, object]:
    """Load persisted updater state, returning an empty dict if absent or corrupt."""
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state_path: Path, state: dict[str, object]) -> None:
    """Persist updater state atomically."""
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = state_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp_path.replace(state_path)
    except OSError as exc:
        logger.warning("Failed to persist state to %s: %s", state_path, exc)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="antigravity-updater",
        description="Check for and safely install Antigravity Linux tar.gz updates.",
    )
    parser.add_argument(
        "--install-dir",
        type=Path,
        default=DEFAULT_INSTALL_DIR,
        help=f"Antigravity installation directory (default: {DEFAULT_INSTALL_DIR})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only check for updates without downloading or installing.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be updated without downloading or modifying files.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reinstall even if the installed version matches the latest version.",
    )
    parser.add_argument(
        "--min-interval-hours",
        type=float,
        default=0.0,
        help="Skip network check if last successful check was newer than this many hours "
        "(ignored when an update is pending or --force/--check/--dry-run is used).",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Disable desktop notifications via notify-send.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def run_update(
    install_dir: Path,
    *,
    check_only: bool = False,
    dry_run: bool = False,
    force: bool = False,
    notify: bool = True,
    min_interval_hours: float = 0.0,
    state_dir: Path = DEFAULT_STATE_DIR,
    download_url: str = DOWNLOAD_PAGE_URL,
) -> int:
    """Run one update check-and-install cycle."""
    install_dir = install_dir.expanduser().resolve()
    lock_path = state_dir / "update.lock"
    state_path = state_dir / "state.json"

    with acquire_lock(lock_path):
        local_version = read_installed_version(install_dir)
        logger.info("Installed Antigravity version: %s (%s)", local_version, install_dir)

        state = load_state(state_path)
        pending_version = state.get("pending_version")
        pending_force = bool(state.get("pending_force"))
        notified_version = state.get("notified_version")
        last_check_ts = state.get("last_check_ts")

        has_pending = False
        if isinstance(pending_version, str) and pending_version:
            try:
                has_pending = is_newer_version(pending_version, local_version) or (
                    pending_force and parse_semver(pending_version) == parse_semver(local_version)
                )
            except UpdaterError as exc:
                logger.warning(
                    "Ignoring invalid pending_version %r in %s: %s",
                    pending_version,
                    state_path,
                    exc,
                )
                pending_version = None
                pending_force = False
        else:
            pending_force = False

        effective_force = force or (has_pending and pending_force)

        if not check_only and not dry_run and not force:
            if has_pending:
                if is_app_running(install_dir):
                    logger.info(
                        "Pending update (%s -> %s) still deferred: Antigravity is running.",
                        local_version,
                        pending_version,
                    )
                    return 0
                logger.info(
                    "Antigravity is now closed; proceeding with pending update (%s -> %s).",
                    local_version,
                    pending_version,
                )
            elif (
                min_interval_hours > 0
                and isinstance(last_check_ts, (int, float))
                and (time.time() - float(last_check_ts)) < min_interval_hours * 3600
            ):
                elapsed_hours = (time.time() - float(last_check_ts)) / 3600
                logger.debug(
                    "Last check was %.1f hours ago (< %.1f h); skipping.",
                    elapsed_hours,
                    min_interval_hours,
                )
                return 0

        release = fetch_latest_release(download_url)
        logger.info("Latest available version: %s (%s)", release.version, release.release_id)
        now_ts = time.time()

        has_update = is_newer_version(release.version, local_version)
        if not has_update and not effective_force:
            logger.info("Antigravity is already up to date (%s).", local_version)
            if not check_only and not dry_run:
                save_state(
                    state_path,
                    {
                        "last_check_ts": now_ts,
                        "pending_version": None,
                        "pending_force": False,
                        "notified_version": None,
                    },
                )
            return 0

        if check_only:
            logger.info(
                "Update available: %s -> %s (%s)",
                local_version,
                release.version,
                release.url,
            )
            return 0

        if dry_run:
            logger.info(
                "[dry-run] Would download %s and update %s (%s -> %s).",
                release.url,
                install_dir,
                local_version,
                release.version,
            )
            return 0

        if is_app_running(install_dir):
            is_forced_reinstall = effective_force and not has_update
            if is_forced_reinstall:
                logger.info(
                    "Antigravity is currently running; deferring forced reinstall (%s) until app closes.",
                    release.version,
                )
            else:
                logger.info(
                    "Antigravity is currently running; deferring update (%s -> %s) until app closes.",
                    local_version,
                    release.version,
                )
            if notified_version != release.version or (is_forced_reinstall and not pending_force):
                if is_forced_reinstall:
                    send_notification(
                        "Antigravity Reinstall Ready",
                        f"Forced reinstall of version {release.version} is queued. "
                        "It will install automatically once Antigravity is closed.",
                        enabled=notify,
                    )
                else:
                    send_notification(
                        "Antigravity Update Ready",
                        f"Version {release.version} is available (installed: {local_version}). "
                        "It will install automatically once Antigravity is closed.",
                        enabled=notify,
                    )
            save_state(
                state_path,
                {
                    "last_check_ts": now_ts,
                    "pending_version": release.version,
                    "pending_force": is_forced_reinstall,
                    "notified_version": release.version,
                },
            )
            return 0

        staging_dir = install_dir.parent / f".{install_dir.name}.update-staging"
        _remove_path(staging_dir)
        try:
            staging_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise UpdaterError(f"Failed to create staging directory {staging_dir}: {exc}") from exc

        try:
            tarball_path = staging_dir / "Antigravity.tar.gz"
            logger.info("Downloading %s ...", release.url)
            download_file(release.url, tarball_path)

            logger.info("Extracting and verifying archive...")
            extracted_dir = extract_and_verify(tarball_path, staging_dir, release.version)

            if is_app_running(install_dir):
                logger.info(
                    "Antigravity was launched during download; deferring swap until app closes."
                )
                save_state(
                    state_path,
                    {
                        "last_check_ts": now_ts,
                        "pending_version": release.version,
                        "pending_force": bool(effective_force and not has_update),
                        "notified_version": notified_version,
                    },
                )
                return 0

            logger.info("Installing Antigravity %s into %s ...", release.version, install_dir)
            atomic_swap_install(install_dir, extracted_dir)
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

        save_state(
            state_path,
            {
                "last_check_ts": now_ts,
                "pending_version": None,
                "pending_force": False,
                "notified_version": None,
            },
        )
        logger.info(
            "Successfully updated Antigravity: %s -> %s",
            local_version,
            release.version,
        )
        send_notification(
            "Antigravity Updated",
            f"Updated from {local_version} to {release.version}.",
            enabled=notify,
        )
        return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    try:
        return run_update(
            args.install_dir,
            check_only=args.check,
            dry_run=args.dry_run,
            force=args.force,
            notify=not args.no_notify,
            min_interval_hours=args.min_interval_hours,
        )
    except LockError as exc:
        logger.warning("%s", exc)
        return 0
    except UpdaterError as exc:
        logger.error("Update failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
