"""Tests for auto class starting equipment and catalog-style choice pickers with side details."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine
from aurora_borealis.equipment import STARTING_EQUIPMENT_NOTE_PREFIX
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import InventoryItem
from aurora_borealis.ui.level_up_wizard import LevelUpWizardDialog
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.widgets.catalog_selector import ChoiceCatalogCombo, ChoiceCatalogPanel

_APP = QApplication.instance() or QApplication(sys.argv)


_TEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Fighter" type="Class" source="Player's Handbook" id="ID_TEST_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <select type="Class Feature" name="Fighting Style" supports="Fighting Style" number="1" level="1"/>
      <select type="Archetype" name="Martial Archetype" supports="Martial Archetype" level="3"/>
    </rules>
  </element>
  <element name="Artificer" type="Class" source="Tasha’s Cauldron of Everything" id="ID_TEST_CLASS_ARTIFICER">
    <setters><set name="hd">d8</set></setters>
    <rules>
      <select type="Class Feature" name="Artificer Infusion (Level 2)" supports="Artificer Infusion" number="2" level="2"/>
    </rules>
  </element>
  <element name="Cleric" type="Class" source="Player's Handbook" id="ID_TEST_CLASS_CLERIC">
    <setters><set name="hd">d8</set></setters>
  </element>

  <element name="Defense" type="Class Feature" source="Player's Handbook" id="ID_TEST_FS_DEFENSE">
    <supports>Fighting Style</supports>
    <description><p>While wearing armor, you gain a +1 bonus to AC.</p></description>
  </element>
  <element name="Dueling" type="Class Feature" source="Player's Handbook" id="ID_TEST_FS_DUELING">
    <supports>Fighting Style</supports>
    <description><p>When wielding a melee weapon in one hand, gain +2 damage.</p></description>
  </element>
  <element name="Archery" type="Class Feature" source="Player's Handbook" id="ID_TEST_FS_ARCHERY">
    <supports>Fighting Style</supports>
    <description><p>You gain a +2 bonus to attack rolls you make with ranged weapons.</p></description>
  </element>

  <element name="Champion" type="Archetype" source="Player's Handbook" id="ID_TEST_ARCH_CHAMPION">
    <supports>Martial Archetype</supports>
    <description><p>Improved Critical on 19-20.</p></description>
  </element>
  <element name="Battle Master" type="Archetype" source="Player's Handbook" id="ID_TEST_ARCH_BM">
    <supports>Martial Archetype</supports>
    <description><p>Learn combat maneuvers and superiority dice.</p></description>
  </element>

  <element name="Enhanced Defense" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_TEST_INF_ENH_DEF">
    <supports>Artificer Infusion</supports>
    <description><p>A creature gains a +1 bonus to AC while wearing the infused armor or shield.</p></description>
  </element>

  <element name="Chain Mail" type="Armor" source="Player's Handbook" id="ID_TEST_ARM_CHAIN">
    <setters><set name="armor">Heavy</set><set name="armorClass">16</set><set name="weight" lb="55">55 lb.</set></setters>
  </element>
  <element name="Studded Leather Armor" type="Armor" source="Player's Handbook" id="ID_TEST_ARM_STUDDED">
    <setters><set name="armor">Light</set><set name="armorClass">12</set><set name="weight" lb="13">13 lb.</set></setters>
  </element>
  <element name="Shield" type="Armor" source="Player's Handbook" id="ID_TEST_ARM_SHIELD">
    <setters><set name="armor">Shield</set><set name="weight" lb="6">6 lb.</set></setters>
  </element>
  <element name="Longsword" type="Weapon" source="Player's Handbook" id="ID_TEST_WPN_LONGSWORD">
    <setters><set name="damage">1d8</set><set name="damage_type">slashing</set><set name="weight" lb="3">3 lb.</set></setters>
  </element>
  <element name="Light Crossbow" type="Weapon" source="Player's Handbook" id="ID_TEST_WPN_LCROSSBOW">
    <setters><set name="damage">1d8</set><set name="damage_type">piercing</set><set name="weight" lb="5">5 lb.</set></setters>
  </element>
  <element name="Dagger" type="Weapon" source="Player's Handbook" id="ID_TEST_WPN_DAGGER">
    <setters><set name="damage">1d4</set><set name="damage_type">piercing</set><set name="weight" lb="1">1 lb.</set></setters>
  </element>
  <element name="Thieves' Tools" type="Item" source="Player's Handbook" id="ID_TEST_ITEM_THIEVES">
    <setters><set name="weight" lb="1">1 lb.</set></setters>
  </element>
</elements>
"""


