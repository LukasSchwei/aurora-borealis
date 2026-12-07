"""Regression tests for skill, saving throw, passive, and ASI score visibility across UI tabs."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel
from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.widgets.catalog_selector import ChoiceCatalogCombo, ChoiceCatalogPanel

_APP = QApplication.instance() or QApplication(sys.argv)


_TEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Rogue" type="Class" source="Player's Handbook" id="ID_TEST_CLASS_ROGUE">
    <setters><set name="hd">d8</set></setters>
    <rules>
      <select type="Proficiency" name="Rogue Skills" supports="Skill" number="2" level="1"/>
      <select type="Proficiency" name="Save Focus" supports="Saving Throw" number="1" level="1"/>
      <select type="Class Feature" name="Expertise" supports="Skill Expertise" number="1" level="1"/>
    </rules>
  </element>

  <element name="Skill (Acrobatics)" type="Proficiency" source="Core" id="ID_PROFICIENCY_SKILL_ACROBATICS">
    <supports>Skill</supports>
  </element>
  <element name="Skill (Perception)" type="Proficiency" source="Core" id="ID_PROFICIENCY_SKILL_PERCEPTION">
    <supports>Skill</supports>
  </element>
  <element name="Skill (Stealth)" type="Proficiency" source="Core" id="ID_PROFICIENCY_SKILL_STEALTH">
    <supports>Skill</supports>
  </element>

  <element name="Saving Throw Proficiency (Dexterity)" type="Proficiency" source="Core" id="ID_PROFICIENCY_SAVINGTHROW_DEXTERITY">
    <supports>Saving Throw</supports>
  </element>
  <element name="Saving Throw Proficiency (Wisdom)" type="Proficiency" source="Core" id="ID_PROFICIENCY_SAVINGTHROW_WISDOM">
    <supports>Saving Throw</supports>
  </element>

  <element name="Expertise (Stealth)" type="Class Feature" source="Player's Handbook" id="ID_INTERNAL_EXPERTISE_SKILL_STEALTH">
    <supports>Skill Expertise</supports>
    <description><p>Double proficiency bonus for Stealth checks.</p></description>
  </element>
</elements>
"""


def _load_repo(tmp_dir: Path) -> ContentRepository:
    (tmp_dir / "data.xml").write_text(_TEST_XML, encoding="utf-8")
    repo = ContentRepository()
    repo.load_directory(tmp_dir, use_cache=False)
    return repo


