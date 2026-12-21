"""Active combat buffs, class toggles, and custom temporary modifiers for Playing tab."""

from __future__ import annotations

import html
import math
import re
import uuid
from typing import Optional

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...engine import CONDITION_EFFECT_SUMMARIES
from ...loader import ContentRepository
from ...models import CharacterState, ComputedCharacter
from ..icons import apply_button_icon
from ..ui_helpers import clear_layout_widgets, ensure_widgets_fit, fit_button

STANDARD_CONDITIONS: tuple[str, ...] = (
    "Blinded",
    "Charmed",
    "Deafened",
    "Frightened",
    "Grappled",
    "Incapacitated",
    "Invisible",
    "Paralyzed",
    "Petrified",
    "Poisoned",
    "Prone",
    "Restrained",
    "Stunned",
    "Unconscious",
)

BUILTIN_COMBAT_BUFFS: list[dict] = [
    {"id": "rage", "name": "Rage", "hint": "Scaled melee dmg (+2/+3/+4), Adv STR checks/saves, phys. resist"},
    {"id": "reckless", "name": "Reckless Attack", "hint": "Advantage on attack rolls"},
    {"id": "sneak_attack", "name": "Sneak Attack", "hint": "Adds Rogue Sneak Attack dice (+Xd6) to damage"},
    {"id": "bless", "name": "Bless", "hint": "+1d4 to attack rolls and saving throws"},
    {"id": "guidance", "name": "Guidance", "hint": "+1d4 to ability checks and skill rolls"},
    {"id": "shield_spell", "name": "Shield", "hint": "+5 AC until next turn"},
    {"id": "shield_of_faith", "name": "Shield of Faith", "hint": "+2 AC"},
    {"id": "haste", "name": "Haste", "hint": "+2 AC, Double Speed, Adv DEX saves"},
    {"id": "gwm_ss", "name": "Power Attack (-5/+10)", "hint": "-5 to attack rolls, +10 to damage"},
    {"id": "bardic_insp", "name": "Bardic Inspiration (+1d6)", "hint": "+1d6 to next attack, check, or save"},
]

_BUFF_BY_ID: dict[str, dict] = {b["id"]: b for b in BUILTIN_COMBAT_BUFFS}


def _class_level(state: CharacterState, repo: ContentRepository, keyword: str) -> int:
    total = 0
    for cl in state.normalized_classes():
        cel = repo.get(cl.class_id)
        if cel and keyword in cel.name.lower():
            total += max(0, int(cl.level or 0))
    return total


def _parse_bonus_expr(expr: str) -> tuple[int, list[str]]:
    """Split a bonus string like '+1d4+2' or '-5' into (flat_bonus, dice_terms)."""
    flat = 0
    dice: list[str] = []
    cleaned = str(expr or "").strip()
    if not cleaned:
        return 0, []
    for m in re.finditer(r"([+-]?)\s*(\d*[dD]\d+|\d+)", cleaned):
        sign = -1 if m.group(1) == "-" else 1
        tok = m.group(2)
        if "d" in tok.lower():
            prefix = "-" if sign < 0 else ""
            dice.append(f"{prefix}{tok.lower()}")
        else:
            flat += sign * int(tok)
    return flat, dice


