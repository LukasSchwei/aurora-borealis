"""Tests for Playing-tab Wild Shape transformation, reorganized Playing tabs, and Animal Forms UI."""

from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from aurora_borealis.animal_forms import ANIMAL_FORMS, parse_animal_form_attacks
from aurora_borealis.config import AppConfig
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.persistence import load_dnd5e, save_dnd5e
from aurora_borealis.ui.main_window import MainWindow


def _write_druid_repo(base_dir: Path) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    xml = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Human" type="Race" source="PHB" id="ID_RACE_HUMAN">
    <supports>Humanoid</supports>
    <setters><set name="speed">30</set></setters>
    <rules>
      <stat name="wisdom" value="1" />
      <stat name="constitution" value="1" />
    </rules>
  </element>
  <element name="Fighter" type="Class" source="PHB" id="ID_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_STRENGTH" level="1" />
    </rules>
  </element>
  <element name="Druid" type="Class" source="PHB" id="ID_CLASS_DRUID">
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Druid" ability="Wisdom" prepare="true" allowRituals="true">
      <list>Druid</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_WISDOM" level="1" />
      <grant type="Class Feature" id="ID_CF_WILD_SHAPE" level="2" />
      <select type="Archetype" name="Druid Circle" supports="Druid Circle" level="2" />
    </rules>
  </element>
  <element name="Wild Shape" type="Class Feature" source="PHB" id="ID_CF_WILD_SHAPE">
    <sheet action="Action" usage="2/Short Rest">
      <description>Transform into a beast you have seen before.</description>
    </sheet>
    <description><p>You can use your action to magically assume the shape of a beast.</p></description>
  </element>
  <element name="Circle of the Moon" type="Archetype" source="PHB" id="ID_ARCH_MOON">
    <supports>Druid Circle</supports>
    <description><p>Guardians of the wilds who transform into more dangerous beasts.</p></description>
  </element>
  <element name="Quarterstaff" type="Weapon" source="PHB" id="ID_WPN_QSTAFF">
    <supports>Simple, Versatile</supports>
    <setters>
      <set name="damage" type="bludgeoning">1d6</set>
      <set name="cost">2 sp</set>
      <set name="weight">4</set>
      <set name="proficiency">Simple Weapons</set>
    </setters>
  </element>
