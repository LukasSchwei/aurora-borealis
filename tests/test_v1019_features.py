"""Regression tests for v1.0.19 features and fixes."""

from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QPushButton

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine, condition_speed_zero, evaluate_roll_modifiers
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.ui.icons import install_aurora_proxy_style, theme_icon_color
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.tabs.playing_tab import DiceRollerDialog, _HpTempProgressBar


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
      <stat name="intelligence" value="1" />
      <stat name="wisdom" value="1" />
      <stat name="charisma" value="1" />
    </rules>
  </element>
  <element name="Fighter" type="Class" source="PHB" id="ID_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_STRENGTH" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SKILL_PERCEPTION" level="1" />
    </rules>
  </element>
  <element name="Wizard" type="Class" source="PHB" id="ID_CLASS_WIZARD">
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true" allowRituals="true">
      <list>Wizard</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_WISDOM" level="1" />
    </rules>
  </element>
  <element name="Detect Magic" type="Spell" source="PHB" id="ID_SPL_DETECT_MAGIC">
    <supports>Wizard</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Divination</set>
      <set name="isConcentration">true</set>
    </setters>
  </element>
  <element name="Dagger" type="Weapon" source="PHB" id="ID_WPN_DAGGER">
    <setters>
      <set name="damage">1d4</set>
      <set name="damage_type">piercing</set>
    </setters>
  </element>
