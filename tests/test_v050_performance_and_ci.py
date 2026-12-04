"""Tests for v0.5.0 performance optimizations, caching, frozen assets, and CI packaging."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lxml import etree
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QSpinBox

from aurora_borealis.library import scan_characters_folder
from aurora_borealis.loader import ContentRepository, _directory_cache_path
from aurora_borealis.main import ensure_bundled_templates
from aurora_borealis.models import CharacterState
from aurora_borealis.paths import (
    ensure_appimage_sandbox_dirs,
    get_app_data_dir,
    get_appimage_sandbox_dir,
    get_assets_dir,
    get_cache_dir,
    get_config_path,
    get_default_characters_dir,
    is_appimage,
)
from aurora_borealis.pdf_export import fill_pdf_form_qpdf
from aurora_borealis.persistence import save_dnd5e
from aurora_borealis.platform_utils import clean_subprocess_env, find_executable
from aurora_borealis.engine import RulesEngine
from aurora_borealis.ui.icons import AuroraProxyStyle, install_aurora_proxy_style
from aurora_borealis.ui.ui_helpers import install_global_wheel_filter, suspend_style_events

ROOT_DIR = Path(__file__).resolve().parent.parent


class PerformanceAndCiTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        install_global_wheel_filter(cls.app)
        install_aurora_proxy_style(cls.app, "dark")

    def test_xml_directory_cache_hit_invalidation_and_corrupt_fallback(self) -> None:
        xml_race = """<?xml version="1.0" encoding="utf-8" ?>
<elements>
  <element name="Star Elf" type="Race" source="Test Book" id="ID_TEST_RACE_STAR_ELF">
    <supports>Humanoid</supports>
    <description><p>Graceful starlight folk.</p></description>
    <rules>
      <stat name="dexterity" value="2" />
    </rules>
  </element>
</elements>
"""
        xml_append = """<?xml version="1.0" encoding="utf-8" ?>
<elements>
  <append id="ID_TEST_RACE_STAR_ELF">
    <supports>Fey</supports>
    <rules>
      <stat name="wisdom" value="1" />
    </rules>
  </append>