</elements>
"""
    (base_dir / "core.xml").write_text(xml, encoding="utf-8")


class WildShapePlayingTabTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _make_win(self, root: Path) -> MainWindow:
        data_dir = root / "elements"
        custom_dir = root / "custom"
        chars_dir = root / "chars"
        custom_dir.mkdir(exist_ok=True)
        chars_dir.mkdir(exist_ok=True)
        _write_druid_repo(data_dir)
        repo = ContentRepository()
        repo.load_directory(data_dir, cache_dir=root / "cache")
        cfg = AppConfig(characters_dir=str(chars_dir), auto_imported_official=True)
        return MainWindow(
            repo=repo,
            data_dir=data_dir,
            custom_dir=custom_dir,
            config=cfg,
            config_path=root / "config.json",
            auto_sync=False,
        )

    def test_01_all_builtin_animal_forms_parse_cleanly(self) -> None:
        for form in ANIMAL_FORMS:
            attacks, specials = parse_animal_form_attacks(form)
            if form.id != "frog":
                self.assertTrue(
                    attacks or specials,
                    f"{form.name} should produce at least one attack or special action",
                )
            for atk in attacks:
                self.assertTrue(atk["name"], f"Missing attack name for {form.name}")
                self.assertIsInstance(atk["to_hit"], int)

    def test_02_non_wildshape_tabs_and_no_animal_forms_activate_button(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                win.state = CharacterState(
                    name="Torg Fighter",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_FIGHTER", 3)],
                    class_id="ID_CLASS_FIGHTER",
                    level=3,
                )
                win._recalculate_and_refresh()
                win.show_builder()
                win._switch_builder_tab(10)
                self.app.processEvents()

                tab_titles = [
                    win.play_right_tabs.tabText(i)
                    for i in range(win.play_right_tabs.count())
                ]
                self.assertEqual(
                    tab_titles,
                    ["Actions", "Spells", "Inventory", "Trackers", "Features", "Notes"],
                )
                self.assertNotIn("Wild Shape", tab_titles)

                # Animal Forms sub-tab in Skills & Features has NO Activate / Revert button
                self.assertFalse(hasattr(win, "btn_toggle_active_form"))
                win._switch_builder_tab(6)
                win.tab6_right_tabs.setCurrentIndex(2)
                self.app.processEvents()
                af_page = win.tab6_right_tabs.widget(2)
                btn_texts = [b.text() for b in af_page.findChildren(QPushButton)]
                self.assertFalse(
                    any("Activate" in t or "Revert" in t for t in btn_texts),
                    f"Unexpected Activate/Revert button in Animal Forms: {btn_texts}",
                )
            finally:
                win.screen_stack.setCurrentIndex(0)
                win._dirty = False
                win.close()

    def test_03_5e_moon_druid_wildshape_transforms_stats_hp_attacks_and_overflow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            win = self._make_win(root)
            try:
                win.state = CharacterState(
                    name="Sylva 5e",
                    ruleset="5e",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_DRUID", 4)],
                    class_id="ID_CLASS_DRUID",
                    level=4,
                    abilities={
                        "strength": 8,
                        "dexterity": 12,
                        "constitution": 14,
                        "intelligence": 11,
                        "wisdom": 16,
                        "charisma": 10,
                    },
                    selections={"Druid Circle (Druid 2)": ["ID_ARCH_MOON"]},
                    inventory=[
                        InventoryItem(
                            element_id="ID_WPN_QSTAFF",
                            name="Quarterstaff",
                            quantity=1,
                            equipped=True,
                            category="Weapon",
                        )
                    ],
                )
                win.state.selections = {
                    k: ["ID_ARCH_MOON"]
                    for k in win.computed.active_selections_keys
                } if hasattr(win.computed, "active_selections_keys") else win.state.selections
                win._recalculate_and_refresh()
                # Bind Druid Circle selection dynamically using engine selection key
                for sel in win.computed.active_selections:
                    if "Moon" in dict(sel.options).values() or any("Moon" in lbl for _oid, lbl in sel.options):
                        win.state.selections[sel.key] = ["ID_ARCH_MOON"]
                win._recalculate_and_refresh()
                win.show_builder()
                win._switch_builder_tab(10)
                self.app.processEvents()

                tab_titles = [
                    win.play_right_tabs.tabText(i)
                    for i in range(win.play_right_tabs.count())
                ]
                self.assertEqual(
                    tab_titles,
                    ["Actions", "Spells", "Wild Shape", "Inventory", "Trackers", "Features", "Notes"],
                )
                self.assertTrue(win.play_ws_banner.isHidden())
                normal_max_hp = win.computed.max_hp
                win.state.current_hp = normal_max_hp - 2

                # Enter Brown Bear via Playing -> Wild Shape
                win._focus_play_wildshape_tab()
                self.assertEqual(win.play_right_tabs.tabText(win.play_right_tabs.currentIndex()), "Wild Shape")
                self.assertTrue(win._activate_play_wildshape("brown_bear"))
                self.app.processEvents()

                self.assertEqual(win.state.active_animal_form_id, "brown_bear")
                self.assertEqual(win.state.active_animal_form_hp, 34)
                self.assertFalse(win.play_ws_banner.isHidden())
                self.assertIn("Brown Bear", win.lbl_play_ws_banner.text())
                self.assertEqual(win.lbl_play_hp.text(), "Brown Bear HP: 34 / 34")
                self.assertEqual(win.play_vital_vals["ac"].text(), "11")
                self.assertEqual(win.play_vital_vals["speed"].text(), "40 ft")

                # Physical abilities become Bear's (STR 19, DEX 10, CON 16); mental abilities stay Druid's (WIS 17)
                self.assertEqual(win.play_ab_scores["strength"].text(), "Score 19")
                self.assertEqual(win.play_ab_btns["strength"].text(), "+4")
                self.assertEqual(win.play_ab_scores["dexterity"].text(), "Score 10")
                self.assertEqual(win.play_ab_btns["dexterity"].text(), "+0")
                self.assertEqual(win.play_ab_scores["constitution"].text(), "Score 16")
                self.assertEqual(win.play_ab_btns["constitution"].text(), "+3")
                self.assertEqual(win.play_ab_scores["wisdom"].text(), "Score 17")
                self.assertEqual(win.play_ab_btns["wisdom"].text(), "+3")

                # Initiative, Saves, and Skills update & roll using Bear stats
                self.assertEqual(win.btn_play_init.text(), "+0")
                self.assertEqual(win.play_skill_btns["Athletics"].text(), "+4")
                ath_res = None
                win._roll_play_skill("Athletics")
                self.assertIn("Athletics", win._play_roll_history[0])
                self.assertIn("1d20+4", win._play_roll_history[0])

                # Weapon Attacks table switches to Brown Bear's Bite & Claws
                self.assertEqual(win.play_wpn_box.title(), "Wild Shape Attacks — Brown Bear")
                wpn_names = [win.tbl_play_weapons.item(r, 0).text() for r in range(win.tbl_play_weapons.rowCount())]
                self.assertEqual(wpn_names, ["Bite", "Claws"])
                bite_atk_btn = win.tbl_play_weapons.cellWidget(0, 3)
                bite_dmg_btn = win.tbl_play_weapons.cellWidget(0, 4)
                self.assertEqual(bite_atk_btn.text(), "+6")
                self.assertIn("1d8+4", bite_dmg_btn.text())
                bite_atk_btn.click()
                self.assertIn("Brown Bear Bite Attack", win._play_roll_history[0])
                self.assertIn("1d20+6", win._play_roll_history[0])

                # Actions table includes Keen Smell trait
                act_names = [win.tbl_play_actions.item(r, 0).text() for r in range(win.tbl_play_actions.rowCount())]
                self.assertIn("Keen Smell", act_names)

                # Damage hits Bear HP, not Druid HP; Heal restores Bear HP
                win._apply_play_damage(10)
                self.assertEqual(win.state.active_animal_form_hp, 24)
                self.assertEqual(win.state.current_hp, normal_max_hp - 2)
                win._apply_play_heal(5)
                self.assertEqual(win.state.active_animal_form_hp, 29)

                # XML save & reload preserves active_animal_form_id and active_animal_form_hp
                save_path = root / "chars" / "sylva.dnd5e"
                save_dnd5e(win.state, win.repo, win.computed, save_path)
                reloaded = load_dnd5e(save_path, win.repo)
                self.assertEqual(reloaded.active_animal_form_id, "brown_bear")
                self.assertEqual(reloaded.active_animal_form_hp, 29)

                # Overflow damage reverts Wild Shape and carries remainder to normal HP
                win._apply_play_damage(35)  # 29 Bear HP -> 0, 6 overflow to normal HP
                self.assertEqual(win.state.active_animal_form_id, "")
                self.assertIsNone(win.state.active_animal_form_hp)
                self.assertEqual(win.state.current_hp, normal_max_hp - 8)
                self.assertTrue(win.play_ws_banner.isHidden())
                self.assertEqual(win.play_wpn_box.title(), "Weapon Attacks")
                self.assertEqual(win.play_ab_scores["strength"].text(), "Score 8")
                self.assertEqual(win.tbl_play_weapons.item(0, 0).text(), "Quarterstaff [Eq]")

                # Short Rest restores 5e Wild Shape uses
                self.assertEqual(win.state.feature_uses.get("wild_shape"), 1)
                win._perform_short_rest(rng=random.Random(1))
                self.assertNotIn("wild_shape", win.state.feature_uses)
            finally:
                win.screen_stack.setCurrentIndex(0)
                win._dirty = False
                win.close()

    def test_04_55e_moon_druid_wildshape_temp_hp_moon_ac_and_layout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                win.state = CharacterState(
                    name="Sylva 5.5e",
                    ruleset="5.5e",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_DRUID", 6)],
                    class_id="ID_CLASS_DRUID",
                    level=6,
                    abilities={
                        "strength": 8,
                        "dexterity": 12,
                        "constitution": 14,
                        "intelligence": 11,
                        "wisdom": 18,
                        "charisma": 10,
                    },
                )
                win._recalculate_and_refresh()
                for sel in win.computed.active_selections:
                    if any("Moon" in lbl for _oid, lbl in sel.options):
                        win.state.selections[sel.key] = ["ID_ARCH_MOON"]
                win._recalculate_and_refresh()
                win.resize(1380, 860)
                win.show()
                win.show_builder()
                win._switch_builder_tab(10)
                self.app.processEvents()

                # 5.5e Moon Druid Lv 6: Brown Bear grants +18 Temp HP (3 * 6) and AC 17 (13 + WIS +4)
                self.assertTrue(win._activate_play_wildshape("brown_bear"))
                self.app.processEvents()
                self.assertEqual(win.state.temp_hp, 18)
                self.assertIsNone(win.state.active_animal_form_hp)
                self.assertEqual(win.play_vital_vals["ac"].text(), "17")
                self.assertEqual(win.lbl_play_ws_uses.text(), "Uses: 2/3")

                # Layout check on Wild Shape tab at 100% and 120% scale
                from tests.test_no_ui_overlaps_or_clipping import _collect_layout_issues, _flush

                win._focus_play_wildshape_tab()
                for scale in (1.0, 1.2):
                    win.apply_scale(scale, persist=False)
                    _flush(self.app)
                    issues = _collect_layout_issues(f"WS_{scale}", win)
                    self.assertEqual(issues, [], "\n".join(issues))

                # Revert button returns to normal form
                win.btn_play_ws_banner_revert.click()
                self.assertEqual(win.state.active_animal_form_id, "")
                self.assertTrue(win.play_ws_banner.isHidden())
            finally:
                win.screen_stack.setCurrentIndex(0)
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
