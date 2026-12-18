"""Regression tests ensuring no buttons, combos, or table widgets overlap or clip."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QSplitterHandle,
    QTableWidget,
    QWidget,
)

from aurora_borealis.config import AppConfig
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.ui.dialogs import NewCharacterDialog, RuleOverridesDialog
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.planner_dialog import BuildPlannerDialog
from aurora_borealis.ui.tabs.playing_tab import DiceRollerDialog, RollHistoryDialog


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
      <stat name="dexterity" value="1" />
      <stat name="constitution" value="1" />
      <stat name="intelligence" value="1" />
      <stat name="wisdom" value="1" />
      <stat name="charisma" value="1" />
    </rules>
  </element>
  <element name="Wizard" type="Class" source="PHB" id="ID_CLASS_WIZARD">
    <supports>Arcane</supports>
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true" allowRituals="true">
      <list>Wizard</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE" level="1" />
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_WISDOM" level="1" />
      <grant type="Class Feature" id="ID_CF_ARCANE_RECOVERY" level="1" />
      <grant type="Class Feature" id="ID_CF_QUICK_STRIKE" level="1" />
    </rules>
  </element>
  <element name="Warlock" type="Class" source="PHB" id="ID_CLASS_WARLOCK">
    <supports>Pact</supports>
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Warlock" ability="Charisma" prepare="false" allowRituals="false">
      <list>Warlock</list>
    </spellcasting>
  </element>
  <element name="Arcane Recovery" type="Class Feature" source="PHB" id="ID_CF_ARCANE_RECOVERY">
    <sheet action="Action" usage="1/Long Rest"><description>Recover spell slots on a short rest.</description></sheet>
    <description><p>Once per day during a short rest you recover slots.</p></description>
  </element>
  <element name="Quick Strike" type="Class Feature" source="PHB" id="ID_CF_QUICK_STRIKE">
    <sheet action="Bonus Action" usage="At Will"><description>Make a nimble follow-up move as a bonus action.</description></sheet>
    <description><p>As a bonus action you may take the Dash action.</p></description>
  </element>
  <element name="Fire Bolt" type="Spell" source="PHB" id="ID_SPL_FIRE_BOLT">
    <supports>Wizard</supports>
    <setters>
      <set name="level">0</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">120 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S</set>
    </setters>
    <description><p>You hurl a mote of fire dealing 2d10 fire damage.</p></description>
  </element>
  <element name="Magic Missile" type="Spell" source="PHB" id="ID_SPL_MAGIC_MISSILE">
    <supports>Wizard</supports>
    <setters>
      <set name="level">1</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">120 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S</set>
    </setters>
    <description><p>Each dart hits for 1d4+1 force damage.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="PHB" id="ID_SPL_FIREBALL">
    <supports>Wizard</supports>
    <setters>
      <set name="level">3</set>
      <set name="school">Evocation</set>
      <set name="time">1 Action</set>
      <set name="range">150 feet</set>
      <set name="duration">Instantaneous</set>
      <set name="components">V, S, M</set>
    </setters>
    <description><p>A bright streak deals 8d6 fire damage.</p></description>
  </element>
  <element name="Dagger" type="Weapon" source="PHB" id="ID_WPN_DAGGER">
    <supports>Simple, Finesse, Light, Thrown</supports>
    <setters>
      <set name="damage" type="piercing">1d4</set>
      <set name="range">20/60 ft</set>
      <set name="cost">2 gp</set>
      <set name="weight">1</set>
      <set name="proficiency">Simple Weapons</set>
      <set name="mastery">Nick</set>
    </setters>
    <description><p>A nimble blade.</p></description>
  </element>
  <element name="Scale Mail" type="Armor" source="PHB" id="ID_ARM_SCALE">
    <setters>
      <set name="armor">Medium</set>
      <set name="ac">14 + Dex (max 2)</set>
      <set name="cost">50 gp</set>
      <set name="weight">45</set>
    </setters>
    <description><p>Overlapping metal scales.</p></description>
  </element>
  <element name="Staff of Fire" type="Magic Item" source="DMG" id="ID_MI_STAFF_OF_FIRE">
    <setters>
      <set name="category">Staff</set>
      <set name="attunement">true</set>
      <set name="charges">5</set>
      <set name="weight">4</set>
    </setters>
    <description><p>Grants fire spells using charges.</p></description>
  </element>
</elements>
"""
    (base_dir / "sample.xml").write_text(xml, encoding="utf-8")


def _flush(app: QApplication) -> None:
    for _ in range(4):
        app.processEvents()


