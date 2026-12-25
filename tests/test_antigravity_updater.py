import io
import json
import os
import struct
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock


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


def build_fake_install_dir(
    install_dir: Path, version: str, binary_name: str = "antigravity"
) -> None:
    """Create a minimal Antigravity install directory with binary and app.asar."""
    install_dir.mkdir(parents=True, exist_ok=True)
    binary = install_dir / binary_name
    binary.write_bytes(b"#!/bin/sh\necho antigravity\n")
    binary.chmod(0o755)
    build_fake_asar(
        install_dir / "resources" / "app.asar",
        {"name": "antigravity", "version": version},
    )


def build_fake_tarball(
    tar_path: Path,
    version: str,
    top_dir: str | None = "Antigravity-x64",
    extra_members: list[tuple[str, bytes]] | None = None,
    binary_name: str = "antigravity",
) -> None:
    """Create a synthetic Antigravity.tar.gz archive."""
    with tempfile.TemporaryDirectory() as tmp:
        src_root = Path(tmp) / (top_dir or "flat")
        build_fake_install_dir(src_root, version, binary_name=binary_name)
        with tarfile.open(tar_path, "w:gz") as tf:
            for item in sorted(src_root.rglob("*")):
                rel = item.relative_to(src_root)
                arcname = f"{top_dir}/{rel}" if top_dir else str(rel)
                tf.add(item, arcname=arcname)
            if extra_members:
                for member_name, data in extra_members:
                    info = tarfile.TarInfo(name=member_name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))


