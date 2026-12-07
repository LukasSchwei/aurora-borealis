"""Regression tests ensuring always-prepared spells and cantrips do not count toward prepared limits."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine, is_spell_always_prepared, manual_prepared_spell_ids
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel
from aurora_borealis.persistence import load_dnd5e, save_dnd5e
from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
from aurora_borealis.ui.main_window import MainWindow

_APP = QApplication.instance() or QApplication(sys.argv)


_TEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Cleric" type="Class" source="Player's Handbook" id="ID_TEST_CLASS_CLERIC">
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Cleric" ability="Wisdom" prepare="true">
      <list>Cleric</list>
    </spellcasting>
    <rules>
      <grant type="Class Feature" id="ID_TEST_CF_CLERIC_DOMAIN_PREP" level="1"/>
      <select type="Archetype" name="Divine Domain" supports="Divine Domain" level="1"/>
      <select type="Spell" name="Channel Prepared" supports="Cleric, 1" number="1" level="1" prepared="true"/>
    </rules>
  </element>
  <element name="Channel Divinity Preparation" type="Class Feature" source="Player's Handbook" id="ID_TEST_CF_CLERIC_DOMAIN_PREP">
    <rules>
      <grant type="Spell" id="ID_TEST_SP_SHIELD_OF_FAITH" level="1" prepared="true"/>
    </rules>
  </element>
  <element name="Life Domain" type="Archetype" source="Player's Handbook" id="ID_TEST_ARCH_LIFE">
    <supports>Divine Domain</supports>
    <rules>
      <grant type="Archetype Feature" id="ID_TEST_AF_LIFE_SPELLS" level="1"/>
      <grant type="Class Feature" id="ID_TEST_CHILD_CIRCLE_SPELLS" level="1"/>
    </rules>
  </element>
  <element name="Life Domain Spells" type="Archetype Feature" source="Player's Handbook" id="ID_TEST_AF_LIFE_SPELLS">
    <rules>
      <grant type="Spell" id="ID_TEST_SP_BLESS" level="1"/>
      <grant type="Spell" id="ID_TEST_SP_CURE_WOUNDS" level="1"/>
    </rules>
  </element>
  <element name="Nested Archetype Grant" type="Class Feature" source="Player's Handbook" id="ID_TEST_CHILD_CIRCLE_SPELLS">
    <rules>
      <grant type="Spell" id="ID_TEST_SP_FAERIE_FIRE" level="1"/>
    </rules>
  </element>

  <element name="Sorcerer" type="Class" source="Player's Handbook" id="ID_TEST_CLASS_SORCERER">
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Sorcerer" ability="Charisma" prepare="false">
      <list>Sorcerer</list>
    </spellcasting>
    <rules>
      <select type="Archetype" name="Sorcerous Origin" supports="Sorcerous Origin" level="1"/>
    </rules>
  </element>
  <element name="Aberrant Mind" type="Archetype" source="Tasha's Cauldron of Everything" id="ID_TEST_ARCH_ABERRANT">
    <supports>Sorcerous Origin</supports>
    <rules>
      <grant type="Spell" id="ID_TEST_SP_BLESS" level="1"/>
    </rules>
  </element>

  <element name="Fey Touched" type="Feat" source="Tasha's Cauldron of Everything" id="ID_TEST_FEAT_FEY">
    <rules>
      <grant type="Spell" id="ID_TEST_SP_MISTY_STEP" level="1" always-prepared="true"/>
    </rules>
  </element>

  <element name="Sacred Flame" type="Spell" source="Player's Handbook" id="ID_TEST_SP_SACRED_FLAME">
    <supports>Cleric</supports>
    <setters><set name="level">0</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Bless" type="Spell" source="Player's Handbook" id="ID_TEST_SP_BLESS">
    <supports>Cleric, Sorcerer</supports>
    <setters><set name="level">1</set><set name="school">Enchantment</set><set name="time">1 action</set><set name="range">30 feet</set></setters>
  </element>
  <element name="Bless" type="Spell" source="Player's Handbook (2024)" id="ID_XPHB_SP_BLESS">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Enchantment</set><set name="time">1 action</set><set name="range">30 feet</set></setters>
  </element>
  <element name="Cure Wounds" type="Spell" source="Player's Handbook" id="ID_TEST_SP_CURE_WOUNDS">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">Touch</set></setters>
  </element>
  <element name="Shield of Faith" type="Spell" source="Player's Handbook" id="ID_TEST_SP_SHIELD_OF_FAITH">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Abjuration</set><set name="time">1 bonus action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Faerie Fire" type="Spell" source="Player's Handbook" id="ID_TEST_SP_FAERIE_FIRE">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Misty Step" type="Spell" source="Player's Handbook" id="ID_TEST_SP_MISTY_STEP">
    <supports>Sorcerer</supports>
    <setters><set name="level">2</set><set name="school">Conjuration</set><set name="time">1 bonus action</set><set name="range">Self</set></setters>
  </element>
  <element name="Guiding Bolt" type="Spell" source="Player's Handbook" id="ID_TEST_SP_GUIDING_BOLT">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">120 feet</set></setters>
  </element>
  <element name="Healing Word" type="Spell" source="Player's Handbook" id="ID_TEST_SP_HEALING_WORD">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set><set name="time">1 bonus action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Command" type="Spell" source="Player's Handbook" id="ID_TEST_SP_COMMAND">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Enchantment</set><set name="time">1 action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Bane" type="Spell" source="Player's Handbook" id="ID_TEST_SP_BANE">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Enchantment</set><set name="time">1 action</set><set name="range">30 feet</set></setters>
  </element>
  <element name="Detect Magic" type="Spell" source="Player's Handbook" id="ID_TEST_SP_DETECT_MAGIC">
    <supports>Cleric, Sorcerer</supports>
    <setters><set name="level">1</set><set name="school">Divination</set><set name="isRitual">true</set><set name="time">1 action</set><set name="range">Self</set></setters>
  </element>
  <element name="Sanctuary" type="Spell" source="Player's Handbook" id="ID_TEST_SP_SANCTUARY">
    <supports>Cleric</supports>
    <setters><set name="level">1</set><set name="school">Abjuration</set><set name="time">1 bonus action</set><set name="range">30 feet</set></setters>
  </element>
</elements>
"""