def compute_active_buff_modifiers(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
) -> dict:
    """Aggregate all active built-in and custom combat buff effects."""
    _ = computed
    ac_bonus = 0
    speed_bonus = 0
    speed_mult = 1.0
    attack_bonus = 0
    attack_dice: list[str] = []
    damage_bonus = 0
    damage_dice: list[str] = []
    melee_damage_bonus = 0
    save_bonus = 0
    save_dice: list[str] = []
    check_bonus = 0
    check_dice: list[str] = []
    adv_attacks = False
    adv_str_checks = False
    adv_str_saves = False
    adv_dex_saves = False
    resistances: list[str] = []
    active_names: list[str] = []

    active_ids = list(getattr(state, "active_buffs", None) or [])
    for bid in active_ids:
        if bid == "rage":
            barb_lvl = _class_level(state, repo, "barbarian") or max(1, int(state.level or 1))
            r_dmg = 4 if barb_lvl >= 16 else (3 if barb_lvl >= 9 else 2)
            melee_damage_bonus += r_dmg
            adv_str_checks = True
            adv_str_saves = True
            resistances.extend(["Bludgeoning", "Piercing", "Slashing"])
            active_names.append(f"Rage (+{r_dmg} melee)")
        elif bid == "reckless":
            adv_attacks = True
            active_names.append("Reckless Attack")
        elif bid == "sneak_attack":
            rogue_lvl = _class_level(state, repo, "rogue") or max(1, int(state.level or 1))
            sn_dice = max(1, math.ceil(rogue_lvl / 2))
            damage_dice.append(f"{sn_dice}d6")
            active_names.append(f"Sneak Attack (+{sn_dice}d6)")
        elif bid == "bless":
            attack_dice.append("1d4")
            save_dice.append("1d4")
            active_names.append("Bless (+1d4)")
        elif bid == "guidance":
            check_dice.append("1d4")
            active_names.append("Guidance (+1d4)")
        elif bid == "shield_spell":
            ac_bonus += 5
            active_names.append("Shield (+5 AC)")
        elif bid == "shield_of_faith":
            ac_bonus += 2
            active_names.append("Shield of Faith (+2 AC)")
        elif bid == "haste":
            ac_bonus += 2
            speed_mult *= 2.0
            adv_dex_saves = True
            active_names.append("Haste (+2 AC, 2× Spd)")
        elif bid == "gwm_ss":
            attack_bonus -= 5
            damage_bonus += 10
            active_names.append("Power Attack (-5/+10)")
        elif bid == "bardic_insp":
            attack_dice.append("1d6")
            save_dice.append("1d6")
            check_dice.append("1d6")
            active_names.append("Bardic Insp (+1d6)")

    for cb in getattr(state, "custom_buffs", None) or []:
        if not isinstance(cb, dict) or not cb.get("active", True):
            continue
        cname = str(cb.get("name") or "").strip()
        if not cname:
            continue
        ac_bonus += int(cb.get("ac", 0) or 0)
        speed_bonus += int(cb.get("speed", 0) or 0)
        af, ad = _parse_bonus_expr(str(cb.get("attack") or ""))
        df, dd = _parse_bonus_expr(str(cb.get("damage") or ""))
        sf, sd = _parse_bonus_expr(str(cb.get("save") or ""))
        cf, cd = _parse_bonus_expr(str(cb.get("check") or ""))
        attack_bonus += af
        attack_dice.extend(ad)
        damage_bonus += df
        damage_dice.extend(dd)
        save_bonus += sf
        save_dice.extend(sd)
        check_bonus += cf
        check_dice.extend(cd)
        active_names.append(cname)

    summary_parts: list[str] = []
    if ac_bonus:
        summary_parts.append(f"AC {ac_bonus:+d}")
    if speed_mult > 1.0:
        summary_parts.append(f"{speed_mult:g}× Speed")
    if speed_bonus:
        summary_parts.append(f"Speed {speed_bonus:+d} ft")
    if attack_bonus or attack_dice:
        toks = ([f"{attack_bonus:+d}"] if attack_bonus else []) + [f"+{d}" if not d.startswith("-") else d for d in attack_dice]
        summary_parts.append(f"Atk {''.join(toks)}")
    if damage_bonus or damage_dice or melee_damage_bonus:
        toks = []
        if damage_bonus:
            toks.append(f"{damage_bonus:+d}")
        if melee_damage_bonus:
            toks.append(f"{melee_damage_bonus:+d} melee")
        toks.extend(f"+{d}" if not d.startswith("-") else d for d in damage_dice)
        summary_parts.append(f"Dmg {' '.join(toks)}")
    if save_bonus or save_dice:
        toks = ([f"{save_bonus:+d}"] if save_bonus else []) + [f"+{d}" if not d.startswith("-") else d for d in save_dice]
        summary_parts.append(f"Save {''.join(toks)}")
    if check_bonus or check_dice:
        toks = ([f"{check_bonus:+d}"] if check_bonus else []) + [f"+{d}" if not d.startswith("-") else d for d in check_dice]
        summary_parts.append(f"Check {''.join(toks)}")
    if resistances:
        summary_parts.append("Resist: " + "/".join(dict.fromkeys(resistances)))

    return {
        "ac_bonus": ac_bonus,
        "speed_bonus": speed_bonus,
        "speed_mult": speed_mult,
        "attack_bonus": attack_bonus,
        "attack_dice": attack_dice,
        "damage_bonus": damage_bonus,
        "damage_dice": damage_dice,
        "melee_damage_bonus": melee_damage_bonus,
        "save_bonus": save_bonus,
        "save_dice": save_dice,
        "check_bonus": check_bonus,
        "check_dice": check_dice,
        "adv_attacks": adv_attacks,
        "adv_str_checks": adv_str_checks,
        "adv_str_saves": adv_str_saves,
        "adv_dex_saves": adv_dex_saves,
        "resistances": list(dict.fromkeys(resistances)),
        "active_names": active_names,
        "summary_parts": summary_parts,
    }