</elements>
"""
    (base_dir / "core.xml").write_text(xml, encoding="utf-8")


class _FixedRng:
    def __init__(self, seq: list[int]) -> None:
        self._seq = list(seq)
        self._idx = 0

    def randint(self, _a: int, _b: int) -> int:
        val = self._seq[self._idx % len(self._seq)]
        self._idx += 1
        return val


class V1019FeaturesTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        install_aurora_proxy_style(cls.app, "dark")

    def _make_win(self, root: Path) -> MainWindow:
        data_dir = root / "elements"
        custom_dir = root / "custom"
        chars_dir = root / "chars"
        custom_dir.mkdir(exist_ok=True)
        chars_dir.mkdir(exist_ok=True)
        _write_sample_repo(data_dir)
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

    def test_01_window_snap_helpers_and_maximize_hint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                flags = win.windowFlags()
                self.assertTrue(bool(flags & Qt.WindowType.WindowMaximizeButtonHint))
                self.assertTrue(bool(flags & Qt.WindowType.WindowMinimizeButtonHint))

                avail = QRect(0, 0, 1920, 1080)
                fake_screen = mock.MagicMock()
                fake_screen.availableGeometry.return_value = avail

                with mock.patch("aurora_borealis.ui.widgets.title_bar.QGuiApplication.screenAt", return_value=fake_screen):
                    win.setGeometry(100, 100, 900, 600)
                    res_top = win.title_bar._snap_to_screen_edge(QPoint(800, 2))
                    self.assertEqual(res_top, "maximize")
                    self.assertTrue(win.isMaximized())

                    win.showNormal()
                    self.app.processEvents()
                    res_left = win.title_bar._snap_to_screen_edge(QPoint(2, 450))
                    self.assertEqual(res_left, "left")
                    self.assertEqual(win.geometry(), QRect(0, 0, 960, 1080))

                    res_right = win.title_bar._snap_to_screen_edge(QPoint(1918, 450))
                    self.assertEqual(res_right, "right")
                    self.assertEqual(win.geometry(), QRect(960, 0, 960, 1080))

                    res_tl = win.title_bar._snap_to_screen_edge(QPoint(5, 5))
                    self.assertEqual(res_tl, "top-left")
                    self.assertEqual(win.geometry(), QRect(0, 0, 960, 540))

                    res_br = win.title_bar._snap_to_screen_edge(QPoint(1915, 1075))
                    self.assertEqual(res_br, "bottom-right")
                    self.assertEqual(win.geometry(), QRect(960, 540, 960, 540))
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_02_playing_tab_dice_icon_color_matches_state_and_theme(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                win.show_builder()
                play_btn = win.nav_buttons[10]

                # Inactive on dark theme -> muted
                win._switch_builder_tab(0)
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("dark", "muted"),
                )

                # Hover while inactive -> default text color
                win.title_bar._theme = "dark"
                self.app.sendEvent(play_btn, QEvent(QEvent.Type.Enter))
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("dark", "default"),
                )
                self.app.sendEvent(play_btn, QEvent(QEvent.Type.Leave))
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("dark", "muted"),
                )

                # Active on dark theme -> primary (pill_active_fg)
                win._switch_builder_tab(10)
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("dark", "primary"),
                )

                # Switch to light theme -> active light primary, inactive light muted
                win.apply_theme("light", persist=False)
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("light", "primary"),
                )
                win._switch_builder_tab(0)
                self.assertEqual(
                    play_btn.property("_aurora_icon_applied")[1],
                    theme_icon_color("light", "muted"),
                )
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_03_dice_roller_is_modeless_and_syncs_with_main_window(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                win.show_builder()
                win._switch_builder_tab(10)
                win._open_dice_roller_dialog()
                dlg = getattr(win, "_dice_roller_dialog", None)
                self.assertIsInstance(dlg, DiceRollerDialog)
                self.assertFalse(dlg.isModal())
                self.assertEqual(dlg.windowModality(), Qt.WindowModality.NonModal)
                self.assertTrue(dlg.isVisible())

                # Second click reuses existing dialog instead of creating a second one
                win._open_dice_roller_dialog()
                self.assertIs(getattr(win, "_dice_roller_dialog", None), dlg)

                # Bidirectional roll mode sync while open
                win._set_play_roll_mode("adv")
                self.assertEqual(dlg._mode_btns["adv"].objectName(), "PrimaryBtn")
                dlg._pick_mode("dis")
                self.assertEqual(win._play_roll_mode, "dis")
                self.assertEqual(win.play_mode_btns["dis"].objectName(), "PrimaryBtn")

                # Can still interact with MainWindow while DiceRollerDialog is open
                win._switch_builder_tab(0)
                self.assertEqual(win.builder_tabs_stack.currentIndex(), 0)
                self.assertTrue(dlg.isVisible())

                dlg.close()
                self.app.processEvents()
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_04_exhaustion_and_conditions_in_engine_and_rolls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                # 5e Exhaustion rules
                st5 = CharacterState(
                    name="Borin 5e",
                    ruleset="5e",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_FIGHTER", 4)],
                    class_id="ID_CLASS_FIGHTER",
                    level=4,
                    abilities={"strength": 16, "dexterity": 14, "constitution": 14, "intelligence": 10, "wisdom": 12, "charisma": 10},
                )
                base_comp = win.engine.evaluate(st5)

                st5.exhaustion_level = 1
                comp1 = win.engine.evaluate(st5)
                self.assertEqual(comp1.passive_perception, base_comp.passive_perception - 5)

                st5.exhaustion_level = 2
                comp2 = win.engine.evaluate(st5)
                self.assertEqual(comp2.speed, base_comp.speed // 2)

                st5.exhaustion_level = 4
                comp4 = win.engine.evaluate(st5)
                self.assertEqual(comp4.max_hp, base_comp.max_hp // 2)

                st5.exhaustion_level = 5
                comp5 = win.engine.evaluate(st5)
                self.assertEqual(comp5.speed, 0)

                # 5.5e Exhaustion rules: -2/level on Initiative, Saves, Skills, Attacks and -5 ft/level speed
                st55 = CharacterState(
                    name="Borin 55e",
                    ruleset="5.5e",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_FIGHTER", 4)],
                    class_id="ID_CLASS_FIGHTER",
                    level=4,
                    exhaustion_level=2,
                    abilities={"strength": 16, "dexterity": 14, "constitution": 14, "intelligence": 10, "wisdom": 12, "charisma": 10},
                )
                comp55 = win.engine.evaluate(st55)
                self.assertEqual(comp55.exhaustion_d20_penalty, -4)
                # DEX 14+1=15 (+2) with -4 exhaustion = -2 Initiative
                self.assertEqual(comp55.initiative, -2)
                self.assertEqual(comp55.speed, 20)

                # Condition speed zero and roll modifiers
                self.assertTrue(condition_speed_zero(["Grappled"], "5.5e"))
                self.assertTrue(condition_speed_zero(["Restrained"], "5e"))
                self.assertTrue(condition_speed_zero(["Stunned"], "5e"))
                self.assertFalse(condition_speed_zero(["Stunned"], "5.5e"))

                # Advantage + Disadvantage cancel out
                mod_cancel = evaluate_roll_modifiers(
                    ruleset="5e",
                    exhaustion_level=0,
                    conditions=["Invisible", "Prone"],
                    roll_kind="attack",
                    manual_mode="normal",
                )
                self.assertEqual(mod_cancel["effective_mode"], "normal")

                # Live roll integration on MainWindow
                win.state = CharacterState(
                    name="Caster 5e",
                    ruleset="5e",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_WIZARD", 4)],
                    class_id="ID_CLASS_WIZARD",
                    level=4,
                    known_spells=["ID_SPL_DETECT_MAGIC"],
                    prepared_spells=["ID_SPL_DETECT_MAGIC"],
                    concentration_spell_id="ID_SPL_DETECT_MAGIC",
                    inventory=[InventoryItem(element_id="ID_WPN_DAGGER", name="Dagger", equipped=True, category="Weapon")],
                    abilities={"strength": 10, "dexterity": 14, "constitution": 12, "intelligence": 16, "wisdom": 12, "charisma": 10},
                )
                win._recalculate_and_refresh()

                # Poisoned gives Disadvantage on skill checks & attacks (picks lower of 18, 5 -> 5)
                idx_pois = win.cmb_play_condition.findData("Poisoned")
                win.cmb_play_condition.setCurrentIndex(idx_pois)
                self.assertIn("Poisoned", win.state.conditions)
                res_chk = win._roll_and_log(
                    "Perception", "1d20+3", roll_kind="skill", ability="wisdom", rng=_FixedRng([18, 5])
                )
                self.assertEqual(res_chk["mode"], "dis")
                self.assertEqual(res_chk["raw_d20"], 5)

                # Damage ignores condition Disadvantage
                res_dmg = win._roll_and_log(
                    "Dagger Damage", "1d4+2", ignore_adv=True, roll_kind="damage", rng=_FixedRng([3])
                )
                self.assertEqual(res_dmg["mode"], "normal")
                self.assertEqual(res_dmg["total"], 5)

                # Paralyzed breaks concentration, sets speed=0, and auto-fails STR/DEX saves
                idx_para = win.cmb_play_condition.findData("Paralyzed")
                win.cmb_play_condition.setCurrentIndex(idx_para)
                self.assertEqual(win.state.concentration_spell_id, "")
                self.assertEqual(win.computed.speed, 0)
                res_dex_save = win._roll_and_log(
                    "Dexterity Save", "1d20+2", roll_kind="save", ability="dexterity", rng=_FixedRng([20])
                )
                self.assertTrue(res_dex_save.get("auto_fail"))
                self.assertEqual(win.play_roll_popup.lbl_total.text(), "FAIL")

                # CON save still rolls normally (with Disadvantage from Poisoned? Poisoned is checks/attacks, not saves)
                res_con_save = win._roll_and_log(
                    "Constitution Save", "1d20+1", roll_kind="save", ability="constitution", rng=_FixedRng([14])
                )
                self.assertFalse(res_con_save.get("auto_fail"))
                self.assertEqual(res_con_save["total"], 15)
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_05_temp_hp_bar_rest_clearing_and_separate_heal_input(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                win.state = CharacterState(
                    name="HP Tester",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_FIGHTER", 3)],
                    class_id="ID_CLASS_FIGHTER",
                    level=3,
                    abilities={"strength": 16, "dexterity": 12, "constitution": 14, "intelligence": 10, "wisdom": 10, "charisma": 10},
                )
                win._recalculate_and_refresh()
                max_hp = win.computed.max_hp

                self.assertIsInstance(win.play_hp_bar, _HpTempProgressBar)
                win.spn_play_temp_hp.setValue(8)
                self.assertEqual(win.play_hp_bar.temp_hp(), 8)
                self.assertNotEqual(
                    win.play_hp_bar.temp_hp_color_hex(),
                    win.play_hp_bar.normal_hp_color_hex(),
                )
                self.assertFalse(win.play_hp_bar.grab().isNull())

                # Separate Damage and Heal input fields (larger than compact quick HP buttons)
                win.resize(1380, 860)
                win.show()
                win.show_builder()
                win._switch_builder_tab(10)
                self.app.processEvents()
                self.assertIsNot(win.spn_play_hp_amount, win.spn_play_heal_amount)
                self.assertGreaterEqual(win.spn_play_hp_amount.width(), 68)
                self.assertGreaterEqual(win.spn_play_heal_amount.width(), 68)
                quick_btns = [
                    b
                    for b in win.btn_play_damage.parentWidget().findChildren(QPushButton)
                    if b.objectName() == "HpQuickBtn"
                ]
                self.assertEqual(len(quick_btns), 1)
                self.assertIs(quick_btns[0], win.btn_play_hp_full)
                self.assertEqual(
                    [
                        b
                        for b in win.btn_play_damage.parentWidget().findChildren(QPushButton)
                        if (b.text() or "").strip() in {"-5", "-1", "+1", "+5"}
                    ],
                    [],
                )
                self.assertGreater(win.spn_play_hp_amount.width(), win.btn_play_hp_full.width())
                self.assertGreater(win.spn_play_heal_amount.width(), win.btn_play_hp_full.width())

                # All 5 vital pills are square (width == height)
                self.assertEqual(len(win.play_vital_pills), 5)
                for p in win.play_vital_pills:
                    self.assertEqual(p.width(), p.height())

                # Playing sub-tabs use short clean labels (Wild Shape hidden for non-Wild-Shape Fighter)
                tab_titles = [
                    win.play_right_tabs.tabText(i)
                    for i in range(win.play_right_tabs.count())
                ]
                self.assertEqual(tab_titles, ["Actions", "Spells", "Inventory", "Trackers", "Features", "Notes"])

                # Wider Full button
                self.assertGreaterEqual(win.btn_play_hp_full.width(), 58)

                # Spell level color coding applies ONLY to square SpellSlotPip buttons, not SpellSlotGroup
                from aurora_borealis.ui.styles import get_stylesheet
                from aurora_borealis.ui.widgets.item_icons import SPELL_LEVEL_COLORS, spell_level_colors

                qss = get_stylesheet("dark", 1.0)
                self.assertNotIn("QFrame#SpellSlotGroup[spell_level=", qss)
                for lv in range(1, 10):
                    fg, bg = spell_level_colors(lv)
                    self.assertEqual((fg, bg), SPELL_LEVEL_COLORS[str(lv)])
                    self.assertIn(f'QPushButton#SpellSlotPip[spell_level="{lv}"]', qss)
                    self.assertIn(f'QPushButton#SpellSlotPip[spell_level="{lv}"][available="true"]', qss)
                win.spn_play_hp_amount.setValue(12)  # consumes 8 temp + 4 real HP
                win.spn_play_heal_amount.setValue(3)
                win.btn_play_damage.click()
                self.assertEqual(win.state.temp_hp, 0)
                self.assertEqual(win.state.current_hp, max_hp - 4)
                win.btn_play_heal.click()
                self.assertEqual(win.state.current_hp, max_hp - 1)

                # Short Rest clears Temp HP (default half-HP mode)
                win.spn_play_temp_hp.setValue(6)
                win._perform_short_rest()
                self.assertEqual(win.state.temp_hp, 0)
                self.assertEqual(win.spn_play_temp_hp.value(), 0)
                self.assertEqual(win.play_hp_bar.temp_hp(), 0)

                # Short Rest clears Temp HP (Hit Dice mode)
                win.spn_play_temp_hp.setValue(9)
                win._perform_short_rest(spend_hit_dice={"d10": 1}, rng=random.Random(1))
                self.assertEqual(win.state.temp_hp, 0)

                # Long Rest clears Temp HP
                win.spn_play_temp_hp.setValue(11)
                win._perform_long_rest()
                self.assertEqual(win.state.temp_hp, 0)
                self.assertEqual(win.spn_play_temp_hp.value(), 0)
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_06_library_companions_filter_plus_creates_companion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_win(Path(td))
            try:
                sv = win.select_view
                char_hits: list[int] = []
                comp_hits: list[int] = []
                sv.new_character_requested.disconnect()
                sv.new_companion_requested.disconnect()
                sv.new_character_requested.connect(lambda: char_hits.append(1))
                sv.new_companion_requested.connect(lambda: comp_hits.append(1))

                def _plus_btn() -> QPushButton:
                    self.app.processEvents()
                    btns = [b for b in sv.findChildren(QPushButton) if b.objectName() == "NewCharDashedCard"]
                    self.assertEqual(len(btns), 1)
                    return btns[0]

                # Default "All" -> creates character
                sv._set_filter("all")
                _plus_btn().click()
                self.assertEqual(len(char_hits), 1)
                self.assertEqual(len(comp_hits), 0)

                # "Companions" quick pill -> creates companion
                sv._set_filter("comp")
                btn = _plus_btn()
                self.assertIn("Companion", btn.toolTip())
                btn.click()
                self.assertEqual(len(char_hits), 1)
                self.assertEqual(len(comp_hits), 1)

                # Back to "All", then Ruleset dropdown = "Companion" -> creates companion
                sv._set_filter("all")
                rs_idx = sv.cmb_filter_ruleset.findData("Companion")
                self.assertGreaterEqual(rs_idx, 0)
                sv.cmb_filter_ruleset.setCurrentIndex(rs_idx)
                btn2 = _plus_btn()
                self.assertIn("Companion", btn2.toolTip())
                btn2.click()
                self.assertEqual(len(comp_hits), 2)
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()

    def test_07_numeric_multi_inspiration_and_popup_inspiration_reroll(self) -> None:
        from aurora_borealis.config import load_config
        from aurora_borealis.persistence import load_dnd5e, save_dnd5e

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            win = self._make_win(root)
            try:
                win.state = CharacterState(
                    name="Insp Hero",
                    race_id="ID_RACE_HUMAN",
                    classes=[ClassLevel("ID_CLASS_FIGHTER", 3)],
                    class_id="ID_CLASS_FIGHTER",
                    level=3,
                )
                win._recalculate_and_refresh()
                win.resize(1380, 860)
                win.show()
                win.show_builder()
                win._switch_builder_tab(10)
                self.app.processEvents()

                # Default single-point inspiration mode (0 <-> 1)
                self.assertFalse(win.config.allow_multiple_inspiration)
                self.assertEqual(win.btn_play_inspiration.text(), "Inspiration: 0")
                self.assertEqual(win.btn_play_inspiration.property("_aurora_icon_name"), "sparkles")
                self.assertTrue(win.btn_play_insp_minus.isHidden())
                self.assertTrue(win.btn_play_insp_plus.isHidden())

                # Roll without inspiration -> Inspiration Re-roll button is hidden
                win._roll_and_log("Perception", "1d20+2", roll_kind="skill", ability="wisdom", rng=_FixedRng([8]))
                self.assertFalse(win.play_roll_popup.isHidden())
                self.assertTrue(win.play_roll_popup.btn_reroll.isVisible())
                self.assertTrue(win.play_roll_popup.btn_insp_reroll.isHidden())

                # Toggle inspiration on (1) -> Inspiration Re-roll button appears with sparkles icon
                win.btn_play_inspiration.click()
                self.assertEqual(win.state.heroic_inspiration, 1)
                self.assertEqual(win.btn_play_inspiration.text(), "Inspiration: 1")
                win._roll_and_log("Perception", "1d20+2", roll_kind="skill", ability="wisdom", rng=_FixedRng([5]))
                self.assertFalse(win.play_roll_popup.btn_insp_reroll.isHidden())
                self.assertEqual(win.play_roll_popup.btn_insp_reroll.text(), "Re-roll")
                self.assertEqual(win.play_roll_popup.btn_insp_reroll.property("_aurora_icon_name"), "sparkles")
                self.assertEqual(win.play_roll_popup.btn_insp_reroll.property("_aurora_icon_color"), "")
                self.assertEqual(win.play_roll_popup.btn_close.property("_aurora_icon_name"), "x")
                self.assertEqual(win.play_roll_popup.btn_close.text(), "")
                self.assertEqual(win.btn_play_insp_minus.property("_aurora_icon_name"), "minus")
                self.assertEqual(win.btn_play_insp_plus.property("_aurora_icon_name"), "plus")
                self.assertEqual(win.btn_play_insp_minus.text(), "")
                self.assertEqual(win.btn_play_insp_plus.text(), "")
                self.assertEqual(win.btn_save.property("_aurora_icon_name"), "save")
                self.assertNotIn("•", win.btn_save.text())
                self.assertNotIn("✓", win.btn_save.text())

                # Clicking Inspiration Re-roll spends 1 inspiration, rerolls, and hides button when 0 left
                win.play_roll_popup.btn_insp_reroll.click()
                self.assertEqual(win.state.heroic_inspiration, 0)
                self.assertEqual(win.btn_play_inspiration.text(), "Inspiration: 0")
                self.assertTrue(win.play_roll_popup.btn_insp_reroll.isHidden())
                self.assertTrue(any("Spent 1 Inspiration" in line for line in win._play_roll_history))

                # Enable Allow Multiple Inspiration Points in Settings
                win.settings_view.chk_allow_multiple_inspiration.setChecked(True)
                self.assertTrue(win.config.allow_multiple_inspiration)
                self.assertTrue(load_config(root / "config.json").allow_multiple_inspiration)
                self.assertFalse(win.btn_play_insp_minus.isHidden())
                self.assertFalse(win.btn_play_insp_plus.isHidden())

                # Stack up to 3 inspiration points
                win.btn_play_insp_plus.click()
                win.btn_play_insp_plus.click()
                win.btn_play_inspiration.click()
                self.assertEqual(win.state.heroic_inspiration, 3)
                self.assertEqual(win.btn_play_inspiration.text(), "Inspiration: 3")

                # XML save & load preserves numeric inspiration count
                save_path = root / "chars" / "insp_hero.dnd5e"
                save_dnd5e(win.state, win.repo, win.computed, save_path)
                loaded = load_dnd5e(save_path, win.repo)
                self.assertEqual(loaded.heroic_inspiration, 3)

                # Inspiration reroll spends 1 (3 -> 2) and keeps Inspiration Re-roll visible
                win._roll_and_log("Attack", "1d20+5", roll_kind="attack", rng=_FixedRng([7]))
                self.assertFalse(win.play_roll_popup.btn_insp_reroll.isHidden())
                win.play_roll_popup.btn_insp_reroll.click()
                self.assertEqual(win.state.heroic_inspiration, 2)
                self.assertFalse(win.play_roll_popup.btn_insp_reroll.isHidden())

                # Disabling Allow Multiple Inspiration clamps back to 1
                win.settings_view.chk_allow_multiple_inspiration.setChecked(False)
                self.assertEqual(win.state.heroic_inspiration, 1)
                self.assertEqual(win.btn_play_inspiration.text(), "Inspiration: 1")
                self.assertTrue(win.btn_play_insp_minus.isHidden())

                # Spell slot pips use custom SVG circle/diamond icons instead of glyph text
                win.state.classes = [ClassLevel("ID_CLASS_WIZARD", 3)]
                win.state.class_id = "ID_CLASS_WIZARD"
                win.state.sync_from_classes()
                win._recalculate_and_refresh()
                self.app.processEvents()
                pips = [b for b in win.play_slots_box.findChildren(QPushButton) if b.objectName() == "SpellSlotPip"]
                self.assertGreater(len(pips), 0)
                for pip in pips:
                    self.assertEqual(pip.text(), "")
                    self.assertIn(
                        pip.property("_aurora_icon_name"),
                        ("circle-filled", "circle-outline", "diamond-filled", "diamond-outline"),
                    )
                    self.assertFalse(pip.icon().isNull())
            finally:
                win.screen_stack.setCurrentWidget(win.select_view)
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
