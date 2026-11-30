"""Regression tests for Issues #10, #11, #12 and the v0.4.0 UI Rework."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QPushButton

from aurora_borealis.companions import CompanionState
from aurora_borealis.config import AppConfig, load_config, save_config
from aurora_borealis.engine import RulesEngine
from aurora_borealis.library import CharacterSummary
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, Element, GrantRule
from aurora_borealis.pdf_export import (
    _build_5e_field_map,
    build_sheet_html,
    export_character_pdf,
    is_pdf_clutter_feature,
)
from aurora_borealis.platform_utils import apply_windows_taskbar_icon
from aurora_borealis.ui.dialogs import NewCharacterDialog
from aurora_borealis.ui.icons import build_app_icon
from aurora_borealis.ui.main_window import MainWindow


def _populate_repo(repo: ContentRepository, elements: list[Element]) -> None:
    for el in elements:
        repo.by_id[el.id] = el
        repo.by_type[el.type].append(el)
        repo._type_by_id[el.type][el.id] = el
        repo._by_type_name[(el.type.lower(), el.name.lower())] = el
        repo._index_element_metadata(el)
    repo._sync_type_lists_and_caches()


def _build_repo() -> ContentRepository:
    repo = ContentRepository()
    _populate_repo(
        repo,
        [
            Element(
                id="ID_RACE_ELF",
                name="Elf",
                type="Race",
                source="PHB",
                grant_rules=[
                    GrantRule(type="Racial Trait", id="ID_RT_DARKVISION"),
                    GrantRule(type="Racial Trait", id="ID_RT_ABILITY_INCREASE"),
                    GrantRule(type="Racial Trait", id="ID_RT_SPEED"),
                    GrantRule(type="Racial Trait", id="ID_RT_AGE"),
                    GrantRule(type="Racial Trait", id="ID_RT_LANGUAGES"),
                ],
            ),
            Element(
                id="ID_RT_DARKVISION",
                name="Darkvision",
                type="Racial Trait",
                source="PHB",
                description_html="<p>You can see in dim light within 60 feet as bright light.</p>",
            ),
            Element(
                id="ID_RT_ABILITY_INCREASE",
                name="Ability Score Increase",
                type="Racial Trait",
                source="PHB",
                description_html="<p>Your Dexterity score increases by 2.</p>",
            ),
            Element(
                id="ID_RT_SPEED",
                name="Speed",
                type="Racial Trait",
                source="PHB",
                description_html="<p>Your base walking speed is 30 feet.</p>",
            ),
            Element(
                id="ID_RT_AGE",
                name="Age",
                type="Racial Trait",
                source="PHB",
                description_html="<p>Elves reach maturity around age 100.</p>",
            ),
            Element(
                id="ID_RT_LANGUAGES",
                name="Languages",
                type="Racial Trait",
                source="PHB",
                description_html="<p>You can speak Common and Elvish.</p>",
            ),
            Element(
                id="ID_CLASS_FTR",
                name="Fighter",
                type="Class",
                source="PHB",
                setters={"hd": "d10"},
                grant_rules=[
                    GrantRule(type="Class Feature", id="ID_CF_SECOND_WIND"),
                    GrantRule(type="Class Feature", id="ID_CF_ASI"),
                    GrantRule(type="Class Feature", id="ID_CF_MARTIAL_ARCHETYPE"),
                ],
            ),
            Element(
                id="ID_CF_SECOND_WIND",
                name="Second Wind",
                type="Class Feature",
                source="PHB",
                sheet_action="Bonus Action",
                sheet_usage="1/Short Rest",
                sheet_description="<p>Regain 1d10 + Fighter level HP.</p>",
            ),
            Element(
                id="ID_CF_ASI",
                name="Ability Score Improvement",
                type="Class Feature",
                source="PHB",
                description_html="<p>Increase one ability score by 2 or two by 1.</p>",
            ),
            Element(
                id="ID_CF_MARTIAL_ARCHETYPE",
                name="Martial Archetype",
                type="Class Feature",
                source="PHB",
                description_html="<p>Choose an archetype at 3rd level.</p>",
            ),
            Element(
                id="ID_BG_ACOLYTE",
                name="Acolyte",
                type="Background",
                source="PHB",
                grant_rules=[
                    GrantRule(type="Background Feature", id="ID_BGF_SHELTER"),
                    GrantRule(type="Background Feature", id="ID_BGF_BONUS_PROF"),
                ],
            ),
            Element(
                id="ID_BGF_SHELTER",
                name="Shelter of the Faithful",
                type="Background Feature",
                source="PHB",
                description_html="<p>Receive free healing at temples of your faith.</p>",
            ),
            Element(
                id="ID_BGF_BONUS_PROF",
                name="Bonus Proficiency",
                type="Background Feature",
                source="PHB",
                description_html="<p>You gain proficiency with Insight and Religion.</p>",
            ),
            Element(
                id="ID_FEAT_ALERT",
                name="Alert",
                type="Feat",
                source="PHB",
                description_html="<p>You gain a +5 bonus to initiative and cannot be surprised.</p>",
            ),
            Element(
                id="ID_RT_BONUS_ASI",
                name="Bonus Ability Improvement",
                type="Racial Trait",
                source="Custom",
                description_html="<p>Increase one score by 1.</p>",
            ),
            Element(
                id="ID_RT_ORIGIN_FEAT_PLACEHOLDER",
                name="Origin Feat",
                type="Racial Trait",
                source="Custom",
                description_html="<p>Choose an Origin Feat.</p>",
            ),
            Element(id="ID_ALIGN_NG", name="Neutral Good", type="Alignment", source="PHB"),
        ],
    )
    return repo


class V040UiReworkAndIssuesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _make_window(self, repo: ContentRepository, tmp: str) -> MainWindow:
        p = Path(tmp)
        return MainWindow(
            repo,
            p,
            custom_dir=p / "custom",
            templates_dir=p / "tpl",
            config=AppConfig(characters_dir=str(p / "chars")),
            config_path=p / "cfg.json",
            auto_sync=False,
        )

    def test_01_issue_12_app_icon_and_windows_taskbar_helper(self) -> None:
        assets_dir = Path(__file__).resolve().parent.parent / "aurora_borealis" / "assets"
        icon = build_app_icon(assets_dir)
        self.assertFalse(icon.isNull())
        widths = {s.width() for s in icon.availableSizes()}
        self.assertTrue({16, 32, 48, 256}.issubset(widths))
        # On Linux this is a safe no-op; missing/zero hwnd also returns (0, 0)
        self.assertEqual(apply_windows_taskbar_icon(0, assets_dir / "aurora-borealis.ico"), (0, 0))

    def test_02_issue_11_pdf_clutter_filtering(self) -> None:
        repo = _build_repo()
        eng = RulesEngine(repo)

        # Verify classifier directly
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_ABILITY_INCREASE")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_CF_ASI")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_BONUS_ASI")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_SPEED")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_AGE")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_LANGUAGES")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_BGF_BONUS_PROF")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_CF_MARTIAL_ARCHETYPE")))
        self.assertTrue(is_pdf_clutter_feature(repo.get("ID_RT_ORIGIN_FEAT_PLACEHOLDER")))
        self.assertTrue(
            is_pdf_clutter_feature(
                Element(id="ID_AURORA_ASI_PLUS2_STRENGTH", name="Strength +2", type="Ability Score Improvement")
            )
        )

        # Real gameplay features and chosen Feats are kept
        self.assertFalse(is_pdf_clutter_feature(repo.get("ID_RT_DARKVISION")))
        self.assertFalse(is_pdf_clutter_feature(repo.get("ID_CF_SECOND_WIND")))
        self.assertFalse(is_pdf_clutter_feature(repo.get("ID_BGF_SHELTER")))
        self.assertFalse(is_pdf_clutter_feature(repo.get("ID_FEAT_ALERT")))

        state = CharacterState(
            name="Lyra",
            ruleset="5e",
            race_id="ID_RACE_ELF",
            classes=[ClassLevel("ID_CLASS_FTR", 4)],
            background_id="ID_BG_ACOLYTE",
            alignment_id="ID_ALIGN_NG",
            level_up_feats={"4": "ID_FEAT_ALERT"},
        )
        state.sync_from_classes()
        comp = eng.evaluate(state)
        comp.granted_elements.extend(
            [
                repo.get("ID_FEAT_ALERT"),
                repo.get("ID_RT_BONUS_ASI"),
                repo.get("ID_RT_ORIGIN_FEAT_PLACEHOLDER"),
            ]
        )

        vals, _ = _build_5e_field_map(state, comp, repo)
        combined = vals.get("Features and Traits", "") + "\n" + vals.get("Feat+Traits", "")
        self.assertIn("Second Wind", combined)
        self.assertIn("Darkvision", combined)
        self.assertIn("Shelter of the Faithful", combined)
        self.assertIn("Alert", combined)
        for clutter in (
            "Ability Score Increase",
            "Ability Score Improvement",
            "Bonus Ability Improvement",
            "Bonus Proficiency",
            "Martial Archetype",
            "Origin Feat",
            "Languages",
        ):
            self.assertNotIn(clutter, combined)

        html_out = build_sheet_html(state, comp, repo)
        self.assertIn("Second Wind", html_out)
        self.assertIn("Alert", html_out)
        self.assertNotIn("Ability Score Improvement", html_out)
        self.assertNotIn("Bonus Ability Improvement", html_out)

        with tempfile.TemporaryDirectory() as tmp:
            p55e = Path(tmp) / "lyra_55e.pdf"
            state.ruleset = "5.5e"
            state.background_asi = {"dexterity": 2, "wisdom": 1}
            comp55 = eng.evaluate(state)
            export_character_pdf(state, comp55, repo, p55e)
            self.assertTrue(p55e.is_file())
            probe = subprocess.run(
                ["qpdf", "--json", "--json-key=pages", str(p55e)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(len(json.loads(probe.stdout).get("pages", [])), 2)

    def test_03_hub_tabs_visibility_and_navigation(self) -> None:
        repo = _build_repo()
        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)
            win.show()
            self.app.processEvents()

            # Hub bar visible on Library, Content, Homebrew, Settings
            self.assertIs(win.screen_stack.currentWidget(), win.select_view)
            self.assertTrue(win.hub_tab_bar.isVisible())
            self.assertTrue(bool(win.btn_hub_library.property("active")))

            win.btn_hub_content.click()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.github_view)
            self.assertTrue(win.hub_tab_bar.isVisible())
            self.assertTrue(bool(win.btn_hub_content.property("active")))

            win.btn_hub_homebrew.click()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.homebrew_view)
            self.assertTrue(win.hub_tab_bar.isVisible())
            self.assertTrue(bool(win.btn_hub_homebrew.property("active")))

            win.btn_hub_settings.click()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.settings_view)
            self.assertTrue(win.hub_tab_bar.isVisible())
            self.assertTrue(bool(win.btn_hub_settings.property("active")))

            # Hidden in Character Editor and Companion View
            win.new_character()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.builder_view)
            self.assertFalse(win.hub_tab_bar.isVisible())

            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.new_companion()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.companion_view)
            self.assertFalse(win.hub_tab_bar.isVisible())

            win.show_character_select()
            self.app.processEvents()
            self.assertIs(win.screen_stack.currentWidget(), win.select_view)
            self.assertTrue(win.hub_tab_bar.isVisible())
            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()

    def test_04_editing_topbar_split_export_menu_and_no_per_tab_override_checks(self) -> None:
        repo = _build_repo()
        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)

            # Per-tab rule override checkboxes must all be gone
            for attr in (
                "chk_override_point_buy",
                "chk_override_asi_cap",
                "chk_override_animal_forms",
                "chk_override_companions",
                "chk_enforce_attunement",
                "chk_override_mastery",
                "chk_override_proficiencies",
                "chk_manual_spells",
            ):
                self.assertFalse(hasattr(win, attr), f"Unexpected per-tab override checkbox: {attr}")

            # Unified Save button (Issue #10)
            self.assertFalse(hasattr(win, "lbl_save_status"))
            self.assertEqual(win.btn_save.objectName(), "SaveStatusBtn")

            # Export PDF split button & Export Bundle inside arrow menu
            self.assertEqual(win.btn_export_pdf.text(), "Export PDF")
            export_actions = [a.text() for a in win.export_menu.actions() if not a.isSeparator()]
            self.assertIn("Export PDF", export_actions)
            self.assertIn("Export Bundle", export_actions)

            # ☰ editor menu holds Rule Overrides, Build Planner, Homebrew
            editor_actions = [a.text() for a in win.editor_menu.actions() if not a.isSeparator()]
            self.assertTrue(any("Rule Overrides" in t for t in editor_actions))
            self.assertTrue(any("Build Planner" in t for t in editor_actions))
            self.assertTrue(any("Homebrew" in t for t in editor_actions))

            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()

    def test_05_library_menu_plus_only_card_and_filters(self) -> None:
        repo = _build_repo()
        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)
            sv = win.select_view

            # Library ☰ dropdown menu actions (Import, Create Character, Create Companion)
            menu_texts = [a.text() for a in sv.library_menu.actions() if not a.isSeparator()]
            self.assertEqual(menu_texts, ["Create Character", "Create Companion", "Import", "Refresh"])

            # Populate summaries to test Ruleset, Class, and Sort filters
            p = Path(tmp) / "chars"
            p.mkdir(parents=True, exist_ok=True)
            sums = [
                CharacterSummary(
                    path=p / "a.dnd5e",
                    filename="a.dnd5e",
                    name="Aldric",
                    race="Human",
                    class_name="Fighter 5",
                    background="Soldier",
                    level=5,
                    favorite=False,
                    modified_ts=100.0,
                    ruleset="5e",
                ),
                CharacterSummary(
                    path=p / "b.dnd55e",
                    filename="b.dnd55e",
                    name="Lyra",
                    race="Elf",
                    class_name="Wizard 3",
                    background="Sage",
                    level=3,
                    favorite=True,
                    modified_ts=300.0,
                    ruleset="5.5e",
                ),
                CharacterSummary(
                    path=p / "c.dndcomp",
                    filename="c.dndcomp",
                    name="Fang",
                    race="Beast",
                    class_name="Wolf",
                    background="",
                    level=2,
                    favorite=False,
                    modified_ts=200.0,
                    ruleset="Companion",
                    entry_kind="companion",
                ),
            ]
            sv.set_characters(sums)
            self.app.processEvents()
            # 3 cards + 1 "+" card = 4
            self.assertEqual(len(sv._cards), 4)

            # Plus-only new character card has no text and a non-null icon
            plus_cards = [w for w in sv._cards if w.objectName() == "NewCharDashedCard"]
            self.assertEqual(len(plus_cards), 1)
            self.assertEqual(plus_cards[0].text(), "")
            self.assertFalse(plus_cards[0].icon().isNull())

            # Filter by ruleset 5.5e
            idx_55e = sv.cmb_filter_ruleset.findData("5.5e")
            sv.cmb_filter_ruleset.setCurrentIndex(idx_55e)
            self.app.processEvents()
            self.assertEqual(len(sv._cards), 2)  # Lyra + '+' card
            self.assertFalse(sv.btn_reset_filters.isHidden())

            # Reset and filter by Class = Fighter
            sv.btn_reset_filters.click()
            self.app.processEvents()
            self.assertEqual(len(sv._cards), 4)
            idx_ftr = sv.cmb_filter_class.findData("fighter")
            self.assertGreaterEqual(idx_ftr, 0)
            sv.cmb_filter_class.setCurrentIndex(idx_ftr)
            self.app.processEvents()
            self.assertEqual(len(sv._cards), 2)  # Aldric + '+' card

            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()

    def test_06_create_character_dialog_minimal_slider_and_clickable_portrait(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "hero.png"
            img = QImage(96, 96, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.darkGreen)
            img.save(str(img_path))

            dlg = NewCharacterDialog()
            # Zero extra portrait buttons (only Create / Cancel in QDialogButtonBox)
            btn_texts = [b.text() for b in dlg.findChildren(QPushButton)]
            self.assertNotIn("Choose Portrait", btn_texts)
            self.assertNotIn("Clear", btn_texts)
            self.assertEqual(dlg.lbl_preview.text(), "No Image")

            # Slider switches cleanly between 5e and 5.5e
            self.assertEqual(dlg.selected_ruleset(), "5e")
            dlg.sld_ruleset.setValue(1)
            self.assertEqual(dlg.selected_ruleset(), "5.5e")
            dlg.set_ruleset("5e")
            self.assertEqual(dlg.selected_ruleset(), "5e")

            # Clicking portrait box loads image and clears "No Image" label
            with mock.patch(
                "aurora_borealis.ui.dialogs.QFileDialog.getOpenFileName",
                return_value=(str(img_path), "Images"),
            ):
                dlg._pick_portrait()
            self.assertTrue(bool(dlg.portrait_base64))
            self.assertEqual(dlg.lbl_preview.text(), "")
            self.assertFalse(dlg.lbl_preview.pixmap().isNull())
            dlg.close()

    def test_07_settings_default_rule_overrides_and_content_homebrew_tabs(self) -> None:
        repo = _build_repo()
        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)
            # Toggle default override in Settings -> persists to config and seeds new characters
            win.settings_view._override_checks["override_point_buy"].setChecked(True)
            win.settings_view._override_checks["allow_extra_spells"].setChecked(True)
            self.app.processEvents()
            self.assertTrue(win.config.default_rule_overrides.get("override_point_buy"))

            reloaded_cfg = load_config(win.config_path)
            self.assertTrue(reloaded_cfg.default_rule_overrides.get("override_point_buy"))
            self.assertTrue(reloaded_cfg.default_rule_overrides.get("allow_extra_spells"))

            win.new_character()
            self.assertTrue(win.state.has_override("override_point_buy"))
            self.assertTrue(win.state.has_override("allow_extra_spells"))

            # Content tab filter
            win.github_view.set_installed_indexes(
                [
                    {"slug": "core", "name": "Core Rules", "url": "https://example.com/core.index", "version": "1.0", "file_count": 10},
                    {"slug": "5etools", "name": "5e.tools", "url": "https://example.com/5et", "version": "1.0", "file_count": 20},
                ]
            )
            self.assertEqual(win.github_view.tbl_indexes.rowCount(), 2)
            win.github_view.txt_source_search.setText("Core")
            self.assertEqual(win.github_view.tbl_indexes.rowCount(), 1)

            # Homebrew tab saves pack and reloads repository
            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.show_homebrew_tab()
            win.homebrew_view.txt_filename.setText("test_tab_pack")
            win.homebrew_view.txt_name.setText("Aurora Tab Feat")
            self.assertTrue(win.homebrew_view.save_pack())
            self.assertTrue((Path(tmp) / "custom" / "homebrew" / "test_tab_pack.xml").is_file())
            self.assertIsNotNone(win.repo.get(win.homebrew_view.txt_id.text() or win.homebrew_view._specs[0]["id"]))

            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()


if __name__ == "__main__":
    unittest.main()