def _load_repo(tmp_dir: Path) -> ContentRepository:
    (tmp_dir / "data.xml").write_text(_TEST_XML, encoding="utf-8")
    repo = ContentRepository()
    repo.load_directory(tmp_dir, use_cache=False)
    return repo


class StartingEquipAndChoicePickerTests(unittest.TestCase):
    def test_01_auto_starting_equipment_on_class_select_switch_clear_and_multiclass(self) -> None:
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

            # Manual item added before class selection must survive class changes
            win.state.inventory.append(
                InventoryItem(element_id="ID_MANUAL_POTION", name="Potion of Healing", quantity=2, custom=True)
            )

            # Select Fighter -> adds Fighter starting equipment AND default Fighter package gold (11 gp)
            win.select_class_by_id("ID_TEST_CLASS_FIGHTER")
            inv_names = {it.name for it in win.state.inventory}
            self.assertIn("Chain Mail", inv_names)
            self.assertIn("Shield", inv_names)
            self.assertIn("Longsword", inv_names)
            self.assertIn("Dungeoneer's Pack", inv_names)
            self.assertIn("Potion of Healing", inv_names)
            self.assertEqual(win.state.currency.get("gp"), 11)
            fighter_auto = [it for it in win.state.inventory if it.notes == f"{STARTING_EQUIPMENT_NOTE_PREFIX}Fighter)"]
            self.assertGreaterEqual(len(fighter_auto), 5)

            # Opening Dungeoneer's Pack in Equipment tab unpacks its contents into Backpack & removes pack
            pack_row = next(
                r for r in range(win.tbl_inventory.rowCount())
                if win.tbl_inventory.item(r, 0).text() == "Dungeoneer's Pack"
            )
            win.tbl_inventory.selectRow(pack_row)
            win._on_inventory_preview(pack_row, 0)
            self.assertFalse(win.btn_open_pack.isHidden())
            self.assertIn("Crowbar", win.equip_desc_browser.toHtml())
            win._open_selected_inventory_pack()
            inv_after_open = {it.name for it in win.state.inventory}
            self.assertNotIn("Dungeoneer's Pack", inv_after_open)
            self.assertIn("Crowbar", inv_after_open)
            self.assertIn("Torch", inv_after_open)
            self.assertIn("Hempen Rope (50 feet)", inv_after_open)

            # Re-selecting same class or adding a multiclass does NOT duplicate or add secondary class gear
            count_before = len(win.state.inventory)
            win.select_class_by_id("ID_TEST_CLASS_FIGHTER")
            self.assertEqual(len(win.state.inventory), count_before)
            win.add_multiclass("ID_TEST_CLASS_CLERIC", 1)
            self.assertEqual(len(win.state.inventory), count_before)

            # Switching primary class Fighter -> Artificer swaps auto-added starting gear & starting gp cleanly
            win.select_class_by_id("ID_TEST_CLASS_ARTIFICER")
            inv_names_art = {it.name for it in win.state.inventory}
            self.assertIn("Studded Leather Armor", inv_names_art)
            self.assertIn("Thieves' Tools", inv_names_art)
            self.assertIn("Potion of Healing", inv_names_art)
            self.assertNotIn("Chain Mail", inv_names_art)
            self.assertNotIn("Longsword", inv_names_art)
            self.assertEqual(win.state.currency.get("gp"), 16)

            # Clearing class removes auto-added starting gear & class gold while keeping manual & unpacked items
            win.select_class_by_id("")
            remaining_names = {it.name for it in win.state.inventory}
            self.assertIn("Potion of Healing", remaining_names)
            self.assertIn("Crowbar", remaining_names)
            self.assertNotIn("Thieves' Tools", remaining_names)
            self.assertEqual(win.state.currency.get("gp"), 0)

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_02_catalog_choice_picker_side_details_and_collapse_in_choices_and_class_tabs(self) -> None:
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
            win.select_class_by_id("ID_TEST_CLASS_FIGHTER")
            win.spn_level.setValue(3)
            _APP.processEvents()

            combos = win.selections_container.findChildren(ChoiceCatalogCombo)
            panels = win.selections_container.findChildren(ChoiceCatalogPanel)
            self.assertEqual(len(combos), 2)
            self.assertEqual(len(panels), 2)
            self.assertFalse(panels[0].is_expanded())
            self.assertFalse(panels[1].is_expanded())

            # Clicking/opening the first choice dropdown reveals its catalog panel
            combos[0].showPopup()
            _APP.processEvents()
            self.assertTrue(panels[0].is_expanded())
            self.assertEqual(panels[0].lst_options.count(), 3)

            # Filtering live in the search box
            panels[0].txt_search.setText("Duel")
            _APP.processEvents()
            self.assertEqual(panels[0].lst_options.count(), 1)
            self.assertEqual(panels[0].lst_options.item(0).text(), "Dueling")

            # Highlighting an option updates side Details browser WITHOUT closing the panel
            panels[0].lst_options.setCurrentRow(0)
            _APP.processEvents()
            self.assertTrue(panels[0].is_expanded())
            self.assertIn("Dueling", win.choice_desc_browser.toHtml())
            self.assertIn("+2 damage", win.choice_desc_browser.toHtml())

            # Opening second choice picker closes the first automatically
            combos[1].showPopup()
            _APP.processEvents()
            self.assertFalse(panels[0].is_expanded())
            self.assertTrue(panels[1].is_expanded())
            self.assertIn("Battle Master", win.choice_desc_browser.toHtml())

            # Clicking Select applies choice and hides the dropdown panel
            panels[1].btn_select.click()
            _APP.processEvents()
            self.assertTrue(
                any(
                    "ID_TEST_ARCH_BM" in vals or "ID_TEST_ARCH_CHAMPION" in vals
                    for vals in win.state.selections.values()
                )
            )
            for pnl in win.selections_container.findChildren(ChoiceCatalogPanel):
                self.assertFalse(pnl.is_expanded())

            # Class tab scoped choices also preview into tab_class.desc_browser and collapse on select
            cls_combos = win.tab_class.choices_container.findChildren(ChoiceCatalogCombo)
            cls_panels = win.tab_class.choices_container.findChildren(ChoiceCatalogPanel)
            self.assertEqual(len(cls_combos), 2)
            cls_combos[0].showPopup()
            _APP.processEvents()
            self.assertTrue(cls_panels[0].is_expanded())
            for r in range(cls_panels[0].lst_options.count()):
                if cls_panels[0].lst_options.item(r).text() == "Archery":
                    cls_panels[0].lst_options.setCurrentRow(r)
                    break
            _APP.processEvents()
            self.assertIn("Archery", win.tab_class.desc_browser.toHtml())
            self.assertIn("ranged weapons", win.tab_class.desc_browser.toHtml())
            cls_panels[0].btn_select.click()
            _APP.processEvents()
            for pnl in win.tab_class.choices_container.findChildren(ChoiceCatalogPanel):
                self.assertFalse(pnl.is_expanded())
            self.assertTrue(any(e.id == "ID_TEST_FS_ARCHERY" for e in win.computed.granted_elements))

            # Clear button clears selection and keeps panel collapsed
            cls_combos_after = win.tab_class.choices_container.findChildren(ChoiceCatalogCombo)
            cls_panels_after = win.tab_class.choices_container.findChildren(ChoiceCatalogPanel)
            cls_combos_after[0].showPopup()
            _APP.processEvents()
            self.assertTrue(cls_panels_after[0].is_expanded())
            cls_panels_after[0].btn_clear.click()
            _APP.processEvents()
            self.assertFalse(any(e.id == "ID_TEST_FS_ARCHERY" for e in win.computed.granted_elements))
            for pnl in win.tab_class.choices_container.findChildren(ChoiceCatalogPanel):
                self.assertFalse(pnl.is_expanded())

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_03_level_up_wizard_choice_picker_side_details_and_collapse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            repo = _load_repo(p)
            eng = RulesEngine(repo)
            from aurora_borealis.models import CharacterState, ClassLevel

            st = CharacterState(name="Val", classes=[ClassLevel("ID_TEST_CLASS_FIGHTER", 2)])
            st.sync_from_classes()
            wiz = LevelUpWizardDialog(st, repo, eng)
            _APP.processEvents()

            wiz_combos = wiz.choices_host.findChildren(ChoiceCatalogCombo)
            wiz_panels = wiz.choices_host.findChildren(ChoiceCatalogPanel)
            self.assertGreaterEqual(len(wiz_combos), 1)
            self.assertFalse(wiz_panels[0].is_expanded())

            wiz_combos[0].showPopup()
            _APP.processEvents()
            self.assertTrue(wiz_panels[0].is_expanded())
            self.assertTrue(
                "Battle Master" in wiz.feat_desc_browser.toHtml()
                or "Champion" in wiz.feat_desc_browser.toHtml()
                or "Fighting Style" in wiz.feat_desc_browser.toHtml()
                or "Defense" in wiz.feat_desc_browser.toHtml()
                or "Archery" in wiz.feat_desc_browser.toHtml()
            )
            wiz_panels[0].btn_select.click()
            _APP.processEvents()
            for pnl in wiz.choices_host.findChildren(ChoiceCatalogPanel):
                self.assertFalse(pnl.is_expanded())
            wiz.close()


if __name__ == "__main__":
    unittest.main()