class AlwaysPreparedSpellsTests(unittest.TestCase):
    def _setup_repo(self, root: Path) -> tuple[ContentRepository, Path]:
        xml_dir = root / "elements"
        xml_dir.mkdir(parents=True, exist_ok=True)
        (xml_dir / "always_prep.xml").write_text(_TEST_XML, encoding="utf-8")
        repo = ContentRepository()
        repo.load_directory(xml_dir)
        return repo, xml_dir

    def test_01_xml_prepared_rules_archetype_descendants_and_dnd5e_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, _xml_dir = self._setup_repo(root)
            engine = RulesEngine(repo)

            arch_sel_key = engine.selection_key("ID_TEST_CLASS_CLERIC", "Archetype", "Divine Domain", 1, 0)
            prep_sel_key = engine.selection_key("ID_TEST_CLASS_CLERIC", "Spell", "Channel Prepared", 1, 1)
            st = CharacterState(
                name="Alda",
                ruleset="5e",
                level=1,
                classes=[ClassLevel("ID_TEST_CLASS_CLERIC", 1)],
                level_up_feats={"ID_TEST_CLASS_CLERIC::1": "ID_TEST_FEAT_FEY"},
                selections={
                    arch_sel_key: ["ID_TEST_ARCH_LIFE"],
                    prep_sel_key: ["ID_TEST_SP_SANCTUARY"],
                },
                abilities={"strength": 10, "dexterity": 10, "constitution": 12, "intelligence": 10, "wisdom": 16, "charisma": 10},
            )
            comp = engine.evaluate(st)
            self.assertIsNotNone(comp.spellcasting)
            assert comp.spellcasting is not None
            ap = set(comp.spellcasting.always_prepared_spell_ids)
            # Subclass feature grants, nested descendant under archetype, class-feature grant prepared="true",
            # select prepared="true", and feat grant always-prepared="true" must all be marked always prepared.
            self.assertTrue(
                {
                    "ID_TEST_SP_BLESS",
                    "ID_TEST_SP_CURE_WOUNDS",
                    "ID_TEST_SP_FAERIE_FIRE",
                    "ID_TEST_SP_SHIELD_OF_FAITH",
                    "ID_TEST_SP_SANCTUARY",
                    "ID_TEST_SP_MISTY_STEP",
                }.issubset(ap)
            )
            # Edition counterpart ID matches via canonical edition name
            self.assertTrue(is_spell_always_prepared("ID_XPHB_SP_BLESS", ap, repo))
            # Manual helper strips always-prepared, cross-edition duplicate, and cantrips
            manual = manual_prepared_spell_ids(
                ["ID_TEST_SP_BLESS", "ID_XPHB_SP_BLESS", "ID_TEST_SP_SACRED_FLAME", "ID_TEST_SP_GUIDING_BOLT"],
                ap,
                repo,
                "5e",
            )
            self.assertEqual(manual, ["ID_TEST_SP_GUIDING_BOLT"])

            # .dnd5e save/load preserves always-prepared="true" in state.always_prepared_spells & state.prepared_spells
            legacy_path = root / "legacy.dnd5e"
            legacy_path.write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<character version="Aurora">
  <build>
    <input><name>Legacy</name><level>1</level></input>
    <abilities><strength>10</strength><dexterity>10</dexterity><constitution>12</constitution><intelligence>10</intelligence><wisdom>16</wisdom><charisma>10</charisma></abilities>
    <elements>
      <element type="Level" name="1" id="ID_LVL_1">
        <element type="Class" name="Cleric" id="ID_TEST_CLASS_CLERIC"/>
      </element>
    </elements>
    <magic>
      <spellcasting name="Cleric" ability="Wisdom">
        <spells>
          <spell id="ID_TEST_SP_COMMAND" known="false" always-prepared="true" />
        </spells>
      </spellcasting>
    </magic>
  </build>
