import json
import struct
import tempfile
import unittest
from pathlib import Path


def build_fake_asar(asar_path: Path, package_json: dict) -> None:
    """Create a minimal valid Electron .asar archive containing package.json."""
    payload = json.dumps(package_json).encode("utf-8")
    header_obj = {
        "files": {
            "package.json": {
                "size": len(payload),
                "offset": "0",
            }
        }
    }
    header_bytes = json.dumps(header_obj).encode("utf-8")
    string_size = len(header_bytes)
    pad = (4 - (string_size % 4)) % 4
    padded_header = header_bytes + (b"\x00" * pad)
    header_size = 4 + len(padded_header)
    total_size = 4 + header_size

    asar_path.parent.mkdir(parents=True, exist_ok=True)
    with asar_path.open("wb") as f:
        f.write(struct.pack("<IIII", 4, total_size, header_size, string_size))
        f.write(padded_header)
        f.write(payload)


class TestVersionAndReleaseDiscovery(unittest.TestCase):
    def test_read_installed_version_from_asar(self) -> None:
        from antigravity_updater import read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp) / "Antigravity-x64"
            build_fake_asar(
                install_dir / "resources" / "app.asar",
                {"name": "antigravity", "version": "2.38.0"},
            )
            self.assertEqual(read_installed_version(install_dir), "2.38.0")

    def test_read_installed_version_missing_asar_raises(self) -> None:
        from antigravity_updater import UpdaterError, read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(UpdaterError):
                read_installed_version(Path(tmp) / "Antigravity-x64")

    def test_semver_comparison_multi_digit(self) -> None:
        from antigravity_updater import is_newer_version, parse_semver

        self.assertEqual(parse_semver("2.10.0"), (2, 10, 0))
        self.assertTrue(is_newer_version("2.10.0", "2.9.0"))
        self.assertFalse(is_newer_version("2.38.0", "2.38.0"))
        self.assertFalse(is_newer_version("2.37.9", "2.38.0"))

    def test_parse_download_page_selects_linux_x64_hub(self) -> None:
        from antigravity_updater import ReleaseInfo, parse_download_page

        html = """
        <html><body>
          <a href="https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/2.10.0-5643617398816768/linux-x64/Antigravity%20IDE.tar.gz">IDE</a>
          <a href="https://storage.googleapis.com/antigravity-public/antigravity-hub/2.39.0-9999999/linux-arm/Antigravity.tar.gz">ARM</a>
          <a href="https://storage.googleapis.com/antigravity-public/antigravity-hub/2.39.0-9999999/linux-x64/Antigravity.tar.gz">x64</a>
        </body></html>
        """
        release = parse_download_page(html)
        self.assertEqual(
            release,
            ReleaseInfo(
                version="2.39.0",
                release_id="2.39.0-9999999",
                url="https://storage.googleapis.com/antigravity-public/antigravity-hub/2.39.0-9999999/linux-x64/Antigravity.tar.gz",
            ),
        )

    def test_parse_download_page_missing_url_raises(self) -> None:
        from antigravity_updater import UpdaterError, parse_download_page

        with self.assertRaises(UpdaterError):
            parse_download_page("<html><body>No downloads here</body></html>")


if __name__ == "__main__":
    unittest.main()
