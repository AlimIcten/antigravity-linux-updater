#!/usr/bin/env python3
"""Auto-updater for the Linux tar.gz distribution of Google Antigravity App."""

from __future__ import annotations

import json
import re
import struct
import urllib.error
import urllib.request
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
