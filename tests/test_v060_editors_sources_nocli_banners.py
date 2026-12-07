"""Tests for v0.6.0: icon-only source actions, Companion/Homebrew studio upgrades, CLI removal, and SVG banners."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from lxml import etree
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QPushButton

from aurora_borealis import __version__
from aurora_borealis.companions import (
    COMPANION_TEMPLATES,
    CompanionState,
    compute_companion_scaling_hint,
    create_companion_from_template,
    render_companion_sheet_html,
)
from aurora_borealis.homebrew import (
    HOMEBREW_STARTER_TEMPLATES,
    build_homebrew_element,
    delete_homebrew_pack,
    make_template_spec,
    parse_homebrew_xml_to_specs,
    render_homebrew_preview_html,
    save_homebrew_pack,
    serialize_homebrew_elements,
)
from aurora_borealis.ui.companion_view import CompanionEditorView
from aurora_borealis.ui.github_view import GitHubContentView
from aurora_borealis.ui.homebrew_editor import HomebrewEditorWidget
from aurora_borealis.ui.icons import install_aurora_proxy_style

ROOT_DIR = Path(__file__).resolve().parent.parent


class V060FeaturesTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        install_aurora_proxy_style(cls.app, "dark")

    def test_01_sources_update_and_remove_buttons_are_icon_only_and_themed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gh = GitHubContentView(Path(td))
            gh.set_installed_indexes(
                [
                    {
                        "slug": "core",
                        "name": "Core Rules",
                        "url": "https://example.com/core.index",
                        "version": "1.0",
                        "file_count": 12,
                    }
                ]
            )
            self.assertEqual(gh.tbl_indexes.rowCount(), 1)
            cell = gh.tbl_indexes.cellWidget(0, 4)
            self.assertIsNotNone(cell)
            btns = cell.findChildren(QPushButton)
            self.assertEqual(len(btns), 2)
            upd_btn, rem_btn = btns[0], btns[1]
            self.assertEqual(upd_btn.text(), "")
            self.assertEqual(rem_btn.text(), "")
            self.assertEqual(upd_btn.property("_aurora_icon_name"), "refresh")
            self.assertEqual(rem_btn.property("_aurora_icon_name"), "trash")
            self.assertFalse(upd_btn.icon().isNull())
            self.assertFalse(rem_btn.icon().isNull())
            self.assertIn("Update", upd_btn.toolTip())
            self.assertIn("Remove", rem_btn.toolTip())

            # Busy disables row buttons as well
            gh._set_busy(True)
            self.assertFalse(upd_btn.isEnabled())
            self.assertFalse(rem_btn.isEnabled())
            gh._set_busy(False)
            self.assertTrue(upd_btn.isEnabled())
            self.assertTrue(rem_btn.isEnabled())

            # Theme switch re-tints row buttons
            gh.set_theme("light")
            self.assertEqual(upd_btn.property("_aurora_icon_applied")[1], "#1f1f1f")
            self.assertEqual(rem_btn.property("_aurora_icon_applied")[1], "#b91c1c")
            gh.close()

    def test_02_companion_editor_hp_tracker_skills_presets_details_and_templates(self) -> None:
        # New templates exist and create valid companions
        for key in (
            "familiar_pseudodragon",
            "familiar_sprite",
            "eldritch_cannon",
            "find_steed_mastiff",
            "sidekick_warrior",
        ):
            self.assertIn(key, COMPANION_TEMPLATES)
            comp = create_companion_from_template(key)
            self.assertTrue(comp.name)

        comp = create_companion_from_template("beast_land")
        comp.current_hp = 10
        self.assertIn("AC = 13 + PB", compute_companion_scaling_hint(comp))
        dark_html = render_companion_sheet_html(comp, theme="dark")
        light_html = render_companion_sheet_html(comp, theme="light")
        self.assertIn("#eef0f3", dark_html)
        self.assertIn("#1f1f1f", light_html)
        self.assertIn("Spell Attack (+5)", dark_html)

        view = CompanionEditorView()
        view.load_companion(comp)

        # HP quick-adjust buttons
        view._adjust_hp(-3)
        self.assertEqual(view.comp.current_hp, 7)
        self.assertEqual(view.hp_bar.value(), 7)
        view._restore_full_hp()
        self.assertEqual(view.comp.current_hp, 10)

        # Skill checklist syncs bidirectionally with txt_skills
        view.skill_checks["Perception"].setChecked(True)
        self.assertIn("Perception", view.comp.skill_profs)
        self.assertIn("Perception", view.txt_skills.text())

        # Preset, duplicate, move, and detail editor for traits & actions
        start_traits = len(view.comp.traits)
        view._add_trait_preset()
        self.assertEqual(len(view.comp.traits), start_traits + 1)
        view.tbl_traits.setCurrentCell(start_traits, 0)
        view.txt_trait_name.setText("Pack Sense")
        view.txt_trait_desc.setPlainText("Custom detail text")
        self.assertEqual(view.comp.traits[start_traits].name, "Pack Sense")
        self.assertEqual(view.comp.traits[start_traits].description, "Custom detail text")

        view._duplicate_trait_row()
        self.assertEqual(len(view.comp.traits), start_traits + 2)
        view._move_trait_row(-1)
        self.assertEqual(view.comp.traits[start_traits].name, "Pack Sense (Copy)")

        start_actions = len(view.comp.actions)
        view._add_action_preset()
        self.assertEqual(len(view.comp.actions), start_actions + 1)
        view.tbl_actions.setCurrentCell(start_actions, 0)
        view.txt_action_atk.setText("+7")
        self.assertEqual(view.comp.actions[start_actions].attack_bonus, "+7")

        # Typing while focused does not clear or overwrite active widget text
        view.txt_name.setFocus()
        view.txt_name.setText("Timber ")
        self.assertEqual(view.txt_name.text(), "Timber ")

        # Theme switch updates sheet HTML
        view.set_theme("light")
        self.assertIn("#1f1f1f", view.sheet_browser.toHtml())

        # Layout fits cleanly inside viewport without horizontal clipping/overlap at 1.0x & 1.2x
        from aurora_borealis.ui.styles import get_stylesheet

        for scale in (1.0, 1.2):
            view.setStyleSheet(get_stylesheet("dark", scale))
            view.left_rail_scroll.setMinimumWidth(round(320 * scale))
            view.left_rail_scroll.setMaximumWidth(round(420 * scale))
            view.resize(1280, 800)
            view.show()
            self.app.processEvents()
            self.assertLessEqual(
                view.left_rail_scroll.widget().width(),
                view.left_rail_scroll.viewport().width(),
                f"Companion left rail overflowed viewport at scale {scale}",
            )
            view.tabs.setCurrentIndex(1)
            self.app.processEvents()
            self.assertLessEqual(
                view.stats_scroll.widget().width(),
                view.stats_scroll.viewport().width(),
                f"Companion stats tab overflowed viewport at scale {scale}",
            )
        view.close()

    def test_03_homebrew_studio_preserves_rules_syncs_xml_and_renders_preview(self) -> None:
        self.assertGreaterEqual(len(HOMEBREW_STARTER_TEMPLATES), 8)
        with tempfile.TemporaryDirectory() as td:
            custom_dir = Path(td)
            hb = HomebrewEditorWidget(custom_dir)

            # Add Race starter template which has multiple stats, grants, and selects
            idx = hb.cmb_template.findData("race")
            self.assertGreaterEqual(idx, 0)
            hb.cmb_template.setCurrentIndex(idx)
            hb._add_element_from_picker()

            cur = hb._specs[hb._current_idx]
            self.assertEqual(cur["type"], "Race")
            self.assertEqual(len(cur["stats"]), 3)
            self.assertEqual(len(cur["grants"]), 1)
            self.assertEqual(len(cur["selects"]), 1)

            # Editing name/description preserves all rules & grants (no data loss)
            hb.txt_name.setText("Frostvale Elf")
            hb.txt_desc.setPlainText("Adapted to icy peaks.")
            updated = hb._specs[hb._current_idx]
            self.assertEqual(len(updated["stats"]), 3)
            self.assertEqual(len(updated["grants"]), 1)
            self.assertEqual(len(updated["selects"]), 1)
            self.assertIn("Frostvale Elf", hb.txt_xml.toPlainText())
            self.assertIn("Frostvale Elf", hb.preview_browser.toHtml())

            # Manual XML edit -> Sync XML to Form
            hb.txt_xml.setPlainText(
                hb.txt_xml.toPlainText().replace("Frostvale Elf", "Glacier Elf")
            )
            hb._sync_form_from_xml()
            self.assertEqual(hb._specs[hb._current_idx]["name"], "Glacier Elf")
            self.assertEqual(hb.txt_name.text(), "Glacier Elf")

            # Add extra stat/grant/select via Rules tab
            hb._add_stat_row()
            hb._add_grant_row()
            hb._add_select_row()
            self.assertEqual(len(hb._specs[hb._current_idx]["stats"]), 4)
            self.assertEqual(len(hb._specs[hb._current_idx]["grants"]), 2)
            self.assertEqual(len(hb._specs[hb._current_idx]["selects"]), 2)

            # Save, parse round-trip, and delete pack
            hb.txt_filename.setText("glacier_pack")
            self.assertTrue(hb.save_pack())
            saved = custom_dir / "homebrew" / "glacier_pack.xml"
            self.assertTrue(saved.is_file())

            roundtrip = parse_homebrew_xml_to_specs(saved.read_text(encoding="utf-8"))
            self.assertTrue(any(sp["name"] == "Glacier Elf" for sp in roundtrip))
            prev_html = render_homebrew_preview_html(make_template_spec("spell"), theme="light")
            self.assertIn("Aurora Bolt", prev_html)

            hb.set_theme("light")
            self.assertLessEqual(hb.minimumSizeHint().width(), 1100)
            self.assertTrue(delete_homebrew_pack(saved, custom_dir))
            self.assertFalse(saved.exists())
            hb.close()

    def test_04_cli_removed_and_open_target_resolver_works(self) -> None:
        import aurora_borealis.main as main_mod

        self.assertFalse(hasattr(main_mod, "_build_arg_parser"))
        self.assertIsNone(main_mod._resolve_open_target([]))
        self.assertIsNone(main_mod._resolve_open_target(["--open"]))
        self.assertEqual(
            main_mod._resolve_open_target(["/tmp/char.dnd55e"]),
            Path("/tmp/char.dnd55e"),
        )
        self.assertEqual(
            main_mod._resolve_open_target(["--open", "/tmp/comp.dndcomp"]),
            Path("/tmp/comp.dndcomp"),
        )

        pyproj = (ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("aurora-borealis-cli", pyproj)
        self.assertNotIn("[project.scripts]", pyproj)
        self.assertIn("[project.gui-scripts]", pyproj)

        readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("CLI Flags", readme)
        self.assertNotIn("--sync-official", readme)
        self.assertNotIn("--extract-msi", readme)

    def test_05_svg_banners_valid_and_version_060(self) -> None:
        banners = [
            ROOT_DIR / "docs" / "banners" / "hero-banner.svg",
            ROOT_DIR / "docs" / "banners" / "section-features.svg",
            ROOT_DIR / "docs" / "banners" / "section-install.svg",
            ROOT_DIR / "docs" / "banners" / "section-dev.svg",
        ]
        readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        for bpath in banners:
            self.assertTrue(bpath.is_file(), f"Missing SVG banner: {bpath}")
            rel = bpath.relative_to(ROOT_DIR).as_posix()
            self.assertIn(rel, readme)
            etree.parse(str(bpath))
            renderer = QSvgRenderer(str(bpath))
            self.assertTrue(renderer.isValid(), f"Invalid SVG in QSvgRenderer: {bpath}")
            img = QImage(300, 80, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            renderer.render(p)
            p.end()
            self.assertFalse(img.isNull())

        self.assertEqual(__version__, "1.0.11")
        pyproj = (ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "1.0.11"', pyproj)
        win_ps1 = (ROOT_DIR / "installer" / "install-windows.ps1").read_text(encoding="utf-8")
        self.assertIn('"1.0.11"', win_ps1)


if __name__ == "__main__":
    unittest.main()