def _collect_layout_issues(label: str, root: QWidget) -> list[str]:
    issues: list[str] = []
    widgets = [
        w
        for w in root.findChildren(QWidget)
        if w.isVisible() and w.width() > 0 and w.height() > 0 and not isinstance(w, QSplitterHandle)
    ]

    for b in widgets:
        if not isinstance(b, QAbstractButton):
            continue
        txt = (b.text() or "").strip()
        if txt and b.height() < 16:
            issues.append(f"[{label}] BTN_SHORT({b.objectName() or b.metaObject().className()} '{txt}'): h={b.height()}")
        p = b.parentWidget()
        if p and not isinstance(p, QAbstractScrollArea):
            pp = p.parentWidget()
            if not (p.objectName() == "qt_scrollarea_viewport" and isinstance(pp, QAbstractScrollArea)):
                r = b.geometry()
                pr = p.rect()
                if r.right() > pr.right() + 2 or r.bottom() > pr.bottom() + 2 or r.left() < -2 or r.top() < -2:
                    issues.append(
                        f"[{label}] BTN_CLIP_PARENT({b.objectName() or txt}): rect={r.getRect()} parent={pr.getRect()}"
                    )
        if txt and b.minimumSizeHint().width() > b.width() + 6:
            issues.append(
                f"[{label}] BTN_NARROW({b.objectName() or txt}): w={b.width()} minHintW={b.minimumSizeHint().width()}"
            )

    for c in widgets:
        if not isinstance(c, QComboBox):
            continue
        if c.height() < 18:
            issues.append(f"[{label}] CMB_SHORT({c.objectName()}): h={c.height()}")
        p = c.parentWidget()
        if p and not (p.objectName() == "qt_scrollarea_viewport" and isinstance(p.parentWidget(), QAbstractScrollArea)):
            r = c.geometry()
            pr = p.rect()
            if r.right() > pr.right() + 2 or r.bottom() > pr.bottom() + 2 or r.left() < -2 or r.top() < -2:
                issues.append(f"[{label}] CMB_CLIP({c.objectName()}): rect={r.getRect()} parent={pr.getRect()}")

    interactive = [w for w in widgets if isinstance(w, (QAbstractButton, QComboBox, QTableWidget))]
    by_parent: dict[int, list[QWidget]] = {}
    for w in interactive:
        if w.parentWidget() is not None:
            by_parent.setdefault(id(w.parentWidget()), []).append(w)
    for grp in by_parent.values():
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                w1, w2 = grp[i], grp[j]
                g1, g2 = w1.geometry(), w2.geometry()
                inter = g1.intersected(g2)
                if not inter.isEmpty() and inter.width() > 2 and inter.height() > 2:
                    n1 = getattr(w1, "text", lambda: "")() or w1.objectName() or w1.metaObject().className()
                    n2 = getattr(w2, "text", lambda: "")() or w2.objectName() or w2.metaObject().className()
                    issues.append(
                        f"[{label}] SIBLING_OVERLAP({n1} vs {n2}): {g1.getRect()} & {g2.getRect()}"
                    )

    for t in widgets:
        if not isinstance(t, QTableWidget):
            continue
        vp = t.viewport()
        active_cells: set[QWidget] = set()
        for r in range(t.rowCount()):
            rh = t.rowHeight(r)
            for c in range(t.columnCount()):
                cw = t.cellWidget(r, c)
                if cw is None:
                    continue
                active_cells.add(cw)
                if cw.isVisible():
                    colw = t.columnWidth(c)
                    if cw.width() > colw + 4:
                        issues.append(f"[{label}] TBL_CELL_W({t.objectName()} r{r}c{c}): w={cw.width()} colw={colw}")
                    if cw.height() > rh + 4:
                        issues.append(f"[{label}] TBL_CELL_H({t.objectName()} r{r}c{c}): h={cw.height()} rowh={rh}")
                    for child_btn in cw.findChildren(QAbstractButton):
                        if child_btn.isVisible() and child_btn.height() > rh + 2:
                            issues.append(
                                f"[{label}] TBL_BTN_TALL({t.objectName()} r{r}c{c} '{child_btn.text()}'): h={child_btn.height()} rowh={rh}"
                            )
                        if child_btn.isVisible() and child_btn.geometry().right() > cw.width() + 2:
                            issues.append(
                                f"[{label}] TBL_BTN_RCLIP({t.objectName()} r{r}c{c} '{child_btn.text()}'): right={child_btn.geometry().right()} cellw={cw.width()}"
                            )
        for ch in vp.children():
            if isinstance(ch, QWidget) and ch.isVisible() and ch not in active_cells:
                issues.append(f"[{label}] TBL_ORPHAN({t.objectName()}): {ch.metaObject().className()} {ch.geometry().getRect()}")

    return issues