</elements>
"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            xml_dir = root / "elements"
            cache_dir = root / "cache"
            xml_dir.mkdir()
            f1 = xml_dir / "01_race.xml"
            f2 = xml_dir / "02_append.xml"
            f1.write_text(xml_race, encoding="utf-8")
            f2.write_text(xml_append, encoding="utf-8")

            cold = ContentRepository()
            cold_count = cold.load_directory(xml_dir, cache_dir=cache_dir)
            cache_file = _directory_cache_path(xml_dir, cache_dir)
            self.assertTrue(cache_file.is_file())
            self.assertGreaterEqual(cold_count, 2)

            warm = ContentRepository()
            warm_count = warm.load_directory(xml_dir, cache_dir=cache_dir)
            self.assertEqual(warm_count, cold_count)
            self.assertEqual(warm.file_count, cold.file_count)
            self.assertEqual(set(warm.by_id.keys()), set(cold.by_id.keys()))
            self.assertEqual(warm.by_id["ID_TEST_RACE_STAR_ELF"].supports, cold.by_id["ID_TEST_RACE_STAR_ELF"].supports)
            self.assertEqual(warm._support_tokens, cold._support_tokens)
            self.assertEqual(warm._search_blobs, cold._search_blobs)

            # Modifying a file invalidates fingerprint and refreshes cached data
            updated_race = xml_race.replace("Graceful starlight folk.", "Luminous astral elves.")
            f1.write_text(updated_race, encoding="utf-8")
            st = f1.stat()
            os.utime(f1, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            reloaded = ContentRepository()
            reloaded.load_directory(xml_dir, cache_dir=cache_dir)
            self.assertIn("Luminous astral elves.", reloaded.by_id["ID_TEST_RACE_STAR_ELF"].description_html)

            # Corrupt cache falls back safely to cold parse
            cache_file.write_bytes(b"not-a-valid-pickle")
            fallback = ContentRepository()
            self.assertEqual(fallback.load_directory(xml_dir, cache_dir=cache_dir), warm_count)
            self.assertIn("ID_TEST_RACE_STAR_ELF", fallback.by_id)

    def test_scan_characters_folder_cache_updates_favorites_and_invalidates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            repo = ContentRepository()
            eng = RulesEngine(repo)
            state = CharacterState(name="Nyxara", ruleset="5e", level=3)
            comp = eng.evaluate(state)
            char_path = folder / "nyxara.dnd5e"
            save_dnd5e(state, repo, comp, char_path)

            first = scan_characters_folder(folder, set())
            self.assertEqual(len(first), 1)
            self.assertFalse(first[0].favorite)

            second = scan_characters_folder(folder, {"nyxara.dnd5e"})
            self.assertEqual(len(second), 1)
            self.assertTrue(second[0].favorite)

            state2 = CharacterState(name="Nyxara Updated", ruleset="5e", level=7)
            save_dnd5e(state2, repo, eng.evaluate(state2), char_path)
            st = char_path.stat()
            os.utime(char_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            third = scan_characters_folder(folder, set())
            self.assertEqual(third[0].name, "Nyxara Updated")
            self.assertEqual(third[0].level, 7)

    def test_assets_and_cache_paths_support_meipass(self) -> None:
        self.assertTrue((get_assets_dir() / "aurora-borealis.svg").is_file())
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td)
            bundled_assets = mp / "aurora_borealis" / "assets"
            bundled_assets.mkdir(parents=True)
            with mock.patch.object(sys, "_MEIPASS", str(mp), create=True):
                self.assertEqual(get_assets_dir(), bundled_assets)
            with mock.patch.dict(os.environ, {"AURORA_BOREALIS_CACHE_DIR": str(mp / "custom_cache")}):
                self.assertEqual(get_cache_dir(), mp / "custom_cache")

    def test_proxy_style_uses_fusion_and_suspend_style_events_restores(self) -> None:
        style = self.app.style()
        self.assertIsInstance(style, AuroraProxyStyle)
        self.assertEqual(style.baseStyle().objectName().lower(), "fusion")

        flt = self.app.property("_aurora_wheel_filter")
        self.assertIsNotNone(flt)
        self.assertEqual(flt._suspend_depth, 0)
        spn = QSpinBox()
        with suspend_style_events(self.app):
            self.assertEqual(flt._suspend_depth, 1)
            flt.eventFilter(spn, QEvent(QEvent.Type.Polish))
        self.assertEqual(flt._suspend_depth, 0)

    def test_packaging_ci_and_legacy_installers_present_and_valid(self) -> None:
        required_packaging = [
            ROOT_DIR / "packaging" / "entrypoint.py",
            ROOT_DIR / "packaging" / "aurora_borealis.spec",
            ROOT_DIR / "packaging" / "windows" / "aurora_borealis.wxs",
            ROOT_DIR / "packaging" / "windows" / "build_msi.ps1",
            ROOT_DIR / "packaging" / "linux" / "build_appimage.sh",
            ROOT_DIR / ".github" / "workflows" / "release.yml",
            ROOT_DIR / ".github" / "workflows" / "ci.yml",
        ]
        for p in required_packaging:
            self.assertTrue(p.is_file(), f"Missing packaging/CI file: {p}")

        # Validate WiX authoring XML structure and interactive installer UI
        wxs_text = (ROOT_DIR / "packaging" / "windows" / "aurora_borealis.wxs").read_text(encoding="utf-8")
        wxs_tree = etree.parse(str(ROOT_DIR / "packaging" / "windows" / "aurora_borealis.wxs"))
        wxs_root = wxs_tree.getroot()
        self.assertTrue(wxs_root.tag.endswith("Wix"))
        self.assertIn("http://wixtoolset.org/schemas/v4/wxs/ui", wxs_root.nsmap.values())
        self.assertIn('Id="WixUI_InstallDir"', wxs_text)
        self.assertIn('InstallDirectory="INSTALLFOLDER"', wxs_text)
        self.assertIn('Id="LaunchApplication"', wxs_text)
        self.assertIn('FileRef="AuroraBorealisExe"', wxs_text)
        self.assertIn('WIXUI_EXITDIALOGOPTIONALCHECKBOX', wxs_text)

        build_msi_ps1 = (ROOT_DIR / "packaging" / "windows" / "build_msi.ps1").read_text(encoding="utf-8")
        self.assertIn("-ext WixToolset.UI.wixext", build_msi_ps1)

        # Check AppImage script executable bit & release workflow triggers
        self.assertTrue(os.access(ROOT_DIR / "packaging" / "linux" / "build_appimage.sh", os.X_OK))
        rel_yml = (ROOT_DIR / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("build-linux-appimage", rel_yml)
        self.assertIn("build-windows-msi", rel_yml)
        self.assertIn("WixToolset.UI.wixext", rel_yml)
        self.assertIn("publish-release-assets", rel_yml)
        self.assertIn("gh release upload", rel_yml)

        # Ensure all existing installer scripts remain intact
        legacy_scripts = [
            ROOT_DIR / "setup-wizard-linux.sh",
            ROOT_DIR / "setup-wizard-windows.bat",
            ROOT_DIR / "aurora-borealis",
            ROOT_DIR / "aurora-borealis.bat",
            ROOT_DIR / "installer" / "install-linux.sh",
            ROOT_DIR / "installer" / "install-windows.ps1",
            ROOT_DIR / "installer" / "linux_wizard.py",
            ROOT_DIR / "installer" / "windows_wizard.ps1",
            ROOT_DIR / "installer" / "uninstall-linux.sh",
            ROOT_DIR / "installer" / "uninstall-windows.ps1",
        ]
        for p in legacy_scripts:
            self.assertTrue(p.is_file(), f"Existing installer script missing: {p}")

    def test_fill_pdf_form_qpdf_falls_back_to_pypdf_on_old_qpdf(self) -> None:
        tpl = get_assets_dir() / "templates" / "dnd5e_sheet.pdf"
        self.assertTrue(tpl.is_file())
        with tempfile.TemporaryDirectory() as td:
            out_pdf = Path(td) / "out.pdf"
            fake_proc = subprocess.CompletedProcess(
                args=["qpdf"],
                returncode=2,
                stdout="",
                stderr="qpdf: unrecognized argument --json-stream-data=inline",
            )
            with mock.patch("aurora_borealis.pdf_export.find_executable", return_value="qpdf"), mock.patch(
                "aurora_borealis.pdf_export.subprocess.run", return_value=fake_proc
            ), mock.patch("aurora_borealis.pdf_export._fill_pdf_form_pypdf") as mock_pypdf:
                fill_pdf_form_qpdf(tpl, {"CharacterName": "Lyra"}, set(), out_pdf)
                mock_pypdf.assert_called_once()
                self.assertEqual(mock_pypdf.call_args.args[0], tpl)
                self.assertEqual(mock_pypdf.call_args.args[1], {"CharacterName": "Lyra"})
                self.assertEqual(mock_pypdf.call_args.args[3], out_pdf)

    def test_appimage_sandbox_path_resolution_and_readonly_resilience(self) -> None:
        self.assertFalse(is_appimage({}))
        self.assertTrue(is_appimage({"APPIMAGE": "/opt/Aurora.AppImage"}))
        self.assertTrue(is_appimage({"APPDIR": "/tmp/.mount_Aurora"}))
        self.assertTrue(is_appimage({"AURORA_BOREALIS_APPIMAGE_MODE": "1"}))
        self.assertIsNone(get_appimage_sandbox_dir({}))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ro_parent = root / "ro_parent"
            ro_parent.mkdir()
            ro_app_dir = root / "ro_app"
            ro_app_dir.mkdir()
            runtime_dir = root / "runtime"
            runtime_dir.mkdir()

            fake_appimage = ro_app_dir / "Aurora.AppImage"
            fake_appimage.write_bytes(b"appimage")

            os.chmod(ro_parent, 0o555)
            os.chmod(ro_app_dir, 0o555)
            try:
                env = {
                    "APPIMAGE": str(fake_appimage),
                    "APPDIR": str(root / "mount"),
                    "AURORA_BOREALIS_APPIMAGE_MODE": "1",
                    "XDG_DATA_HOME": str(ro_parent / "xdg_data"),
                    "XDG_RUNTIME_DIR": str(runtime_dir),
                }
                sandbox = get_appimage_sandbox_dir(env)
                self.assertIsNotNone(sandbox)
                self.assertTrue(str(sandbox).startswith(str(runtime_dir)))

                with mock.patch.dict(os.environ, env, clear=True):
                    ensured = ensure_appimage_sandbox_dirs()
                    self.assertEqual(ensured, sandbox)
                    self.assertTrue((sandbox / "data" / "elements").is_dir())
                    self.assertTrue((sandbox / "data" / "custom").is_dir())
                    self.assertTrue((sandbox / "data" / "templates").is_dir())
                    self.assertTrue((sandbox / "config").is_dir())
                    self.assertTrue((sandbox / "cache").is_dir())
                    self.assertTrue((sandbox / "characters").is_dir())
                    self.assertTrue((sandbox / "updates").is_dir())
                    self.assertEqual(get_app_data_dir(), sandbox / "data")
                    self.assertEqual(get_config_path(), sandbox / "config" / "config.json")
                    self.assertEqual(get_cache_dir(), sandbox / "cache")
                    self.assertEqual(get_default_characters_dir(), sandbox / "characters")

                # Read-only templates dir does not crash ensure_bundled_templates
                ro_tpl = ro_parent / "templates"
                self.assertEqual(ensure_bundled_templates(ro_tpl), 0)
            finally:
                os.chmod(ro_parent, 0o755)
                os.chmod(ro_app_dir, 0o755)

            # Portable .home folder next to the AppImage is preferred when present & writable
            portable_home = Path(f"{fake_appimage}.home")
            portable_home.mkdir()
            self.assertEqual(
                get_appimage_sandbox_dir(
                    {"APPIMAGE": str(fake_appimage), "XDG_DATA_HOME": str(root / "xdg")}
                ),
                portable_home,
            )

            # Bundled tool lookup checks $APPDIR/usr/bin when PATH lookup misses
            appdir_bin = root / "mount" / "usr" / "bin"
            appdir_bin.mkdir(parents=True)
            fake_qpdf = appdir_bin / "qpdf"
            fake_qpdf.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_qpdf.chmod(0o755)
            with mock.patch("aurora_borealis.platform_utils.shutil.which", return_value=None), mock.patch.dict(
                os.environ, {"APPDIR": str(root / "mount")}, clear=False
            ):
                self.assertEqual(find_executable("qpdf"), str(fake_qpdf))

    def test_appimage_build_script_syntax_and_sandbox_hooks(self) -> None:
        script_path = ROOT_DIR / "packaging" / "linux" / "build_appimage.sh"
        text = script_path.read_text(encoding="utf-8")
        self.assertIn("AURORA_BOREALIS_SANDBOX_DIR", text)
        self.assertIn("AURORA_BOREALIS_CHARACTERS_DIR", text)
        self.assertIn("AURORA_ORIG_XDG_CONFIG_HOME", text)
        self.assertIn("bundle_tool_binary", text)
        self.assertIn("_resolve_real_elf", text)
        self.assertIn("7z.so", text)
        self.assertIn("libreadline.so*", text)
        self.assertIn("libfontconfig.so*", text)
        self.assertIn("libdbus-1.so*", text)
        self.assertIn("libstdc++.so*", text)
        self.assertIn("cacert.pem", text)
        spec_text = (ROOT_DIR / "packaging" / "aurora_borealis.spec").read_text(encoding="utf-8")
        self.assertIn('"readline"', spec_text)
        proc = subprocess.run(["bash", "-n", str(script_path)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_clean_subprocess_env_strips_pyinstaller_and_appimage_vars(self) -> None:
        sample_env = {
            "PATH": "/usr/bin:/tmp/.mount_AB/usr/bin",
            "LD_LIBRARY_PATH": "/tmp/.mount_AB/usr/bin/AuroraBorealis/_internal:/opt/custom/lib",
            "LD_LIBRARY_PATH_ORIG": "/opt/custom/lib",
            "APPDIR": "/tmp/.mount_AB",
            "APPIMAGE": "/home/user/Aurora.AppImage",
            "AURORA_BOREALIS_APPIMAGE_MODE": "1",
            "SSL_CERT_FILE": "/tmp/.mount_AB/usr/share/ssl/cacert.pem",
            "REQUESTS_CA_BUNDLE": "/tmp/.mount_AB/usr/share/ssl/cacert.pem",
            "AURORA_ORIG_XDG_SAVED": "1",
            "AURORA_ORIG_XDG_CONFIG_HOME": "/home/user/.config",
            "AURORA_ORIG_XDG_DATA_HOME": "",
            "AURORA_ORIG_XDG_CACHE_HOME": "/home/user/.cache",
            "XDG_CONFIG_HOME": "/sandbox/xdg/config",
            "XDG_DATA_HOME": "/sandbox/xdg/data",
            "XDG_CACHE_HOME": "/sandbox/xdg/cache",
        }
        cleaned = clean_subprocess_env(sample_env, strip_appimage=False)
        self.assertEqual(cleaned["LD_LIBRARY_PATH"], "/opt/custom/lib")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", cleaned)
        self.assertEqual(cleaned["APPDIR"], "/tmp/.mount_AB")

        stripped = clean_subprocess_env(sample_env, strip_appimage=True)
        self.assertEqual(stripped["LD_LIBRARY_PATH"], "/opt/custom/lib")
        self.assertEqual(stripped["PATH"], "/usr/bin")
        self.assertNotIn("APPDIR", stripped)
        self.assertNotIn("APPIMAGE", stripped)
        self.assertNotIn("SSL_CERT_FILE", stripped)
        self.assertNotIn("REQUESTS_CA_BUNDLE", stripped)
        self.assertEqual(stripped["XDG_CONFIG_HOME"], "/home/user/.config")
        self.assertNotIn("XDG_DATA_HOME", stripped)
        self.assertEqual(stripped["XDG_CACHE_HOME"], "/home/user/.cache")

        # Also strips _internal even without LD_LIBRARY_PATH_ORIG
        no_orig = {
            "LD_LIBRARY_PATH": "/tmp/.mount_AB/usr/bin/AuroraBorealis/_internal",
            "APPDIR": "/tmp/.mount_AB",
        }
        self.assertNotIn("LD_LIBRARY_PATH", clean_subprocess_env(no_orig))