</character>
""",
                encoding="utf-8",
            )
            loaded = load_dnd5e(legacy_path, repo)
            self.assertIn("ID_TEST_SP_COMMAND", loaded.prepared_spells)
            self.assertIn("ID_TEST_SP_COMMAND", loaded.always_prepared_spells)
            comp_loaded = engine.evaluate(loaded)
            assert comp_loaded.spellcasting is not None
            self.assertIn("ID_TEST_SP_COMMAND", comp_loaded.spellcasting.always_prepared_spell_ids)

            out_path = root / "roundtrip.dnd5e"
            save_dnd5e(loaded, repo, comp_loaded, out_path)
            reloaded = load_dnd5e(out_path, repo)
            self.assertIn("ID_TEST_SP_COMMAND", reloaded.always_prepared_spells)

    def test_02_spells_tab_excludes_always_prepared_and_cantrips_from_prepared_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, xml_dir = self._setup_repo(root)
            engine = RulesEngine(repo)
            arch_sel_key = engine.selection_key("ID_TEST_CLASS_CLERIC", "Archetype", "Divine Domain", 1, 0)

            win = MainWindow(
                repo,
                xml_dir,
                custom_dir=root / "custom",
                templates_dir=root / "templates",
                config=AppConfig(characters_dir=str(root / "chars")),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                # Cleric Lv 1 with WIS 16 (+3) -> max_prepared_spells = 4.
                # Even if always-prepared IDs (or cantrips) exist in state.prepared_spells, they must NOT count.
                win.state = CharacterState(
                    name="Elena",
                    ruleset="5e",
                    level=1,
                    classes=[ClassLevel("ID_TEST_CLASS_CLERIC", 1)],
                    selections={arch_sel_key: ["ID_TEST_ARCH_LIFE"]},
                    abilities={"strength": 10, "dexterity": 10, "constitution": 12, "intelligence": 10, "wisdom": 16, "charisma": 10},
                    known_spells=[
                        "ID_TEST_SP_SACRED_FLAME",
                        "ID_TEST_SP_GUIDING_BOLT",
                        "ID_TEST_SP_HEALING_WORD",
                        "ID_TEST_SP_COMMAND",
                        "ID_TEST_SP_BANE",
                        "ID_TEST_SP_DETECT_MAGIC",
                    ],
                    prepared_spells=[
                        "ID_TEST_SP_BLESS",
                        "ID_XPHB_SP_BLESS",
                        "ID_TEST_SP_CURE_WOUNDS",
                        "ID_TEST_SP_SACRED_FLAME",
                    ],
                )
                win._recalculate_and_refresh()

                limits_txt = win.lbl_spell_limits.text()
                self.assertIn("Prepared: 0 / 4", limits_txt)
                self.assertIn("Always Prepared: 4", limits_txt)

                # Always-prepared and cantrip checkboxes in tbl_spells must be checked & disabled
                row_by_id: dict[str, int] = {}
                for r in range(win.tbl_spells.rowCount()):
                    sid = win.tbl_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    row_by_id[sid] = r
                for ap_or_cantrip in ("ID_TEST_SP_BLESS", "ID_TEST_SP_CURE_WOUNDS", "ID_TEST_SP_SACRED_FLAME"):
                    chk = win.tbl_spells.cellWidget(row_by_id[ap_or_cantrip], 5)
                    self.assertIsInstance(chk, QCheckBox)
                    self.assertTrue(chk.isChecked())
                    self.assertFalse(chk.isEnabled())

                # User can prepare all 4 manual spells; 5th manual spell is blocked
                for sp_id in (
                    "ID_TEST_SP_GUIDING_BOLT",
                    "ID_TEST_SP_HEALING_WORD",
                    "ID_TEST_SP_COMMAND",
                    "ID_TEST_SP_BANE",
                ):
                    r = row_by_id[sp_id]
                    chk = win.tbl_spells.cellWidget(r, 5)
                    self.assertTrue(chk.isEnabled())
                    chk.setChecked(True)

                self.assertIn("Prepared: 4 / 4", win.lbl_spell_limits.text())

                r_extra = row_by_id["ID_TEST_SP_DETECT_MAGIC"]
                chk_extra = win.tbl_spells.cellWidget(r_extra, 5)
                with mock.patch("aurora_borealis.ui.tabs.spells_tab.QMessageBox.information") as m_info:
                    chk_extra.setChecked(True)
                    self.assertTrue(m_info.called)
                self.assertNotIn("ID_TEST_SP_DETECT_MAGIC", win.state.prepared_spells)

                # Overview tab must show 4 prepared (+4 always prepared), not 8 prepared
                ov_txt = win.lbl_ov_spellcasting.text()
                self.assertIn("4 prepared (+4 always prepared)", ov_txt)

                # Known/spellbook caster (Sorcerer Lv 1, max_known_spells=2) with always-prepared Bless:
                # Bless must not count against Spells Known/Book or block adding 2 normal spells.
                sorc_arch_key = engine.selection_key("ID_TEST_CLASS_SORCERER", "Archetype", "Sorcerous Origin", 1, 0)
                win.state = CharacterState(
                    name="Vex",
                    ruleset="5e",
                    level=1,
                    classes=[ClassLevel("ID_TEST_CLASS_SORCERER", 1)],
                    selections={sorc_arch_key: ["ID_TEST_ARCH_ABERRANT"]},
                    abilities={"strength": 8, "dexterity": 14, "constitution": 12, "intelligence": 10, "wisdom": 10, "charisma": 16},
                    known_spells=["ID_TEST_SP_DETECT_MAGIC"],
                )
                win._recalculate_and_refresh()
                self.assertIn("Spells Known/Book: 1 / 2", win.lbl_spell_limits.text())
            finally:
                win._dirty = False
                win.close()

    def test_03_playing_tab_and_level_up_wizard_enforce_manual_prepared_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, xml_dir = self._setup_repo(root)
            engine = RulesEngine(repo)
            arch_sel_key = engine.selection_key("ID_TEST_CLASS_CLERIC", "Archetype", "Divine Domain", 1, 0)

            win = MainWindow(
                repo,
                xml_dir,
                custom_dir=root / "custom",
                templates_dir=root / "templates",
                config=AppConfig(characters_dir=str(root / "chars")),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                # WIS 12 (+1) at Lv 1 -> max_prepared_spells = 2 (+4 always prepared)
                win.state = CharacterState(
                    name="Talia",
                    ruleset="5e",
                    level=1,
                    classes=[ClassLevel("ID_TEST_CLASS_CLERIC", 1)],
                    selections={arch_sel_key: ["ID_TEST_ARCH_LIFE"]},
                    abilities={"strength": 10, "dexterity": 10, "constitution": 12, "intelligence": 10, "wisdom": 12, "charisma": 10},
                    known_spells=[
                        "ID_TEST_SP_SACRED_FLAME",
                        "ID_TEST_SP_GUIDING_BOLT",
                        "ID_TEST_SP_HEALING_WORD",
                        "ID_TEST_SP_COMMAND",
                    ],
                    prepared_spells=["ID_TEST_SP_BLESS", "ID_TEST_SP_CURE_WOUNDS"],
                )
                win._recalculate_and_refresh()

                # Toggling an always-prepared or cantrip spell does nothing
                win._toggle_play_spell_prepared("ID_TEST_SP_SACRED_FLAME", True)
                self.assertNotIn("ID_TEST_SP_SACRED_FLAME", win.state.prepared_spells)

                # Preparing 2 manual spells succeeds, 3rd is rejected by limit
                win._toggle_play_spell_prepared("ID_TEST_SP_GUIDING_BOLT", True)
                win._toggle_play_spell_prepared("ID_TEST_SP_HEALING_WORD", True)
                self.assertIn("ID_TEST_SP_GUIDING_BOLT", win.state.prepared_spells)
                self.assertIn("ID_TEST_SP_HEALING_WORD", win.state.prepared_spells)

                win._toggle_play_spell_prepared("ID_TEST_SP_COMMAND", True)
                self.assertNotIn("ID_TEST_SP_COMMAND", win.state.prepared_spells)

                # Level-Up Wizard _wizard_spell_counts excludes always-prepared spells & cantrips
                dlg = LevelUpWizardDialog(win.state, repo, engine)
                try:
                    caster = dlg._active_target_caster()
                    self.assertIsNotNone(caster)
                    assert caster is not None
                    _c_cnt, k_cnt, p_cnt = dlg._wizard_spell_counts(caster)
                    self.assertEqual(k_cnt, 3)  # Guiding Bolt, Healing Word, Command (not Bless/Cure/Faerie/Shield)
                    self.assertEqual(p_cnt, 2)  # Guiding Bolt, Healing Word (not Bless/Cure)
                finally:
                    dlg.close()
            finally:
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
