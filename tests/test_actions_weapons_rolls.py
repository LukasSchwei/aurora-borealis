"""Regression tests for weapon range, damage type abbreviations, action filtering, and roll calculations."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from aurora_borealis.config import AppConfig
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import InventoryItem
from aurora_borealis.pdf_export import (
    _compute_weapon_attack_and_damage,
    abbreviate_damage_type,
    full_damage_type,
    weapon_range_text,
)
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.tabs.playing_tab import extract_first_dice_formula, roll_dice_expression

_APP = QApplication.instance() or QApplication(sys.argv)


_TEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Artificer" type="Class" source="TCE" id="ID_TEST_CLASS_ARTIFICER">
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Artificer" ability="Intelligence" prepare="true">
      <list>Artificer</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_SIMPLE_WEAPONS" level="1"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS" level="1"/>
      <grant type="Class Feature" id="ID_TEST_CF_SPELLCASTING" level="1"/>
      <grant type="Class Feature" id="ID_TEST_CF_TOOLS_OF_THE_TRADE" level="1"/>
      <grant type="Class Feature" id="ID_TEST_CF_GUARDIAN" level="3"/>
      <grant type="Class Feature" id="ID_TEST_CF_DEFENSIVE_FIELD" level="3"/>
      <grant type="Class Feature" id="ID_TEST_CF_FLASH_OF_GENIUS" level="7"/>
      <grant type="Racial Trait" id="ID_TEST_RT_DARKVISION" level="1"/>
      <grant type="Class Feature" id="ID_TEST_FS_ARCHERY" level="1"/>
    </rules>
  </element>

  <element name="Weapon Proficiency (Simple Weapons)" type="Proficiency" source="Core" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_SIMPLE_WEAPONS"/>
  <element name="Weapon Proficiency (Martial Weapons)" type="Proficiency" source="Core" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS"/>
  <element name="Archery" type="Class Feature" source="PHB" id="ID_TEST_FS_ARCHERY">
    <description><p>You gain a +2 bonus to attack rolls you make with ranged weapons.</p></description>
  </element>

  <element name="Spellcasting" type="Class Feature" source="TCE" id="ID_TEST_CF_SPELLCASTING">
    <sheet action="Special"/>
    <description><p>You have studied the workings of magic.</p></description>
  </element>
  <element name="Tools of the Trade" type="Class Feature" source="TCE" id="ID_TEST_CF_TOOLS_OF_THE_TRADE">
    <description><p>You gain tool proficiencies.</p></description>
  </element>
  <element name="Guardian" type="Class Feature" source="TCE" id="ID_TEST_CF_GUARDIAN">
    <sheet action="Special"><description>Armor model selector.</description></sheet>
    <description><p>You design your armor to be in the front line of conflict.</p></description>
  </element>
  <element name="Defensive Field" type="Class Feature" source="TCE" id="ID_TEST_CF_DEFENSIVE_FIELD">
    <sheet action="Bonus Action" usage="PB/Long Rest">
      <description>As a bonus action, gain 1d8 + your spellcasting ability modifier temporary hit points.</description>
    </sheet>
    <description><p>As a bonus action, gain 1d8 + your spellcasting ability modifier temporary hit points.</p></description>
  </element>
  <element name="Flash of Genius" type="Class Feature" source="TCE" id="ID_TEST_CF_FLASH_OF_GENIUS">
    <sheet action="Reaction" usage="INT/Long Rest">
      <description>When you or a creature within 30 feet makes a check or save, use your reaction to add your INT modifier.</description>
    </sheet>
    <description><p>Use your reaction to add your Intelligence modifier.</p></description>
  </element>
  <element name="Darkvision" type="Racial Trait" source="PHB" id="ID_TEST_RT_DARKVISION">
    <description><p>You can see in dim light within 60 feet.</p></description>
  </element>

  <element name="Light Crossbow" type="Weapon" source="PHB" id="ID_TEST_WPN_LCROSSBOW">
    <setters>
      <set name="category">Simple Ranged Weapons</set>
      <set name="damage" type="piercing">1d8</set>
      <set name="range">80/320</set>
      <set name="properties">Ammunition, Loading, Two-Handed</set>
    </setters>
  </element>
  <element name="Dagger" type="Weapon" source="PHB" id="ID_TEST_WPN_DAGGER">
    <setters>
      <set name="category">Simple Melee Weapons</set>
      <set name="damage" type="piercing">1d4</set>
      <set name="properties">Finesse, Light, Thrown (range 20/60)</set>
    </setters>
  </element>
  <element name="Halberd" type="Weapon" source="PHB" id="ID_TEST_WPN_HALBERD">
    <setters>
      <set name="category">Martial Melee Weapons</set>
      <set name="damage" type="slashing">1d10</set>
      <set name="properties">Heavy, Reach, Two-Handed</set>
    </setters>
  </element>
  <element name="Mace" type="Weapon" source="PHB" id="ID_TEST_WPN_MACE">
    <setters>
      <set name="category">Simple Melee Weapons</set>
      <set name="damage" type="bludgeoning">1d6+1</set>
    </setters>
  </element>
  <element name="Thunder Gauntlets" type="Weapon" source="TCE" id="ID_TEST_WPN_THUNDER_GAUNTLETS">
    <setters>
      <set name="category">Simple Melee Weapons</set>
      <set name="damage" type="thunder">1d8</set>
    </setters>
  </element>
</elements>
"""