class TestUiNoOverlapsOrClipping(unittest.TestCase):
    """Verify no UI widget overlap, clipping, squishing, or orphan cell widgets."""

    def test_all_screens_tabs_and_dialogs_at_100_and_120_percent(self) -> None:
        app = QApplication.instance() or QApplication([])
        issues: list[str] = []

        for scale, (win_w, win_h) in ((100, (1280, 760)), (120, (1380, 860))):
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
                    win.resize(win_w, win_h)
                    win.show()
                    win.apply_scale(scale / 100.0, persist=False)
                    _flush(app)

                    screen_names = {0: "Library", 1: "Content", 2: "Homebrew", 3: "Settings", 5: "Companion"}
                    for idx, sname in screen_names.items():
                        win.screen_stack.setCurrentIndex(idx)
                        _flush(app)
                        if idx == 5:
                            for ti in range(win.companion_view.tabs.count()):
                                win.companion_view.tabs.setCurrentIndex(ti)
                                _flush(app)
                                issues.extend(_collect_layout_issues(f"{scale}%:{sname}_t{ti}", win))
                        else:
                            issues.extend(_collect_layout_issues(f"{scale}%:{sname}", win))

                    win.state = CharacterState(
                        name="Lyra Playing",
                        race_id="ID_RACE_HUMAN",
                        classes=[ClassLevel("ID_CLASS_WIZARD", 5), ClassLevel("ID_CLASS_WARLOCK", 2)],
                        class_id="ID_CLASS_WIZARD",
                        level=7,
                        ruleset="5.5e",
                        abilities={
                            "strength": 10,
                            "dexterity": 14,
                            "constitution": 14,
                            "intelligence": 18,
                            "wisdom": 12,
                            "charisma": 14,
                        },
                        known_spells=["ID_SPL_FIRE_BOLT", "ID_SPL_MAGIC_MISSILE", "ID_SPL_FIREBALL"],
                        prepared_spells=["ID_SPL_MAGIC_MISSILE", "ID_SPL_FIREBALL"],
                        weapon_masteries=["ID_WPN_DAGGER"],
                        hp_rolls={1: 8, 2: 6, 3: 5, 4: 7, 5: 6},
                        custom_trackers=[
                            {"name": "Ki Points", "max": 4, "used": 1, "reset": "short"},
                            {"name": "Channel Divinity", "max": 2, "used": 0, "reset": "long"},
                        ],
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
                                element_id="ID_ARM_SCALE",
                                name="Scale Mail",
                                quantity=1,
                                equipped=True,
                                weight=45.0,
                                category="Armor",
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
                            InventoryItem(
                                element_id="",
                                name="Arrows",
                                quantity=20,
                                equipped=False,
                                weight=1.0,
                                category="Ammunition",
                            ),
                        ],
                    )
                    win._recalculate_and_refresh()
                    win.show_builder()
                    _flush(app)
                    issues.extend(_collect_layout_issues(f"{scale}%:TitleBar", win.title_bar))

                    for ti in range(win.builder_tabs_stack.count()):
                        win._switch_builder_tab(ti)
                        _flush(app)
                        if hasattr(win, "tab6_right_tabs") and win.tab6_right_tabs.isVisible():
                            for si in range(win.tab6_right_tabs.count()):
                                win.tab6_right_tabs.setCurrentIndex(si)
                                _flush(app)
                                issues.extend(_collect_layout_issues(f"{scale}%:Skills_sub{si}", win))
                        elif ti == 10 and hasattr(win, "play_right_tabs"):
                            for si in range(win.play_right_tabs.count()):
                                win.play_right_tabs.setCurrentIndex(si)
                                _flush(app)
                                tab_lbl = win.play_right_tabs.tabText(si)
                                if tab_lbl == "Spells" and win.tbl_play_spells.rowCount() > 0:
                                    win.tbl_play_spells.selectRow(0)
                                elif tab_lbl == "Actions":
                                    if win.tbl_play_weapons.rowCount() > 0:
                                        atk_btn = win.tbl_play_weapons.cellWidget(0, 3)
                                        dmg_btn = win.tbl_play_weapons.cellWidget(0, 4)
                                        self.assertIsNotNone(atk_btn)
                                        self.assertIsNotNone(dmg_btn)
                                        self.assertEqual(atk_btn.objectName(), "PlayTableRollBtn")
                                        self.assertEqual(dmg_btn.objectName(), "PlayTableDmgBtn")
                                        win.tbl_play_weapons.selectRow(0)
                                    if win.tbl_play_actions.rowCount() > 0:
                                        act_consumable = {}
                                        for r_act in range(win.tbl_play_actions.rowCount()):
                                            act_name = win.tbl_play_actions.item(r_act, 0).text()
                                            act_consumable[act_name] = (
                                                win.tbl_play_actions.cellWidget(r_act, 3) is not None
                                            )
                                        self.assertTrue(act_consumable.get("Arcane Recovery"))
                                        self.assertFalse(act_consumable.get("Quick Strike"))
                                        win.tbl_play_actions.selectRow(0)
                                    act_sizes = win.play_actions_splitter.sizes()
                                    self.assertGreater(
                                        act_sizes[0],
                                        act_sizes[1] * 2,
                                        f"Expected wider Actions left pane at {scale}%: {act_sizes}",
                                    )
                                elif tab_lbl == "Inventory":
                                    inv_use_btns = {
                                        win.tbl_play_inventory.item(r_inv, 0).text(): (
                                            win.tbl_play_inventory.cellWidget(r_inv, 4) is not None
                                        )
                                        for r_inv in range(win.tbl_play_inventory.rowCount())
                                    }
                                    self.assertFalse(inv_use_btns.get("Dagger"))
                                    self.assertFalse(inv_use_btns.get("Scale Mail"))
                                    self.assertFalse(inv_use_btns.get("Staff of Fire"))
                                    self.assertTrue(inv_use_btns.get("Arrows"))
                                _flush(app)
                                if si == 0:
                                    # Single-row HP controls (Damage, Heal, Full only) & square equal-size vital pills
                                    hp_row_btns = [
                                        win.btn_play_damage,
                                        win.btn_play_heal,
                                        win.btn_play_hp_full,
                                    ]
                                    removed_quick = [
                                        b
                                        for b in win.btn_play_damage.parentWidget().findChildren(QAbstractButton)
                                        if (b.text() or "").strip() in {"-5", "-1", "+1", "+5"}
                                    ]
                                    self.assertEqual(removed_quick, [])
                                    ys = [b.geometry().center().y() for b in hp_row_btns]
                                    self.assertLessEqual(max(ys) - min(ys), 4)
                                    for b in hp_row_btns:
                                        self.assertGreaterEqual(b.height(), 28)
                                    self.assertEqual(win.btn_play_init.objectName(), "PlayVitalRollBtn")
                                    pill_sizes = {(p.width(), p.height()) for p in win.play_vital_pills}
                                    self.assertEqual(len(win.play_vital_pills), 5)
                                    self.assertEqual(len(pill_sizes), 1, f"Vital sizes differ: {pill_sizes}")
                                    for p in win.play_vital_pills:
                                        self.assertEqual(p.width(), p.height())
                                    for vlbl in win.play_vital_vals.values():
                                        self.assertEqual(vlbl.objectName(), "PlayVitalValue")
                                        self.assertEqual(vlbl.parentWidget().objectName(), "PlayVitalPill")
                                    self.assertEqual([b.text() for b in win.chk_play_ds_succ + win.chk_play_ds_fail], [""] * 6)
                                    self.assertEqual([b.property("_aurora_ds_icon") for b in win.chk_play_ds_succ], ["check"] * 3)
                                    self.assertEqual([b.property("_aurora_ds_icon") for b in win.chk_play_ds_fail], ["x"] * 3)
                                    for b in win.chk_play_ds_succ:
                                        self.assertEqual(b.objectName(), "DeathSaveBox")
                                        self.assertEqual(b.property("ds_kind"), "succ")
                                        self.assertFalse(b.icon().isNull())
                                    for b in win.chk_play_ds_fail:
                                        self.assertEqual(b.objectName(), "DeathSaveBox")
                                        self.assertEqual(b.property("ds_kind"), "fail")
                                        self.assertFalse(b.icon().isNull())
                                issues.extend(_collect_layout_issues(f"{scale}%:Playing_sub{si}", win))
                        else:
                            issues.extend(_collect_layout_issues(f"{scale}%:Builder_t{ti}", win))

                    for dlg_label, dlg in (
                        ("NewCharDlg", NewCharacterDialog(win)),
                        ("OverridesDlg", RuleOverridesDialog(win.state, win)),
                        (
                            "DiceRollerDlg",
                            DiceRollerDialog(
                                get_mode=lambda: "normal",
                                set_mode=lambda _m: None,
                                on_roll=lambda _l, _e: None,
                                parent=win,
                            ),
                        ),
                        ("RollHistoryDlg", RollHistoryDialog(["<b>Attack</b>: 18"], on_clear=lambda: None, parent=win)),
                        ("PlannerDlg", BuildPlannerDialog(win.state, win.computed, win.repo, win)),
                    ):
                        if dlg_label == "NewCharDlg":
                            dlg.resize(round(560 * scale / 100), round(480 * scale / 100))
                        dlg.show()
                        _flush(app)
                        issues.extend(_collect_layout_issues(f"{scale}%:{dlg_label}", dlg))
                        dlg.close()
                finally:
                    win.screen_stack.setCurrentIndex(0)
                    win._dirty = False
                    win.close()

        self.assertEqual(issues, [], "\n".join(issues))
