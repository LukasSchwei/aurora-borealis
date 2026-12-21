"""Tests for startup loading optimization, Playing tab, and interactive Spellbook/Spell Tracking."""

from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QGridLayout, QPushButton

from aurora_borealis.config import AppConfig, load_config
from aurora_borealis.engine import RulesEngine
from aurora_borealis.loader import ContentRepository, _snapshot_cache_path
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.paths import get_assets_dir
from aurora_borealis.persistence import load_dnd5e, save_dnd5e
from aurora_borealis.ui.icons import build_app_icon, install_aurora_proxy_style, svg_icon, svg_pixmap
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.tabs.playing_tab import (
    _DIE_SVG_TEMPLATES,
    DiceRollerDialog,
    detect_primary_die_sides,
    die_icon_name,
    extract_first_dice_formula,
    roll_dice_expression,
)
from aurora_borealis.ui.ui_helpers import install_global_wheel_filter


def _write_sample_repo(base_dir: Path) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    xml = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Human" type="Race" source="PHB" id="ID_RACE_HUMAN">
    <supports>Humanoid</supports>
    <description><p>Versatile folk.</p></description>
    <setters><set name="speed">30</set></setters>
    <rules>
      <stat name="strength" value="1" />
      <stat name="constitution" value="1" />
      <stat name="intelligence" value="1" />
      <stat name="charisma" value="1" />
    </rules>
  </element>
  <element name="Wizard" type="Class" source="PHB" id="ID_CLASS_WIZARD">
    <supports>Arcane</supports>
    <setters>
      <set name="hd">d6</set>
    </setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true" allowRituals="true">
      <list>Wizard</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_WISDOM" level="1" />
      <grant type="Class Feature" id="ID_CF_ARCANE_BURST" level="1" />
    </rules>
  </element>
  <element name="Arcane Burst" type="Class Feature" source="PHB" id="ID_CF_ARCANE_BURST">
    <description><p>Release a pulse of arcane power dealing 2d8 force damage.</p></description>
    <sheet action="Action" usage="1/Short Rest">
      <description>Release a pulse of arcane power dealing 2d8 force damage.</description>
    </sheet>
  </element>
  <element name="Warlock" type="Class" source="PHB" id="ID_CLASS_WARLOCK">
    <supports>Pact</supports>
    <setters>
      <set name="hd">d8</set>
    </setters>
    <spellcasting name="Warlock" ability="Charisma" prepare="false" allowRituals="false">
      <list>Warlock</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_CHARISMA" level="1" />
    </rules>
  </element>
  <element name="Fire Bolt" type="Spell" source="PHB" id="ID_SPL_FIRE_BOLT">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">0</set>
      <set name="school">Evocation</set>
      <set name="time">1 action</set>
      <set name="range">120 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="hasVerbalComponent">true</set>
      <set name="hasSomaticComponent">true</set>
    </setters>
    <description><p>Make a ranged spell attack. On a hit, the target takes 1d10 fire damage.</p></description>
  </element>
  <element name="Magic Missile" type="Spell" source="PHB" id="ID_SPL_MAGIC_MISSILE">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Evocation</set>
      <set name="time">1 action</set>
      <set name="range">120 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="hasVerbalComponent">true</set>
      <set name="hasSomaticComponent">true</set>
    </setters>
    <description><p>Each dart deals 1d4+1 force damage.</p></description>
  </element>
  <element name="Detect Magic" type="Spell" source="PHB" id="ID_SPL_DETECT_MAGIC">
    <supports>Wizard, Warlock</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Divination</set>
      <set name="time">1 action</set>
      <set name="range">Self</set>
      <set name="duration">Concentration, up to 10 minutes</set>
      <set name="isRitual">true</set>
      <set name="isConcentration">true</set>
    </setters>
    <description><p>Sense magic within 30 feet.</p></description>
  </element>
  <element name="Hex" type="Spell" source="PHB" id="ID_SPL_HEX">
    <supports>Warlock</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Enchantment</set>
      <set name="time">1 bonus action</set>
      <set name="range">90 feet</set>
      <set name="duration">Concentration, up to 1 hour</set>
      <set name="isConcentration">true</set>
    </setters>
    <description><p>Deal an extra 1d6 necrotic damage.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="PHB" id="ID_SPL_FIREBALL">
    <supports>Wizard, Sorcerer</supports>
    <setters>
      <set name="level">3</set>
      <set name="school">Evocation</set>
      <set name="time">1 action</set>
      <set name="range">150 feet</set>
      <set name="duration">Instantaneous</set>
    </setters>
    <description><p>A target takes 8d6 fire damage on a failed save.</p></description>
  </element>
  <element name="Dagger" type="Weapon" source="PHB" id="ID_WPN_DAGGER">
    <setters>
      <set name="damage">1d4</set>
      <set name="damage_type">piercing</set>
      <set name="weight" lb="1">1 lb.</set>
    </setters>
    <description><p>A light finesse piercing blade.</p></description>
  </element>
  <element name="Staff of Fire" type="Magic Item" source="DMG" id="ID_MI_STAFF_OF_FIRE">
    <setters>
      <set name="rarity">Very Rare</set>
      <set name="attunement">true</set>
      <set name="weight" lb="4">4 lb.</set>
      <set name="cost" currency="gp">5000</set>
    </setters>
    <description><p>Spend 3 charges to cast Fireball dealing 8d6 fire damage.</p></description>
  </element>
