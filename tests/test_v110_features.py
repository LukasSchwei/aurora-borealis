"""Tests for v1.1.0 features: Quick Wins, Live Play, Currency Rates, Encumbrance, Campaigns, Notes, Undo/Auto-Save & Homebrew."""

from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aurora_borealis.companions import CompanionAction, CompanionState, load_dndcomp, save_dndcomp
from aurora_borealis.config import (
    DEFAULT_CURRENCY_RATES,
    AppConfig,
    load_config,
    normalize_currency_rates,
    save_config,
)
from aurora_borealis.engine import RulesEngine
from aurora_borealis.equipment import (
    add_currency_cp,
    coin_values_in_cp,
    consolidate_currency,
    convert_currency,
    currency_total_cp,
    sell_item_value_cp,
)
from aurora_borealis.fivetools_importer import render_5etools_entries, render_5etools_text
from aurora_borealis.homebrew import (
    HOMEBREW_ELEMENT_TYPES,
    HOMEBREW_STARTER_TEMPLATES,
    build_homebrew_element,
    element_to_homebrew_spec,
    make_template_spec,
    serialize_homebrew_elements,
    validate_homebrew_xml,
)
from aurora_borealis.library import scan_characters_folder
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, ComputedCharacter, InventoryItem, SpellcastingSummary
from aurora_borealis.persistence import load_dnd5e, save_dnd5e
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.tabs.play_buffs import compute_active_buff_modifiers
from aurora_borealis.ui.tabs.play_dice import _resolve_textual_dice_bonus, roll_dice_expression


def _get_app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _write_sample_repo(base_dir: Path) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    xml = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Human" type="Race" source="PHB" id="ID_RACE_HUMAN">
    <supports>Humanoid</supports>
    <setters><set name="speed">30</set></setters>
    <rules>
      <stat name="strength" value="1" />
      <stat name="dexterity" value="1" />
      <stat name="constitution" value="1" />
    </rules>
  </element>
  <element name="Barbarian" type="Class" source="PHB" id="ID_CLASS_BARBARIAN">
    <setters><set name="hd">d12</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_STRENGTH" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION" level="1" />
    </rules>
  </element>
  <element name="Rogue" type="Class" source="PHB" id="ID_CLASS_ROGUE">
    <setters><set name="hd">d8</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_DEXTERITY" level="1" />
    </rules>
  </element>
  <element name="Bless" type="Spell" source="PHB" id="ID_SPELL_BLESS">
    <supports>Cleric, Paladin</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Enchantment</set>
      <set name="isConcentration">true</set>
    </setters>
    <description><p>Bless allies.</p></description>
  </element>
  <element name="Longsword" type="Weapon" source="PHB" id="ID_WPN_LONGSWORD">
    <supports>Martial, Melee</supports>
    <setters>
      <set name="damage" type="slashing">1d8</set>
      <set name="weight" lb="3">3 lb.</set>
      <set name="cost" currency="gp">15</set>
    </setters>
  </element>
  <element name="Heavy Plate" type="Armor" source="PHB" id="ID_ARM_HEAVY">
    <setters>
      <set name="armorClass">18</set>
      <set name="weight" lb="65">65 lb.</set>
      <set name="cost" currency="gp">1500</set>
    </setters>
  </element>