def _append_bonus_to_expr(expr: str, flat: int, dice_terms: list[str]) -> str:
    """Append flat bonuses and dice expressions cleanly to a dice formula."""
    out = (expr or "").strip()
    if flat:
        out += f"+{flat}" if flat > 0 else str(flat)
    for dt in dice_terms:
        clean = dt.strip()
        if not clean:
            continue
        if clean.startswith(("+", "-")):
            out += clean
        else:
            out += f"+{clean}"
    return out


class CustomBuffDialog(QDialog):
    """Compact dialog to create a custom temporary combat buff or modifier."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Custom Buff / Effect")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.txt_name = QLineEdit()
        self.txt_name.setPlaceholderText("e.g. Aura of Protection, Enlarge, Magic Weapon…")
        self.spn_ac = QSpinBox()
        self.spn_ac.setRange(-20, 20)
        self.spn_speed = QSpinBox()
        self.spn_speed.setRange(-60, 120)
        self.spn_speed.setSingleStep(5)
        self.txt_attack = QLineEdit()
        self.txt_attack.setPlaceholderText("e.g. +2 or +1d4")
        self.txt_damage = QLineEdit()
        self.txt_damage.setPlaceholderText("e.g. +1d4 or +3")
        self.txt_save = QLineEdit()
        self.txt_save.setPlaceholderText("e.g. +3 or +1d4")
        self.txt_check = QLineEdit()
        self.txt_check.setPlaceholderText("e.g. +1d4 or +2")

        form.addRow("Effect Name:", self.txt_name)
        form.addRow("AC Bonus (+/-):", self.spn_ac)
        form.addRow("Speed Bonus (ft):", self.spn_speed)
        form.addRow("Attack Bonus:", self.txt_attack)
        form.addRow("Damage Bonus:", self.txt_damage)
        form.addRow("Saving Throw Bonus:", self.txt_save)
        form.addRow("Ability/Skill Check:", self.txt_check)
        lay.addLayout(form)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Add Buff")
            ok_btn.setObjectName("PrimaryBtn")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        ensure_widgets_fit(self)

    def buff_dict(self) -> Optional[dict]:
        name = self.txt_name.text().strip()
        if not name:
            return None
        return {
            "id": f"cb_{uuid.uuid4().hex[:8]}",
            "name": name,
            "ac": int(self.spn_ac.value()),
            "speed": int(self.spn_speed.value()),
            "attack": self.txt_attack.text().strip(),
            "damage": self.txt_damage.text().strip(),
            "save": self.txt_save.text().strip(),
            "check": self.txt_check.text().strip(),
            "active": True,
        }


class PlayBuffsMixin:
    """Unified live conditions, combat buff toggles, and custom modifiers for the Playing tab."""

    def _build_play_conditions_menu(self) -> QMenu:
        menu = QMenu(self)
        active_conds = set(getattr(self.state, "conditions", None) or [])
        menu.addSection("Conditions")
        for cond in STANDARD_CONDITIONS:
            act = QAction(cond, menu)
            act.setCheckable(True)
            act.setChecked(cond in active_conds)
            desc = CONDITION_EFFECT_SUMMARIES.get(cond, "")
            if desc:
                act.setToolTip(desc)
            act.triggered.connect(lambda _=False, _cond=cond: self._toggle_play_condition(_cond))
            menu.addAction(act)

        active_ids = set(getattr(self.state, "active_buffs", None) or [])
        menu.addSection("Combat Buffs")
        for buff in BUILTIN_COMBAT_BUFFS:
            bid = buff["id"]
            act = QAction(buff["name"], menu)
            act.setCheckable(True)
            act.setChecked(bid in active_ids)
            act.setToolTip(buff["hint"])
            act.triggered.connect(lambda _=False, _bid=bid: self._toggle_play_buff(_bid))
            menu.addAction(act)

        custom_list = list(getattr(self.state, "custom_buffs", None) or [])
        has_active_custom = False
        if custom_list:
            menu.addSection("Custom Effects")
            for cb in custom_list:
                if not isinstance(cb, dict):
                    continue
                cid = str(cb.get("id") or "")
                cname = str(cb.get("name") or "Custom Effect")
                is_on = bool(cb.get("active", True))
                if is_on:
                    has_active_custom = True
                act = QAction(cname, menu)
                act.setCheckable(True)
                act.setChecked(is_on)
                act.triggered.connect(lambda _=False, _cid=cid: self._toggle_custom_buff(_cid))
                menu.addAction(act)

        menu.addSeparator()
        act_add = QAction("Add Custom Effect", menu)
        act_add.triggered.connect(self._open_add_custom_buff_dialog)
        menu.addAction(act_add)

        if active_conds or active_ids or has_active_custom:
            act_clear = QAction("Clear All Conditions && Buffs", menu)
            act_clear.triggered.connect(self._clear_all_play_conditions_and_buffs)
            menu.addAction(act_clear)

        return menu

    def _open_play_buffs_menu(self) -> None:
        menu = self._build_play_conditions_menu()
        pos = self.btn_play_buffs.mapToGlobal(QPoint(0, self.btn_play_buffs.height() + 4))
        menu.exec(pos)

    def _toggle_play_buff(self, buff_id: str) -> None:
        if buff_id in self.state.active_buffs:
            self.state.active_buffs.remove(buff_id)
            lbl = _BUFF_BY_ID.get(buff_id, {}).get("name", buff_id)
            self._append_play_log(f"Disabled buff: <b>{html.escape(lbl)}</b>")
        else:
            self.state.active_buffs.append(buff_id)
            lbl = _BUFF_BY_ID.get(buff_id, {}).get("name", buff_id)
            self._append_play_log(f"Activated buff: <b>{html.escape(lbl)}</b>")
        self._mark_dirty()
        self._sync_playing_live_only()

    def _toggle_custom_buff(self, custom_id: str) -> None:
        for cb in self.state.custom_buffs:
            if isinstance(cb, dict) and str(cb.get("id") or "") == custom_id:
                cb["active"] = not bool(cb.get("active", True))
                state_lbl = "Activated" if cb["active"] else "Disabled"
                self._append_play_log(
                    f"{state_lbl} custom buff: <b>{html.escape(str(cb.get('name') or 'Buff'))}</b>"
                )
                break
        self._mark_dirty()
        self._sync_playing_live_only()

    def _clear_all_play_conditions_and_buffs(self) -> None:
        had_conds = bool(self.state.conditions)
        self.state.conditions.clear()
        self.state.active_buffs.clear()
        for cb in self.state.custom_buffs:
            if isinstance(cb, dict):
                cb["active"] = False
        self._append_play_log("Cleared all active conditions and buffs.")
        self._mark_dirty()
        if had_conds:
            self._recalculate_and_refresh()
        else:
            self._sync_playing_live_only()

    def _clear_all_play_buffs(self) -> None:
        self.state.active_buffs.clear()
        for cb in self.state.custom_buffs:
            if isinstance(cb, dict):
                cb["active"] = False
        self._append_play_log("Cleared all active combat buffs.")
        self._mark_dirty()
        self._sync_playing_live_only()

    def _open_add_custom_buff_dialog(self) -> None:
        dlg = CustomBuffDialog(parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            data = dlg.buff_dict()
            if data is not None:
                self.state.custom_buffs.append(data)
                self._append_play_log(
                    f"Added custom buff: <b>{html.escape(data['name'])}</b>"
                )
                self._mark_dirty()
                self._sync_playing_live_only()

    def _remove_custom_buff(self, custom_id: str) -> None:
        self.state.custom_buffs = [
            cb
            for cb in self.state.custom_buffs
            if not (isinstance(cb, dict) and str(cb.get("id") or "") == custom_id)
        ]
        self._mark_dirty()
        self._sync_playing_live_only()

    def _sync_playing_buffs_ui(self) -> None:
        active_conds = list(getattr(self.state, "conditions", None) or [])
        mods = compute_active_buff_modifiers(self.state, self.computed, self.repo)
        total_cnt = len(active_conds) + len(mods["active_names"])
        theme = str(getattr(self.config, "theme", "dark")).lower()
        scale_pct = round(float(getattr(self.config, "ui_scale", 1.0)) * 100)

        if hasattr(self, "btn_play_buffs"):
            btn_text = f"Conditions ({total_cnt})" if total_cnt else "Conditions"
            obj_name = "PrimaryBtn" if total_cnt else "CompactCardBtn"
            btn_sig = (btn_text, obj_name, theme, scale_pct)
            if btn_sig != getattr(self, "_play_buffs_btn_sig", None):
                self._play_buffs_btn_sig = btn_sig
                self.btn_play_buffs.setText(btn_text)
                if self.btn_play_buffs.objectName() != obj_name:
                    self.btn_play_buffs.setObjectName(obj_name)
                    self.btn_play_buffs.style().unpolish(self.btn_play_buffs)
                    self.btn_play_buffs.style().polish(self.btn_play_buffs)
                apply_button_icon(self.btn_play_buffs, "sparkles", theme=theme, size=14)
                fit_button(self.btn_play_buffs)

        if hasattr(self, "play_buffs_banner") and hasattr(self, "play_buffs_chips_layout"):
            sig = (
                tuple(active_conds),
                tuple(self.state.active_buffs),
                tuple(
                    (cb.get("id"), cb.get("name"), bool(cb.get("active", True)))
                    for cb in self.state.custom_buffs
                    if isinstance(cb, dict)
                ),
                theme,
                scale_pct,
            )
            if sig != getattr(self, "_play_buffs_sig", None):
                self._play_buffs_sig = sig
                clear_layout_widgets(self.play_buffs_chips_layout)
                if total_cnt:
                    for cond in active_conds:
                        chip = QPushButton(cond)
                        chip.setObjectName("ConditionChip")
                        apply_button_icon(chip, "x", theme=theme, size=11)
                        desc = CONDITION_EFFECT_SUMMARIES.get(cond, "")
                        chip.setToolTip(f"{cond}: {desc}\nClick to remove" if desc else f"Click to remove {cond}")
                        chip.clicked.connect(lambda _=False, cname=cond: self._remove_play_condition(cname))
                        fit_button(chip)
                        self.play_buffs_chips_layout.addWidget(chip)
                    for bid in list(self.state.active_buffs):
                        lbl = _BUFF_BY_ID.get(bid, {}).get("name", bid)
                        chip = QPushButton(lbl)
                        chip.setObjectName("ConditionChip")
                        apply_button_icon(chip, "x", theme=theme, size=11)
                        chip.setToolTip(_BUFF_BY_ID.get(bid, {}).get("hint", "") + "\nClick to disable")
                        chip.clicked.connect(lambda _=False, _bid=bid: self._toggle_play_buff(_bid))
                        fit_button(chip)
                        self.play_buffs_chips_layout.addWidget(chip)
                    for cb in list(self.state.custom_buffs):
                        if not isinstance(cb, dict) or not cb.get("active", True):
                            continue
                        cid = str(cb.get("id") or "")
                        cname = str(cb.get("name") or "Custom")
                        chip = QPushButton(cname)
                        chip.setObjectName("ConditionChip")
                        apply_button_icon(chip, "x", theme=theme, size=11)
                        chip.setToolTip("Click to disable custom effect")
                        chip.clicked.connect(lambda _=False, _cid=cid: self._toggle_custom_buff(_cid))
                        fit_button(chip)
                        self.play_buffs_chips_layout.addWidget(chip)
                    self.play_buffs_chips_layout.addStretch()
            if hasattr(self, "lbl_play_buffs_summary"):
                summary_txt = " • ".join(mods["summary_parts"])
                if self.lbl_play_buffs_summary.text() != summary_txt:
                    self.lbl_play_buffs_summary.setText(summary_txt)
            should_show = total_cnt > 0
            if self.play_buffs_banner.isHidden() == should_show:
                self.play_buffs_banner.setVisible(should_show)

        if hasattr(self, "play_custom_buffs_layout"):
            cb_sig = tuple(
                (cb.get("id"), cb.get("name"), cb.get("ac"), cb.get("speed"), cb.get("attack"), cb.get("damage"), cb.get("save"), cb.get("check"), bool(cb.get("active", True)))
                for cb in self.state.custom_buffs
                if isinstance(cb, dict)
            )
            if cb_sig != getattr(self, "_play_custom_buffs_panel_sig", None):
                self._play_custom_buffs_panel_sig = cb_sig
                clear_layout_widgets(self.play_custom_buffs_layout)
                if not self.state.custom_buffs:
                    empty_lbl = QLabel("No custom buffs yet. Click '+ Custom Buff' to create one.")
                    empty_lbl.setObjectName("MutedText")
                    self.play_custom_buffs_layout.addWidget(empty_lbl)
                else:
                    for cb in self.state.custom_buffs:
                        if not isinstance(cb, dict):
                            continue
                        cid = str(cb.get("id") or "")
                        row_f = QFrame()
                        row_f.setObjectName("TrackerRow")
                        rl = QHBoxLayout(row_f)
                        rl.setContentsMargins(8, 4, 8, 4)
                        rl.setSpacing(6)
                        is_on = bool(cb.get("active", True))
                        btn_tog = QPushButton("On" if is_on else "Off")
                        btn_tog.setObjectName("PrimaryBtn" if is_on else "CompactCardBtn")
                        btn_tog.clicked.connect(lambda _=False, _cid=cid: self._toggle_custom_buff(_cid))
                        fit_button(btn_tog)
                        parts = []
                        if cb.get("ac"):
                            parts.append(f"AC {int(cb['ac']):+d}")
                        if cb.get("speed"):
                            parts.append(f"Spd {int(cb['speed']):+d}")
                        if cb.get("attack"):
                            parts.append(f"Atk {cb['attack']}")
                        if cb.get("damage"):
                            parts.append(f"Dmg {cb['damage']}")
                        if cb.get("save"):
                            parts.append(f"Save {cb['save']}")
                        if cb.get("check"):
                            parts.append(f"Chk {cb['check']}")
                        desc = f"<b>{html.escape(str(cb.get('name') or 'Buff'))}</b>"
                        if parts:
                            desc += f" <span style='color:#9aa0a6;'>({' • '.join(html.escape(p) for p in parts)})</span>"
                        lbl = QLabel(desc)
                        lbl.setWordWrap(True)
                        btn_del = QPushButton("")
                        btn_del.setObjectName("TrashBtn")
                        btn_del.setToolTip("Remove custom buff")
                        apply_button_icon(btn_del, "trash", theme=theme, size=13)
                        btn_del.clicked.connect(lambda _=False, _cid=cid: self._remove_custom_buff(_cid))
                        rl.addWidget(btn_tog)
                        rl.addWidget(lbl, 1)
                        rl.addWidget(btn_del)
                        self.play_custom_buffs_layout.addWidget(row_f)