def _load_repo(tmp_dir: Path) -> ContentRepository:
    (tmp_dir / "data.xml").write_text(_TEST_XML, encoding="utf-8")
    repo = ContentRepository()
    repo.load_directory(tmp_dir, use_cache=False)
    return repo


class ActionsWeaponsAndRollsTests(unittest.TestCase):
    def test_01_weapons_range_short_and_full_damage_types_and_roll_math(self) -> None:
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
            win.select_class_by_id("ID_TEST_CLASS_ARTIFICER")
            win.state.ruleset = "5.5e"
            win.state.level = 7
            win.state.abilities = {
                "strength": 10,
                "dexterity": 16,
                "constitution": 14,
                "intelligence": 18,
                "wisdom": 12,
                "charisma": 8,
            }
            win.state.inventory = [
                InventoryItem(element_id="ID_TEST_WPN_LCROSSBOW", name="Light Crossbow", equipped=True, category="Weapon"),
                InventoryItem(element_id="ID_TEST_WPN_DAGGER", name="Dagger", equipped=True, category="Weapon"),
                InventoryItem(element_id="ID_TEST_WPN_HALBERD", name="Halberd", equipped=True, category="Weapon"),
                InventoryItem(element_id="ID_TEST_WPN_MACE", name="Mace +1", equipped=True, category="Weapon", enchantment="Enhanced Weapon (+1)"),
                InventoryItem(element_id="ID_TEST_WPN_THUNDER_GAUNTLETS", name="Thunder Gauntlets", equipped=True, category="Weapon"),
            ]
            win._recalculate_and_refresh()
            _APP.processEvents()

            # Check helpers
            self.assertEqual(abbreviate_damage_type("pierc."), "P")
            self.assertEqual(abbreviate_damage_type("Slashing"), "S")
            self.assertEqual(abbreviate_damage_type("Bludgeoning"), "B")
            self.assertEqual(abbreviate_damage_type("Thunder"), "T")
            self.assertEqual(full_damage_type("pierc."), "Piercing")
            self.assertEqual(full_damage_type("T"), "Thunder")
            self.assertEqual(
                weapon_range_text(win.state.inventory[0], repo.get("ID_TEST_WPN_LCROSSBOW")),
                "80/320 ft",
            )
            self.assertEqual(
                weapon_range_text(win.state.inventory[1], repo.get("ID_TEST_WPN_DAGGER")),
                "5 ft (20/60)",
            )
            self.assertEqual(
                weapon_range_text(win.state.inventory[2], repo.get("ID_TEST_WPN_HALBERD")),
                "10 ft",
            )

            # Check Playing -> Weapons table (5 columns: Weapon, Range, Notes / Mastery, To Hit, Damage)
            self.assertEqual(win.tbl_play_weapons.columnCount(), 5)
            self.assertEqual(win.tbl_play_weapons.horizontalHeaderItem(1).text(), "Range")

            # Row 0: Light Crossbow -> DEX (+3) + PB (+3) + Archery (+2) = +8, damage 1d8+3 P
            self.assertEqual(win.tbl_play_weapons.item(0, 1).text(), "80/320 ft")
            self.assertEqual(win.tbl_play_weapons.cellWidget(0, 3).text(), "+8")
            self.assertEqual(win.tbl_play_weapons.cellWidget(0, 4).text(), "1d8+3 P")

            # Row 1: Dagger -> Finesse DEX (+3) + PB (+3) = +6, damage 1d4+3 P, Range 5 ft (20/60)
            self.assertEqual(win.tbl_play_weapons.item(1, 1).text(), "5 ft (20/60)")
            self.assertEqual(win.tbl_play_weapons.cellWidget(1, 3).text(), "+6")
            self.assertEqual(win.tbl_play_weapons.cellWidget(1, 4).text(), "1d4+3 P")

            # Row 2: Halberd -> Reach 10 ft, 1d10+0 -> "1d10 S"
            self.assertEqual(win.tbl_play_weapons.item(2, 1).text(), "10 ft")
            self.assertEqual(win.tbl_play_weapons.cellWidget(2, 4).text(), "1d10 S")

            # Row 3: Mace +1 -> Base 1d6+1 + STR(0) + Magic(+1) = "1d6+2 B" (no double "+1+1"!)
            self.assertEqual(win.tbl_play_weapons.item(3, 1).text(), "5 ft")
            self.assertEqual(win.tbl_play_weapons.cellWidget(3, 4).text(), "1d6+2 B")

            # Row 4: Thunder Gauntlets -> Uses INT (+4) for Armorer: abbreviated "T" in table, full "Thunder" in details
            self.assertEqual(win.tbl_play_weapons.cellWidget(4, 4).text(), "1d8+4 T")

            # Selecting Light Crossbow displays Range and FULL damage type ("Piercing") in detail view
            win._on_play_weapon_selected(0, 0)
            _APP.processEvents()
            self.assertIn("Range 80/320 ft", win.lbl_play_action_sub.text())
            self.assertIn("1d8+3 Piercing", win.lbl_play_action_sub.text())
            self.assertIn("Piercing", win.play_action_desc.toHtml())
            self.assertTrue(win.lbl_play_action_sub.text().endswith("1d8+3 Piercing"))

            # Actions filter hides Guardian/Spellcasting/Tools/Darkvision by default ("important")
            self.assertEqual(win.cmb_play_action_filter.currentData(), "important")
            shown_actions = [win.tbl_play_actions.item(r, 0).text() for r in range(win.tbl_play_actions.rowCount())]
            self.assertIn("Defensive Field", shown_actions)
            self.assertIn("Flash of Genius", shown_actions)
            self.assertNotIn("Guardian", shown_actions)
            self.assertNotIn("Spellcasting", shown_actions)
            self.assertNotIn("Tools of the Trade", shown_actions)
            self.assertNotIn("Darkvision", shown_actions)

            # Selecting Defensive Field resolves "1d8 + your spellcasting ability modifier" -> "1d8+4" (INT 18 = +4)
            def_row = shown_actions.index("Defensive Field")
            win._on_play_action_selected(def_row, 0)
            _APP.processEvents()
            self.assertEqual(win.btn_play_action_roll_dice.property("_formula"), "1d8+4")
            self.assertEqual(win.btn_play_action_roll_dice.text(), "Roll 1d8+4")

            # Switching filter to "all" still allows viewing all features including Guardian
            all_idx = win.cmb_play_action_filter.findData("all")
            win.cmb_play_action_filter.setCurrentIndex(all_idx)
            _APP.processEvents()
            all_actions = [win.tbl_play_actions.item(r, 0).text() for r in range(win.tbl_play_actions.rowCount())]
            self.assertIn("Guardian", all_actions)

            # Exhaustion subtracts penalty (-2 per level in 5.5e), never adds it
            win.state.exhaustion_level = 1
            win._recalculate_and_refresh()
            _APP.processEvents()
            # INT +4 with Exhaustion 1 (-2) = +2
            self.assertEqual(win.play_ab_btns["intelligence"].text(), "+2")
            # Spell Attack: INT(+4) + PB(+3) = +7; with Exhaustion 1 (-2) = +5
            self.assertIn("+5", win.btn_play_spell_attack.text())
            # Light Crossbow To Hit: +8 - 2 = +6
            self.assertEqual(win.tbl_play_weapons.cellWidget(0, 3).text(), "+6")

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_02_roll_dice_expression_handles_bare_plus_and_die_face(self) -> None:
        class _ConstRng:
            def __init__(self, val: int) -> None:
                self._val = val

            def randint(self, _a: int, _b: int) -> int:
                return self._val

        # "+5" typed in custom dice roller rolls 1d20+5
        res_plus = roll_dice_expression("+5", rng=_ConstRng(11))
        self.assertEqual(res_plus["expression"], "1d20+5")
        self.assertEqual(res_plus["total"], 16)
        self.assertEqual(res_plus["raw_d20"], 11)

        # Damage roll "1d8+3" tracks primary die roll separately from modified total
        res_dmg = roll_dice_expression("1d8+3", rng=_ConstRng(5))
        self.assertEqual(res_dmg["total"], 8)
        self.assertEqual(res_dmg["display_total"], 8)
        self.assertEqual(res_dmg["raw_primary_die"], 5)

        # Negative sign normalization
        res_minus = roll_dice_expression("1d20 + -2", rng=_ConstRng(10))
        self.assertEqual(res_minus["expression"], "1d20-2")
        self.assertEqual(res_minus["total"], 8)


if __name__ == "__main__":
    unittest.main()
