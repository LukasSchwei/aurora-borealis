"""Tests for automatic generation and UI browsing/usage of Spell Scrolls for all spells."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aurora_borealis.config import AppConfig
from aurora_borealis.loader import SPELL_SCROLL_ID_PREFIX, ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel
from aurora_borealis.ui.main_window import MainWindow


def _write_multi_edition_spell_repo(base_dir: Path) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    spells_xml = [
        """
  <element name="Human" type="Race" source="PHB" id="ID_RACE_HUMAN">
    <supports>Humanoid</supports>
    <setters><set name="speed">30</set></setters>
  </element>
  <element name="Wizard" type="Class" source="PHB" id="ID_CLASS_WIZARD">
    <supports>Arcane</supports>
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true" allowRituals="true">
      <list>Wizard</list>
    </spellcasting>
  </element>
  <element name="Spell Scroll of Shield" type="Magic Item" source="DMG" id="ID_DMG_SCROLL_SHIELD">
    <supports>Scroll</supports>
    <setters>
      <set name="category">Scroll</set>
      <set name="rarity">Common</set>
      <set name="consumable">true</set>
    </setters>
    <description><p>Explicit DMG spell scroll of Shield.</p></description>
  </element>
  <element name="Shield" type="Spell" source="PHB" id="ID_SPL_SHIELD_5E">
    <supports>Wizard</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Abjuration</set>
      <set name="time">1 Reaction</set>
      <set name="range">Self</set>
      <set name="duration">1 round</set>
      <set name="components">V, S</set>
    </setters>
    <description><p>An invisible barrier of magical force appears.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="PHB" id="ID_SPL_FIREBALL_5E">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">3</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">150 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S, M</set>
    </setters>
    <description><p>Each creature in a 20-foot-radius sphere takes 8d6 fire damage.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="XPHB" id="ID_SPL_FIREBALL_XPHB">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">3</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">150 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S, M</set>
    </setters>
    <description><p>2024 Fireball deals 8d6 fire damage.</p></description>
  </element>
  <element name="Meteor Swarm" type="Spell" source="PHB" id="ID_SPL_METEOR_9">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">9</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">1 mile</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S</set>
    </setters>
    <description><p>Deals 20d6 fire damage plus 20d6 bludgeoning damage.</p></description>
  </element>"""
    ]
    # Add 320 extra spells to verify Scrolls catalog displays all (>300) without truncation
    for idx in range(320):
        lvl = idx % 10
        spells_xml.append(
            f"""
  <element name="Arcane Spark {idx:03d}" type="Spell" source="HB" id="ID_SPL_BULK_{idx:03d}">
    <supports>Wizard</supports>
    <setters>
      <set name="level">{lvl}</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">60 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S</set>
    </setters>
    <description><p>Deals 1d6 force damage.</p></description>
  </element>"""
        )
    xml = "<?xml version='1.0' encoding='utf-8'?><elements>\n" + "\n".join(spells_xml) + "\n</elements>\n"
    (base_dir / "spells.xml").write_text(xml, encoding="utf-8")


class SpellScrollsTests(unittest.TestCase):
    """Verify every spell automatically generates a DMG/5.5e Spell Scroll."""

    def test_01_all_spells_generate_scrolls_respecting_editions_existing_scrolls_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "elements"
            cache_dir = root / "cache"
            _write_multi_edition_spell_repo(data_dir)

            cold = ContentRepository()
            cold.load_directories([data_dir], use_cache=True, cache_dir=cache_dir)

            # 5e Shield already has ID_DMG_SCROLL_SHIELD, so no duplicate synthetic scroll for it
            self.assertNotIn(f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_SHIELD_5E", cold.by_id)
            self.assertIn("ID_DMG_SCROLL_SHIELD", cold.by_id)

            # Level 3 Fireball (5e and 5.5e) & Level 9 Meteor Swarm get scrolls with proper stats
            fb_5e = cold.get(f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_FIREBALL_5E")
            self.assertIsNotNone(fb_5e)
            self.assertEqual(fb_5e.type, "Magic Item")
            self.assertEqual(fb_5e.name, "Spell Scroll: Fireball")
            self.assertEqual(fb_5e.setters.get("rarity"), "Uncommon")
            self.assertEqual(fb_5e.setters.get("save_dc"), "15")
            self.assertEqual(fb_5e.setters.get("attack_bonus"), "+7")
            self.assertEqual(fb_5e.setters.get("cost"), "300")
            self.assertEqual(fb_5e.setters.get("consumable"), "true")
            self.assertIn("8d6 fire damage", fb_5e.description_html)

            ms_9 = cold.get(f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_METEOR_9")
            self.assertIsNotNone(ms_9)
            self.assertEqual(ms_9.setters.get("rarity"), "Legendary")
            self.assertEqual(ms_9.setters.get("save_dc"), "19")
            self.assertEqual(ms_9.setters.get("attack_bonus"), "+11")
            self.assertEqual(ms_9.setters.get("cost"), "100000")

            # Every level 0..9 bulk spell has its generated Spell Scroll
            lvl0_scroll = cold.get(f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_BULK_000")
            self.assertIsNotNone(lvl0_scroll)
            self.assertEqual(lvl0_scroll.setters.get("rarity"), "Common")
            self.assertEqual(lvl0_scroll.setters.get("cost"), "30")

            # Edition filtering shows only the active edition's scrolls without duplicates
            scrolls_5e = cold.search("Fireball", ["Magic Item"], ruleset="5e")
            self.assertEqual([e.id for e in scrolls_5e], [f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_FIREBALL_5E"])
            scrolls_55e = cold.search("Fireball", ["Magic Item"], ruleset="5.5e")
            self.assertEqual([e.id for e in scrolls_55e], [f"{SPELL_SCROLL_ID_PREFIX}ID_SPL_FIREBALL_XPHB"])

            # Warm snapshot load matches cold keys identically
            warm = ContentRepository()
            warm.load_directories([data_dir], use_cache=True, cache_dir=cache_dir)
            self.assertEqual(set(warm.by_id.keys()), set(cold.by_id.keys()))

    def test_02_equipment_and_playing_tabs_show_all_scrolls_and_roll_spell_dice(self) -> None:
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "elements"
            custom_dir = root / "custom"
            chars_dir = root / "chars"
            custom_dir.mkdir()
            chars_dir.mkdir()
            _write_multi_edition_spell_repo(data_dir)
            repo = ContentRepository()
            repo.load_directory(data_dir, cache_dir=root / "cache")

            win = MainWindow(
                repo=repo,
                data_dir=data_dir,
                custom_dir=custom_dir,
                config=AppConfig(characters_dir=str(chars_dir), auto_imported_official=True),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                win.state = CharacterState(
                    name="Scroll Sage",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_WIZARD", 5)],
                    class_id="ID_CLASS_WIZARD",
                    level=5,
                )
                win._recalculate_and_refresh()
                win.show_builder()
                win._switch_builder_tab(7)  # Equipment tab

                win.cmb_equip_category.setCurrentText("Scrolls")
                app.processEvents()
                # More than 300 generated Spell Scrolls are displayed without 300-row truncation
                self.assertGreater(win.tbl_equip_catalog.rowCount(), 315)

                win.txt_equip_search.setText("Spell Scroll: Fireball")
                app.processEvents()
                self.assertEqual(win.tbl_equip_catalog.rowCount(), 1)
                win.tbl_equip_catalog.selectRow(0)
                win._add_selected_equipment()
                self.assertEqual(len(win.state.inventory), 1)
                self.assertEqual(win.state.inventory[0].name, "Spell Scroll: Fireball")

                # Playing Tab Inventory shows the '-1' consume button and extracts '8d6' for rolling
                win._switch_builder_tab(10)
                win.play_right_tabs.setCurrentWidget(win._play_inventory_tab_widget)
                app.processEvents()
                self.assertEqual(win.tbl_play_inventory.rowCount(), 1)
                self.assertIsNotNone(win.tbl_play_inventory.cellWidget(0, 4))
                win._on_play_inventory_selected(0, 0)
                self.assertTrue(win.btn_play_item_roll.isEnabled())
                self.assertEqual(win.btn_play_item_roll.text(), "Roll 8d6")
            finally:
                win.screen_stack.setCurrentIndex(0)
                win._dirty = False
                win.close()
