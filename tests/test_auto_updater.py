"""Tests for the cross-platform GitHub Releases auto-update system."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from aurora_borealis.config import AppConfig, load_config, save_config
from aurora_borealis.ui.settings_view import SettingsView
from aurora_borealis.ui.updater_dialog import UpdateDialog, UpdaterMixin
from aurora_borealis.updater import (
    UpdateApplyResult,
    UpdateInfo,
    apply_downloaded_update,
    apply_git_pull_update,
    check_for_update,
    detect_install_mode,
    download_update_asset,
    is_newer_version,
    parse_sha256sums,
    parse_version,
    select_platform_asset,
    stage_downloaded_update,
)

_APP = QApplication.instance() or QApplication(sys.argv)


class _FakeHTTPResponse:
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self._stream = io.BytesIO(data)
        self.headers = headers or {"Content-Length": str(len(data))}

    def read(self, n: int = -1) -> bytes:
        return self._stream.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class AutoUpdaterCoreTests(unittest.TestCase):
    def test_01_version_parsing_and_comparison(self) -> None:
        self.assertGreater(parse_version("0.7.0"), parse_version("0.6.0"))
        self.assertGreater(parse_version("v1.0.0"), parse_version("0.9.9"))
        self.assertGreater(parse_version("0.7.0"), parse_version("0.7.0-rc1"))
        self.assertTrue(is_newer_version("v0.6.1", "0.6.0"))
        self.assertFalse(is_newer_version("0.6.0", "0.6.0"))
        self.assertFalse(is_newer_version("0.5.9", "0.6.0"))

    def test_02_detect_install_mode_and_asset_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                detect_install_mode("linux", {"APPIMAGE": "/opt/Aurora.AppImage"}, repo_root=root),
                "appimage",
            )
            self.assertEqual(detect_install_mode("linux", {}, repo_root=root), "linux_shell")
            self.assertEqual(detect_install_mode("win32", {}, repo_root=root), "windows_msi")
            self.assertEqual(detect_install_mode("darwin", {}, repo_root=root), "manual")

            (root / "aurora-borealis.bat").write_text("@echo off\n", encoding="utf-8")
            self.assertEqual(detect_install_mode("win32", {}, repo_root=root), "windows_shell")

            (root / ".git").mkdir()
            self.assertEqual(detect_install_mode("linux", {}, repo_root=root), "git")
            self.assertEqual(detect_install_mode("win32", {}, repo_root=root), "git")

        assets = [
            {
                "name": "Aurora-Borealis-0.7.0-x86_64.AppImage",
                "browser_download_url": "https://example.invalid/Aurora.AppImage",
                "size": 1234,
            },
            {
                "name": "Aurora-Borealis-0.7.0-win64.msi",
                "browser_download_url": "https://example.invalid/Aurora.msi",
                "size": 5678,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
                "size": 128,
            },
        ]
        linux_asset, sha_url = select_platform_asset(assets, "linux", "appimage")
        self.assertEqual(linux_asset["name"], "Aurora-Borealis-0.7.0-x86_64.AppImage")
        self.assertEqual(sha_url, "https://example.invalid/SHA256SUMS.txt")

        win_asset, _ = select_platform_asset(assets, "win32", "windows_msi")
        self.assertEqual(win_asset["name"], "Aurora-Borealis-0.7.0-win64.msi")

        git_asset, git_sha = select_platform_asset(assets, "linux", "git")
        self.assertEqual(git_asset, {})
        self.assertEqual(git_sha, "https://example.invalid/SHA256SUMS.txt")

        shell_asset, shell_sha = select_platform_asset(assets, "linux", "linux_shell")
        self.assertEqual(shell_asset, {})
        self.assertEqual(shell_sha, "https://example.invalid/SHA256SUMS.txt")

        win_shell_asset, win_shell_sha = select_platform_asset(assets, "win32", "windows_shell")
        self.assertEqual(win_shell_asset, {})
        self.assertEqual(win_shell_sha, "https://example.invalid/SHA256SUMS.txt")

    def test_03_parse_sha256sums_and_check_for_update(self) -> None:
        digest = "a" * 64
        parsed = parse_sha256sums(
            f"# comment\n{digest} *dist/Aurora-Borealis-0.7.0.AppImage\n"
            f"badlineonly\n12345 short.msi\n"
        )
        self.assertEqual(parsed, {"Aurora-Borealis-0.7.0.AppImage": digest})

        payload = {
            "tag_name": "v0.7.0",
            "html_url": "https://github.com/LukasSchwei/aurora-borealis/releases/tag/v0.7.0",
            "body": "## Changes\n- Faster load",
            "published_at": "2026-12-01T00:00:00Z",
            "zipball_url": "https://example.invalid/archive.zip",
            "assets": [
                {
                    "name": "Aurora-Borealis-0.7.0-x86_64.AppImage",
                    "browser_download_url": "https://example.invalid/Aurora.AppImage",
                    "size": 42,
                },
                {
                    "name": "SHA256SUMS.txt",
                    "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
                    "size": 90,
                },
            ],
        }
        info = check_for_update(
            current_version="0.6.0",
            platform_name="linux",
            install_mode="appimage",
            fetcher=lambda _url, _t: payload,
        )
        self.assertTrue(info.is_update_available)
        self.assertEqual(info.latest_version, "0.7.0")
        self.assertEqual(info.asset_name, "Aurora-Borealis-0.7.0-x86_64.AppImage")
        self.assertEqual(info.archive_url, "https://example.invalid/archive.zip")
        self.assertIn("Faster load", info.release_notes)

        draft_info = check_for_update(
            current_version="0.6.0",
            fetcher=lambda _url, _t: {**payload, "draft": True},
        )
        self.assertFalse(draft_info.is_update_available)

    def test_04_download_sha256_verification_and_mismatch_cleanup(self) -> None:
        binary = b"#!/bin/sh\necho updated\n"
        good_sha = hashlib.sha256(binary).hexdigest()
        info = UpdateInfo(
            current_version="0.6.0",
            latest_version="0.7.0",
            tag_name="v0.7.0",
            release_url="https://example.invalid/release",
            release_notes="",
            published_at="",
            asset_name="Aurora.AppImage",
            asset_url="https://example.invalid/Aurora.AppImage",
            asset_size=len(binary),
            sha256_url="https://example.invalid/SHA256SUMS.txt",
            install_mode="appimage",
            is_update_available=True,
        )

        progress_calls: list[tuple[int, int]] = []
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch.object(
                urllib.request, "urlopen", return_value=_FakeHTTPResponse(binary)
            ):
                out_path = download_update_asset(
                    info,
                    dest_dir=dest,
                    progress_cb=lambda d, t: progress_calls.append((d, t)),
                    text_fetcher=lambda _u, _t: f"{good_sha}  Aurora.AppImage\n",
                )
            self.assertTrue(out_path.exists())
            self.assertEqual(out_path.read_bytes(), binary)
            self.assertTrue(progress_calls and progress_calls[-1][0] == len(binary))

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch.object(
                urllib.request, "urlopen", return_value=_FakeHTTPResponse(binary)
            ):
                with self.assertRaises(ValueError):
                    download_update_asset(
                        info,
                        dest_dir=dest,
                        text_fetcher=lambda _u, _t: f"{'0' * 64}  Aurora.AppImage\n",
                    )
            self.assertEqual(list(dest.iterdir()), [])

        archive_info = UpdateInfo(
            current_version="0.6.0",
            latest_version="0.7.0",
            tag_name="v0.7.0",
            release_url="https://example.invalid/release",
            release_notes="",
            published_at="",
            archive_url="https://example.invalid/archive.zip",
            sha256_url="https://example.invalid/SHA256SUMS.txt",
            install_mode="manual",
            is_update_available=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            archive_bytes = b"PK\x03\x04dummyzip"
            with patch.object(
                urllib.request, "urlopen", return_value=_FakeHTTPResponse(archive_bytes)
            ):
                out_zip = download_update_asset(archive_info, dest_dir=dest)
            self.assertTrue(out_zip.exists())
            self.assertEqual(out_zip.name, "Aurora-Borealis-0.7.0.zip")
            self.assertEqual(out_zip.read_bytes(), archive_bytes)

    def test_05_apply_downloaded_and_git_pull(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            new_appimage = root / "downloaded.AppImage"
            new_appimage.write_bytes(b"new-appimage")
            target_appimage = root / "Aurora-Borealis.AppImage"
            target_appimage.write_bytes(b"old-appimage")

            popen_calls: list[tuple[list[str], dict]] = []

            def fake_popen(cmd, **kwargs):
                popen_calls.append((cmd, kwargs))
                return SimpleNamespace()

            with patch.object(subprocess, "Popen", side_effect=fake_popen):
                should_quit, _msg = apply_downloaded_update(
                    new_appimage,
                    "appimage",
                    env={"APPIMAGE": str(target_appimage)},
                )
            self.assertTrue(should_quit)
            self.assertEqual(target_appimage.read_bytes(), b"new-appimage")
            self.assertEqual(popen_calls[0][0], [str(target_appimage)])

            msi_path = root / "Aurora.msi"
            msi_path.write_bytes(b"msi")
            popen_calls.clear()
            with patch.object(subprocess, "Popen", side_effect=fake_popen):
                should_quit, msg = apply_downloaded_update(msi_path, "windows_msi")
            self.assertTrue(should_quit)
            self.assertIn("automatically", msg.lower())
            ps_cmd = popen_calls[0][0]
            self.assertEqual(ps_cmd[0], "powershell.exe")
            self.assertIn("-WindowStyle", ps_cmd)
            self.assertIn("Hidden", ps_cmd)
            self.assertIn("-File", ps_cmd)
            ps_script = Path(ps_cmd[-1])
            self.assertTrue(ps_script.is_file())
            ps_text = ps_script.read_text(encoding="utf-8-sig")
            self.assertIn("msiexec.exe", ps_text)
            self.assertIn("/passive", ps_text)
            self.assertIn("/norestart", ps_text)
            self.assertIn(str(msi_path), ps_text)
            self.assertIn("WaitForExit", ps_text)
            self.assertIn("AuroraBorealis.exe", ps_text)

            # Windows PowerShell script update extracts archive and stages install-windows.ps1 auto-runner
            win_shell_target = root / "win_installed_app"
            win_shell_target.mkdir()
            (win_shell_target / "aurora-borealis.bat").write_text("@echo off\n", encoding="utf-8")
            win_zip = root / "win_release_src.zip"
            with zipfile.ZipFile(win_zip, "w") as zf:
                zf.writestr(
                    "Aurora-Borealis-1.0.25/installer/install-windows.ps1",
                    "param([string]$InstallDir, [switch]$SkipWinget)\n",
                )
            staged_win_shell = stage_downloaded_update(
                win_zip,
                "windows_shell",
                install_dir=win_shell_target,
            )
            self.assertTrue(staged_win_shell.can_restart)
            self.assertTrue(staged_win_shell.is_installer)
            self.assertTrue(staged_win_shell.auto_launch)
            self.assertEqual(staged_win_shell.restart_command[0], "powershell.exe")
            win_runner_path = Path(staged_win_shell.restart_command[-1])
            self.assertTrue(win_runner_path.is_file())
            win_runner_text = win_runner_path.read_text(encoding="utf-8-sig")
            self.assertIn("install-windows.ps1", win_runner_text)
            self.assertIn(str(win_shell_target), win_runner_text)
            self.assertIn("-SkipWinget", win_runner_text)
            self.assertIn("aurora-borealis.bat", win_runner_text)

            evil_win_zip = root / "evil_win.zip"
            with zipfile.ZipFile(evil_win_zip, "w") as zf:
                zf.writestr("../escape.txt", "nope")
            with self.assertRaises(ValueError):
                stage_downloaded_update(evil_win_zip, "windows_shell", install_dir=win_shell_target)

            dl_dir = root / "downloads"
            manual_src_dir = root / "tmp_stage"
            manual_src_dir.mkdir()
            manual_appimage = manual_src_dir / "Aurora-Borealis-1.0.0-x86_64.AppImage"
            manual_appimage.write_bytes(b"appimage-manual")
            popen_calls.clear()
            with patch.object(subprocess, "Popen", side_effect=fake_popen):
                should_quit, msg = apply_downloaded_update(
                    manual_appimage,
                    "manual",
                    downloads_dir=dl_dir,
                    platform_name="linux",
                )
            self.assertTrue(should_quit)
            saved_appimage = dl_dir / "Aurora-Borealis-1.0.0-x86_64.AppImage"
            self.assertTrue(saved_appimage.exists())
            self.assertIn("launched it", msg)
            self.assertEqual(popen_calls[0][0], [str(saved_appimage)])

            zip_path = manual_src_dir / "Aurora-Borealis-1.0.0.zip"
            zip_path.write_bytes(b"zipdata")
            should_quit, msg = apply_downloaded_update(
                zip_path,
                "manual",
                downloads_dir=dl_dir,
                platform_name="linux",
            )
            self.assertFalse(should_quit)
            self.assertTrue((dl_dir / "Aurora-Borealis-1.0.0.zip").exists())
            self.assertIn("Downloaded update", msg)

            # Linux shell-script update extracts release archive, runs install-linux.sh, and relaunches
            shell_target = root / "installed_app"
            shell_target.mkdir()
            (shell_target / "aurora-borealis").write_text("#!/bin/sh\n", encoding="utf-8")
            shell_zip = root / "release_src.zip"
            with zipfile.ZipFile(shell_zip, "w") as zf:
                zf.writestr(
                    "Aurora-Borealis-1.0.0/installer/install-linux.sh",
                    "#!/usr/bin/env bash\necho ok\n",
                )

            run_calls: list[list[str]] = []

            def fake_run(cmd, **_kwargs):
                run_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            popen_calls.clear()
            with (
                patch.object(subprocess, "run", side_effect=fake_run),
                patch.object(subprocess, "Popen", side_effect=fake_popen),
            ):
                should_quit, msg = apply_downloaded_update(
                    shell_zip,
                    "linux_shell",
                    install_dir=shell_target,
                )
            self.assertTrue(should_quit)
            self.assertIn("install-linux.sh", msg)
            self.assertEqual(run_calls[0][0], "bash")
            self.assertTrue(run_calls[0][1].endswith("installer/install-linux.sh"))
            self.assertIn("--prefix", run_calls[0])
            self.assertIn(str(shell_target), run_calls[0])
            self.assertIn("--no-system-deps", run_calls[0])
            self.assertIn("--yes", run_calls[0])
            self.assertEqual(popen_calls[0][0], [str(shell_target / "aurora-borealis")])

            # Zip Slip traversal attempt is rejected
            bad_zip = root / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "nope")
            with self.assertRaises(ValueError):
                apply_downloaded_update(bad_zip, "linux_shell", install_dir=shell_target)

        with tempfile.TemporaryDirectory() as tmp:
            git_dir = Path(tmp)
            (git_dir / ".git").mkdir()
            with patch.object(
                subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 0, stdout=" M modified.py\n", stderr=""),
            ):
                ok, msg = apply_git_pull_update(git_dir)
            self.assertFalse(ok)
            self.assertIn("uncommitted changes", msg)

            responses = [
                subprocess.CompletedProcess([], 0, stdout="", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="Fast-forward", stderr=""),
            ]
            with patch.object(subprocess, "run", side_effect=responses):
                ok, msg = apply_git_pull_update(git_dir)
            self.assertTrue(ok)
            self.assertIn("Fast-forward", msg)


class AutoUpdaterConfigAndUITests(unittest.TestCase):
    def test_06_config_persistence_and_settings_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = AppConfig(
                auto_check_updates=False,
                auto_restart_after_update=True,
                skipped_update_version="0.7.0",
            )
            save_config(cfg, cfg_path)
            loaded = load_config(cfg_path)
            self.assertFalse(loaded.auto_check_updates)
            self.assertTrue(loaded.auto_restart_after_update)
            self.assertEqual(loaded.skipped_update_version, "0.7.0")

            default_loaded = load_config(Path(tmp) / "missing.json")
            self.assertFalse(default_loaded.auto_restart_after_update)

        view = SettingsView()
        emitted: list[bool] = []
        restart_emitted: list[bool] = []
        manual_clicks: list[bool] = []
        view.auto_check_updates_changed.connect(emitted.append)
        view.auto_restart_after_update_changed.connect(restart_emitted.append)
        view.check_updates_now_requested.connect(lambda: manual_clicks.append(True))

        view.sync_from_config(
            AppConfig(auto_check_updates=False, auto_restart_after_update=True)
        )
        self.assertFalse(view.chk_auto_updates.isChecked())
        self.assertTrue(view.chk_auto_restart_updates.isChecked())
        self.assertEqual(emitted, [])
        self.assertEqual(restart_emitted, [])

        view.chk_auto_updates.setChecked(True)
        self.assertEqual(emitted, [True])
        view.chk_auto_restart_updates.setChecked(False)
        self.assertEqual(restart_emitted, [False])
        view.btn_check_updates.click()
        self.assertEqual(manual_clicks, [True])
        view.set_update_status("Up to date.")
        self.assertEqual(view.lbl_update_status.text(), "Up to date.")
        self.assertGreaterEqual(
            view.btn_check_updates.minimumWidth(),
            view.btn_check_updates.sizeHint().width(),
        )

    def test_07_update_dialog_modes_and_skipped_version_logic(self) -> None:
        info = UpdateInfo(
            current_version="0.6.0",
            latest_version="0.7.0",
            tag_name="v0.7.0",
            release_url="https://example.invalid/release",
            release_notes="Bugfixes and improvements",
            published_at="",
            asset_name="Aurora.AppImage",
            asset_url="https://example.invalid/Aurora.AppImage",
            install_mode="appimage",
            is_update_available=True,
        )
        dlg = UpdateDialog(info)
        self.assertIsNotNone(dlg.btn_install)
        self.assertEqual(dlg.btn_install.text(), "Download and Install")
        dlg._on_skip()
        self.assertTrue(dlg.skip_version)

        manual_asset_dlg = UpdateDialog(
            UpdateInfo(
                current_version="0.6.0",
                latest_version="1.0.0",
                tag_name="v1.0.0",
                release_url="https://example.invalid/release",
                release_notes="",
                published_at="",
                asset_name="Aurora-Borealis-1.0.0-x86_64.AppImage",
                asset_url="https://example.invalid/Aurora.AppImage",
                install_mode="manual",
                is_update_available=True,
            )
        )
        self.assertIsNotNone(manual_asset_dlg.btn_install)
        self.assertEqual(manual_asset_dlg.btn_install.text(), "Download and Install")

        manual_archive_dlg = UpdateDialog(
            UpdateInfo(
                current_version="0.6.0",
                latest_version="1.0.0",
                tag_name="v1.0.0",
                release_url="https://example.invalid/release",
                release_notes="",
                published_at="",
                archive_url="https://example.invalid/archive.zip",
                install_mode="manual",
                is_update_available=True,
            )
        )
        self.assertIsNotNone(manual_archive_dlg.btn_install)
        self.assertEqual(manual_archive_dlg.btn_install.text(), "Download Update")

        shell_dlg = UpdateDialog(
            UpdateInfo(
                current_version="0.6.0",
                latest_version="1.0.0",
                tag_name="v1.0.0",
                release_url="https://example.invalid/release",
                release_notes="",
                published_at="",
                archive_url="https://example.invalid/archive.zip",
                install_mode="linux_shell",
                is_update_available=True,
            )
        )
        self.assertIsNotNone(shell_dlg.btn_install)
        self.assertEqual(shell_dlg.btn_install.text(), "Download and Install")

        win_shell_dlg = UpdateDialog(
            UpdateInfo(
                current_version="1.0.24",
                latest_version="1.0.25",
                tag_name="v1.0.25",
                release_url="https://example.invalid/release",
                release_notes="",
                published_at="",
                archive_url="https://example.invalid/archive.zip",
                install_mode="windows_shell",
                is_update_available=True,
            )
        )
        self.assertIsNotNone(win_shell_dlg.btn_install)
        self.assertEqual(win_shell_dlg.btn_install.text(), "Download and Install")

        git_dlg = UpdateDialog(
            UpdateInfo(
                current_version="0.6.0",
                latest_version="0.7.0",
                tag_name="v0.7.0",
                release_url="",
                release_notes="",
                published_at="",
                install_mode="git",
                is_update_available=True,
            )
        )
        self.assertEqual(git_dlg.btn_install.text(), "Update via Git Pull")

        class _DummyHost(UpdaterMixin):
            def __init__(self) -> None:
                self.config = AppConfig(skipped_update_version="0.7.0")
                self.saved = 0
                self.settings_view = SettingsView()
                self._update_check_manual = False

            def _save_config(self) -> None:
                self.saved += 1

        host = _DummyHost()
        # Skipped version does not open dialog on automatic startup check
        with patch("aurora_borealis.ui.updater_dialog.UpdateDialog") as mock_dlg:
            host._on_update_check_finished(info)
            mock_dlg.assert_not_called()
        self.assertIn("skipped", host.settings_view.lbl_update_status.text().lower())

        # Offline startup error stays silent (no status text / warning dialog)
        host._on_update_check_failed("Network unreachable")
        self.assertEqual(host.settings_view.lbl_update_status.text(), "")

        # Auto-update toggle updates config and saves
        host._on_settings_auto_update_changed(False)
        self.assertFalse(host.config.auto_check_updates)
        self.assertEqual(host.saved, 1)

        host._on_settings_auto_restart_changed(True)
        self.assertTrue(host.config.auto_restart_after_update)
        self.assertEqual(host.saved, 2)

    def test_08_appimage_sandbox_update_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(detect_install_mode("linux", {"APPDIR": "/tmp/.mount_Aurora"}, repo_root=root), "appimage")
            self.assertEqual(
                detect_install_mode("linux", {"AURORA_BOREALIS_APPIMAGE_MODE": "1"}, repo_root=root),
                "appimage",
            )

            ro_dir = root / "ro_appdir"
            ro_dir.mkdir()
            ro_appimage = ro_dir / "Aurora-Borealis.AppImage"
            ro_appimage.write_bytes(b"old-ro")
            sandbox_dir = root / "sandbox"
            sandbox_dir.mkdir()
            dl_file = root / "Aurora-Borealis-2.0.0-x86_64.AppImage"
            dl_file.write_bytes(b"new-appimage-bytes")

            popen_calls: list[list[str]] = []

            def fake_popen(cmd, **_kwargs):
                popen_calls.append(cmd)
                return SimpleNamespace()

            os.chmod(ro_dir, 0o555)
            try:
                with patch.object(subprocess, "Popen", side_effect=fake_popen):
                    should_quit, msg = apply_downloaded_update(
                        dl_file,
                        "appimage",
                        env={
                            "APPIMAGE": str(ro_appimage),
                            "AURORA_BOREALIS_SANDBOX_DIR": str(sandbox_dir),
                        },
                    )
                self.assertTrue(should_quit)
                expected_target = sandbox_dir / "updates" / dl_file.name
                self.assertTrue(expected_target.is_file())
                self.assertEqual(expected_target.read_bytes(), b"new-appimage-bytes")
                self.assertIn("sandbox", msg.lower())
                self.assertEqual(popen_calls[0], [str(expected_target)])
            finally:
                os.chmod(ro_dir, 0o755)

    def test_09_stage_does_not_launch_and_dialog_restart_closes_old_window_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            new_appimage = root / "downloaded.AppImage"
            new_appimage.write_bytes(b"new-appimage")
            target_appimage = root / "Aurora-Borealis.AppImage"
            target_appimage.write_bytes(b"old-appimage")

            with patch.object(subprocess, "Popen") as mock_popen:
                staged = stage_downloaded_update(
                    new_appimage,
                    "appimage",
                    env={"APPIMAGE": str(target_appimage)},
                )
            mock_popen.assert_not_called()
            self.assertTrue(staged.can_restart)
            self.assertEqual(staged.restart_command, (str(target_appimage),))

        info = UpdateInfo(
            current_version="1.0.3",
            latest_version="1.0.4",
            tag_name="v1.0.4",
            release_url="https://example.invalid/release",
            release_notes="",
            published_at="",
            asset_name="Aurora.AppImage",
            asset_url="https://example.invalid/Aurora.AppImage",
            install_mode="appimage",
            is_update_available=True,
        )

        class _FakeMainWindow(QWidget):
            def __init__(self, events: list[str], *, allow_close: bool = True) -> None:
                super().__init__()
                self._events = events
                self._allow_close = allow_close

            def closeEvent(self, event) -> None:
                self._events.append("close_parent")
                if self._allow_close:
                    event.accept()
                else:
                    event.ignore()

        # 1) Manual restart (default auto_restart=False): shows Restart Now button, does not auto-launch
        events: list[str] = []
        parent = _FakeMainWindow(events, allow_close=True)
        parent.show()
        dlg = UpdateDialog(info, parent=parent, auto_restart=False)
        self.assertTrue(dlg.btn_restart.isHidden())

        result = UpdateApplyResult(
            can_restart=True,
            message="Updated AppImage at /tmp/Aurora.AppImage.",
            restart_command=("/tmp/Aurora.AppImage",),
        )
        with (
            patch("aurora_borealis.ui.updater_dialog.launch_restart_command") as mock_launch,
            patch.object(_APP, "quit") as mock_quit,
        ):
            dlg._on_download_finished(result)
            mock_launch.assert_not_called()
            mock_quit.assert_not_called()

        self.assertFalse(dlg.btn_restart.isHidden())
        self.assertEqual(dlg.btn_restart.text(), "Restart Now")
        self.assertTrue(dlg.btn_install.isHidden())
        self.assertTrue(dlg.btn_skip.isHidden())
        self.assertIn("Restart Now", dlg.lbl_status.text())

        def _record_launch(cmd, cwd=None):
            events.append(f"launch:{cmd[0]}")

        def _record_quit():
            events.append("quit")

        with (
            patch(
                "aurora_borealis.ui.updater_dialog.launch_restart_command",
                side_effect=_record_launch,
            ),
            patch.object(_APP, "quit", side_effect=_record_quit),
        ):
            dlg.btn_restart.click()

        self.assertEqual(events, ["close_parent", "launch:/tmp/Aurora.AppImage", "quit"])
        self.assertFalse(parent.isVisible())

        # 2) Cancelled close aborts restart cleanly (neither launches nor quits)
        cancel_events: list[str] = []
        cancel_parent = _FakeMainWindow(cancel_events, allow_close=False)
        cancel_parent.show()
        auto_dlg = UpdateDialog(info, parent=cancel_parent, auto_restart=True)
        with (
            patch("aurora_borealis.ui.updater_dialog.launch_restart_command") as mock_launch,
            patch.object(_APP, "quit") as mock_quit,
        ):
            auto_dlg._on_download_finished(result)
            mock_launch.assert_not_called()
            mock_quit.assert_not_called()
        self.assertEqual(cancel_events, ["close_parent"])
        self.assertFalse(auto_dlg.btn_restart.isHidden())
        cancel_parent._allow_close = True
        cancel_parent.close()
        auto_dlg.close()

        # 3) Auto-restart enabled (auto_restart=True): closes parent first, then launches & quits
        auto_events: list[str] = []
        auto_parent = _FakeMainWindow(auto_events, allow_close=True)
        auto_parent.show()
        auto_dlg2 = UpdateDialog(info, parent=auto_parent, auto_restart=True)
        with (
            patch(
                "aurora_borealis.ui.updater_dialog.launch_restart_command",
                side_effect=lambda cmd, cwd=None: auto_events.append(f"launch:{cmd[0]}"),
            ),
            patch.object(_APP, "quit", side_effect=lambda: auto_events.append("quit")),
        ):
            auto_dlg2._on_download_finished(result)
        self.assertEqual(auto_events, ["close_parent", "launch:/tmp/Aurora.AppImage", "quit"])

        # 4) Git pull also offers Restart Now button when auto_restart=False
        git_info = UpdateInfo(
            current_version="1.0.3",
            latest_version="1.0.4",
            tag_name="v1.0.4",
            release_url="",
            release_notes="",
            published_at="",
            install_mode="git",
            is_update_available=True,
        )
        git_dlg = UpdateDialog(git_info, auto_restart=False)
        with (
            patch(
                "aurora_borealis.ui.updater_dialog.apply_git_pull_update",
                return_value=(True, "Fast-forward"),
            ),
            patch("aurora_borealis.ui.updater_dialog.launch_restart_command") as mock_launch,
        ):
            git_dlg._on_git_pull()
            mock_launch.assert_not_called()
        self.assertFalse(git_dlg.btn_restart.isHidden())
        self.assertEqual(git_dlg.btn_restart.text(), "Restart Now")
        git_dlg.close()

        # 5) Manual installer fallback (auto_launch=False) shows Launch Installer button
        win_dlg = UpdateDialog(info, auto_restart=False)
        win_result = UpdateApplyResult(
            can_restart=True,
            message="Downloaded Windows installer (Aurora.msi).",
            restart_command=("msiexec", "/i", "C:\\Aurora.msi"),
            is_installer=True,
            auto_launch=False,
        )
        win_dlg._on_download_finished(win_result)
        self.assertFalse(win_dlg.btn_restart.isHidden())
        self.assertEqual(win_dlg.btn_restart.text(), "Launch Installer")
        self.assertIn("ready to install", win_dlg.lbl_title.text().lower())
        win_dlg.close()

        # 6) Windows auto_launch=True automatically closes parent, runs installer, and quits app
        win_auto_events: list[str] = []
        win_parent = _FakeMainWindow(win_auto_events, allow_close=True)
        win_parent.show()
        win_auto_dlg = UpdateDialog(info, parent=win_parent, auto_restart=False)
        win_auto_result = UpdateApplyResult(
            can_restart=True,
            message="Ready to install Windows update (Aurora.msi).",
            restart_command=(
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                "C:\\Temp\\aurora_apply_update.ps1",
            ),
            is_installer=True,
            auto_launch=True,
        )
        with (
            patch(
                "aurora_borealis.ui.updater_dialog.launch_restart_command",
                side_effect=lambda cmd, cwd=None: win_auto_events.append(f"launch:{cmd[0]}"),
            ),
            patch.object(_APP, "quit", side_effect=lambda: win_auto_events.append("quit")),
        ):
            win_auto_dlg._on_download_finished(win_auto_result)
        self.assertEqual(win_auto_events, ["close_parent", "launch:powershell.exe", "quit"])

        # Cancelled close falls back to showing Launch Installer button safely
        win_cancel_events: list[str] = []
        win_cancel_parent = _FakeMainWindow(win_cancel_events, allow_close=False)
        win_cancel_parent.show()
        win_cancel_dlg = UpdateDialog(info, parent=win_cancel_parent, auto_restart=False)
        with (
            patch("aurora_borealis.ui.updater_dialog.launch_restart_command") as mock_launch,
            patch.object(_APP, "quit") as mock_quit,
        ):
            win_cancel_dlg._on_download_finished(win_auto_result)
            mock_launch.assert_not_called()
            mock_quit.assert_not_called()
        self.assertEqual(win_cancel_events, ["close_parent"])
        self.assertFalse(win_cancel_dlg.btn_restart.isHidden())
        self.assertEqual(win_cancel_dlg.btn_restart.text(), "Launch Installer")
        win_cancel_parent._allow_close = True
        win_cancel_parent.close()
        win_cancel_dlg.close()


if __name__ == "__main__":
    unittest.main()