</elements>
"""
    (base_dir / "core.xml").write_text(xml, encoding="utf-8")


class PlayingTabAndPerfTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        install_global_wheel_filter(cls.app)
        install_aurora_proxy_style(cls.app, "dark")

    def test_01_multi_dir_snapshot_cache_and_parallel_cold_load(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dir_a = root / "dir_a"
            dir_b = root / "dir_b"
            cache_dir = root / "cache"
            dir_a.mkdir()
            dir_b.mkdir()

            # 24 files to exercise parallel cold XML parsing path (>= 16 files)
            for idx in range(24):
                target = dir_a if idx < 18 else dir_b
                (target / f"item_{idx:02d}.xml").write_text(
                    f"""<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Sample {idx}" type="Spell" source="TestBook" id="ID_TEST_SPL_{idx}">
    <supports>Wizard</supports>
    <setters><set name="level">{idx % 5}</set><set name="school">Evocation</set></setters>
  </element>
</elements>""",
                    encoding="utf-8",
                )

            cold = ContentRepository()
            cold_cnt = cold.load_directories([dir_a, dir_b], cache_dir=cache_dir)
            self.assertEqual(cold_cnt, 24)
            snap_file = _snapshot_cache_path([dir_a, dir_b], cache_dir)
            self.assertTrue(snap_file.is_file())

            warm = ContentRepository()
            warm_cnt = warm.load_directories([dir_a, dir_b], cache_dir=cache_dir)
            self.assertEqual(warm_cnt, cold_cnt)
            self.assertEqual(set(warm.by_id.keys()), set(cold.by_id.keys()))
            self.assertEqual(warm._search_blobs, cold._search_blobs)
            self.assertEqual(warm._support_tokens, cold._support_tokens)
            self.assertEqual(warm.file_count, 24)

            # Corrupt snapshot safely falls back to directory caches / XML parse
            snap_file.write_bytes(b"corrupt")
            recovered = ContentRepository()
            self.assertEqual(recovered.load_directories([dir_a, dir_b], cache_dir=cache_dir), 24)

            # Editing an XML file invalidates snapshot cleanly
            edited = dir_b / "item_23.xml"
            edited.write_text(
                edited.read_text(encoding="utf-8").replace("Sample 23", "Sample 23 Edited"),
                encoding="utf-8",
            )
            st = edited.stat()
            os.utime(edited, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            reloaded = ContentRepository()
            reloaded.load_directories([dir_a, dir_b], cache_dir=cache_dir)
            self.assertEqual(reloaded.by_id["ID_TEST_SPL_23"].name, "Sample 23 Edited")

            # build_app_icon cached helper returns valid non-null icon
            ic1 = build_app_icon(get_assets_dir())
            ic2 = build_app_icon(get_assets_dir())
            self.assertFalse(ic1.isNull())
            self.assertFalse(ic2.isNull())

    def test_02_dice_helpers_extract_and_roll(self) -> None:
        rng = random.Random(42)
        res = roll_dice_expression("2d6+3", mode="normal", rng=rng)
        self.assertGreaterEqual(res["total"], 5)
        self.assertLessEqual(res["total"], 15)
        self.assertIsNone(res["raw_d20"])

        adv = roll_dice_expression("1d20+5", mode="adv", rng=random.Random(7))
        self.assertIn("Adv:", adv["detail"])

        self.assertEqual(extract_first_dice_formula("<p>Deals 8d6 fire damage.</p>"), "8d6")
        self.assertEqual(extract_first_dice_formula("<p>Deals 1d4 + 1 force.</p>"), "1d4+1")
        self.assertEqual(detect_primary_die_sides("2d6+4"), 6)
        self.assertEqual(detect_primary_die_sides("1d20+5"), 20)
        self.assertEqual(detect_primary_die_sides("1d8"), 8)
        self.assertEqual(detect_primary_die_sides("1d100"), 100)

        # True regular icosahedron d20 SVG template (2 polygons + 9 interior edge lines)
        self.assertEqual(_DIE_SVG_TEMPLATES[20].count("<polygon "), 2)
        self.assertEqual(_DIE_SVG_TEMPLATES[20].count("<line "), 9)

        # Actual polyhedral SVG files exist and render cleanly for d4, d6, d8, d10, d12, d20, d100 & dice
        self.assertEqual(die_icon_name("2d6+3"), "d6")
        self.assertEqual(die_icon_name(12), "d12")
        self.assertEqual(die_icon_name("1d100"), "d100")
        rendered_templates: set[str] = set()
        for sides in (4, 6, 8, 10, 12, 20, 100):
            icon_name = f"d{sides}"
            self.assertTrue((get_assets_dir() / "icons" / f"{icon_name}.svg").is_file())
            self.assertIn("<polygon ", _DIE_SVG_TEMPLATES[sides])
            rendered_templates.add(_DIE_SVG_TEMPLATES[sides])
            pix = svg_pixmap(icon_name, "#34d399", 24)
            self.assertFalse(pix.isNull(), f"svg_pixmap null for {icon_name}")
            ic = svg_icon(icon_name, "#34d399", 20)
            self.assertFalse(ic.isNull(), f"svg_icon null for {icon_name}")
        self.assertEqual(len(rendered_templates), 7)
        self.assertEqual(_DIE_SVG_TEMPLATES[100].count("<polygon "), 3)
        self.assertEqual(_DIE_SVG_TEMPLATES[100].count("<line "), 24)
        self.assertFalse(svg_icon("dice", "#eef0f3", 18).isNull())

        dlg = DiceRollerDialog(
            get_mode=lambda: "normal",
            set_mode=lambda _m: None,
            on_roll=lambda _l, _e: None,
        )
        try:
            from PySide6.QtWidgets import QPushButton

            quick_icons = {
                b.text(): (b.property("_aurora_icon_name"), b.icon().isNull())
                for b in dlg.findChildren(QPushButton)
                if b.text().startswith("d")
            }
            for sides in (4, 6, 8, 10, 12, 20, 100):
                self.assertEqual(quick_icons[f"d{sides}"], (f"d{sides}", False))
        finally:
            dlg.close()

        # Nat 20 & Nat 1 display raw unmodified d20 score (20 / 1) while preserving raw total
        class _FixedRng:
            def __init__(self, val: int) -> None:
                self._val = val

            def randint(self, _a: int, _b: int) -> int:
                return self._val

        nat20 = roll_dice_expression("1d20+5", mode="normal", rng=_FixedRng(20))
        self.assertEqual(nat20["nat"], "Nat 20!")
        self.assertEqual(nat20["total"], 25)
        self.assertEqual(nat20["display_total"], 20)
        self.assertEqual(nat20["raw_d20"], 20)
        self.assertEqual(nat20["display_detail"], "[20]")

        nat1 = roll_dice_expression("1d20+5", mode="normal", rng=_FixedRng(1))
        self.assertEqual(nat1["nat"], "Nat 1!")
        self.assertEqual(nat1["total"], 6)
        self.assertEqual(nat1["display_total"], 1)
        self.assertEqual(nat1["raw_d20"], 1)
        self.assertEqual(nat1["display_detail"], "[1]")

        norm = roll_dice_expression("1d20+5", mode="normal", rng=_FixedRng(12))
        self.assertEqual(norm["nat"], "")
        self.assertEqual(norm["display_total"], 17)
        self.assertEqual(norm["raw_d20"], 12)

    def test_03_playing_tab_hp_slots_casting_concentration_rests_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "elements"
            custom_dir = root / "custom"
            chars_dir = root / "chars"
            custom_dir.mkdir()
            chars_dir.mkdir()
            _write_sample_repo(data_dir)

            repo = ContentRepository()
            repo.load_directory(data_dir, cache_dir=root / "cache")
            cfg = AppConfig(characters_dir=str(chars_dir), auto_imported_official=True)
            win = MainWindow(
                repo=repo,
                data_dir=data_dir,
                custom_dir=custom_dir,
                config=cfg,
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                # 11 builder tabs with Playing at index 10 while preserving indices 0..9
                self.assertEqual(win.builder_tabs_stack.count(), 11)
                self.assertEqual(win.nav_buttons[10].text(), "Playing")

                # Wizard 5 / Warlock 2 multicaster for both regular + Pact Magic slot tracking
                win.state = CharacterState(
                    name="Lyra Playing",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_WIZARD", 5), ClassLevel("ID_CLASS_WARLOCK", 2)],
                    class_id="ID_CLASS_WIZARD",
                    level=7,
                    abilities={
                        "strength": 8,
                        "dexterity": 14,
                        "constitution": 14,
                        "intelligence": 16,
                        "wisdom": 12,
                        "charisma": 14,
                    },
                    known_spells=[
                        "ID_SPL_FIRE_BOLT",
                        "ID_SPL_MAGIC_MISSILE",
                        "ID_SPL_DETECT_MAGIC",
                        "ID_SPL_HEX",
                        "ID_SPL_FIREBALL",
                    ],
                    prepared_spells=["ID_SPL_MAGIC_MISSILE", "ID_SPL_FIREBALL"],
                    inventory=[
                        InventoryItem(
                            element_id="ID_WPN_DAGGER",
                            name="Dagger",
                            quantity=1,
                            equipped=True,
                            weight=1.0,
                            category="Weapon",
                            charges=0,
                            max_charges=0,
                        ),
                        InventoryItem(
                            element_id="ID_MI_STAFF_OF_FIRE",
                            name="Staff of Fire",
                            quantity=1,
                            equipped=True,
                            attuned=True,
                            weight=4.0,
                            category="Magic Item",
                            charges=5,
                            max_charges=5,
                        ),
                    ],
                )
                win._recalculate_and_refresh()
                win.show_builder()
                win._switch_builder_tab(10)
                self.assertEqual(win.builder_tabs_stack.currentIndex(), 10)
                # Sidebar auto-hides on Playing tab for maximum spellbook & description width
                self.assertTrue(win.sidebar_panel.isHidden())
                win._switch_builder_tab(0)
                self.assertFalse(win.sidebar_panel.isHidden())
                win._switch_builder_tab(10)

                # Side-by-side spellbook splitter & 3-column spell slot grid
                self.assertEqual(win.play_spell_splitter.orientation(), Qt.Orientation.Horizontal)
                self.assertIsInstance(win.play_slots_layout, QGridLayout)

                # Dice rolls trigger non-blocking floating popup with SVG animation & record in history
                win._roll_play_ability("intelligence")
                self.assertFalse(win.play_roll_popup.isHidden())
                self.assertFalse(win.play_roll_popup.dice_anim.isHidden())
                self.assertEqual(win.play_roll_popup.dice_anim._sides, 20)
                pix = win.play_roll_popup.dice_anim.grab()
                self.assertFalse(pix.isNull())
                self.assertIn("Intelligence Check", win.play_roll_popup.lbl_title.text())
                self.assertEqual(len(win._play_roll_history), 1)
                win.play_roll_popup.btn_close.click()
                self.assertTrue(win.play_roll_popup.isHidden())

                win._roll_play_skill("Arcana")
                self.assertFalse(win.play_roll_popup.isHidden())
                self.assertEqual(win.play_roll_popup.lbl_title.text(), "Arcana")

                # Nat 20 & Nat 1 popup shows unmodified score (20 gold / 1 red)
                class _ConstRng:
                    def __init__(self, val: int) -> None:
                        self._val = val

                    def randint(self, _a: int, _b: int) -> int:
                        return self._val

                win._roll_and_log("Test Attack", "1d20+5", rng=_ConstRng(20))
                self.assertEqual(win.play_roll_popup.lbl_total.text(), "20")
                self.assertEqual(win.play_roll_popup.property("nat"), "crit")
                self.assertEqual(win.play_roll_popup.lbl_total.property("nat"), "crit")
                self.assertEqual(win.play_roll_popup.dice_anim._color_hex, "#facc15")

                win._roll_and_log("Test Attack", "1d20+5", rng=_ConstRng(1))
                self.assertEqual(win.play_roll_popup.lbl_total.text(), "1")
                self.assertEqual(win.play_roll_popup.property("nat"), "fumble")
                self.assertEqual(win.play_roll_popup.lbl_total.property("nat"), "fumble")
                self.assertEqual(win.play_roll_popup.dice_anim._color_hex, "#f87171")

                # Normal d20 roll: total includes modifier (25), SVG face displays raw d20 score (17)
                win._roll_and_log("Test Attack", "1d20+8", rng=_ConstRng(17))
                self.assertEqual(win.play_roll_popup.lbl_total.text(), "25")
                self.assertEqual(win.play_roll_popup.dice_anim._final_value, 17)
                self.assertGreaterEqual(win.play_roll_popup.dice_anim._final_value, 1)
                self.assertLessEqual(win.play_roll_popup.dice_anim._final_value, 20)

                # Skill buttons are compact and fit inside table column/row without overflowing
                col_w = win.tbl_play_skills.columnWidth(2)
                row_h = win.tbl_play_skills.rowHeight(0)
                for sk_btn in win.play_skill_btns.values():
                    self.assertEqual(sk_btn.objectName(), "PlaySkillRollBtn")
                    self.assertLess(sk_btn.minimumWidth(), col_w)
                    self.assertLessEqual(sk_btn.sizeHint().height(), row_h)

                # Actions & Attacks sub-tab shows side-by-side Weapon / Action / Feature descriptions
                self.assertEqual(win.play_actions_splitter.orientation(), Qt.Orientation.Horizontal)
                self.assertGreaterEqual(win.tbl_play_weapons.rowCount(), 1)
                self.assertGreaterEqual(win.tbl_play_actions.rowCount(), 1)
                win._on_play_action_selected(0, 0)
                self.assertIn("Arcane Burst", win.lbl_play_action_title.text())
                self.assertIn("2d8", win.play_action_desc.toHtml())
                self.assertTrue(win.btn_play_action_use.isEnabled())
                win.btn_play_action_use.click()
                self.assertEqual(win.state.feature_uses.get("ID_CF_ARCANE_BURST"), 1)
                win.btn_play_action_roll_dice.click()
                self.assertEqual(win.play_roll_popup.dice_anim._sides, 8)
                self.assertEqual(win.btn_play_action_roll_dice.property("_aurora_icon_name"), "d8")
                self.assertEqual(win.play_roll_popup.btn_reroll.property("_aurora_icon_name"), "d8")

                win._on_play_weapon_selected(0, 0)
                self.assertIn("Dagger", win.lbl_play_action_title.text())
                self.assertTrue(win.btn_play_action_roll_dice.isEnabled())
                self.assertEqual(win.btn_play_action_roll_dice.property("_aurora_icon_name"), "d4")
                win.btn_play_action_roll_dice.click()
                self.assertFalse(win.play_roll_popup.isHidden())
                self.assertEqual(win.play_roll_popup.dice_anim._sides, 4)
                self.assertEqual(win.play_roll_popup.btn_reroll.property("_aurora_icon_name"), "d4")

                # Inventory & Magic Item description panel
                self.assertEqual(win.play_inventory_splitter.orientation(), Qt.Orientation.Horizontal)
                self.assertEqual(win.tbl_play_inventory.rowCount(), 2)
                win._on_play_inventory_selected(1, 0)
                self.assertIn("Staff of Fire", win.lbl_play_item_title.text())
                self.assertIn("Very Rare", win.lbl_play_item_sub.text())
                self.assertIn("8d6", win.play_item_desc.toHtml())
                self.assertTrue(win.btn_play_item_roll.isEnabled())
                self.assertEqual(win.btn_play_item_roll.property("_aurora_icon_name"), "d6")
                win.btn_play_item_roll.click()
                self.assertEqual(win.play_roll_popup.dice_anim._sides, 6)
                self.assertEqual(win.play_roll_popup.btn_reroll.property("_aurora_icon_name"), "d6")
                self.assertTrue(win.btn_play_item_use_charge.isEnabled())
                win.btn_play_item_use_charge.click()
                self.assertEqual(win.state.inventory[1].charges, 4)

                # Non-dice notice hides the animated die cleanly
                win.play_roll_popup.show_notice("Info", "Test notice")
                self.assertTrue(win.play_roll_popup.dice_anim.isHidden())

                max_hp = win.computed.max_hp
                self.assertGreater(max_hp, 20)
                self.assertEqual(win._effective_current_hp(), max_hp)

                # Temp HP + Damage absorption + Death Saves + Heal
                win.spn_play_temp_hp.setValue(5)
                self.assertEqual(win.state.temp_hp, 5)
                win._apply_play_damage(8)
                self.assertEqual(win.state.temp_hp, 0)
                self.assertEqual(win.state.current_hp, max_hp - 3)

                win._apply_play_damage(max_hp + 50)
                self.assertEqual(win.state.current_hp, 0)
                win.chk_play_ds_succ[0].setChecked(True)
                win.chk_play_ds_fail[0].setChecked(True)
                self.assertEqual(win.state.death_save_successes, 1)
                self.assertEqual(win.state.death_save_failures, 1)

                win._apply_play_heal(10)
                self.assertEqual(win.state.current_hp, 10)
                self.assertEqual(win.state.death_save_successes, 0)
                self.assertEqual(win.state.death_save_failures, 0)

                # Conditions & Inspiration
                win.btn_play_inspiration.click()
                self.assertTrue(win.state.heroic_inspiration)
                self.assertFalse(hasattr(win, "cmb_play_condition"))
                win._toggle_play_condition("Prone")
                self.assertIn("Prone", win.state.conditions)
                self.assertTrue(win.btn_play_buffs.text().startswith("Conditions ("))
                self.assertFalse(win.play_buffs_banner.isHidden())

                # Spellbook & Spell Tracking: Cantrip (0 slots), Ritual (0 slots), Leveled, Upcast, Pact, Concentration
                self.assertTrue(win._cast_spell_by_id("ID_SPL_FIRE_BOLT"))
                self.assertEqual(win.state.expended_spell_slots, {})

                # Ritual cast Detect Magic: sets concentration, spends 0 slots
                self.assertTrue(win._cast_spell_by_id("ID_SPL_DETECT_MAGIC", as_ritual=True))
                self.assertEqual(win.state.concentration_spell_id, "ID_SPL_DETECT_MAGIC")
                self.assertEqual(win.state.expended_spell_slots, {})
                self.assertFalse(win.play_conc_banner.isHidden())

                # Cast Fireball (Lv 3): spends Lv 3 slot and automatically rolls 8d6 spell damage
                self.assertTrue(win._cast_spell_by_id("ID_SPL_FIREBALL"))
                self.assertEqual(win.state.expended_spell_slots.get(3), 1)
                self.assertFalse(win.play_roll_popup.dice_anim.isHidden())
                self.assertEqual(win.play_roll_popup.dice_anim._sides, 6)
                self.assertIn("Fireball", win._play_roll_history[0])
                self.assertIn("8d6", win._play_roll_history[0])

                # Cast Hex using Pact Magic: replaces concentration and spends 1 Pact slot
                self.assertTrue(win._cast_spell_by_id("ID_SPL_HEX", use_pact=True))
                self.assertEqual(win.state.concentration_spell_id, "ID_SPL_HEX")
                self.assertEqual(win.state.expended_pact_slots, 1)

                # Upcast Magic Missile at Level 2
                self.assertTrue(win._cast_spell_by_id("ID_SPL_MAGIC_MISSILE", slot_level=2))
                self.assertEqual(win.state.expended_spell_slots.get(2), 1)

                # Per-spell note & custom tracker
                win._play_selected_spell_id = "ID_SPL_FIREBALL"
                win._refresh_play_spell_drawer()
                self.assertEqual(win.btn_play_roll_spell_dmg.property("_aurora_icon_name"), "d6")
                win.txt_play_spell_note.setText("DC 15 DEX save")
                self.assertEqual(win.state.spellbook_notes.get("ID_SPL_FIREBALL"), "DC 15 DEX save")

                win.txt_play_tracker_name.setText("Arcane Recovery")
                win.spn_play_tracker_max.setValue(2)
                win._add_play_custom_tracker()
                win._step_custom_tracker(0, 1)
                self.assertEqual(win.state.custom_trackers[0]["used"], 1)

                # Browse / Add Spells mode lists selectable spells and lets user add them directly
                win.state.known_spells.remove("ID_SPL_MAGIC_MISSILE")
                win._recalculate_and_refresh()
                win._set_play_spell_view_mode("catalog")
                self.assertGreaterEqual(win.tbl_play_spells.rowCount(), 4)
                win._quick_add_play_spell("ID_SPL_MAGIC_MISSILE")
                self.assertIn("ID_SPL_MAGIC_MISSILE", win.state.known_spells)
                self.assertIn("Magic Missile", win.lbl_play_spell_title.text())
                win._set_play_spell_view_mode("spellbook")

                # Short Rest default (short_rest_use_hit_dice=False) -> Half Max HP & clears temp HP
                win.state.current_hp = 5
                win.state.temp_hp = 12
                expected_half = max(1, max_hp // 2)
                healed_half = win._perform_short_rest()
                self.assertEqual(healed_half, expected_half)
                self.assertEqual(win.state.current_hp, min(max_hp, 5 + expected_half))
                self.assertEqual(win.state.temp_hp, 0)
                self.assertEqual(win.state.expended_pact_slots, 0)
                self.assertEqual(win.state.expended_spell_slots.get(3), 1)
                self.assertEqual(win.state.custom_trackers[0]["used"], 0)

                # Enabling Hit Dice Short Rest in Settings persists to config and enables Hit Dice mode
                win.settings_view.chk_short_rest_hit_dice.setChecked(True)
                self.assertTrue(win.config.short_rest_use_hit_dice)
                reloaded_cfg = load_config(root / "config.json")
                self.assertTrue(reloaded_cfg.short_rest_use_hit_dice)

                healed_hd = win._perform_short_rest(spend_hit_dice={"d8": 1}, rng=random.Random(1))
                self.assertGreaterEqual(healed_hd, 1)

                # Save & Load XML Round-trip before Long Rest
                save_path = chars_dir / "lyra_playing.dnd5e"
                save_dnd5e(win.state, repo, win.computed, save_path)
                loaded = load_dnd5e(save_path, repo)
                self.assertEqual(loaded.current_hp, win.state.current_hp)
                self.assertEqual(loaded.concentration_spell_id, "ID_SPL_HEX")
                self.assertEqual(loaded.expended_spell_slots.get(3), 1)
                self.assertEqual(loaded.expended_spell_slots.get(2), 1)
                self.assertEqual(loaded.conditions, ["Prone"])
                self.assertEqual(loaded.spellbook_notes.get("ID_SPL_FIREBALL"), "DC 15 DEX save")
                self.assertEqual(len(loaded.custom_trackers), 1)

                # Long Rest restores Full HP, clears all slots, concentration & hit dice
                win._perform_long_rest()
                self.assertEqual(win.state.current_hp, win.computed.max_hp)
                self.assertEqual(win.state.expended_spell_slots, {})
                self.assertEqual(win.state.expended_pact_slots, 0)
                self.assertEqual(win.state.concentration_spell_id, "")
                self.assertEqual(win.state.hit_dice_used, {})

                # Level 20 multicaster (Wizard 18 / Warlock 2): all 9 spell levels + Pact Magic stay on 1 single row and only square pips are level color-coded
                win.state.classes = [ClassLevel("ID_CLASS_WIZARD", 18), ClassLevel("ID_CLASS_WARLOCK", 2)]
                win.state.sync_from_classes()
                win._recalculate_and_refresh()
                self.assertEqual(len(win.computed.spellcasting.slots), 9)
                self.assertEqual(win.play_slots_layout.rowCount(), 1)
                self.assertLessEqual(win.play_slots_scroll.maximumHeight(), 68)
                self.assertGreaterEqual(win.play_spell_splitter.minimumHeight(), 260)
                from PySide6.QtWidgets import QFrame
                from aurora_borealis.ui.widgets.item_icons import SPELL_LEVEL_COLORS

                groups = [
                    w for w in win.play_slots_container.findChildren(QFrame)
                    if w.objectName() == "SpellSlotGroup"
                ]
                self.assertEqual(len(groups), 10)  # 9 regular + 1 Pact
                for grp in groups:
                    self.assertIsNone(grp.property("spell_level"))
                    pips = [b for b in grp.findChildren(QPushButton) if b.objectName() == "SpellSlotPip"]
                    self.assertTrue(pips)
                    for pip in pips:
                        lv = str(pip.property("spell_level") or "")
                        self.assertIn(lv, SPELL_LEVEL_COLORS)
            finally:
                win._dirty = False
                win.screen_stack.setCurrentWidget(win.select_view)
                win.close()