</elements>
"""
    (base_dir / "sample.xml").write_text(xml, encoding="utf-8")


class FixedRng:
    def __init__(self, values: list[int]) -> None:
        self._values = list(values)
        self._idx = 0

    def randint(self, a: int, b: int) -> int:
        val = self._values[self._idx % len(self._values)]
        self._idx += 1
        return max(a, min(b, val))


class TestV110CoreFeatures(unittest.TestCase):
    def test_fivetools_escaping_and_tables(self) -> None:
        out = render_5etools_text("A < B & C > D {@bold Strong} {@italic Soft} <script>")
        self.assertIn("A &lt; B &amp; C &gt; D", out)
        self.assertIn("<b>Strong</b>", out)
        self.assertIn("<i>Soft</i>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn("<script>", out)

        entries = [
            {
                "type": "table",
                "caption": "Wild Surge <Test>",
                "colLabels": ["d4", "Effect"],
                "rows": [
                    [{"type": "cell", "roll": {"exact": 1}}, "Gain {@bold 1d4} HP"],
                    [{"type": "cell", "roll": {"min": 2, "max": 4}}, "Sparks & lights"],
                ],
            }
        ]
        html_out = render_5etools_entries(entries)
        self.assertIn("<table>", html_out)
        self.assertIn("<th>d4</th>", html_out)
        self.assertIn("<th>Effect</th>", html_out)
        self.assertIn("<td>1</td>", html_out)
        self.assertIn("<td>2–4</td>", html_out)
        self.assertIn("<b>1d4</b>", html_out)
        self.assertIn("Sparks &amp; lights", html_out)
        self.assertIn("Wild Surge &lt;Test&gt;", html_out)

    def test_config_and_currency_conversion_rates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg = AppConfig(
                auto_save_enabled=True,
                variant_encumbrance=True,
                currency_conversion_rates={
                    "cp_per_sp": 100,
                    "sp_per_gp": 100,
                    "ep_per_gp": 4,
                    "gp_per_pp": 10,
                },
            )
            save_config(cfg, cfg_path)
            loaded = load_config(cfg_path)
            self.assertTrue(loaded.auto_save_enabled)
            self.assertTrue(loaded.variant_encumbrance)
            self.assertEqual(loaded.currency_conversion_rates["cp_per_sp"], 100)
            self.assertEqual(loaded.currency_conversion_rates["sp_per_gp"], 100)

        norm_bad = normalize_currency_rates({"cp_per_sp": -5, "sp_per_gp": "abc"})
        self.assertEqual(norm_bad["cp_per_sp"], 1)
        self.assertEqual(norm_bad["sp_per_gp"], DEFAULT_CURRENCY_RATES["sp_per_gp"])

        # Standard conversion: 25 SP -> 2 GP + 5 SP
        ok, new_cur, msg = convert_currency(
            {"cp": 0, "sp": 25, "ep": 0, "gp": 0, "pp": 0}, "sp", "gp", 25
        )
        self.assertTrue(ok, msg)
        self.assertEqual(new_cur["gp"], 2)
        self.assertEqual(new_cur["sp"], 5)

        # Custom decimal rates: 100 CP = 1 SP, 100 SP = 1 GP
        dec_rates = {"cp_per_sp": 100, "sp_per_gp": 100, "ep_per_gp": 2, "gp_per_pp": 10}
        vals = coin_values_in_cp(dec_rates)
        self.assertEqual(vals["sp"], 100)
        self.assertEqual(vals["gp"], 10000)
        ok2, cur2, _ = convert_currency(
            {"cp": 250, "sp": 0, "ep": 0, "gp": 0, "pp": 0}, "cp", "sp", 250, rates=dec_rates
        )
        self.assertTrue(ok2)
        self.assertEqual(cur2["sp"], 2)
        self.assertEqual(cur2["cp"], 50)

        cons = consolidate_currency(
            {"cp": 15, "sp": 22, "ep": 4, "gp": 12, "pp": 0}, keep_ep=False
        )
        self.assertEqual(cons["pp"], 1)
        self.assertEqual(cons["gp"], 6)
        self.assertEqual(cons["sp"], 3)
        self.assertEqual(cons["cp"], 5)
        self.assertEqual(currency_total_cp(cons), currency_total_cp({"cp": 15, "sp": 22, "ep": 4, "gp": 12, "pp": 0}))

        cons_keep = consolidate_currency(
            {"cp": 15, "sp": 22, "ep": 4, "gp": 12, "pp": 0}, keep_ep=True
        )
        self.assertEqual(cons_keep["ep"], 4)

    def test_sell_item_value_and_variant_encumbrance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            _write_sample_repo(data_dir)
            repo = ContentRepository()
            repo.load_directories([data_dir])

            wpn_el = repo.get("ID_WPN_LONGSWORD")
            inv = InventoryItem(element_id="ID_WPN_LONGSWORD", name="Longsword", quantity=1)
            gain_cp = sell_item_value_cp(inv, wpn_el, ratio=0.5)
            self.assertEqual(gain_cp, 750)  # 7.5 gp = 7 gp + 5 sp
            credited = add_currency_cp({"cp": 0, "sp": 0, "ep": 0, "gp": 0, "pp": 0}, gain_cp)
            self.assertEqual(credited["gp"], 7)
            self.assertEqual(credited["sp"], 5)

            # STR 10 -> light 50 lb, heavy 100 lb, max 150 lb
            state = CharacterState(
                race_id="ID_RACE_HUMAN",
                class_id="ID_CLASS_BARBARIAN",
                abilities={"strength": 9, "dexterity": 10, "constitution": 10, "intelligence": 10, "wisdom": 10, "charisma": 10},
                inventory=[InventoryItem(element_id="ID_ARM_HEAVY", name="Heavy Plate", weight=65.0, quantity=1)],
            )
            # Human +1 STR -> 10 STR -> light 50, heavy 100
            eng_std = RulesEngine(repo, variant_encumbrance=False)
            c_std = eng_std.evaluate(state)
            self.assertEqual(c_std.encumbrance_status, "Normal")
            self.assertEqual(c_std.speed, 30)

            eng_var = RulesEngine(repo, variant_encumbrance=True)
            c_light = eng_var.evaluate(state)
            self.assertIn("Encumbered (-10 ft)", c_light.encumbrance_status)
            self.assertEqual(c_light.speed, 20)

            state.inventory.append(InventoryItem(element_id="", name="Loot", weight=45.0, quantity=1))
            c_heavy = eng_var.evaluate(state)
            self.assertIn("Heavily Encumbered (-20 ft)", c_heavy.encumbrance_status)
            self.assertEqual(c_heavy.speed, 10)

            state.inventory.append(InventoryItem(element_id="", name="Gold", weight=50.0, quantity=1))
            c_over = eng_var.evaluate(state)
            self.assertEqual(c_over.encumbrance_status, "Over Capacity")
            self.assertEqual(c_over.speed, 10)

    def test_homebrew_new_types_and_cloning(self) -> None:
        for et in ("Class", "Subrace", "Language", "Deity"):
            self.assertIn(et, HOMEBREW_ELEMENT_TYPES)
        for key in ("class", "subrace", "language", "deity"):
            self.assertIn(key, HOMEBREW_STARTER_TEMPLATES)
            spec = make_template_spec(key)
            el_node = build_homebrew_element(spec)
            xml_text = serialize_homebrew_elements([el_node])
            ok, errs = validate_homebrew_xml(xml_text)
            self.assertTrue(ok, f"Template {key} failed validation: {errs}")

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            _write_sample_repo(data_dir)
            repo = ContentRepository()
            repo.load_directories([data_dir])
            barb = repo.get("ID_CLASS_BARBARIAN")
            self.assertIsNotNone(barb)
            cloned = element_to_homebrew_spec(barb, source="MyCampaign")
            self.assertEqual(cloned["type"], "Class")
            self.assertTrue(cloned["name"].endswith("(Copy)"))
            self.assertEqual(cloned["source"], "MyCampaign")
            self.assertNotEqual(cloned["id"], barb.id)
            xml_text = serialize_homebrew_elements([build_homebrew_element(cloned)])
            ok, errs = validate_homebrew_xml(xml_text)
            self.assertTrue(ok, errs)

    def test_persistence_campaigns_notes_buffs_companions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            chars_dir = Path(td) / "chars"
            chars_dir.mkdir(parents=True)
            _write_sample_repo(data_dir)
            repo = ContentRepository()
            repo.load_directories([data_dir])
            eng = RulesEngine(repo)

            st = CharacterState(
                name="Kael",
                race_id="ID_RACE_HUMAN",
                classes=[ClassLevel("ID_CLASS_BARBARIAN", 5)],
                campaign="Icewind Dale",
                session_notes=[
                    {
                        "id": "sn_1",
                        "title": "Arrival in Bryn Shander",
                        "date": "2026-12-21",
                        "category": "Session",
                        "content": "Met Duvessa Shane.",
                    }
                ],
                active_buffs=["rage", "bless"],
                custom_buffs=[
                    {
                        "id": "cb_1",
                        "name": "Frost Aura",
                        "ac": 1,
                        "speed": 5,
                        "attack": "+1",
                        "damage": "+1d4",
                        "save": "+2",
                        "check": "",
                        "active": True,
                    }
                ],
            )
            comp = eng.evaluate(st)
            char_path = chars_dir / "kael.dnd5e"
            save_dnd5e(st, repo, comp, char_path)
            loaded = load_dnd5e(char_path, repo)
            self.assertEqual(loaded.campaign, "Icewind Dale")
            self.assertEqual(len(loaded.session_notes), 1)
            self.assertEqual(loaded.session_notes[0]["title"], "Arrival in Bryn Shander")
            self.assertEqual(loaded.active_buffs, ["rage", "bless"])
            self.assertEqual(len(loaded.custom_buffs), 1)
            self.assertEqual(loaded.custom_buffs[0]["name"], "Frost Aura")
            self.assertEqual(loaded.custom_buffs[0]["ac"], 1)

            c_obj = CompanionState(
                name="Timber",
                campaign="Icewind Dale",
                conditions=["Poisoned"],
                actions=[CompanionAction("Bite", "+5", "1d6+3", "Piercing")],
            )
            comp_path = chars_dir / "timber.dndcomp"
            save_dndcomp(c_obj, comp_path)
            c_loaded = load_dndcomp(comp_path)
            self.assertEqual(c_loaded.campaign, "Icewind Dale")
            self.assertEqual(c_loaded.conditions, ["Poisoned"])

            summaries = scan_characters_folder(chars_dir)
            self.assertEqual(len(summaries), 2)
            for s in summaries:
                self.assertEqual(s.campaign, "Icewind Dale")

    def test_dice_adv_dis_with_bonus_dice_and_abbrev_spellcasting(self) -> None:
        res_adv = roll_dice_expression("1d20+5+1d4", mode="adv", rng=FixedRng([4, 17, 3]))
        self.assertEqual(res_adv["raw_d20"], 17)
        self.assertEqual(res_adv["total"], 25)  # 17 + 5 + 3
        self.assertIn("[Adv: 4, 17 → 17]", res_adv["detail"])
        self.assertIn("+[3]", res_adv["detail"])

        res_dis = roll_dice_expression("1d20+5+1d4", mode="dis", rng=FixedRng([4, 17, 2]))
        self.assertEqual(res_dis["raw_d20"], 4)
        self.assertEqual(res_dis["total"], 11)  # 4 + 5 + 2
        self.assertIn("[Dis: 4, 17 → 4]", res_dis["detail"])

        from types import SimpleNamespace

        comp_char = SimpleNamespace(
            ability_modifiers={"intelligence": 4, "wisdom": 2, "charisma": 1},
            proficiency_bonus=2,
            total_level=1,
            spellcasting=SpellcastingSummary(
                caster_name="Wizard",
                ability="INT",
                ability_mod=4,
                save_dc=14,
                attack_bonus=6,
                prepare=True,
                spell_list="Wizard",
            ),
        )
        bonus = _resolve_textual_dice_bonus("+ your spellcasting ability modifier", comp_char)
        self.assertEqual(bonus, 4)


class TestV110GuiIntegration(unittest.TestCase):
    def test_playing_concentration_buffs_companions_undo_and_filters(self) -> None:
        _get_app()
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            chars_dir = Path(td) / "chars"
            custom_dir = Path(td) / "custom"
            chars_dir.mkdir(parents=True)
            custom_dir.mkdir(parents=True)
            _write_sample_repo(data_dir)
            repo = ContentRepository()
            repo.load_directories([data_dir])

            cfg = AppConfig(characters_dir=str(chars_dir), auto_check_updates=False)
            win = MainWindow(repo, data_dir, custom_dir=custom_dir, config=cfg, config_path=Path(td) / "cfg.json")
            try:
                # 1. Auto concentration check on damage
                win.state = CharacterState(
                    name="Talia",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_BARBARIAN", 9)],
                    concentration_spell_id="ID_SPELL_BLESS",
                    current_hp=60,
                    campaign="Curse of Strahd",
                    companions=[
                        CompanionState(
                            name="Fenrir",
                            companion_type="Wolf",
                            ac=13,
                            max_hp=20,
                            current_hp=20,
                            actions=[CompanionAction("Bite", "+4", "2d4+2", "Piercing")],
                        ).to_dict()
                    ],
                )
                win._recalculate_and_refresh()
                win._reset_undo_history()

                # High roll keeps concentration
                win._apply_play_damage(10, rng=FixedRng([18]))
                self.assertEqual(win.state.concentration_spell_id, "ID_SPELL_BLESS")

                # Low roll drops concentration; Inspiration reroll passing restores it
                win.state.heroic_inspiration = 1
                win._apply_play_damage(10, rng=FixedRng([1]))
                self.assertEqual(win.state.concentration_spell_id, "")
                cb_reroll = getattr(win.play_roll_popup, "_insp_reroll_cb", None)
                self.assertIsNotNone(cb_reroll)
                # Verify callback restores concentration when a passing result comes back
                orig_roll_fn = win._roll_and_log
                win._roll_and_log = lambda *args, **kwargs: orig_roll_fn(*args, rng=FixedRng([18]), **kwargs)
                try:
                    cb_reroll()
                finally:
                    win._roll_and_log = orig_roll_fn
                self.assertEqual(win.state.concentration_spell_id, "ID_SPELL_BLESS")
                self.assertEqual(win.state.heroic_inspiration, 0)

                # 2. Combat buffs affect AC, speed, and rolls
                base_ac = int(win.play_vital_vals["ac"].text())
                base_spd = win.computed.speed
                win.state.active_buffs = ["rage", "shield_spell", "haste"]
                win._sync_playing_live_only()
                self.assertEqual(int(win.play_vital_vals["ac"].text()), base_ac + 7)
                self.assertEqual(win.play_vital_vals["speed"].text(), f"{base_spd * 2} ft")
                bmods = compute_active_buff_modifiers(win.state, win.computed, win.repo)
                self.assertEqual(bmods["melee_damage_bonus"], 3)  # Lv 9 Barbarian Rage

                res = win._roll_and_log("Greataxe Damage", "1d12", roll_kind="damage", is_melee=True, rng=FixedRng([5]))
                self.assertIsNotNone(res)
                self.assertEqual(res["total"], 8)  # 5 + 3 Rage

                # 3. Live Companions tab appears and mutates state
                comp_idx = win.play_right_tabs.indexOf(win._play_companions_tab_widget)
                self.assertGreaterEqual(comp_idx, 0)
                win._apply_play_comp_damage(6)
                self.assertEqual(win.state.companions[0]["current_hp"], 14)
                win._apply_play_comp_heal(3)
                self.assertEqual(win.state.companions[0]["current_hp"], 17)
                win._restore_play_comp_full_hp()
                self.assertEqual(win.state.companions[0]["current_hp"], 20)

                # 4. Structured Session Notes sync across Playing & Notes tabs
                win.state.session_notes.append(
                    {"id": "sn_x", "title": "Strahd Dinner", "date": "2026-12-21", "category": "Session", "content": "Tense."}
                )
                win._on_session_notes_changed("notes")
                self.assertEqual(win.play_session_notes_panel.lst_entries.count(), 1)

                # 5. Undo / Redo round-trip
                win._commit_undo_snapshot()
                win.state.name = "Talia Renamed"
                win._commit_undo_snapshot()
                self.assertTrue(win.undo_character())
                self.assertEqual(win.state.name, "Talia")
                self.assertTrue(win.redo_character())
                self.assertEqual(win.state.name, "Talia Renamed")

                # 6. Library campaign filter
                cpath = chars_dir / "talia.dnd5e"
                save_dnd5e(win.state, win.repo, win.computed, cpath)
                win.refresh_library()
                cidx = win.select_view.cmb_filter_campaign.findData("curse of strahd")
                self.assertGreater(cidx, 0)

                # 7. Rage resistances appear in Playing -> Features defenses label
                self.assertIn("Bludgeoning (Buff)", win.lbl_play_defenses.text())

                # 8. Scaling Companion resolves PB/Spell Attack & isolates rolls from player buffs
                win.state.active_buffs = ["rage", "gwm_ss", "bless"]
                scaling_comp = CompanionState(
                    name="Primal Beast",
                    companion_type="Primal Companion",
                    owner_proficiency=4,
                    owner_spell_attack=8,
                    scale_with_owner=True,
                    ac=13,
                    max_hp=30,
                    current_hp=30,
                    actions=[CompanionAction("Maul", "Spell Attack", "1d8 + 2 + PB", "Force")],
                )
                win.state.companions = [scaling_comp.to_dict()]
                win._sync_playing_companions_tab()
                win._render_play_companion_detail(0)
                atk_btn = win.tbl_play_comp_actions.cellWidget(0, 1)
                dmg_btn = win.tbl_play_comp_actions.cellWidget(0, 2)
                self.assertIsNotNone(atk_btn)
                self.assertIsNotNone(dmg_btn)
                self.assertEqual(atk_btn.text(), "+8")
                self.assertEqual(dmg_btn.text(), "1d8 + 6")

                # Companion roll must NOT inherit player's Rage (+3), Power Attack (-5/+10), or Bless (+1d4)
                comp_res = win._roll_and_log(
                    "Primal Beast: Maul Damage",
                    "1d8+2+4",
                    ignore_adv=True,
                    roll_kind="damage",
                    apply_player_mods=False,
                    rng=FixedRng([5]),
                )
                self.assertIsNotNone(comp_res)
                self.assertEqual(comp_res["total"], 11)  # 5 + 2 + 4 only

                # 9. CompanionsTabMixin syncs Playing -> Companions tab visibility
                win.lst_char_companions.setCurrentRow(0)
                win._remove_selected_companion()
                self.assertEqual(win.play_right_tabs.indexOf(win._play_companions_tab_widget), -1)
                win._add_companion_from_template()
                self.assertGreaterEqual(win.play_right_tabs.indexOf(win._play_companions_tab_widget), 0)

                # 10. Silent auto-save writes atomically and defers Library refresh
                win.screen_stack.setCurrentWidget(win.builder_view)
                win.current_file = cpath
                win._library_dirty = False
                win._dirty = True
                refresh_calls: list[int] = []
                orig_refresh = win.refresh_library
                win.refresh_library = lambda: refresh_calls.append(1)
                try:
                    self.assertTrue(win.save_character(silent=True))
                    self.assertEqual(refresh_calls, [])
                    self.assertTrue(win._library_dirty)
                    self.assertTrue(cpath.is_file())
                finally:
                    win.refresh_library = orig_refresh

                # 11. Theme toggle syncs SessionNotesPanel & Playing tab cleanly
                win.apply_theme("light", persist=False)
                self.assertEqual(win.notes_session_panel._theme, "light")
                self.assertEqual(win.play_session_notes_panel._theme, "light")
                win.apply_theme("dark", persist=False)
                self.assertEqual(win.notes_session_panel._theme, "dark")
                self.assertEqual(win.play_session_notes_panel._theme, "dark")

                # 12. Unified Conditions & Buffs menu + banner chips
                from aurora_borealis.ui.tabs.play_buffs import BUILTIN_COMBAT_BUFFS, STANDARD_CONDITIONS

                win.state.conditions = []
                win.state.active_buffs = []
                win.state.custom_buffs = [{"id": "cb_test", "name": "Frost Aura", "ac": 1, "active": False}]
                win.state.concentration_spell_id = "ID_SPL_BLESS"
                win._recalculate_and_refresh()
                self.assertEqual(win.btn_play_buffs.text(), "Conditions")
                self.assertTrue(win.play_buffs_banner.isHidden())

                menu = win._build_play_conditions_menu()
                action_texts = [a.text() for a in menu.actions() if a.text()]
                for cond in STANDARD_CONDITIONS:
                    self.assertIn(cond, action_texts)
                for b in BUILTIN_COMBAT_BUFFS:
                    self.assertIn(b["name"], action_texts)
                self.assertIn("Frost Aura", action_texts)
                self.assertIn("Add Custom Effect", action_texts)
                menu.deleteLater()

                win._toggle_play_condition("Prone")
                win._toggle_play_buff("bless")
                self.assertEqual(win.btn_play_buffs.text(), "Conditions (2)")
                self.assertFalse(win.play_buffs_banner.isHidden())
                self.assertEqual(win.play_buffs_chips_layout.count(), 3)  # 2 chips + stretch

                menu2 = win._build_play_conditions_menu()
                self.assertIn("Clear All Conditions && Buffs", [a.text() for a in menu2.actions()])
                menu2.deleteLater()

                win._toggle_play_condition("Stunned")
                self.assertEqual(win.state.concentration_spell_id, "")
                self.assertEqual(win.btn_play_buffs.text(), "Conditions (3)")

                win._clear_all_play_conditions_and_buffs()
                self.assertEqual(win.state.conditions, [])
                self.assertEqual(win.state.active_buffs, [])
                self.assertEqual(win.btn_play_buffs.text(), "Conditions")
                self.assertTrue(win.play_buffs_banner.isHidden())

                # 13. Perf guard: HP damage & repeated recalc preserve cached spellbook/inventory sigs
                win._recalculate_and_refresh()
                sp_sig_before = win._play_spellbook_sig
                inv_sig_before = win._play_inv_sig
                win.state.current_hp = max(1, win.computed.max_hp)
                win._apply_play_damage(2)
                self.assertEqual(win._play_spellbook_sig, sp_sig_before)
                self.assertEqual(win._play_inv_sig, inv_sig_before)
            finally:
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
