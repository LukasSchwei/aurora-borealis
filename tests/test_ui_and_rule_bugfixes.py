"""Automated tests for all 12 reported Windows/Linux UI, scroll, Point Buy, cap, override & wizard bug fixes."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, Element, GrantRule, SelectRule, SpellcastingInfo
from aurora_borealis.persistence import load_dnd5e, save_dnd5e
from aurora_borealis.ui.styles import DARK_STYLESHEET, LIGHT_STYLESHEET


def _populate_repo(repo: ContentRepository, elements: list[Element]) -> None:
    for el in elements:
        repo.by_id[el.id] = el
        repo.by_type[el.type].append(el)
        repo._type_by_id[el.type][el.id] = el
        repo._by_type_name[(el.type, el.name.lower())] = el
        repo._index_element_metadata(el)
    repo._sync_type_lists_and_caches()


class UiAndRuleBugfixTests(unittest.TestCase):
    def _make_repo(self) -> ContentRepository:
        repo = ContentRepository()
        langs = [Element(id=f"ID_LANG_{i}", name=f"Language {i:02d}", type="Language") for i in range(30)]
        skills = [Element(id=f"ID_SKILL_{i}", name=f"Skill ({i:02d})", type="Proficiency", supports=["Skill"]) for i in range(12)]
        spells = [
            Element(id=f"ID_SP_C_{i}", name=f"Cantrip {i}", type="Spell", supports=["Wizard", "Sorcerer", "Bard"], setters={"level": "0", "school": "Evocation"})
            for i in range(6)
        ] + [
            Element(id=f"ID_SP_L1_{i}", name=f"Spell Lv1 {i}", type="Spell", supports=["Wizard", "Sorcerer", "Bard"], setters={"level": "1", "school": "Evocation"})
            for i in range(10)
        ]
        _populate_repo(
            repo,
            [
                *langs,
                *skills,
                *spells,
                Element(
                    id="ID_CLS_WIZ",
                    name="Wizard",
                    type="Class",
                    setters={"hd": "d6"},
                    spellcasting=SpellcastingInfo(name="Wizard", ability="Intelligence", spell_list="Wizard", prepare=True),
                    select_rules=[
                        SelectRule(type="Language", name="Wizard Languages", number=6, level=1, supports=""),
                        SelectRule(type="Proficiency", name="Wizard Extra Skill", number=4, level=1, supports="Skill"),
                    ],
                ),
                Element(
                    id="ID_CLS_SORC",
                    name="Sorcerer",
                    type="Class",
                    setters={"hd": "d6"},
                    spellcasting=SpellcastingInfo(name="Sorcerer", ability="Charisma", spell_list="Sorcerer", prepare=False),
                ),
                Element(
                    id="ID_BG_SAGE",
                    name="Sage",
                    type="Background",
                    setters={"ability_scores": "Constitution, Intelligence, Wisdom"},
                ),
            ],
        )
        return repo

    def test_01_styles_radiobutton_spinbox_stacked_arrows_and_wheel_scroll(self) -> None:
        from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication, QComboBox, QScrollArea, QVBoxLayout, QWidget

        from aurora_borealis.ui.ui_helpers import configure_dropdown_combo, install_global_wheel_filter

        app = QApplication.instance() or QApplication([])
        install_global_wheel_filter(app)

        assets = Path(__file__).resolve().parent.parent / "aurora_borealis" / "assets"
        for svg in ("chevron-up-light.svg", "chevron-down-light.svg", "chevron-up-dark.svg", "chevron-down-dark.svg"):
            self.assertTrue((assets / svg).is_file(), f"Missing chevron icon {svg}")

        for css in (DARK_STYLESHEET, LIGHT_STYLESHEET):
            self.assertIn("QRadioButton::indicator:checked", css)
            self.assertIn("qradialgradient", css)
            self.assertIn('QSpinBox[buttonSymbols="0"]::up-button', css)
            self.assertIn("subcontrol-position: top right;", css)
            self.assertIn('QSpinBox[buttonSymbols="0"]::down-button', css)
            self.assertIn("subcontrol-position: bottom right;", css)
            self.assertIn("combobox-popup: 0;", css)

        # Hovering QComboBox inside a QScrollArea forwards wheel events to QScrollArea
        scroll = QScrollArea()
        scroll.resize(300, 160)
        host = QWidget()
        vl = QVBoxLayout(host)
        cmb = QComboBox()
        configure_dropdown_combo(cmb, max_visible=14)
        self.assertLessEqual(cmb.maxVisibleItems(), 14)
        for i in range(25):
            cmb.addItem(f"Option {i}", i)
        cmb.setCurrentIndex(0)
        vl.addWidget(cmb)
        spacer = QWidget()
        spacer.setFixedHeight(800)
        vl.addWidget(spacer)
        scroll.setWidget(host)
        scroll.show()
        app.processEvents()

        self.assertEqual(scroll.verticalScrollBar().value(), 0)
        ev = QWheelEvent(
            QPointF(10, 10),
            QPointF(cmb.mapToGlobal(QPoint(10, 10))),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(cmb, ev)
        app.processEvents()
        self.assertEqual(cmb.currentIndex(), 0)
        self.assertGreater(scroll.verticalScrollBar().value(), 0)
        scroll.close()

    def test_02_point_buy_enforced_asi_cap_above_20_and_proficiency_overrides(self) -> None:
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        repo = self._make_repo()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )

            # Default character starts with 27/27 Point Buy enforced
            self.assertTrue(win._is_point_buy_enforced())
            self.assertIn("27 / 27", win.lbl_point_buy.text())
            self.assertFalse(win.ab_plus_btns["strength"].isEnabled())
            win._step_ability("strength", 1)
            self.assertEqual(win.state.abilities["strength"], 15)

            # Lowering STR frees points, allowing DEX to increase
            win._step_ability("strength", -1)
            self.assertEqual(win.state.abilities["strength"], 14)
            self.assertTrue(win.ab_plus_btns["dexterity"].isEnabled())

            # Override Point Buy unlocks up to 20; Override ASI Cap unlocks up to 30
            win.state.set_override("override_point_buy", True)
            win._recalculate_and_refresh()
            self.assertFalse(win._is_point_buy_enforced())
            win.ab_spinboxes["strength"].setValue(20)
            self.assertEqual(win.state.abilities["strength"], 20)

            win.state.abilities["strength"] = 24
            win._recalculate_and_refresh()
            # Without override_asi_cap, total is capped at 20
            self.assertEqual(win.computed.ability_totals["strength"], 20)

            win.state.set_override("override_asi_cap", True)
            win._recalculate_and_refresh()
            app.processEvents()
            self.assertEqual(win.ab_spinboxes["strength"].maximum(), 30)
            self.assertEqual(win.computed.ability_totals["strength"], 24)

            # Manual Proficiency Override (Saves, Skills + Expertise, Extra Proficiencies + Persistence)
            self.assertFalse(win.computed.saving_throws["constitution"].proficient)
            win.state.set_override("override_proficiencies", True)
            win._recalculate_and_refresh()
            win._on_save_cell_clicked(2, 1)  # CON save
            self.assertTrue(win.computed.saving_throws["constitution"].proficient)

            win._on_skill_cell_clicked(0, 2)  # Acrobatics -> Proficient
            self.assertTrue(win.computed.skills["Acrobatics"].proficient)
            self.assertFalse(win.computed.skills["Acrobatics"].expertise)
            win._on_skill_cell_clicked(0, 2)  # Acrobatics -> Expertise
            self.assertTrue(win.computed.skills["Acrobatics"].expertise)

            win.cmb_manual_prof.setCurrentText("Heavy Armor")
            win._add_manual_proficiency()
            self.assertIn("Heavy Armor", win.computed.proficiencies)

            save_path = p / "overrides.dnd5e"
            save_dnd5e(win.state, repo, win.computed, save_path)
            loaded = load_dnd5e(save_path, repo)
            self.assertIn("constitution", loaded.manual_save_profs)
            self.assertIn("Acrobatics", loaded.manual_skill_expertise)
            self.assertIn("Heavy Armor", loaded.manual_proficiencies)

            win._dirty = False
            win.close()

    def test_03_overview_scroll_full_hp_table_bg_asi_and_choices_scroll_preserve(self) -> None:
        from PySide6.QtWidgets import QApplication, QScrollArea
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        repo = self._make_repo()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.resize(900, 620)
            win.show()

            # Overview tab is wrapped in a QScrollArea
            self.assertIsInstance(win.builder_tabs_stack.widget(0), QScrollArea)
            self.assertIs(win.overview_scroll, win.builder_tabs_stack.widget(0))

            # Full HP table without scrolling for Lv 12 rolled HP
            win.state.ruleset = "5.5e"
            win.state.classes = [ClassLevel("ID_CLS_WIZ", 12)]
            win.state.sync_from_classes()
            win.state.hp_mode = "rolled"
            win.state.background_id = "ID_BG_SAGE"
            win._recalculate_and_refresh()
            app.processEvents()

            self.assertEqual(win.tbl_hp_rolls.rowCount(), 12)
            self.assertEqual(win.tbl_hp_rolls.verticalScrollBar().maximum(), 0)
            self.assertGreaterEqual(win.tbl_hp_rolls.height(), 12 * 34)

            # Choices scroll preserved across choice combo selection
            win.builder_tabs_stack.setCurrentIndex(5)
            app.processEvents()
            sb = win.selections_scroll.verticalScrollBar()
            if sb.maximum() > 20:
                sb.setValue(sb.maximum() // 2)
                saved = sb.value()
                # Trigger a selection change
                combos = win.selections_container.findChildren(type(win.cmb_ruleset))
                self.assertTrue(len(combos) >= 1)
                combos[0].setCurrentIndex(1)
                app.processEvents()
                self.assertGreater(win.selections_scroll.verticalScrollBar().value(), 0)
                self.assertLessEqual(abs(win.selections_scroll.verticalScrollBar().value() - saved), 40)

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_04_level_up_wizard_choices_width_and_spell_limit_enforcement(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog

        app = QApplication.instance() or QApplication([])
        repo = self._make_repo()
        engine = RulesEngine(repo)

        # Level 1 -> Level 2 Sorcerer: Lv 2 Sorcerer knows max 4 cantrips & 3 leveled spells in 5e
        st = CharacterState(
            name="Lyra",
            ruleset="5e",
            classes=[ClassLevel("ID_CLS_SORC", 1)],
            known_spells=["ID_SP_C_0", "ID_SP_C_1", "ID_SP_C_2", "ID_SP_L1_0", "ID_SP_L1_1"],
            spell_sources={s: "ID_CLS_SORC" for s in ("ID_SP_C_0", "ID_SP_C_1", "ID_SP_C_2", "ID_SP_L1_0", "ID_SP_L1_1")},
        )
        st.sync_from_classes()
        dlg = LevelUpWizardDialog(st, repo, engine)
        self.assertEqual(dlg.choices_scroll.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.assertGreaterEqual(dlg.spn_hp_roll.width(), 84)

        dlg.go_to = None
        dlg._go_to_page(3)  # Spells page
        app.processEvents()

        # Select Cantrip 3 (4th cantrip - allowed because Sorcerer max_cantrips == 4)
        def select_spell_by_id(sid: str) -> None:
            for r in range(dlg.tbl_spell_catalog.rowCount()):
                if dlg.tbl_spell_catalog.item(r, 0).data(Qt.ItemDataRole.UserRole) == sid:
                    dlg.tbl_spell_catalog.selectRow(r)
                    return

        select_spell_by_id("ID_SP_C_3")
        dlg._add_wizard_spell()
        self.assertIn("ID_SP_C_3", dlg._wizard_added_spells)

        # Trying to add a 5th cantrip (ID_SP_C_4) is blocked with info popup
        select_spell_by_id("ID_SP_C_4")
        with mock.patch("aurora_borealis.ui.level_up_wizard.QMessageBox.information") as m_info:
            dlg._add_wizard_spell()
            self.assertTrue(m_info.called)
        self.assertNotIn("ID_SP_C_4", dlg._wizard_added_spells)

        # Add 3rd leveled spell (ID_SP_L1_2 -> allowed since Sorc Lv2 max_known == 3)
        select_spell_by_id("ID_SP_L1_2")
        dlg._add_wizard_spell()
        self.assertIn("ID_SP_L1_2", dlg._wizard_added_spells)

        # Trying to add a 4th leveled spell (ID_SP_L1_3) is blocked
        select_spell_by_id("ID_SP_L1_3")
        with mock.patch("aurora_borealis.ui.level_up_wizard.QMessageBox.information") as m_info:
            dlg._add_wizard_spell()
            self.assertTrue(m_info.called)
        self.assertNotIn("ID_SP_L1_3", dlg._wizard_added_spells)

        # Checking "Override spell limits" unlocks adding ID_SP_L1_3
        dlg.chk_override_spells.setChecked(True)
        select_spell_by_id("ID_SP_L1_3")
        dlg._add_wizard_spell()
        self.assertIn("ID_SP_L1_3", dlg._wizard_added_spells)
        dlg.close()

    def test_05_xp_level_bidirectional_sync_and_rescale_performance(self) -> None:
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.engine import level_for_xp, xp_for_level
        from aurora_borealis.level_up import apply_level_up_step
        from aurora_borealis.library import CharacterSummary
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        self.assertEqual(xp_for_level(1), 0)
        self.assertEqual(xp_for_level(2), 300)
        self.assertEqual(xp_for_level(5), 6500)
        self.assertEqual(xp_for_level(20), 355000)
        self.assertEqual(level_for_xp(0), 1)
        self.assertEqual(level_for_xp(299), 1)
        self.assertEqual(level_for_xp(300), 2)
        self.assertEqual(level_for_xp(6500), 5)
        self.assertEqual(level_for_xp(400000), 20)

        repo = self._make_repo()
        st = CharacterState(name="Xena", classes=[ClassLevel("ID_CLS_WIZ", 1)])
        st.sync_from_classes()
        step2 = apply_level_up_step(st, "ID_CLS_WIZ")
        self.assertEqual(step2.level, 2)
        self.assertEqual(step2.xp, 300)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.select_class_by_id("ID_CLS_WIZ")

            # Level -> XP
            win.spn_level.setValue(5)
            app.processEvents()
            self.assertEqual(win.state.xp, 6500)
            self.assertEqual(win.spn_xp.value(), 6500)

            win.spn_level.setValue(2)
            app.processEvents()
            self.assertEqual(win.state.xp, 300)

            # XP -> Level
            win.spn_xp.setValue(14000)
            app.processEvents()
            self.assertEqual(win.state.level, 6)
            self.assertEqual(win.state.classes[0].level, 6)

            win.spn_xp.setValue(900)
            app.processEvents()
            self.assertEqual(win.state.level, 3)

            # Rescale updates fixed widget sizes cleanly without scrollbars on Saves/Skills & snaps to 5 named stages
            win.apply_scale(1.2, persist=False)
            app.processEvents()
            self.assertEqual(win.sidebar_panel.minimumWidth(), round(265 * 1.2))
            self.assertEqual(win.tbl_saves.rowHeight(0), round(22 * 1.2))
            self.assertEqual(win.tbl_saves.verticalScrollBar().maximum(), 0)
            self.assertEqual(win.tbl_skills.verticalScrollBar().maximum(), 0)
            self.assertEqual(win.title_bar.cmb_scale_stage.currentText(), "Extra Large (120%)")

            win.apply_scale(1.5, persist=False)
            self.assertEqual(win.config.ui_scale, 1.2)
            self.assertEqual(win.title_bar.cmb_scale_stage.currentText(), "Extra Large (120%)")
            win.apply_scale(0.6, persist=False)
            self.assertEqual(win.config.ui_scale, 0.8)
            self.assertEqual(win.title_bar.cmb_scale_stage.currentText(), "Compact (80%)")

            # CharacterSelectView _relayout_cards reuses card instances without recreating widgets
            win.select_view.set_characters([
                CharacterSummary(
                    path=p / "chars" / f"c{i}.dnd5e",
                    filename=f"c{i}.dnd5e",
                    name=f"Char {i}",
                    level=i + 1,
                    race="Human",
                    class_name="Wizard",
                    background="Sage",
                    ruleset="5e",
                    modified_ts=0.0,
                    portrait_base64="",
                    portrait_path="",
                    favorite=False,
                )
                for i in range(6)
            ])
            cards_before = list(win.select_view._cards)
            win.select_view._last_cols = 1
            win.select_view._relayout_cards()
            cards_after = list(win.select_view._cards)
            self.assertEqual(cards_before, cards_after)
            for a, b in zip(cards_before, cards_after):
                self.assertIs(a, b)

            win._dirty = False
            win.close()

    def test_06_level_up_wizard_add_and_remove_known_and_new_spells(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.level_up import compute_character_diff, render_diff_html
        from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog

        app = QApplication.instance() or QApplication([])
        repo = self._make_repo()
        # Add a sorcerer-granted always-prepared spell to verify [Granted] cannot be removed
        _populate_repo(
            repo,
            [
                Element(
                    id="ID_SP_GRANTED",
                    name="Granted Surge",
                    type="Spell",
                    supports=["Sorcerer"],
                    setters={"level": "1", "school": "Evocation"},
                ),
                Element(
                    id="ID_FEAT_GRANT_SP",
                    name="Sorcerer Bloodline",
                    type="Archetype Feature",
                    grant_rules=[GrantRule(type="Spell", id="ID_SP_GRANTED", level=2)],
                ),
                Element(
                    id="ID_CLS_SORC_FULL",
                    name="Sorcerer",
                    type="Class",
                    setters={"hd": "d6"},
                    spellcasting=SpellcastingInfo(name="Sorcerer", ability="Charisma", spell_list="Sorcerer", prepare=False),
                    grant_rules=[GrantRule(type="Archetype Feature", id="ID_FEAT_GRANT_SP", level=2)],
                ),
            ],
        )
        engine = RulesEngine(repo)

        # Level 1 -> Level 2 Sorcerer: starts with 3 leveled spells (already at Lv 2 Sorcerer cap of 3!)
        st = CharacterState(
            name="Kaelen",
            ruleset="5e",
            classes=[ClassLevel("ID_CLS_SORC_FULL", 1)],
            known_spells=["ID_SP_C_0", "ID_SP_L1_0", "ID_SP_L1_1", "ID_SP_L1_2"],
            spell_sources={s: "ID_CLS_SORC_FULL" for s in ("ID_SP_C_0", "ID_SP_L1_0", "ID_SP_L1_1", "ID_SP_L1_2")},
        )
        st.sync_from_classes()
        dlg = LevelUpWizardDialog(st, repo, engine)
        dlg._go_to_page(3)
        app.processEvents()

        # Verify current known spells + granted spell are shown in lst_added_spells
        listed_ids = {
            dlg.lst_added_spells.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(dlg.lst_added_spells.count())
        }
        self.assertTrue({"ID_SP_C_0", "ID_SP_L1_0", "ID_SP_L1_1", "ID_SP_L1_2", "ID_SP_GRANTED"}.issubset(listed_ids))

        def select_catalog_spell(sid: str) -> bool:
            for r in range(dlg.tbl_spell_catalog.rowCount()):
                if dlg.tbl_spell_catalog.item(r, 0).data(Qt.ItemDataRole.UserRole) == sid:
                    dlg.tbl_spell_catalog.selectRow(r)
                    return True
            return False

        def select_owned_spell(sid: str) -> bool:
            for i in range(dlg.lst_added_spells.count()):
                it = dlg.lst_added_spells.item(i)
                if it.data(Qt.ItemDataRole.UserRole) == sid:
                    dlg.lst_added_spells.setCurrentItem(it)
                    return True
            return False

        # Initially at known leveled spell cap (3/3): adding ID_SP_L1_3 is blocked
        self.assertTrue(select_catalog_spell("ID_SP_L1_3"))
        with mock.patch("aurora_borealis.ui.level_up_wizard.QMessageBox.information") as m_info:
            dlg._add_wizard_spell()
            self.assertTrue(m_info.called)
        self.assertNotIn("ID_SP_L1_3", dlg._draft_state.known_spells)

        # Attempting to remove feature-granted spell shows info and keeps it
        self.assertTrue(select_owned_spell("ID_SP_GRANTED"))
        with mock.patch("aurora_borealis.ui.level_up_wizard.QMessageBox.information") as m_info:
            dlg._remove_wizard_spell()
            self.assertTrue(m_info.called)

        # Remove an already-known spell (ID_SP_L1_0) -> frees a slot & reappears in catalog
        self.assertTrue(select_owned_spell("ID_SP_L1_0"))
        dlg._remove_wizard_spell()
        app.processEvents()
        self.assertIn("ID_SP_L1_0", dlg._wizard_removed_spells)
        self.assertNotIn("ID_SP_L1_0", dlg._draft_state.known_spells)
        self.assertTrue(select_catalog_spell("ID_SP_L1_0"))

        # Now add replacement spell ID_SP_L1_3 without override -> succeeds!
        self.assertTrue(select_catalog_spell("ID_SP_L1_3"))
        dlg._add_wizard_spell()
        app.processEvents()
        self.assertIn("ID_SP_L1_3", dlg._wizard_added_spells)
        self.assertIn("ID_SP_L1_3", dlg._draft_state.known_spells)

        # Also add and then remove a newly added cantrip (ID_SP_C_1) in the same wizard session
        self.assertTrue(select_catalog_spell("ID_SP_C_1"))
        dlg._add_wizard_spell()
        self.assertIn("ID_SP_C_1", dlg._wizard_added_spells)
        self.assertTrue(select_owned_spell("ID_SP_C_1"))
        dlg._remove_wizard_spell()
        self.assertNotIn("ID_SP_C_1", dlg._wizard_added_spells)
        self.assertNotIn("ID_SP_C_1", dlg._draft_state.known_spells)

        final_st = dlg.result_state()
        self.assertNotIn("ID_SP_L1_0", final_st.known_spells)
        self.assertIn("ID_SP_L1_3", final_st.known_spells)

        diff = compute_character_diff(st, engine.evaluate(st), final_st, engine.evaluate(final_st), repo, "ID_CLS_SORC_FULL")
        self.assertIn("Spell Lv1 3", [s for s, _ in diff.new_spells])
        self.assertIn("Spell Lv1 0", [s for s, _ in diff.removed_spells])
        diff_html = render_diff_html(diff)
        self.assertIn("Removed Spells", diff_html)
        self.assertIn("Spell Lv1 0", diff_html)
        dlg.close()

    def test_07_level4_asi_options_populated_and_applied(self) -> None:
        from PySide6.QtWidgets import QApplication, QComboBox
        from aurora_borealis.engine import (
            ASI_MODE_FEAT_ID,
            ASI_MODE_PLUS1_PLUS1_ID,
            ASI_MODE_PLUS2_ID,
            is_synthetic_asi_id,
        )
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        repo = ContentRepository()
        _populate_repo(
            repo,
            [
                Element(
                    id="ID_FEAT_ALERT",
                    name="Alert",
                    type="Feat",
                    description_html="<p>+5 bonus to initiative.</p>",
                ),
                # (a) Aurora-style Fighter class with ASI <select> & empty repo "Ability Score Improvement"
                Element(
                    id="ID_CLS_FIGHTER_AURORA",
                    name="Fighter",
                    type="Class",
                    setters={"hd": "d10"},
                    select_rules=[
                        SelectRule(
                            type="Class Feature",
                            name="Ability Score Improvement (Level 4)",
                            number=1,
                            level=4,
                            supports="Improvement Option,Fighter,4",
                        ),
                        SelectRule(
                            type="Class Feature",
                            name="Ability Score Improvement (Level 6)",
                            number=1,
                            level=6,
                            supports="Improvement Option,Fighter,6",
                        ),
                    ],
                ),
                # (b) 2-slot <select type="Ability Score Improvement" number="2">
                Element(
                    id="ID_CLS_CLERIC_2SLOT",
                    name="Cleric",
                    type="Class",
                    setters={"hd": "d8"},
                    select_rules=[
                        SelectRule(
                            type="Ability Score Improvement",
                            name="Ability Score Improvement",
                            number=2,
                            level=4,
                            supports="",
                        ),
                    ],
                ),
                # (c) 5e.tools-style class with NO ASI <select> rule
                Element(
                    id="ID_CLS_BARB_5T",
                    name="Barbarian",
                    type="Class",
                    setters={"hd": "d12"},
                ),
            ],
        )
        engine = RulesEngine(repo)

        # (a) Level 6 Fighter gets Lv4 + Lv6 ASI mode options (+2, +1/+1, Feat)
        st_f = CharacterState(
            name="Bram",
            ruleset="5e",
            classes=[ClassLevel("ID_CLS_FIGHTER_AURORA", 6)],
            abilities={"strength": 15, "dexterity": 12, "constitution": 14, "intelligence": 8, "wisdom": 10, "charisma": 10},
        )
        st_f.sync_from_classes()
        comp_f0 = engine.evaluate(st_f)
        asi_sels = [s for s in comp_f0.active_selections if "Ability Score Improvement" in s.rule.name]
        self.assertEqual(len(asi_sels), 2)
        for s in asi_sels:
            opt_ids = [oid for oid, _ in s.options]
            self.assertEqual(opt_ids, [ASI_MODE_PLUS2_ID, ASI_MODE_PLUS1_PLUS1_ID, ASI_MODE_FEAT_ID])
            self.assertTrue(all(is_synthetic_asi_id(oid) for oid in opt_ids))

        # Selecting legacy direct +2 STR at Lv4 AND +1 STR / +1 DEX at Lv6 still works for backwards compatibility
        st_f.selections[asi_sels[0].key] = ["ID_AURORA_ASI_PLUS2_STRENGTH"]
        st_f.selections[asi_sels[1].key] = ["ID_AURORA_ASI_PLUS1_STRENGTH_DEXTERITY"]
        comp_f1 = engine.evaluate(st_f)
        self.assertEqual(comp_f1.ability_totals["strength"], 18)
        self.assertEqual(comp_f1.ability_totals["dexterity"], 13)

        # Selecting same +2 STR twice respects 20 cap unless override_asi_cap is enabled
        st_f.abilities["strength"] = 18
        st_f.selections[asi_sels[1].key] = ["ID_AURORA_ASI_PLUS2_STRENGTH"]
        comp_f_cap = engine.evaluate(st_f)
        self.assertEqual(comp_f_cap.ability_totals["strength"], 20)
        st_f.set_override("override_asi_cap", True)
        comp_f_uncap = engine.evaluate(st_f)
        self.assertEqual(comp_f_uncap.ability_totals["strength"], 22)

        # (b) 2-slot ASI yields 6 +1 options and stacking same +1 twice yields +2
        st_c = CharacterState(
            name="Mira",
            classes=[ClassLevel("ID_CLS_CLERIC_2SLOT", 4)],
            abilities={"strength": 10, "dexterity": 10, "constitution": 12, "intelligence": 10, "wisdom": 15, "charisma": 10},
        )
        st_c.sync_from_classes()
        comp_c0 = engine.evaluate(st_c)
        c_asi = next(s for s in comp_c0.active_selections if s.rule.type == "Ability Score Improvement")
        self.assertEqual(len(c_asi.options), 6)
        st_c.selections[c_asi.key] = ["ID_AURORA_ASI_PLUS1_WISDOM", "ID_AURORA_ASI_PLUS1_WISDOM"]
        comp_c1 = engine.evaluate(st_c)
        self.assertEqual(comp_c1.ability_totals["wisdom"], 17)

        # (c) 5e.tools-style Barbarian with NO XML ASI select still emits Lv4 ASI (mode picker) and skips it if level_up_asi is set
        st_b = CharacterState(
            name="Grog",
            classes=[ClassLevel("ID_CLS_BARB_5T", 4)],
            abilities={"strength": 15, "dexterity": 14, "constitution": 14, "intelligence": 8, "wisdom": 10, "charisma": 8},
        )
        st_b.sync_from_classes()
        comp_b0 = engine.evaluate(st_b)
        b_asi = [s for s in comp_b0.active_selections if "Ability Score Improvement" in s.rule.name]
        self.assertEqual(len(b_asi), 1)
        st_b.selections[b_asi[0].key] = [ASI_MODE_FEAT_ID]
        comp_b_feat_prompt = engine.evaluate(st_b)
        feat_child = next(s for s in comp_b_feat_prompt.active_selections if s.key.endswith("::asi_feat"))
        st_b.selections[feat_child.key] = ["ID_FEAT_ALERT"]
        comp_b1 = engine.evaluate(st_b)
        self.assertTrue(any(e.id == "ID_FEAT_ALERT" for e in comp_b1.granted_elements))

        st_b.level_up_asi["ID_CLS_BARB_5T::4"] = {"strength": 2}
        comp_b2 = engine.evaluate(st_b)
        self.assertEqual([s for s in comp_b2.active_selections if "Ability Score Improvement" in s.rule.name], [])

        # (d) MainWindow Choices tab shows 3 ASI mode choices (+2, +1/+1, Feat), spawns child dropdowns,
        # and allows picking duplicate +2 STR across levels!
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.state.classes = [ClassLevel("ID_CLS_FIGHTER_AURORA", 6)]
            win.state.sync_from_classes()
            win._recalculate_and_refresh()
            win.builder_tabs_stack.setCurrentIndex(5)
            app.processEvents()

            combos = win.selections_container.findChildren(QComboBox)
            self.assertEqual(len(combos), 2)
            self.assertEqual(combos[0].count(), 4)  # "-- Choose --" + (+2, +1/+1, Feat)
            self.assertEqual(combos[1].count(), 4)

            # Choose +2 mode at Lv4 -> spawns 1 ability (+2) combo
            combos[0].setCurrentIndex(combos[0].findData(ASI_MODE_PLUS2_ID))
            app.processEvents()
            combos_lv4 = win.selections_container.findChildren(QComboBox)
            self.assertEqual(len(combos_lv4), 3)
            idx_str2 = combos_lv4[1].findData("ID_AURORA_ASI_PLUS2_STRENGTH")
            self.assertGreater(idx_str2, 0)
            combos_lv4[1].setCurrentIndex(idx_str2)
            app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 17)

            # Choose +2 mode at Lv6 -> spawns second +2 combo that STILL offers Strength (+2)
            combos_lv4 = win.selections_container.findChildren(QComboBox)
            combos_lv4[2].setCurrentIndex(combos_lv4[2].findData(ASI_MODE_PLUS2_ID))
            app.processEvents()
            combos_after = win.selections_container.findChildren(QComboBox)
            self.assertEqual(len(combos_after), 4)
            idx_str2_lv6 = combos_after[3].findData("ID_AURORA_ASI_PLUS2_STRENGTH")
            self.assertGreater(idx_str2_lv6, 0)
            combos_after[3].setCurrentIndex(idx_str2_lv6)
            app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 19)

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_08_no_elision_and_full_sizing_on_buttons_combos_tabs_and_tables(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QSizePolicy
        from aurora_borealis.ui.companion_view import CompanionEditorView
        from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
        from aurora_borealis.ui.main_window import MainWindow
        from aurora_borealis.ui.ui_helpers import configure_dropdown_combo

        app = QApplication.instance() or QApplication([])
        repo = self._make_repo()

        cmb_standalone = QComboBox()
        cmb_standalone.addItem("A Very Long Ability Score Improvement Option Label (+1 Strength, +1 Dexterity)", "x")
        configure_dropdown_combo(cmb_standalone)
        self.assertEqual(cmb_standalone.sizeAdjustPolicy(), QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.assertEqual(cmb_standalone.view().textElideMode(), Qt.TextElideMode.ElideNone)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.show()
            app.processEvents()

            self.assertGreaterEqual(win.select_view._card_size(), 280)
            self.assertEqual(win.tab6_right_tabs.elideMode(), Qt.TextElideMode.ElideNone)
            self.assertEqual(win.tbl_spell_catalog.textElideMode(), Qt.TextElideMode.ElideNone)
            self.assertEqual(win.tbl_equip_catalog.textElideMode(), Qt.TextElideMode.ElideNone)
            self.assertGreaterEqual(win.tbl_equip_catalog.columnWidth(2), 90)
            self.assertGreaterEqual(win.tbl_spell_catalog.columnWidth(2), 130)

            for cmb in win.findChildren(QComboBox):
                self.assertEqual(cmb.sizeAdjustPolicy(), QComboBox.SizeAdjustPolicy.AdjustToContents)
                self.assertEqual(cmb.view().textElideMode(), Qt.TextElideMode.ElideNone)

            fixed_names = {
                "ThemeToggleBtn",
                "KdeWinBtn",
                "KdeCloseBtn",
                "StepperBtn",
                "TrashBtn",
                "FavBtn",
                "RailPortraitBtn",
                "CharPortraitBtn",
                "NewCharDashedCard",
                "OverviewCard",
                "IconMenuBtn",
                "SplitBtnArrow",
                "CreateCharPortraitBtn",
            }
            for btn in win.findChildren(QPushButton):
                if btn.objectName() in fixed_names or not btn.text().strip():
                    continue
                self.assertEqual(btn.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Minimum)
                self.assertGreaterEqual(btn.minimumWidth(), btn.sizeHint().width())

            # Scaling up widens buttons & columns so nothing truncates at 120% (Extra Large)
            win.apply_scale(1.2, persist=False)
            app.processEvents()
            self.assertGreaterEqual(win.btn_level_up.minimumWidth(), win.btn_level_up.sizeHint().width())
            self.assertGreaterEqual(win.btn_export_pdf.minimumWidth(), win.btn_export_pdf.sizeHint().width())

            win.current_file = p / "dummy.dnd5e"
            win._dirty = False
            win.close()

        # Wizard & CompanionEditorView also configure non-eliding combos/tabs
        st = CharacterState(name="Aria", classes=[ClassLevel("ID_CLS_WIZ", 1)])
        st.sync_from_classes()
        wiz = LevelUpWizardDialog(st, repo, RulesEngine(repo))
        for cmb in wiz.findChildren(QComboBox):
            self.assertEqual(cmb.view().textElideMode(), Qt.TextElideMode.ElideNone)
        wiz.close()

        comp_view = CompanionEditorView()
        self.assertEqual(comp_view.tabs.elideMode(), Qt.TextElideMode.ElideNone)
        for cmb in comp_view.findChildren(QComboBox):
            self.assertEqual(cmb.view().textElideMode(), Qt.TextElideMode.ElideNone)
        comp_view.close()

    def test_09_linux_and_windows_setup_wizards(self) -> None:
        import os
        import subprocess
        from PySide6.QtWidgets import QApplication
        from installer.linux_wizard import (
            build_install_command,
            build_uninstall_command,
            build_qt_wizard_dialog,
            detect_linux_installation,
        )

        root_dir = Path(__file__).resolve().parent.parent
        for rel in (
            "setup-wizard-linux.sh",
            "installer/__init__.py",
            "installer/linux_wizard.py",
            "installer/install-linux.sh",
            "installer/uninstall-linux.sh",
            "setup-wizard-windows.bat",
            "installer/windows_wizard.ps1",
            "installer/install-windows.ps1",
            "installer/uninstall-windows.ps1",
        ):
            self.assertTrue((root_dir / rel).is_file(), f"Missing {rel}")

        # Shell syntax validation on all Linux setup scripts
        for sh in ("setup-wizard-linux.sh", "installer/install-linux.sh", "installer/uninstall-linux.sh"):
            proc = subprocess.run(["bash", "-n", str(root_dir / sh)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        # Windows setup wizard & installer feature checks
        win_wiz_ps1 = (root_dir / "installer" / "windows_wizard.ps1").read_text(encoding="utf-8")
        self.assertIn("System.Windows.Forms", win_wiz_ps1)
        self.assertIn("install-windows.ps1", win_wiz_ps1)
        self.assertIn("uninstall-windows.ps1", win_wiz_ps1)
        self.assertIn("-PurgeConfig", win_wiz_ps1)
        self.assertIn("-InstallAuroraLegacy", win_wiz_ps1)
        self.assertIn("-InstallFiveTools", win_wiz_ps1)
        self.assertIn("Install / Repair Aurora Borealis", win_wiz_ps1)
        self.assertIn("Uninstall Aurora Borealis", win_wiz_ps1)

        win_inst_ps1 = (root_dir / "installer" / "install-windows.ps1").read_text(encoding="utf-8")
        self.assertIn("$InstallAuroraLegacy", win_inst_ps1)
        self.assertIn("$InstallFiveTools", win_inst_ps1)
        self.assertIn("--sync-official", win_inst_ps1)
        self.assertIn("--sync-5etools", win_inst_ps1)

        # Command builder & --help checks
        help_proc = subprocess.run(["bash", str(root_dir / "installer" / "install-linux.sh"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--install-aurora-legacy", help_proc.stdout)
        self.assertIn("--install-5etools", help_proc.stdout)
        self.assertIn("--desktop-only", help_proc.stdout)
        self.assertIn("--gui", help_proc.stdout)

        in_cmd = build_install_command(root_dir, "/tmp/ab", in_place=False, install_system_deps=False, install_desktop=True)
        self.assertEqual(in_cmd[:2], ["bash", str(root_dir / "installer" / "install-linux.sh")])
        self.assertIn("--prefix", in_cmd)
        self.assertIn("/tmp/ab", in_cmd)
        self.assertIn("--no-system-deps", in_cmd)
        self.assertNotIn("--install-aurora-legacy", in_cmd)
        self.assertNotIn("--install-5etools", in_cmd)

        in_cmd_packs = build_install_command(
            root_dir,
            "/tmp/ab",
            in_place=False,
            install_system_deps=False,
            install_desktop=True,
            install_aurora_legacy=True,
            install_5etools=True,
        )
        self.assertIn("--install-aurora-legacy", in_cmd_packs)
        self.assertIn("--install-5etools", in_cmd_packs)

        un_cmd = build_uninstall_command(root_dir, "/tmp/ab", purge_config=True)
        self.assertEqual(un_cmd[:2], ["bash", str(root_dir / "installer" / "uninstall-linux.sh")])
        self.assertIn("--purge-config", un_cmd)

        # Qt Wizard offscreen instantiation, content pack toggles & Install/Uninstall switching
        app = QApplication.instance() or QApplication([])
        dlg = build_qt_wizard_dialog(root_dir, initial_action="install", initial_prefix="/tmp/ab-test")
        self.assertFalse(dlg.is_uninstall_selected())
        self.assertTrue(dlg.chk_aurora_legacy.isChecked())
        self.assertTrue(dlg.chk_5etools.isChecked())
        self.assertIn("--install-aurora-legacy", dlg.planned_command())
        self.assertIn("--install-5etools", dlg.planned_command())
        dlg.chk_5etools.setChecked(False)
        self.assertIn("--install-aurora-legacy", dlg.planned_command())
        self.assertNotIn("--install-5etools", dlg.planned_command())
        dlg.rad_uninstall.setChecked(True)
        dlg._go_to_page(1)
        app.processEvents()
        self.assertTrue(dlg.is_uninstall_selected())
        self.assertEqual(dlg.opt_stack.currentIndex(), 1)
        self.assertIn("Uninstall", dlg.btn_next.text())
        dlg.close()

        # Isolated uninstall-linux.sh --prefix --purge-config preserves Documents characters
        with tempfile.TemporaryDirectory() as fake_home:
            fh = Path(fake_home)
            app_dir = fh / ".local" / "share" / "aurora-borealis" / "app"
            cfg_dir = fh / ".config" / "aurora-borealis"
            bin_dir = fh / ".local" / "bin"
            docs_dir = fh / "Documents" / "Aurora Borealis" / "Characters"
            for d in (app_dir / "aurora_borealis", cfg_dir, bin_dir, docs_dir):
                d.mkdir(parents=True, exist_ok=True)
            (bin_dir / "aurora-borealis").write_text("#!/bin/sh\n", encoding="utf-8")
            (cfg_dir / "config.json").write_text("{}", encoding="utf-8")
            char_file = docs_dir / "hero.dnd55e"
            char_file.write_text("{}", encoding="utf-8")

            det_before = detect_linux_installation(fh)
            self.assertTrue(det_before["installed"])

            env = dict(os.environ)
            env["HOME"] = str(fh)
            env["XDG_DATA_HOME"] = str(fh / ".local" / "share")
            env["XDG_CONFIG_HOME"] = str(fh / ".config")
            proc_un = subprocess.run(
                ["bash", str(root_dir / "installer" / "uninstall-linux.sh"), "--prefix", str(app_dir), "--purge-config"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_un.returncode, 0, proc_un.stderr)
            self.assertFalse(app_dir.exists())
            self.assertFalse((bin_dir / "aurora-borealis").exists())
            self.assertFalse(cfg_dir.exists())
            self.assertTrue(char_file.is_file(), "Saved characters in Documents must be preserved!")

    def test_10_bundled_icons_pdf_templates_55e_alignment_and_windows_wizard_safety(self) -> None:
        import json
        import struct
        import subprocess
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.main import ensure_bundled_templates
        from aurora_borealis.models import InventoryItem
        from aurora_borealis.pdf_export import (
            _get_pdf_page_size,
            _resolve_template_pdf,
            export_character_pdf,
        )

        app = QApplication.instance() or QApplication([])
        root_dir = Path(__file__).resolve().parent.parent
        assets_dir = root_dir / "aurora_borealis" / "assets"

        # 1. Valid multi-resolution .ico + 256x256 .png bundled
        ico_path = assets_dir / "aurora-borealis.ico"
        png_path = assets_dir / "aurora-borealis.png"
        self.assertTrue(ico_path.is_file())
        self.assertTrue(png_path.is_file())
        ico_bytes = ico_path.read_bytes()
        reserved, ico_type, count = struct.unpack("<HHH", ico_bytes[:6])
        self.assertEqual((reserved, ico_type), (0, 1))
        self.assertGreaterEqual(count, 5)
        self.assertFalse(QIcon(str(ico_path)).isNull())

        # 2. Official 5e & 5.5e PDF templates bundled & resolved even with an empty user templates_dir
        with tempfile.TemporaryDirectory() as empty_tpl:
            tpl_5e = _resolve_template_pdf("dnd5e_sheet.pdf", Path(empty_tpl))
            tpl_55e = _resolve_template_pdf("dnd55e_sheet.pdf", Path(empty_tpl))
            self.assertIsNotNone(tpl_5e)
            self.assertIsNotNone(tpl_55e)
            assert tpl_5e is not None and tpl_55e is not None
            self.assertTrue(tpl_5e.is_file())
            self.assertTrue(tpl_55e.is_file())

            repo = self._make_repo()
            _populate_repo(
                repo,
                [
                    Element(id="ID_RACE_ELF", name="High Elf", type="Race"),
                    Element(id="ID_ALIGN_NG", name="Neutral Good", type="Alignment"),
                    Element(id="ID_FEAT_ALERT", name="Alert", type="Feat"),
                    Element(
                        id="ID_WPN_STAFF",
                        name="Quarterstaff",
                        type="Weapon",
                        setters={"damage": "1d6", "damage_type": "bludgeoning"},
                    ),
                ],
            )
            engine = RulesEngine(repo)

            # 3. Export 5e & 5.5e using bundled templates (NOT 1-page HTML fallback!)
            st_5e = CharacterState(
                name="Aldric 5e",
                ruleset="5e",
                race_id="ID_RACE_ELF",
                class_id="ID_CLS_WIZ",
                background_id="ID_BG_SAGE",
                alignment_id="ID_ALIGN_NG",
                classes=[ClassLevel("ID_CLS_WIZ", 5)],
                level=5,
                known_spells=["ID_SP_C_0", "ID_SP_L1_0"],
                prepared_spells=["ID_SP_L1_0"],
            )
            st_5e.sync_from_classes()
            out_5e = Path(empty_tpl) / "aldric_5e.pdf"
            export_character_pdf(st_5e, engine.evaluate(st_5e), repo, out_5e, templates_dir=Path(empty_tpl))
            self.assertTrue(out_5e.is_file())
            p5e = subprocess.run(
                ["qpdf", "--json", "--json-key=pages", "--json-key=acroform", "--json-key=qpdf", str(out_5e)],
                capture_output=True, text=True, check=True,
            )
            d5e = json.loads(p5e.stdout)
            self.assertEqual(len(d5e.get("pages", [])), 3)
            objs5e = d5e["qpdf"][1]
            vals5e = {
                f.get("fullname", ""): objs5e.get("obj:" + f["object"], {}).get("value", {}).get("/V")
                for f in d5e.get("acroform", {}).get("fields", [])
            }
            self.assertEqual(vals5e.get("CharacterName"), "u:Aldric 5e")

            st_55e = CharacterState(
                name="Elara 55e",
                ruleset="5.5e",
                race_id="ID_RACE_ELF",
                class_id="ID_CLS_WIZ",
                background_id="ID_BG_SAGE",
                alignment_id="ID_ALIGN_NG",
                classes=[ClassLevel("ID_CLS_WIZ", 5)],
                level=5,
                xp=6500,
                background_asi={"intelligence": 2, "constitution": 1},
                inventory=[InventoryItem(element_id="ID_WPN_STAFF", name="Quarterstaff", category="Weapon")],
                known_spells=["ID_SP_C_0", "ID_SP_L1_0"],
                prepared_spells=["ID_SP_L1_0"],
            )
            st_55e.sync_from_classes()
            out_55e = Path(empty_tpl) / "elara_55e.pdf"
            export_character_pdf(st_55e, engine.evaluate(st_55e), repo, out_55e, templates_dir=Path(empty_tpl))
            self.assertTrue(out_55e.is_file())
            p55e = subprocess.run(
                ["qpdf", "--json", "--json-key=pages", str(out_55e)],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(len(json.loads(p55e.stdout).get("pages", [])), 2)
            exp_w, exp_h = _get_pdf_page_size(tpl_55e)
            w_55e, h_55e = _get_pdf_page_size(out_55e)
            self.assertAlmostEqual(w_55e, exp_w, delta=1.0)
            self.assertAlmostEqual(h_55e, exp_h, delta=1.0)

        # 3b. Fresh-install template seeding & .gitignore un-ignoring check
        with tempfile.TemporaryDirectory() as seed_dir:
            sd = Path(seed_dir)
            copied_count = ensure_bundled_templates(sd)
            self.assertGreaterEqual(copied_count, 2)
            self.assertTrue((sd / "dnd5e_sheet.pdf").is_file())
            self.assertTrue((sd / "dnd55e_sheet.pdf").is_file())
            # Existing custom template must not be overwritten
            (sd / "dnd5e_sheet.pdf").write_bytes(b"custom")
            ensure_bundled_templates(sd)
            self.assertEqual((sd / "dnd5e_sheet.pdf").read_bytes(), b"custom")

        for tpl_rel in (
            "aurora_borealis/assets/templates/dnd5e_sheet.pdf",
            "aurora_borealis/assets/templates/dnd55e_sheet.pdf",
            "aurora_borealis/assets/templates/companion_sheet.pdf",
        ):
            chk = subprocess.run(
                ["git", "-C", str(root_dir), "check-ignore", tpl_rel],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(chk.returncode, 0, f".gitignore must not ignore {tpl_rel}")

        # 4. Windows Setup Wizard & Installer PowerShell 5.1 safety & layout checks
        wiz_bytes = (root_dir / "installer" / "windows_wizard.ps1").read_bytes()
        wiz_body = wiz_bytes.removeprefix(b"\xef\xbb\xbf")
        self.assertTrue(all(b < 128 for b in wiz_body), "installer/windows_wizard.ps1 body must stay pure ASCII for PS 5.1")
        wiz_txt = wiz_body.decode("ascii")
        self.assertIn("System.Windows.Forms.Timer", wiz_txt)
        self.assertIn("Start-Process", wiz_txt)
        self.assertIn("TableLayoutPanel", wiz_txt)
        self.assertIn("$FooterLayout.Controls.Add($BtnNext", wiz_txt)
        self.assertNotIn('Anchor = "Top,Right"', wiz_txt)
        self.assertNotIn('Anchor = "Top,Bottom,Left,Right"', wiz_txt)
        self.assertNotIn("add_OutputDataReceived", wiz_txt)
        self.assertNotIn("BeginInvoke", wiz_txt)
        bat_txt = (root_dir / "setup-wizard-windows.bat").read_text(encoding="ascii")
        self.assertIn("-STA", bat_txt)
        self.assertIn(r"installer\windows_wizard.ps1", bat_txt)

        inst_ps1 = (root_dir / "installer" / "install-windows.ps1").read_text(encoding="utf-8")
        self.assertIn("-not (Test-Path $IcoPath)", inst_ps1)
        self.assertIn("SHChangeNotify", inst_ps1)
        self.assertIn("UserTplDir", inst_ps1)

    def test_11_companion_sheet_official_acroform_pdf_export(self) -> None:
        import json
        import subprocess
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from aurora_borealis.companions import (
            _build_companion_field_map,
            create_companion_from_template,
            export_companion_pdf,
        )
        from aurora_borealis.models import CharacterState, ClassLevel
        from aurora_borealis.pdf_export import _get_pdf_page_size, _pypdf_annot_fullname, _resolve_template_pdf

        QApplication.instance() or QApplication([])

        owner = CharacterState(name="Seraphina", ruleset="5e", level=7, classes=[ClassLevel("ID_CLS", 7)])
        comp = create_companion_from_template("steel_defender", owner)
        comp.owner_proficiency = 3
        comp.owner_spell_attack = 7
        comp.owner_ability_mod = 4
        comp.speed = "40 ft., climb 20 ft., fly 30 ft."
        comp.senses = "Darkvision 60 ft., Blindsight 10 ft., passive Perception 14"
        comp.skill_profs = ["Athletics", "Perception", "Stealth"]
        comp.saving_throw_profs = ["dexterity", "constitution"]
        comp.condition_immunities = "charmed, exhaustion, poisoned, frightened"
        comp.damage_immunities = "poison; resistance: fire, cold; vulnerability: lightning"
        comp.temp_hp = 5
        comp.notes = "Constructed with gleaming mithral plating."

        text_vals, checked_set, _da, _ff = _build_companion_field_map(comp)
        self.assertEqual(text_vals.get("Text1"), "Steel Defender")
        self.assertEqual(text_vals.get("Text4"), "Seraphina (Lv 7)")
        self.assertIn("Check Box8", checked_set)

        with tempfile.TemporaryDirectory() as empty_tpl:
            out_pdf = Path(empty_tpl) / "steel_defender.pdf"
            export_companion_pdf(comp, out_pdf, templates_dir=Path(empty_tpl))
            self.assertTrue(out_pdf.is_file())
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

            tpl_comp = _resolve_template_pdf("companion_sheet.pdf", Path(empty_tpl))
            if tpl_comp is not None:
                self.assertTrue(tpl_comp.is_file())
                w_pt, h_pt = _get_pdf_page_size(out_pdf)
                self.assertAlmostEqual(w_pt, 612.0, delta=1.0)
                self.assertAlmostEqual(h_pt, 792.0, delta=1.0)

                probe = subprocess.run(
                    ["qpdf", "--json", "--json-key=pages", "--json-key=acroform", "--json-key=qpdf", str(out_pdf)],
                    capture_output=True, text=True, check=True,
                )
                data = json.loads(probe.stdout)
                self.assertEqual(len(data.get("pages", [])), 1)
                objs = data["qpdf"][1]
                vals = {
                    f.get("fullname", ""): objs.get("obj:" + f["object"], {}).get("value", {}).get("/V")
                    for f in data.get("acroform", {}).get("fields", [])
                }
                self.assertEqual(vals.get("Text1"), "u:Steel Defender")
                self.assertEqual(vals.get("Text4"), "u:Seraphina (Lv 7)")
                self.assertEqual(vals.get("Text43"), "u:15")
                self.assertEqual(vals.get("Text46"), "u:40 / 41")
                self.assertEqual(vals.get("Text47"), "u:5")
                self.assertEqual(vals.get("Text23"), "u:14")
                self.assertEqual(vals.get("Text24"), "u:+2")
                self.assertEqual(vals.get("Text70.3.0.0"), "u:+5")
                self.assertIn("210 lb.", str(vals.get("Text63")))
                self.assertIn("CR: +3", str(vals.get("Text67")))
                self.assertIn("exhaustion", str(vals.get("Text67")).lower())
                self.assertIn("Melee Weapon Attack: +7 to hit", str(vals.get("Text68")))
                self.assertIn("Vigilant.", str(vals.get("Text54")))

                for expected_chk in (
                    "Check Box8",
                    "Check Box9",
                    "Check Box11",
                    "Check Box30.1",
                    "Check Box30.2",
                    "Check Box38.5.0",
                    "Check Box38.4.1",
                    "Check Box39.3.2",
                    "Check Box40.1",
                    "Check Box40.3",
                    "Check Box41.2",
                    "Check Box48.3.0",
                    "Check Box48.5.1.0",
                    "Check Box48.4.1.1",
                    "Check Box69.0",
                    "Check Box69.1",
                ):
                    self.assertEqual(vals.get(expected_chk), "/Yes", f"{expected_chk} should be checked")

        # Verify hierarchical AcroForm fullname resolution used by pypdf Windows fallback
        node_root = {"/T": "Text70"}
        node_mid = {"/T": "0", "/Parent": node_root}
        node_mid2 = {"/T": "0", "/Parent": node_mid}
        node_leaf = {"/T": "0", "/Parent": node_mid2}
        self.assertEqual(_pypdf_annot_fullname(node_leaf), "Text70.0.0.0")

    def test_12_svg_icons_and_five_named_zoom_stages(self) -> None:
        from PySide6.QtWidgets import QApplication, QPushButton, QSizePolicy
        from aurora_borealis.config import (
            UI_ZOOM_STAGES,
            get_zoom_stage_label,
            load_config,
            save_config,
            snap_ui_scale,
        )
        from aurora_borealis.library import CharacterSummary
        from aurora_borealis.ui.companion_view import CompanionEditorView
        from aurora_borealis.ui.github_view import GitHubContentView
        from aurora_borealis.ui.icons import ICONS_DIR, svg_icon, svg_pixmap
        from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        root_dir = Path(__file__).resolve().parent.parent

        expected_svgs = (
            "sun",
            "moon",
            "star-filled",
            "star-outline",
            "paw",
            "refresh",
            "arrow-left",
            "arrow-right",
            "arrow-up-circle",
            "settings",
            "dice",
            "sparkles",
            "sword",
            "shield",
            "backpack",
            "check",
            "warning",
            "trash",
            "plus",
            "minus",
            "window-minimize",
            "window-maximize",
            "window-restore",
            "window-close",
            "aurora-logo-subtle",
        )
        for name in expected_svgs:
            self.assertTrue((ICONS_DIR / f"{name}.svg").is_file(), f"Missing SVG icon: {name}.svg")
            pix = svg_pixmap(name, "#34d399", 18)
            self.assertFalse(pix.isNull(), f"Null pixmap for {name}")
            self.assertEqual((pix.width(), pix.height()), (18, 18))
            ic = svg_icon(name, "#eef0f3", 16)
            self.assertFalse(ic.isNull(), f"Null QIcon for {name}")

        pyproject_txt = (root_dir / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("assets/icons/*", pyproject_txt)

        # 5 named zoom stages: 80%, 90%, 100%, 110%, 120%
        self.assertEqual(
            UI_ZOOM_STAGES,
            (
                (0.8, "Compact"),
                (0.9, "Small"),
                (1.0, "Normal"),
                (1.1, "Large"),
                (1.2, "Extra Large"),
            ),
        )
        self.assertEqual(snap_ui_scale(0.5), 0.8)
        self.assertEqual(snap_ui_scale(0.86), 0.9)
        self.assertEqual(snap_ui_scale(1.02), 1.0)
        self.assertEqual(snap_ui_scale(1.4), 1.2)
        self.assertEqual(get_zoom_stage_label(0.8), "Compact (80%)")
        self.assertEqual(get_zoom_stage_label(1.0), "Normal (100%)")
        self.assertEqual(get_zoom_stage_label(1.2), "Extra Large (120%)")

        repo = self._make_repo()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            cfg_path = p / "cfg.json"
            save_config(AppConfig(characters_dir=str(p / "chars"), ui_scale=1.37), cfg_path)
            loaded_cfg = load_config(cfg_path)
            self.assertEqual(loaded_cfg.ui_scale, 1.2)

            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=cfg_path,
                auto_sync=False,
            )
            win.select_view.set_characters(
                [
                    CharacterSummary(
                        path=p / "chars" / "hero.dnd5e",
                        filename="hero.dnd5e",
                        name="Aldric",
                        level=3,
                        race="Human",
                        class_name="Wizard",
                        background="Sage",
                        ruleset="5e",
                        modified_ts=0.0,
                        portrait_base64="",
                        portrait_path="",
                        favorite=True,
                    )
                ]
            )
            cmb = win.title_bar.cmb_scale_stage
            self.assertTrue(hasattr(win.title_bar, "lbl_logo"))
            self.assertFalse(hasattr(win.title_bar, "lbl_title"))
            self.assertFalse(hasattr(win.title_bar, "lbl_breadcrumb"))
            self.assertFalse(win.title_bar.lbl_logo.pixmap().isNull())
            self.assertEqual(cmb.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Fixed)
            self.assertLessEqual(cmb.width(), 210)
            self.assertEqual(cmb.count(), 5)
            self.assertEqual(
                [cmb.itemText(i) for i in range(5)],
                [
                    "Compact (80%)",
                    "Small (90%)",
                    "Normal (100%)",
                    "Large (110%)",
                    "Extra Large (120%)",
                ],
            )
            self.assertEqual(cmb.currentIndex(), 2)
            self.assertTrue(win.title_bar.btn_scale_minus.isEnabled())
            self.assertTrue(win.title_bar.btn_scale_plus.isEnabled())

            # Step down to 80% Compact
            win.title_bar.btn_scale_minus.click()
            self.assertEqual(win.config.ui_scale, 0.9)
            self.assertEqual(cmb.currentText(), "Small (90%)")
            win.title_bar.btn_scale_minus.click()
            self.assertEqual(win.config.ui_scale, 0.8)
            self.assertEqual(cmb.currentText(), "Compact (80%)")
            self.assertFalse(win.title_bar.btn_scale_minus.isEnabled())

            # Jump straight to 120% Extra Large via stage dropdown
            cmb.setCurrentIndex(4)
            app.processEvents()
            self.assertEqual(win.config.ui_scale, 1.2)
            self.assertEqual(cmb.currentText(), "Extra Large (120%)")
            self.assertFalse(win.title_bar.btn_scale_plus.isEnabled())

            # Theme toggle updates SVG icons cleanly
            win.toggle_theme()
            self.assertEqual(win.title_bar.btn_theme.property("_aurora_icon_name"), "moon")
            win.toggle_theme()
            self.assertEqual(win.title_bar.btn_theme.property("_aurora_icon_name"), "sun")

            # Verify zero emoji glyphs remain on any QPushButton across views
            forbidden_glyphs = set("☀☾★☆🐾🎲⚙⬆✦⚔🛡🗑↻←→✓⚠")
            st = CharacterState(name="Aria", classes=[ClassLevel("ID_CLS_WIZ", 1)])
            st.sync_from_classes()
            wiz = LevelUpWizardDialog(st, repo, RulesEngine(repo), parent=win)
            comp_view = CompanionEditorView()
            gh_view = GitHubContentView(p / "c")
            for root_widget in (win, win.select_view, wiz, comp_view, gh_view):
                for btn in root_widget.findChildren(QPushButton):
                    btn_txt = btn.text()
                    bad = [ch for ch in btn_txt if ch in forbidden_glyphs]
                    self.assertEqual(bad, [], f"Emoji/glyph {bad} found in button {btn_txt!r}")

            wiz.close()
            comp_view.close()
            gh_view.close()
            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_14_titlebar_ux_choices_cards_and_downloads_defaults(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QPixmap
        from PySide6.QtWidgets import (
            QApplication,
            QCheckBox,
            QComboBox,
            QGroupBox,
            QPushButton,
            QRadioButton,
            QTabWidget,
        )

        from aurora_borealis.engine import effective_selection_slot_count, selection_filled_count
        from aurora_borealis.library import CharacterSummary
        from aurora_borealis.paths import get_os_downloads_dir
        from aurora_borealis.pdf_export import validate_character_for_pdf
        from aurora_borealis.ui.character_select import _round_top_pixmap
        from aurora_borealis.ui.companion_view import CompanionEditorView
        from aurora_borealis.ui.dialogs import NewCharacterDialog
        from aurora_borealis.ui.github_view import GitHubContentView
        from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
        from aurora_borealis.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        dl_dir = get_os_downloads_dir()
        self.assertTrue(isinstance(dl_dir, Path))
        self.assertTrue(dl_dir.is_dir())

        # Rounded top portrait pixmap keeps top corners transparent and bottom/center opaque
        rect_img = QImage(100, 80, QImage.Format.Format_ARGB32)
        rect_img.fill(QColor(220, 40, 40, 255))
        rounded = _round_top_pixmap(QPixmap.fromImage(rect_img), 12.0).toImage()
        self.assertEqual(rounded.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(rounded.pixelColor(99, 0).alpha(), 0)
        self.assertEqual(rounded.pixelColor(50, 40).alpha(), 255)
        self.assertEqual(rounded.pixelColor(0, 79).alpha(), 255)
        self.assertEqual(rounded.pixelColor(99, 79).alpha(), 255)

        repo = ContentRepository()
        s_a = Element(id="ID_SKILL_A", name="Arcana", type="Proficiency", supports=["Skill"])
        s_b = Element(id="ID_SKILL_B", name="History", type="Proficiency", supports=["Skill"])
        race = Element(
            id="ID_RACE_LIMITED",
            name="Elf",
            type="Race",
            grant_rules=[GrantRule(type="Proficiency", id="ID_SKILL_A")],
            select_rules=[SelectRule(type="Proficiency", name="Skill Choice", number=2, supports="Skill")],
        )
        cls_el = Element(id="ID_CLS_FIGHTER", name="Fighter", type="Class", setters={"hitDie": "d10"})
        bg_el = Element(id="ID_BG_SAGE", name="Sage", type="Background")
        align_el = Element(id="ID_ALIGN_NG", name="Neutral Good", type="Alignment")
        _populate_repo(repo, [s_a, s_b, race, cls_el, bg_el, align_el])

        eng = RulesEngine(repo)
        state = CharacterState(
            name="Lyra",
            ruleset="5e",
            race_id="ID_RACE_LIMITED",
            classes=[ClassLevel("ID_CLS_FIGHTER", 1)],
            background_id="ID_BG_SAGE",
            alignment_id="ID_ALIGN_NG",
        )
        state.sync_from_classes()
        comp = eng.evaluate(state)
        self.assertEqual(len(comp.active_selections), 1)
        asel = comp.active_selections[0]
        # Rule asks for number=2, but ID_SKILL_A is already granted so only 1 option is selectable
        self.assertEqual(effective_selection_slot_count(asel, state, comp), 1)
        self.assertEqual(selection_filled_count(asel, state, 1), 0)

        state.selections[asel.key] = ["ID_SKILL_B"]
        comp2 = eng.evaluate(state)
        asel2 = comp2.active_selections[0]
        self.assertEqual(effective_selection_slot_count(asel2, state, comp2), 1)
        self.assertEqual(selection_filled_count(asel2, state, 1), 1)
        self.assertEqual(validate_character_for_pdf(state, comp2, repo), [])

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            cfg = AppConfig(characters_dir=str(p / "chars"), ui_scale=1.0)
            win = MainWindow(
                config=cfg,
                config_path=p / "cfg.json",
                repo=repo,
                data_dir=p / "d",
                custom_dir=p / "cu",
                templates_dir=p / "t",
            )
            win.resize(1200, 800)
            win.show()
            app.processEvents()

            # Slimmer titlebar & flush top-right close button
            tb = win.title_bar
            self.assertLessEqual(tb.height(), 36)
            close_rect = tb.btn_close.geometry()
            self.assertEqual(close_rect.y(), 0)
            self.assertEqual(close_rect.right(), tb.width() - 1)
            self.assertEqual(close_rect.height(), tb.height())

            # Character cards keep body inside rounded border
            win.select_view.set_characters(
                [
                    CharacterSummary(
                        path=p / "chars" / "lyra.dnd5e",
                        filename="lyra.dnd5e",
                        name="Lyra",
                        level=1,
                        race="Elf",
                        class_name="Fighter",
                        background="Sage",
                        ruleset="5e",
                        modified_ts=0.0,
                        portrait_base64="",
                        portrait_path="",
                        favorite=False,
                    )
                ]
            )
            app.processEvents()
            cards = win.select_view.findChildren(QPushButton, "CompactCardBtn")
            self.assertTrue(len(cards) >= 1)
            card_widget = cards[0].parentWidget().parentWidget()
            self.assertEqual(card_widget.layout().contentsMargins().left(), 2)
            self.assertEqual(card_widget.layout().contentsMargins().top(), 2)
            self.assertEqual(card_widget.layout().contentsMargins().right(), 2)
            body_w = cards[0].parentWidget()
            self.assertEqual(body_w.objectName(), "CharCardBody")
            self.assertTrue(body_w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))

            # Capped choice card in MainWindow renders 1 combo and 0 remaining
            win.state = state
            win._choices_sig = None
            win._recalculate_and_refresh()
            app.processEvents()
            self.assertEqual(win.lbl_choices_pending.text(), "All required choices selected")
            self.assertEqual(len(win.selections_container.findChildren(QComboBox)), 1)

            # Check no '...' / '…' on buttons and no unescaped single '&' in mnemonic-aware widgets
            wiz = LevelUpWizardDialog(state, repo, eng, parent=win)
            comp_view = CompanionEditorView()
            gh_view = GitHubContentView(p / "c")
            new_dlg = NewCharacterDialog(win)
            for root_widget in (win, win.select_view, wiz, comp_view, gh_view, new_dlg):
                for btn in root_widget.findChildren(QPushButton):
                    txt = btn.text().strip()
                    self.assertFalse(txt.endswith("…") or txt.endswith("..."), f"Ellipsis on button {txt!r}")
                    self.assertEqual(txt.replace("&&", "").find("&"), -1, f"Unescaped & on button {txt!r}")
                for tw in root_widget.findChildren(QTabWidget):
                    for ti in range(tw.count()):
                        ttxt = tw.tabText(ti)
                        self.assertEqual(ttxt.replace("&&", "").find("&"), -1, f"Unescaped & on tab {ttxt!r}")
                for cls_type in (QGroupBox, QCheckBox, QRadioButton):
                    for w in root_widget.findChildren(cls_type):
                        wtxt = w.text() if hasattr(w, "text") else w.title()
                        self.assertEqual(wtxt.replace("&&", "").find("&"), -1, f"Unescaped & on {cls_type.__name__} {wtxt!r}")

            new_dlg.close()
            wiz.close()
            comp_view.close()
            gh_view.close()
            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_15_pdf_word_wrap_range_fit_and_cli_open_args(self) -> None:
        from PySide6.QtGui import QFont, QFontMetricsF
        from PySide6.QtWidgets import QApplication

        from aurora_borealis.main import _build_arg_parser
        from aurora_borealis.pdf_export import _fit_text_layout, export_character_pdf
        from aurora_borealis.platform_utils import is_windows

        app = QApplication.instance() or QApplication([])
        _ = app

        font_family = "Arial" if is_windows() else "Sans Serif"

        # 1. Word-boundary wrapping never breaks inside a word and shrinks for long words
        sample = "• ExtraordinarilyLongFeatureName and normal companion traits"
        pt, wrapped = _fit_text_layout(sample, w=90.0, h=60.0, size=7.5, wrap=True, min_size=4.0)
        self.assertLessEqual(pt, 7.5)
        self.assertEqual(" ".join(wrapped.split()), " ".join(sample.split()))
        f = QFont(font_family)
        f.setPointSizeF(pt)
        fm = QFontMetricsF(f)
        for line in wrapped.split("\n"):
            self.assertLessEqual(fm.horizontalAdvance(line), 90.0)

        # 2. Long 5.5e spell ranges fit in (41.9 x 16.5) with zero truncation or mid-word break
        for rng in (
            "Self (15-foot cone)",
            "Self (30-foot sphere)",
            "Self (10-foot-radius hemisphere)",
            "150 feet",
        ):
            r_pt, r_txt = _fit_text_layout(rng, w=41.9, h=16.5, size=6.8, wrap=True, min_size=4.0)
            self.assertEqual(" ".join(r_txt.split()), " ".join(rng.split()))
            rf = QFont(font_family)
            rf.setPointSizeF(r_pt)
            rfm = QFontMetricsF(rf)
            r_lines = r_txt.split("\n")
            total_h = max(0, len(r_lines) - 1) * rfm.lineSpacing() + rfm.height()
            self.assertLessEqual(total_h, 17.0, f"Range {rng!r} overflowed height at {r_pt}pt")
            for rl in r_lines:
                self.assertLessEqual(rfm.horizontalAdvance(rl), 41.9)

        # 3. Single-line field shrinks instead of clipping
        s_pt, s_txt = _fit_text_layout("Antidisestablishmentarianism", w=55.0, h=14.0, size=9.0, wrap=False)
        self.assertEqual(s_txt, "Antidisestablishmentarianism")
        sf = QFont(font_family)
        sf.setPointSizeF(s_pt)
        self.assertLessEqual(QFontMetricsF(sf).horizontalAdvance(s_txt), 55.0)

        # 4. Full 5.5e PDF export with long range & long feature names succeeds cleanly
        repo = self._make_repo()
        sp = Element(
            id="ID_SP_CONE",
            name="Prismatic Cascade",
            type="Spell",
            supports=["Wizard"],
            setters={"level": "1", "time": "1 bonus action", "range": "Self (15-foot cone)"},
        )
        feat = Element(
            id="ID_FEAT_LONGWORD",
            name="Supercalifragilisticexpialidocious",
            type="Feat",
        )
        _populate_repo(repo, [*list(repo.by_id.values()), sp, feat])
        st = CharacterState(
            name="Elara",
            ruleset="5.5e",
            race_id="ID_RACE_HUMAN",
            classes=[ClassLevel("ID_CLS_WIZ", 1)],
            known_spells=["ID_SP_CONE"],
            selections={"feat": ["ID_FEAT_LONGWORD"]},
        )
        st.sync_from_classes()
        comp = RulesEngine(repo).evaluate(st)
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "out_55e.pdf"
            export_character_pdf(st, comp, repo, out_pdf)
            self.assertTrue(out_pdf.is_file())
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF"))

        # 5. CLI parser handles Start Menu launches (--open with no arg, positional %f, or empty)
        parser = _build_arg_parser()
        a_empty = parser.parse_args([])
        self.assertEqual((a_empty.open or a_empty.file or "").strip(), "")
        a_legacy = parser.parse_args(["--open"])
        self.assertEqual((a_legacy.open or a_legacy.file or "").strip(), "")
        a_opt = parser.parse_args(["--open", "/tmp/hero.dnd5e"])
        self.assertEqual((a_opt.open or a_opt.file or "").strip(), "/tmp/hero.dnd5e")
        a_pos = parser.parse_args(["/tmp/hero.dnd55e"])
        self.assertEqual((a_pos.open or a_pos.file or "").strip(), "/tmp/hero.dnd55e")


if __name__ == "__main__":
    unittest.main()
