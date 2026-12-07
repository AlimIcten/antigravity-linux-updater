#!/usr/bin/env python3
"""Auto-updater for the Linux tar.gz distribution of Google Antigravity App."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import struct
import subprocess
import tarfile
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

DOWNLOAD_PAGE_URL = "https://antigravity.google/download"
DEFAULT_INSTALL_DIR = Path.home() / "Antigravity-x64"
USER_AGENT = "antigravity-linux-updater/1.0"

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
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise UpdaterError(
            f"Failed to fetch download page {download_url}: {exc}"
        ) from exc
    return parse_download_page(html)


def is_app_running(install_dir: Path, proc_root: Path = Path("/proc")) -> bool:
    """Return True if any process is executing <install_dir>/antigravity."""
    target_exe = (install_dir / "antigravity").resolve()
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
            if Path(link_target).resolve() == target_exe:
                return True
        except OSError:
            continue
    return False


@contextlib.contextmanager
def acquire_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive non-blocking advisory lock."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = lock_path.open("a+")
    try:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LockError(f"Another updater instance holds {lock_path}") from exc
        yield
    finally:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        lock_file.close()


def extract_and_verify(
    tarball_path: Path, staging_dir: Path, expected_version: str
) -> Path:
    """Extract tarball safely into staging_dir and verify binary & version."""
    extract_dir = staging_dir / "extracted"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)

    try:
        with tarfile.open(tarball_path, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise UpdaterError(f"Failed to extract {tarball_path}: {exc}") from exc

    if (extract_dir / "antigravity").is_file():
        candidate = extract_dir
    else:
        subdirs = [p for p in extract_dir.iterdir() if p.is_dir()]
        matching = [p for p in subdirs if (p / "antigravity").is_file()]
        if len(matching) != 1:
            raise UpdaterError(
                f"Extracted archive at {extract_dir} does not contain antigravity binary"
            )
        candidate = matching[0]

    extracted_version = read_installed_version(candidate)
    if extracted_version != expected_version:
        raise UpdaterError(
            f"Version mismatch in archive: expected {expected_version}, got {extracted_version}"
        )
    return candidate


def atomic_swap_install(install_dir: Path, new_dir: Path) -> None:
    """Atomically replace install_dir with new_dir, rolling back on failure."""
    backup_dir = install_dir.with_name(f"{install_dir.name}.bak")
    if backup_dir.exists():
        shutil.rmtree(backup_dir)

    install_dir.rename(backup_dir)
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
