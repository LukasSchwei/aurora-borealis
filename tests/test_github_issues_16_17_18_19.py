"""Regression tests for GitHub issues #16, #17, #18, and #19."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from aurora_borealis.companions import (
    CompanionState,
    _build_companion_field_map,
    compute_companion_stats,
    create_companion_from_template,
    load_dndcomp,
    render_companion_sheet_html,
    save_dndcomp,
)
from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine
from aurora_borealis.fivetools_importer import import_5etools_directory
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.pdf_export import _compute_weapon_attack_and_damage
from aurora_borealis.ui.companion_view import CompanionEditorView
from aurora_borealis.ui.main_window import MainWindow

_APP = QApplication.instance() or QApplication(sys.argv)


class GitHubIssues16To19Tests(unittest.TestCase):
    def test_issue_19_companion_damage_resistance_roundtrip_render_pdf_and_ui(self) -> None:
        comp = create_companion_from_template("drake")
        comp.damage_resistances = "Fire, Cold"

        as_dict = comp.to_dict()
        self.assertEqual(as_dict["damage_resistances"], "Fire, Cold")
        restored = CompanionState.from_dict(as_dict)
        self.assertEqual(restored.damage_resistances, "Fire, Cold")

        with tempfile.TemporaryDirectory() as tmp:
            dndcomp_path = Path(tmp) / "drake.dndcomp"
            save_dndcomp(comp, dndcomp_path)
            loaded = load_dndcomp(dndcomp_path)
            self.assertEqual(loaded.damage_resistances, "Fire, Cold")

        html_out = render_companion_sheet_html(comp)
        self.assertIn("Damage Resistances:", html_out)
        self.assertIn("Fire, Cold", html_out)

        _text_vals, checked_set, _da, _ff = _build_companion_field_map(comp)
        # Fire is row 4 in _COMPANION_DAMAGE_LEFT, Cold is row 3; column 1 = Resistance
        self.assertIn("Check Box38.4.1", checked_set)
        self.assertIn("Check Box38.3.1", checked_set)

        # Backward compatibility: resistance clause inside damage_immunities still maps to Resistance column
        compat_comp = create_companion_from_template("steel_defender")
        compat_comp.damage_immunities = "poison; resistance: fire; vulnerability: lightning"
        _t2, checked2, _da2, _ff2 = _build_companion_field_map(compat_comp)
        self.assertIn("Check Box38.5.0", checked2)
        self.assertIn("Check Box38.4.1", checked2)
        self.assertIn("Check Box39.3.2", checked2)

        view = CompanionEditorView()
        try:
            view.load_companion(create_companion_from_template("custom"))
            view.txt_dmg_res.setText("Acid, Lightning")
            self.assertEqual(view.comp.damage_resistances, "Acid, Lightning")
            self.assertIn("Acid, Lightning", view.sheet_browser.toHtml())
        finally:
            view.close()

    def test_issue_18_companion_max_hp_is_editable_for_custom_and_scaled_companions(self) -> None:
        custom_comp = create_companion_from_template("custom")
        self.assertFalse(custom_comp.scale_with_owner)
        custom_comp.max_hp = 42
        self.assertEqual(compute_companion_stats(custom_comp)["max_hp"], 42)

        unknown_comp = create_companion_from_template("wolf_companion")
        self.assertEqual(unknown_comp.template_key, "custom")
        self.assertFalse(unknown_comp.scale_with_owner)

        view = CompanionEditorView()
        try:
            view.load_companion(custom_comp)
            self.assertTrue(view.spn_max_hp.isEnabled())
            view.spn_max_hp.setValue(55)
            self.assertEqual(view.comp.max_hp, 55)
            self.assertEqual(view.lbl_hp.text(), "55")
            self.assertEqual(view.hp_bar.maximum(), 55)
            self.assertIn("/ 55", view.sheet_browser.toHtml())

            # Scaling companion also permits editing Max HP directly and preserves current scaled AC
            owner = CharacterState(name="Lyra", level=5)
            beast = create_companion_from_template("beast_land", owner_state=owner)
            beast.owner_proficiency = 3
            view.load_companion(beast)
            self.assertTrue(view.chk_scale.isChecked())
            self.assertTrue(view.spn_max_hp.isEnabled())
            scaled_ac = compute_companion_stats(beast)["ac"]
            view.spn_max_hp.setValue(64)
            self.assertFalse(view.chk_scale.isChecked())
            self.assertFalse(view.comp.scale_with_owner)
            self.assertEqual(view.comp.max_hp, 64)
            self.assertEqual(view.comp.ac, scaled_ac)
            self.assertEqual(view.lbl_hp.text(), "64")

            with tempfile.TemporaryDirectory() as tmp:
                out_file = Path(tmp) / "beast.dndcomp"
                view.current_file = out_file
                self.assertTrue(view.save_companion())
                reloaded = load_dndcomp(out_file)
                self.assertFalse(reloaded.scale_with_owner)
                self.assertEqual(reloaded.max_hp, 64)

            # Re-enabling owner scaling restores template scaling
            view.chk_scale.setChecked(True)
            self.assertTrue(view.comp.scale_with_owner)
            self.assertEqual(view.comp.max_hp, 30)  # 5 + 5*5
            self.assertEqual(view.lbl_hp.text(), "30")
        finally:
            view.close()

    def test_issue_17_magic_item_buffs_and_inventory_item_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_dir = root / "elements"
            xml_dir.mkdir()
            (xml_dir / "content.xml").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Druid" type="Class" source="Player's Handbook" id="ID_WOTC_PHB_CLASS_DRUID">
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Druid" ability="Wisdom" prepare="true">
      <list>Druid</list>
    </spellcasting>
  </element>
  <element name="Wizard" type="Class" source="Player's Handbook" id="ID_WOTC_PHB_CLASS_WIZARD">
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true">
      <list>Wizard</list>
    </spellcasting>
  </element>
  <element name="Amulet of Health" type="Magic Item" source="Dungeon Master's Guide" id="ID_WOTC_DMG_ITEM_AMULET_OF_HEALTH">
    <setters><set name="rarity">Rare</set><set name="attunement">true</set></setters>
    <description><p>Your Constitution score is 19 while you wear this amulet.</p></description>
  </element>
  <element name="Belt of Storm Giant Strength" type="Magic Item" source="Dungeon Master's Guide" id="ID_WOTC_DMG_ITEM_BELT_STORM">
    <setters><set name="rarity">Legendary</set><set name="attunement">true</set></setters>
    <description><p>While wearing this belt, your Strength score changes to 29.</p></description>
    <rules>
      <stat name="strength:score:set" value="29" bonus="base"/>
    </rules>
  </element>
  <element name="Moon Sickle, +2" type="Magic Item" source="Tasha's Cauldron of Everything" id="ID_WOTC_TCE_ITEM_MOON_SICKLE_2">
    <setters>
      <set name="rarity">Rare</set>
      <set name="attunement">true</set>
      <set name="damage" type="Slashing">1d4</set>
      <set name="enhancement">2</set>
    </setters>
    <description><p>You gain a +2 bonus to spell attack rolls and the saving throw DCs of your druid and ranger spells.</p></description>
  </element>
  <element name="Wand of the War Mage, +2" type="Magic Item" source="Dungeon Master's Guide" id="ID_WOTC_DMG_ITEM_WAND_WAR_MAGE_2">
    <setters><set name="rarity">Rare</set><set name="attunement">true</set></setters>
    <description><p>While holding this wand, you gain a +2 bonus to spell attack rolls.</p></description>
  </element>
  <element name="Cloak of Protection" type="Magic Item" source="Dungeon Master's Guide" id="ID_WOTC_DMG_ITEM_CLOAK_OF_PROTECTION">
    <setters><set name="rarity">Uncommon</set><set name="attunement">true</set></setters>
    <description><p>You gain a +1 bonus to AC and saving throws while you wear this cloak.</p></description>
  </element>
</elements>
""",
                encoding="utf-8",
            )

            # Also verify 5e.tools importer emits structured rules for Amulet of Health & Moon Sickle
            ft_dir = root / "5etools"
            ft_dir.mkdir()
            (ft_dir / "items.json").write_text(
                json.dumps(
                    {
                        "item": [
                            {
                                "name": "Amulet of Health (5etools)",
                                "source": "DMG",
                                "rarity": "rare",
                                "reqAttune": True,
                                "ability": {"static": {"con": 19}},
                                "entries": ["Your Constitution score is 19 while you wear this amulet."],
                            },
                            {
                                "name": "Moon Sickle, +2 (5etools)",
                                "source": "TCE",
                                "rarity": "rare",
                                "reqAttune": "by a druid or ranger",
                                "weapon": True,
                                "dmg1": "1d4",
                                "dmgType": "S",
                                "bonusWeapon": "+2",
                                "bonusSpellAttack": "+2",
                                "bonusSpellSaveDc": "+2",
                                "entries": [
                                    "You gain a +2 bonus to spell attack rolls and the saving throw DCs of your druid and ranger spells."
                                ],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            custom_dir = root / "custom"
            import_5etools_directory(ft_dir, custom_dir)

            repo = ContentRepository()
            repo.load_directories([xml_dir, custom_dir])
            engine = RulesEngine(repo)

            base_state = CharacterState(
                name="Sylva",
                level=5,
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_DRUID", 5)],
                abilities={
                    "strength": 10,
                    "dexterity": 14,
                    "constitution": 10,
                    "intelligence": 12,
                    "wisdom": 16,  # +3 mod, PB +3 -> DC 14, Atk +6
                    "charisma": 8,
                },
            )
            comp_base = engine.evaluate(base_state)
            self.assertEqual(comp_base.ability_totals["constitution"], 10)
            self.assertEqual(comp_base.spellcasting.save_dc, 14)
            self.assertEqual(comp_base.spellcasting.attack_bonus, 6)
            self.assertEqual(comp_base.armor_class, 12)

            # Unequipped & unattuned items do NOT apply buffs
            inactive_state = CharacterState(
                name="Sylva",
                level=5,
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_DRUID", 5)],
                abilities=dict(base_state.abilities),
                inventory=[
                    InventoryItem("ID_WOTC_DMG_ITEM_AMULET_OF_HEALTH", "Amulet of Health", equipped=False, attuned=False),
                    InventoryItem("ID_WOTC_TCE_ITEM_MOON_SICKLE_2", "Moon Sickle, +2", equipped=False, attuned=False),
                ],
            )
            comp_inactive = engine.evaluate(inactive_state)
            self.assertEqual(comp_inactive.ability_totals["constitution"], 10)
            self.assertEqual(comp_inactive.spellcasting.save_dc, 14)

            # Attuned / Equipped Amulet of Health, Moon Sickle +2, Cloak of Protection, Belt of Storm Giant Strength
            buffed_state = CharacterState(
                name="Sylva",
                level=5,
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_DRUID", 5)],
                abilities=dict(base_state.abilities),
                inventory=[
                    InventoryItem("ID_WOTC_DMG_ITEM_AMULET_OF_HEALTH", "Amulet of Health", equipped=True, attuned=True, category="Magic Item"),
                    InventoryItem("ID_WOTC_TCE_ITEM_MOON_SICKLE_2", "Moon Sickle, +2", equipped=True, attuned=True, category="Magic Item"),
                    InventoryItem("ID_WOTC_DMG_ITEM_CLOAK_OF_PROTECTION", "Cloak of Protection", equipped=True, attuned=True, category="Magic Item"),
                    InventoryItem("ID_WOTC_DMG_ITEM_BELT_STORM", "Belt of Storm Giant Strength", equipped=True, attuned=True, category="Magic Item"),
                ],
            )
            comp_buffed = engine.evaluate(buffed_state)
            self.assertEqual(comp_buffed.ability_totals["constitution"], 19)
            self.assertEqual(comp_buffed.ability_modifiers["constitution"], 4)
            self.assertEqual(comp_buffed.max_hp, comp_base.max_hp + 20)  # +4 CON mod * 5 levels
            self.assertEqual(comp_buffed.ability_totals["strength"], 29)  # Bypasses 20 cap cleanly
            self.assertEqual(comp_buffed.spellcasting.save_dc, 16)  # 8 + 3 + 3 + 2
            self.assertEqual(comp_buffed.spellcasting.attack_bonus, 8)  # 3 + 3 + 2
            self.assertEqual(comp_buffed.armor_class, 13)  # 10 + 2 DEX + 1 Cloak
            self.assertEqual(comp_buffed.saving_throws["constitution"].bonus, 5)  # +4 CON + 1 Cloak

            # Weapon attack & damage for Moon Sickle +2 uses enhancement bonus
            sickle_item = buffed_state.inventory[1]
            sickle_el = repo.get("ID_WOTC_TCE_ITEM_MOON_SICKLE_2")
            wpn_atk, wpn_dmg, _ = _compute_weapon_attack_and_damage(sickle_item, sickle_el, comp_buffed, repo)
            self.assertEqual(wpn_atk, 11)  # +9 STR mod + 2 (non-proficient or prof 0? Wait: no weapon prof on druid test -> 9 + 2 = 11)
            self.assertEqual(wpn_dmg, "1d4+11")

            # Moon Sickle does NOT boost Wizard spellcasting; Wand of the War Mage +2 DOES boost Wizard attack
            wiz_state = CharacterState(
                name="Gale",
                level=5,
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_WIZARD", 5)],
                abilities={"strength": 10, "dexterity": 12, "constitution": 20, "intelligence": 16, "wisdom": 10, "charisma": 10},
                inventory=[
                    InventoryItem("ID_WOTC_DMG_ITEM_AMULET_OF_HEALTH", "Amulet of Health", equipped=True, attuned=True),
                    InventoryItem("ID_WOTC_TCE_ITEM_MOON_SICKLE_2", "Moon Sickle, +2", equipped=True, attuned=True),
                    InventoryItem("ID_WOTC_DMG_ITEM_WAND_WAR_MAGE_2", "Wand of the War Mage, +2", equipped=True, attuned=True),
                ],
            )
            comp_wiz = engine.evaluate(wiz_state)
            self.assertEqual(comp_wiz.ability_totals["constitution"], 20)  # Amulet does not lower 20 -> 19
            self.assertEqual(comp_wiz.spellcasting.save_dc, 14)  # Neither Moon Sickle nor Wand boosts Wizard DC
            self.assertEqual(comp_wiz.spellcasting.attack_bonus, 8)  # 3 + 3 + 2 (Wand)

            # 5e.tools imported Amulet + Moon Sickle also work when attuned
            ft_state = CharacterState(
                name="Sylva5et",
                level=5,
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_DRUID", 5)],
                abilities=dict(base_state.abilities),
                inventory=[
                    InventoryItem("ID_5ETOOLS_ITEM_DMG_AMULET_OF_HEALTH_5ETOOLS", "Amulet of Health (5etools)", attuned=True),
                    InventoryItem("ID_5ETOOLS_ITEM_TCE_MOON_SICKLE_2_5ETOOLS", "Moon Sickle, +2 (5etools)", attuned=True),
                ],
            )
            comp_ft = engine.evaluate(ft_state)
            self.assertEqual(comp_ft.ability_totals["constitution"], 19)
            self.assertEqual(comp_ft.spellcasting.save_dc, 16)
            self.assertEqual(comp_ft.spellcasting.attack_bonus, 8)

            # Inventory click details in Equipment tab UI
            win = MainWindow(
                repo,
                xml_dir,
                custom_dir=custom_dir,
                templates_dir=root / "templates",
                config=AppConfig(characters_dir=str(root / "chars")),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                win.state = buffed_state
                win.state.inventory.append(
                    InventoryItem(
                        element_id="",
                        name="Alchemist's Compass",
                        quantity=2,
                        weight=1.5,
                        category="Item",
                        container="Backpack",
                        notes="Points toward ley lines.",
                        custom=True,
                    )
                )
                win._recalculate_and_refresh()
                self.assertEqual(win.tbl_inventory.rowCount(), 5)

                win.tbl_inventory.setCurrentCell(0, 0)
                win._on_inventory_preview(0, 0)
                desc_amulet = win.equip_desc_browser.toHtml()
                self.assertIn("Amulet of Health", desc_amulet)
                self.assertIn("Constitution score is 19", desc_amulet)

                win.tbl_inventory.setCurrentCell(4, 0)
                win._on_inventory_preview(4, 0)
                desc_custom = win.equip_desc_browser.toHtml()
                self.assertIn("Alchemist", desc_custom)
                self.assertIn("Points toward ley lines.", desc_custom)
            finally:
                win._dirty = False
                win.close()

    def test_issue_16_spells_sorting_and_edition_filtering_in_known_and_playing_tabs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_dir = root / "elements"
            xml_dir.mkdir()
            (xml_dir / "spells.xml").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Wizard" type="Class" source="Player's Handbook" id="ID_PHB_CLASS_WIZARD">
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true">
      <list>Wizard</list>
    </spellcasting>
    <rules>
      <grant type="Spell" id="ID_PHB_SPELL_FIREBALL" level="5"/>
    </rules>
  </element>
  <element name="Fire Bolt" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_FIRE_BOLT">
    <supports>Wizard</supports>
    <setters><set name="level">0</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">120 feet</set></setters>
  </element>
  <element name="Fire Bolt" type="Spell" source="Player's Handbook (2024)" id="ID_XPHB_SPELL_FIRE_BOLT">
    <supports>Wizard</supports>
    <setters><set name="level">0</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">120 feet</set></setters>
  </element>
  <element name="Alarm" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_ALARM">
    <supports>Wizard</supports>
    <setters><set name="level">1</set><set name="school">Abjuration</set><set name="isRitual">true</set><set name="time">1 minute</set><set name="range">30 feet</set></setters>
  </element>
  <element name="Alarm (2024)" type="Spell" source="Player's Handbook (2024)" id="ID_XPHB_SPELL_ALARM">
    <supports>Wizard</supports>
    <setters><set name="level">1</set><set name="school">Abjuration</set><set name="isRitual">true</set><set name="time">1 minute</set><set name="range">30 feet</set></setters>
  </element>
  <element name="Fireball" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_FIREBALL">
    <supports>Wizard</supports>
    <setters><set name="level">3</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">150 feet</set></setters>
  </element>
  <element name="Fireball" type="Spell" source="Player's Handbook (2024)" id="ID_XPHB_SPELL_FIREBALL">
    <supports>Wizard</supports>
    <setters><set name="level">3</set><set name="school">Evocation</set><set name="time">1 action</set><set name="range">150 feet</set></setters>
  </element>
  <element name="Starlight Burst" type="Spell" source="Player's Handbook (2024)" id="ID_XPHB_SPELL_STARLIGHT">
    <supports>Wizard</supports>
    <setters><set name="level">2</set><set name="school">Conjuration</set><set name="time">1 bonus action</set><set name="range">60 feet</set></setters>
  </element>
  <element name="Misty Step" type="Spell" source="Xanathar's Guide to Everything" id="ID_XGE_SPELL_MISTY_STEP">
    <supports>Wizard</supports>
    <setters><set name="level">2</set><set name="school">Conjuration</set><set name="time">1 bonus action</set><set name="range">Self</set></setters>
  </element>
</elements>
""",
                encoding="utf-8",
            )

            repo = ContentRepository()
            repo.load_directory(xml_dir)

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
                # 1. Mixed 5e + 5.5e spells in character state must be strictly filtered by active ruleset
                win.state = CharacterState(
                    name="Merlin",
                    ruleset="5e",
                    level=5,
                    classes=[ClassLevel("ID_PHB_CLASS_WIZARD", 5)],
                    known_spells=[
                        "ID_PHB_SPELL_ALARM",
                        "ID_XPHB_SPELL_ALARM",
                        "ID_PHB_SPELL_FIRE_BOLT",
                        "ID_XPHB_SPELL_FIRE_BOLT",
                        "ID_XPHB_SPELL_STARLIGHT",
                        "ID_XGE_SPELL_MISTY_STEP",
                    ],
                    prepared_spells=["ID_PHB_SPELL_ALARM"],
                )
                win._recalculate_and_refresh()

                known_ids_5e = [
                    win.tbl_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(win.tbl_spells.rowCount())
                ]
                self.assertEqual(
                    known_ids_5e,
                    [
                        "ID_PHB_SPELL_FIRE_BOLT",
                        "ID_PHB_SPELL_ALARM",
                        "ID_XGE_SPELL_MISTY_STEP",
                        "ID_PHB_SPELL_FIREBALL",
                    ],
                )

                # Default sort in Known, Spellbook & Prepared Spells is Level asc, then Name asc
                known_names_5e = [win.tbl_spells.item(r, 0).text() for r in range(win.tbl_spells.rowCount())]
                self.assertEqual(known_names_5e, ["Fire Bolt", "Alarm", "Misty Step", "Fireball"])

                # Freely sortable by clicking headers (Name asc -> desc, School, Prepared)
                win._on_known_spell_header_clicked(0)
                self.assertEqual(
                    [win.tbl_spells.item(r, 0).text() for r in range(win.tbl_spells.rowCount())],
                    ["Alarm", "Fire Bolt", "Fireball", "Misty Step"],
                )
                win._on_known_spell_header_clicked(0)
                self.assertEqual(
                    [win.tbl_spells.item(r, 0).text() for r in range(win.tbl_spells.rowCount())],
                    ["Misty Step", "Fireball", "Fire Bolt", "Alarm"],
                )
                win._on_known_spell_header_clicked(2)  # School asc
                self.assertEqual(win.tbl_spells.item(0, 0).text(), "Alarm")  # Abjuration first

                # Playing Tab -> My Spellbook also filters strictly to 5e and sorts cleanly
                play_ids_5e = [
                    win.tbl_play_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(win.tbl_play_spells.rowCount())
                ]
                self.assertEqual(
                    play_ids_5e,
                    [
                        "ID_PHB_SPELL_FIRE_BOLT",
                        "ID_PHB_SPELL_ALARM",
                        "ID_XGE_SPELL_MISTY_STEP",
                        "ID_PHB_SPELL_FIREBALL",
                    ],
                )
                # Freely sort Playing Tab spellbook by Name asc
                win._on_play_spell_header_clicked(0)
                self.assertEqual(
                    [win.tbl_play_spells.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(win.tbl_play_spells.rowCount())],
                    [
                        "ID_PHB_SPELL_ALARM",
                        "ID_PHB_SPELL_FIRE_BOLT",
                        "ID_PHB_SPELL_FIREBALL",
                        "ID_XGE_SPELL_MISTY_STEP",
                    ],
                )
                # Playing Tab -> Browse / Add Spells catalog only shows 5e spells
                win._set_play_spell_view_mode("catalog")
                cat_ids_5e = [
                    win.tbl_play_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(win.tbl_play_spells.rowCount())
                ]
                self.assertNotIn("ID_XPHB_SPELL_FIRE_BOLT", cat_ids_5e)
                self.assertNotIn("ID_XPHB_SPELL_STARLIGHT", cat_ids_5e)
                self.assertIn("ID_PHB_SPELL_FIREBALL", cat_ids_5e)

                # Switch ruleset to 5.5e -> 2024 variants supersede 5e duplicates, no 5e duplicates remain
                win._set_play_spell_view_mode("spellbook")
                idx_55e = win.cmb_ruleset.findData("5.5e")
                win.cmb_ruleset.setCurrentIndex(idx_55e)

                known_ids_55e = set(
                    win.tbl_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(win.tbl_spells.rowCount())
                )
                self.assertIn("ID_XPHB_SPELL_FIRE_BOLT", known_ids_55e)
                self.assertIn("ID_XPHB_SPELL_ALARM", known_ids_55e)
                self.assertIn("ID_XPHB_SPELL_FIREBALL", known_ids_55e)
                self.assertIn("ID_XPHB_SPELL_STARLIGHT", known_ids_55e)
                self.assertIn("ID_XGE_SPELL_MISTY_STEP", known_ids_55e)
                self.assertNotIn("ID_PHB_SPELL_FIRE_BOLT", known_ids_55e)
                self.assertNotIn("ID_PHB_SPELL_ALARM", known_ids_55e)
                self.assertNotIn("ID_PHB_SPELL_FIREBALL", known_ids_55e)

                play_ids_55e = {
                    win.tbl_play_spells.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(win.tbl_play_spells.rowCount())
                }
                self.assertEqual(play_ids_55e, known_ids_55e)
            finally:
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