class TestProcessLockAndAtomicInstall(unittest.TestCase):
    def test_is_app_running_detects_matching_exe_and_deleted_suffix(self) -> None:
        from antigravity_updater import is_app_running

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            proc_root = root / "proc"
            (proc_root / "100").mkdir(parents=True)
            os.symlink("/usr/bin/python3", proc_root / "100" / "exe")
            self.assertFalse(is_app_running(install_dir, proc_root=proc_root))

            (proc_root / "200").mkdir(parents=True)
            os.symlink(str(install_dir / "antigravity"), proc_root / "200" / "exe")
            self.assertTrue(is_app_running(install_dir, proc_root=proc_root))

            (proc_root / "200" / "exe").unlink()
            os.symlink(
                f"{install_dir / 'antigravity'} (deleted)",
                proc_root / "200" / "exe",
            )
            self.assertTrue(is_app_running(install_dir, proc_root=proc_root))

    def test_is_app_running_detects_antigravity_app_binary(self) -> None:
        from antigravity_updater import is_app_running

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.43.0", binary_name="antigravity-app")
            proc_root = root / "proc"
            (proc_root / "300").mkdir(parents=True)
            os.symlink(str(install_dir / "antigravity-app"), proc_root / "300" / "exe")
            self.assertTrue(is_app_running(install_dir, proc_root=proc_root))

    def test_extract_and_verify_supports_antigravity_app_binary(self) -> None:
        from antigravity_updater import extract_and_verify, read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tar_path = root / "new-layout.tar.gz"
            build_fake_tarball(
                tar_path, "2.43.0", top_dir="Antigravity-x64", binary_name="antigravity-app"
            )
            extracted = extract_and_verify(tar_path, root / "staging", "2.43.0")
            self.assertTrue((extracted / "antigravity-app").is_file())
            self.assertEqual(read_installed_version(extracted), "2.43.0")

    def test_acquire_lock_prevents_concurrent_runs(self) -> None:
        from antigravity_updater import LockError, acquire_lock

        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "state" / "update.lock"
            with acquire_lock(lock_path):
                with self.assertRaises(LockError):
                    with acquire_lock(lock_path):
                        pass

    def test_extract_and_verify_nested_and_flat_tarballs(self) -> None:
        from antigravity_updater import extract_and_verify, read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, top_dir in [("nested", "Antigravity-x64"), ("flat", None)]:
                tar_path = root / f"{label}.tar.gz"
                build_fake_tarball(tar_path, "2.39.0", top_dir=top_dir)
                staging_dir = root / f"stage-{label}"
                extracted = extract_and_verify(tar_path, staging_dir, "2.39.0")
                self.assertTrue((extracted / "antigravity").is_file())
                self.assertEqual(read_installed_version(extracted), "2.39.0")

    def test_extract_and_verify_rejects_version_mismatch(self) -> None:
        from antigravity_updater import UpdaterError, extract_and_verify

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tar_path = root / "badver.tar.gz"
            build_fake_tarball(tar_path, "2.38.0")
            with self.assertRaises(UpdaterError):
                extract_and_verify(tar_path, root / "staging", "2.39.0")

    def test_extract_and_verify_rejects_path_traversal(self) -> None:
        from antigravity_updater import UpdaterError, extract_and_verify

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tar_path = root / "evil.tar.gz"
            build_fake_tarball(
                tar_path,
                "2.39.0",
                extra_members=[("../evil.txt", b"pwned")],
            )
            staging_dir = root / "staging"
            with self.assertRaises(UpdaterError):
                extract_and_verify(tar_path, staging_dir, "2.39.0")
            self.assertFalse((root / "evil.txt").exists())

    def test_extract_and_verify_rejects_non_executable_binary(self) -> None:
        from antigravity_updater import UpdaterError, extract_and_verify

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            build_fake_install_dir(src, "2.39.0")
            (src / "antigravity").chmod(0o644)
            tar_path = root / "nonexec.tar.gz"
            with tarfile.open(tar_path, "w:gz") as tf:
                for item in sorted(src.rglob("*")):
                    tf.add(item, arcname=f"Antigravity-x64/{item.relative_to(src)}")
            with self.assertRaises(UpdaterError):
                extract_and_verify(tar_path, root / "staging", "2.39.0")

    def test_extract_and_verify_wraps_truncated_tarball_in_updater_error(self) -> None:
        from antigravity_updater import UpdaterError, extract_and_verify

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_tar = root / "full.tar.gz"
            build_fake_tarball(full_tar, "2.39.0")
            truncated_tar = root / "truncated.tar.gz"
            raw = full_tar.read_bytes()
            truncated_tar.write_bytes(raw[: len(raw) // 2])
            with self.assertRaises(UpdaterError):
                extract_and_verify(truncated_tar, root / "staging", "2.39.0")

    def test_atomic_swap_handles_dangling_bak_symlink(self) -> None:
        from antigravity_updater import atomic_swap_install, read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            backup_dir = root / "Antigravity-x64.bak"
            new_dir = root / "staging" / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            build_fake_install_dir(new_dir, "2.39.0")
            os.symlink(root / "does-not-exist", backup_dir)

            atomic_swap_install(install_dir, new_dir)

            self.assertEqual(read_installed_version(install_dir), "2.39.0")
            self.assertFalse(os.path.lexists(backup_dir))

    def test_atomic_swap_replaces_and_cleans_stale_bak(self) -> None:
        from antigravity_updater import atomic_swap_install, read_installed_version

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            backup_dir = root / "Antigravity-x64.bak"
            new_dir = root / "staging" / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            build_fake_install_dir(backup_dir, "2.37.0")
            build_fake_install_dir(new_dir, "2.39.0")

            atomic_swap_install(install_dir, new_dir)

            self.assertEqual(read_installed_version(install_dir), "2.39.0")
            self.assertFalse(backup_dir.exists())

    def test_atomic_swap_rolls_back_on_failure(self) -> None:
        from antigravity_updater import (
            UpdaterError,
            atomic_swap_install,
            read_installed_version,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            new_dir = root / "staging" / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            build_fake_install_dir(new_dir, "2.39.0")

            real_rename = Path.rename
            calls = 0

            def flaky_rename(self_path: Path, target: Path) -> Path:
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated swap failure")
                return real_rename(self_path, target)

            with mock.patch.object(Path, "rename", flaky_rename):
                with self.assertRaises(UpdaterError):
                    atomic_swap_install(install_dir, new_dir)

            self.assertEqual(read_installed_version(install_dir), "2.38.0")
            self.assertFalse((root / "Antigravity-x64.bak").exists())


class TestUpdateOrchestrationAndCLI(unittest.TestCase):
    def _make_release(self, version: str):
        from antigravity_updater import ReleaseInfo

        return ReleaseInfo(
            version=version,
            release_id=f"{version}-12345",
            url=f"https://storage.googleapis.com/antigravity-public/antigravity-hub/{version}-12345/linux-x64/Antigravity.tar.gz",
        )

    def test_run_update_up_to_date_skips_download(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.38.0")
                ),
                mock.patch.object(mod, "download_file") as dl_mock,
            ):
                rc = mod.run_update(install_dir, state_dir=root / "state")
            self.assertEqual(rc, 0)
            dl_mock.assert_not_called()

    def test_run_update_check_only_does_not_download(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.39.0")
                ),
                mock.patch.object(mod, "download_file") as dl_mock,
            ):
                rc = mod.run_update(
                    install_dir, check_only=True, state_dir=root / "state"
                )
            self.assertEqual(rc, 0)
            dl_mock.assert_not_called()

    def test_run_update_dry_run_does_not_download(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.39.0")
                ),
                mock.patch.object(mod, "download_file") as dl_mock,
            ):
                rc = mod.run_update(
                    install_dir, dry_run=True, state_dir=root / "state"
                )
            self.assertEqual(rc, 0)
            dl_mock.assert_not_called()

    def test_run_update_skips_when_app_is_running(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.39.0")
                ),
                mock.patch.object(mod, "is_app_running", return_value=True),
                mock.patch.object(mod, "download_file") as dl_mock,
                mock.patch.object(mod, "send_notification") as notify_mock,
            ):
                rc = mod.run_update(install_dir, state_dir=root / "state")
            self.assertEqual(rc, 0)
            dl_mock.assert_not_called()
            notify_mock.assert_called_once()
            self.assertEqual(mod.read_installed_version(install_dir), "2.38.0")

    def test_run_update_full_success_replaces_install_dir(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            src_tar = root / "remote.tar.gz"
            build_fake_tarball(src_tar, "2.39.0")

            def fake_download(url: str, dest: Path, timeout: int = 300) -> None:
                dest.write_bytes(src_tar.read_bytes())

            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.39.0")
                ),
                mock.patch.object(mod, "is_app_running", return_value=False),
                mock.patch.object(mod, "download_file", side_effect=fake_download),
                mock.patch.object(mod, "send_notification") as notify_mock,
            ):
                rc = mod.run_update(install_dir, state_dir=root / "state")
            self.assertEqual(rc, 0)
            self.assertEqual(mod.read_installed_version(install_dir), "2.39.0")
            self.assertFalse((root / ".Antigravity-x64.update-staging").exists())
            notify_mock.assert_called_once()

    def test_run_update_force_reinstalls_same_version(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            build_fake_install_dir(install_dir, "2.38.0")
            src_tar = root / "remote.tar.gz"
            build_fake_tarball(src_tar, "2.38.0")

            def fake_download(url: str, dest: Path, timeout: int = 300) -> None:
                dest.write_bytes(src_tar.read_bytes())

            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.38.0")
                ),
                mock.patch.object(mod, "is_app_running", return_value=False),
                mock.patch.object(mod, "download_file", side_effect=fake_download),
                mock.patch.object(mod, "send_notification"),
            ):
                rc = mod.run_update(install_dir, force=True, state_dir=root / "state")
            self.assertEqual(rc, 0)
            self.assertEqual(mod.read_installed_version(install_dir), "2.38.0")

    def test_min_interval_skips_network_when_recent_check_was_up_to_date(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            state_dir = root / "state"
            build_fake_install_dir(install_dir, "2.38.0")
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.38.0")
                ) as fetch_mock,
                mock.patch.object(mod, "download_file"),
            ):
                rc1 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )
                rc2 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertEqual(fetch_mock.call_count, 1)

    def test_pending_update_retries_without_waiting_24h_and_notifies_once(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity-x64"
            state_dir = root / "state"
            build_fake_install_dir(install_dir, "2.38.0")
            src_tar = root / "remote.tar.gz"
            build_fake_tarball(src_tar, "2.39.0")

            def fake_download(url: str, dest: Path, timeout: int = 300) -> None:
                dest.write_bytes(src_tar.read_bytes())

            running = True
            with (
                mock.patch.object(
                    mod, "fetch_latest_release", return_value=self._make_release("2.39.0")
                ) as fetch_mock,
                mock.patch.object(
                    mod, "is_app_running", side_effect=lambda *_, **__: running
                ),
                mock.patch.object(mod, "download_file", side_effect=fake_download),
                mock.patch.object(mod, "send_notification") as notify_mock,
            ):
                # Run 1: detects 2.39.0, app running -> defers, notifies once, marks pending
                rc1 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )
                # Run 2: 15 min later, still running -> skips network & does not spam notification
                rc2 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )
                # Run 3: 15 min later, app closed -> installs immediately without waiting 24h
                running = False
                rc3 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )
                # Run 4: 15 min later, now up-to-date -> skips network for 24h
                rc4 = mod.run_update(
                    install_dir, state_dir=state_dir, min_interval_hours=24
                )

            self.assertEqual((rc1, rc2, rc3, rc4), (0, 0, 0, 0))
            self.assertEqual(mod.read_installed_version(install_dir), "2.39.0")
            # Run 1 fetched, Run 2 skipped network (still running), Run 3 fetched to install, Run 4 skipped (recent)
            self.assertEqual(fetch_mock.call_count, 2)
            # 1 "Update Ready" notification + 1 "Updated" notification (no duplicate on Run 2)
            self.assertEqual(notify_mock.call_count, 2)

    def test_corrupt_pending_version_in_state_is_ignored(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity"
            state_dir = root / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            build_fake_install_dir(install_dir, "2.39.0")
            (state_dir / "state.json").write_text(
                json.dumps({"pending_version": "not-a-semver", "last_check_ts": 0}),
                encoding="utf-8",
            )
            with mock.patch.object(mod, "fetch_latest_release", return_value=self._make_release("2.39.0")):
                rc = mod.run_update(install_dir, state_dir=state_dir)
            self.assertEqual(rc, 0)
            saved = mod.load_state(state_dir / "state.json")
            self.assertIsNone(saved.get("pending_version"))
            self.assertFalse(saved.get("pending_force"))

    def test_force_reinstall_while_running_executes_when_app_closes(self) -> None:
        import antigravity_updater as mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "Antigravity"
            state_dir = root / "state"
            build_fake_install_dir(install_dir, "2.39.0")
            tarball = root / "same.tar.gz"
            build_fake_tarball(tarball, "2.39.0")

            running = True

            def fake_download(_url: str, dest: Path, timeout: int = 300) -> None:
                dest.write_bytes(tarball.read_bytes())

            with (
                mock.patch.object(mod, "fetch_latest_release", return_value=self._make_release("2.39.0")),
                mock.patch.object(mod, "download_file", side_effect=fake_download) as dl_mock,
                mock.patch.object(mod, "is_app_running", side_effect=lambda *_, **__: running),
                mock.patch.object(mod, "send_notification") as notify_mock,
            ):
                # Run 1: --force while app is running -> defers and records pending_force=True
                rc1 = mod.run_update(install_dir, force=True, state_dir=state_dir)
                state_after_1 = mod.load_state(state_dir / "state.json")
                self.assertTrue(state_after_1.get("pending_force"))
                self.assertEqual(state_after_1.get("pending_version"), "2.39.0")
                self.assertEqual(dl_mock.call_count, 0)

                # Run 2: regular timer run (force=False) once app closes -> executes deferred reinstall!
                running = False
                rc2 = mod.run_update(
                    install_dir, force=False, state_dir=state_dir, min_interval_hours=24
                )
                state_after_2 = mod.load_state(state_dir / "state.json")

            self.assertEqual((rc1, rc2), (0, 0))
            self.assertEqual(dl_mock.call_count, 1)
            self.assertFalse(state_after_2.get("pending_force"))
            self.assertIsNone(state_after_2.get("pending_version"))
            self.assertEqual(notify_mock.call_count, 2)


class TestInstallAndUninstallScripts(unittest.TestCase):
    def test_install_script_missing_install_dir_and_systemd_dollar_newline_escaping(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        install_sh = repo_root / "install.sh"

        with tempfile.TemporaryDirectory() as fake_home:
            env = {**os.environ, "HOME": fake_home}
            # 1. Missing --install-dir argument fails cleanly without unbound variable error
            res_missing = subprocess.run(
                [str(install_sh), "--install-dir"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_missing.returncode, 0)
            self.assertNotIn("unbound variable", res_missing.stderr)

            # 2. Dollar sign in path is escaped as $$ for systemd ExecStart
            res_dollar = subprocess.run(
                [str(install_sh), "--install-dir", "/tmp/agy$HOME_dir", "--no-enable"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_dollar.returncode, 0, msg=res_dollar.stderr)
            service_text = (
                Path(fake_home) / ".config" / "systemd" / "user" / "antigravity-updater.service"
            ).read_text(encoding="utf-8")
            self.assertIn("/tmp/agy$$HOME_dir", service_text)

            # 3. Newline in path is rejected
            res_nl = subprocess.run(
                [str(install_sh), "--install-dir", "/tmp/bad\npath", "--no-enable"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_nl.returncode, 0)

    def test_install_and_uninstall_scripts_in_temp_home(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        install_sh = repo_root / "install.sh"
        uninstall_sh = repo_root / "uninstall.sh"

        with tempfile.TemporaryDirectory() as fake_home:
            env = {**os.environ, "HOME": fake_home}
            res = subprocess.run(
                [str(install_sh), "--install-dir", "/tmp/custom agy", "--no-enable"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)

            home_path = Path(fake_home)
            bin_path = home_path / ".local" / "bin" / "antigravity-updater"
            service_path = (
                home_path / ".config" / "systemd" / "user" / "antigravity-updater.service"
            )
            timer_path = (
                home_path / ".config" / "systemd" / "user" / "antigravity-updater.timer"
            )

            self.assertTrue(bin_path.is_file())
            self.assertTrue(os.access(bin_path, os.X_OK))
            service_text = service_path.read_text(encoding="utf-8")
            self.assertIn(
                f'"{bin_path}" --install-dir "/tmp/custom agy" --min-interval-hours 24',
                service_text,
            )
            self.assertNotIn("network-online.target", service_text)
            self.assertIn("Restart=on-failure", service_text)
            timer_text = timer_path.read_text(encoding="utf-8")
            self.assertIn("OnActiveSec=1min", timer_text)
            self.assertIn("OnUnitInactiveSec=15m", timer_text)
            self.assertIn("Persistent=true", timer_text)

            unres = subprocess.run(
                [str(uninstall_sh), "--no-disable"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(unres.returncode, 0, msg=unres.stderr)
            self.assertFalse(bin_path.exists())
            self.assertFalse(service_path.exists())
            self.assertFalse(timer_path.exists())


if __name__ == "__main__":
    unittest.main()