class SkillAndSaveScoresUiTests(unittest.TestCase):
    def test_01_skills_features_playing_and_overview_show_scores_and_passives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            repo = _load_repo(p)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.resize(1380, 860)
            win.state.level = 17
            win.state.abilities = {
                "strength": 18,
                "dexterity": 16,
                "constitution": 14,
                "intelligence": 12,
                "wisdom": 14,
                "charisma": 8,
            }
            win.state.set_override("override_proficiencies", True)
            win.state.manual_save_profs = ["dexterity"]
            win.state.manual_skill_profs = ["Perception"]
            win.state.manual_skill_expertise = ["Stealth"]
            win._recalculate_and_refresh()
            _APP.processEvents()

            # Skills & Features tab: Saving Throws 4 cols (Prof at col 1, Score at col 2, Bonus at col 3)
            self.assertEqual(win.tbl_saves.rowCount(), 6)
            self.assertEqual(win.tbl_saves.columnCount(), 4)
            self.assertNotIsInstance(win.tbl_saves.parentWidget().parentWidget(), QScrollArea)
            self.assertEqual(win.tbl_saves.item(1, 0).text(), "Dexterity")
            self.assertEqual(win.tbl_saves.item(1, 1).text(), "●")
            self.assertEqual(win.tbl_saves.item(1, 2).text(), "16 (+3)")
            self.assertEqual(win.tbl_saves.item(1, 3).text(), "+9")

            # Skills & Features tab: Skills 5 cols (Attr at col 1, Prof at col 2, Score at col 3, Bonus at col 4)
            self.assertEqual(win.tbl_skills.rowCount(), 18)
            self.assertEqual(win.tbl_skills.columnCount(), 5)
            self.assertEqual(win.tbl_skills.horizontalHeaderItem(3).text(), "Score")
            self.assertEqual(win.tbl_skills.horizontalHeaderItem(4).text(), "Bonus")
            # Row 16 is Stealth (alphabetical in SKILLS)
            self.assertEqual(win.tbl_skills.item(16, 0).text(), "Stealth")
            self.assertEqual(win.tbl_skills.item(16, 1).text(), "DEX")
            self.assertEqual(win.tbl_skills.item(16, 2).text(), "◆ 2x")
            self.assertEqual(win.tbl_skills.item(16, 3).text(), "16")
            self.assertEqual(win.tbl_skills.item(16, 4).text(), "+15")

            # Override clicks still toggle save col 1 and skill col 2
            win._on_save_cell_clicked(2, 1)  # CON save
            _APP.processEvents()
            self.assertEqual(win.tbl_saves.item(2, 1).text(), "●")
            self.assertEqual(win.tbl_saves.item(2, 3).text(), "+8")

            win._on_skill_cell_clicked(0, 2)  # Acrobatics -> Proficient
            _APP.processEvents()
            self.assertEqual(win.tbl_skills.item(0, 2).text(), "●")
            self.assertEqual(win.tbl_skills.item(0, 3).text(), "16")
            self.assertEqual(win.tbl_skills.item(0, 4).text(), "+9")

            # Scaling preserves exact expected row height at 120%
            win.apply_scale(1.2, persist=False)
            _APP.processEvents()
            self.assertEqual(win.tbl_saves.rowHeight(0), round(22 * 1.2))
            self.assertEqual(win.tbl_saves.verticalScrollBar().maximum(), 0)
            self.assertEqual(win.tbl_skills.verticalScrollBar().maximum(), 0)

            # Playing tab: Saving Throw labels show ability score, Skills table shows ability score & unclipped +15 button
            self.assertEqual(win.tbl_play_skills.columnCount(), 4)
            self.assertEqual(win.tbl_play_skills.horizontalHeaderItem(3).text(), "Score")
            self.assertIn("(16)", win.play_save_labels["dexterity"].text())
            self.assertEqual(win.play_save_btns["dexterity"].text(), "+9")
            self.assertEqual(win.play_skill_btns["Stealth"].text(), "+15")
            self.assertEqual(win.tbl_play_skills.item(16, 3).text(), "16")
            self.assertEqual(win.tbl_play_skills.item(3, 3).text(), "18")
            col2_w = win.tbl_play_skills.columnWidth(2)
            self.assertLess(win.play_skill_btns["Stealth"].minimumWidth(), col2_w)
            self.assertIn("Perc: 18", win.lbl_play_passives.text())

            # Overview tab: includes Passives, Proficient Skills, and All Skills with scores
            ov_text = win.lbl_ov_skills.text()
            self.assertIn("Passives:", ov_text)
            self.assertIn("Perception", ov_text)
            self.assertIn("+8", ov_text)
            self.assertIn("All Skills:", ov_text)
            self.assertIn("Stealth", ov_text)
            self.assertIn("+15", ov_text)
            self.assertIn("Athletics", ov_text)
            self.assertIn("+4", ov_text)

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_02_choice_pickers_and_level_up_show_live_score_previews(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            repo = _load_repo(p)
            win = MainWindow(
                repo,
                p,
                custom_dir=p / "c",
                templates_dir=p / "t",
                config=AppConfig(characters_dir=str(p / "chars")),
                config_path=p / "cfg.json",
                auto_sync=False,
            )
            win.state.abilities = {
                "strength": 10,
                "dexterity": 16,
                "constitution": 12,
                "intelligence": 10,
                "wisdom": 14,
                "charisma": 8,
            }
            win.select_class_by_id("ID_TEST_CLASS_ROGUE")
            win.spn_level.setValue(4)
            _APP.processEvents()

            cls_combos = win.tab_class.choices_container.findChildren(ChoiceCatalogCombo)
            all_combos = win.selections_container.findChildren(ChoiceCatalogCombo)
            self.assertGreaterEqual(len(cls_combos), 4)
            self.assertGreaterEqual(len(all_combos), 4)

            # Skill choice option shows governing ability score and bonus before -> after
            skill_cmb = cls_combos[0]
            stealth_idx = skill_cmb.findData("ID_PROFICIENCY_SKILL_STEALTH")
            self.assertGreater(stealth_idx, 0)
            stealth_txt = skill_cmb.itemText(stealth_idx)
            self.assertIn("DEX 16", stealth_txt)
            self.assertIn("+3 → +5", stealth_txt)

            # Saving throw choice option shows ability score and save bonus before -> after
            save_cmb = next(c for c in cls_combos if c.findData("ID_PROFICIENCY_SAVINGTHROW_DEXTERITY") > 0)
            dex_save_idx = save_cmb.findData("ID_PROFICIENCY_SAVINGTHROW_DEXTERITY")
            self.assertGreater(dex_save_idx, 0)
            dex_save_txt = save_cmb.itemText(dex_save_idx)
            self.assertIn("Score 16", dex_save_txt)
            self.assertIn("+3 → +5", dex_save_txt)

            # Expertise choice option shows Stealth +3 -> +7 (since PB=2)
            exp_cmb = next(c for c in cls_combos if c.findData("ID_INTERNAL_EXPERTISE_SKILL_STEALTH") > 0)
            exp_idx = exp_cmb.findData("ID_INTERNAL_EXPERTISE_SKILL_STEALTH")
            self.assertGreater(exp_idx, 0)
            self.assertIn("+3 → +7", exp_cmb.itemText(exp_idx))

            # Highlighting an option populates side details with score preview banner
            skill_cmb.showPopup()
            _APP.processEvents()
            cls_panels = win.tab_class.choices_container.findChildren(ChoiceCatalogPanel)
            for r in range(cls_panels[0].lst_options.count()):
                if cls_panels[0].lst_options.item(r).data(Qt.ItemDataRole.UserRole) == "ID_PROFICIENCY_SKILL_STEALTH":
                    cls_panels[0].lst_options.setCurrentRow(r)
                    break
            _APP.processEvents()
            desc_html = win.tab_class.desc_browser.toHtml()
            self.assertIn("Stealth", desc_html)
            self.assertIn("Passive 15", desc_html)
            cls_panels[0].set_expanded(False)

            # Updating ability score refreshes choice combo score annotations
            win.state.abilities["dexterity"] = 18
            win._recalculate_and_refresh()
            _APP.processEvents()
            refreshed_cls_combos = win.tab_class.choices_container.findChildren(ChoiceCatalogCombo)
            ref_idx = refreshed_cls_combos[0].findData("ID_PROFICIENCY_SKILL_STEALTH")
            self.assertIn("DEX 18", refreshed_cls_combos[0].itemText(ref_idx))
            self.assertIn("+4 → +6", refreshed_cls_combos[0].itemText(ref_idx))

            # ASI choice in All Choices also shows before -> after ability score and modifier
            asi_mode_combos = [
                c for c in win.selections_container.findChildren(ChoiceCatalogCombo)
                if c.findData("ID_AURORA_ASI_MODE_PLUS2") >= 0
            ]
            self.assertTrue(asi_mode_combos)
            asi_mode_idx = asi_mode_combos[0].findData("ID_AURORA_ASI_MODE_PLUS2")
            asi_mode_combos[0].setCurrentIndex(asi_mode_idx)
            _APP.processEvents()
            plus2_combos = [
                c for c in win.selections_container.findChildren(ChoiceCatalogCombo)
                if c.findData("ID_AURORA_ASI_PLUS2_DEXTERITY") >= 0
            ]
            self.assertTrue(plus2_combos)
            p2_idx = plus2_combos[0].findData("ID_AURORA_ASI_PLUS2_DEXTERITY")
            self.assertIn("18 → 20", plus2_combos[0].itemText(p2_idx))
            self.assertIn("+4 → +5", plus2_combos[0].itemText(p2_idx))

            # LevelUpWizard also displays live score annotations on newly unlocked skill/expertise choices
            eng = RulesEngine(repo)
            st = CharacterState(
                name="Val",
                abilities={"strength": 10, "dexterity": 16, "constitution": 12, "intelligence": 10, "wisdom": 14, "charisma": 8},
                classes=[ClassLevel("ID_TEST_CLASS_ROGUE", 0)],
            )
            st.classes = [ClassLevel("ID_TEST_CLASS_ROGUE", 1)]
            st.sync_from_classes()
            wiz = LevelUpWizardDialog(st, repo, eng)
            _APP.processEvents()
            wiz_combos = wiz.choices_host.findChildren(ChoiceCatalogCombo)
            self.assertTrue(
                any(
                    "DEX 16" in cmb.itemText(i)
                    for cmb in wiz_combos
                    for i in range(cmb.count())
                )
            )
            wiz.close()

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()


if __name__ == "__main__":
    unittest.main()
