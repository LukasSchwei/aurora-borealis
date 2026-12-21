"""Live Companion combat sub-tab mixin for the Playing tab."""

from __future__ import annotations

import html
import re
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...companions import (
    CompanionState,
    _resolve_companion_pb_expr,
    compute_companion_stats,
    render_companion_sheet_html,
)
from ...models import ABILITIES, ABILITY_ABBR
from ..icons import apply_button_icon
from ..ui_helpers import clear_layout_widgets, clear_table_cell_widgets, configure_dropdown_combo, fit_button
from ..widgets.item_icons import _fmt_mod

_COMP_STANDARD_CONDITIONS: tuple[str, ...] = (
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


class PlayCompanionsMixin:
    """Manage attached companions live (HP, conditions, saves, attacks) inside Playing tab."""

    def _build_play_companions_subtab(self) -> QWidget:
        from .playing_tab import _HpTempProgressBar

        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        self.play_comp_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left pane: Companion list
        left_w = QWidget()
        left_l = QVBoxLayout(left_w)
        left_l.setContentsMargins(0, 0, 4, 0)
        left_l.setSpacing(6)

        lhdr = QHBoxLayout()
        lhdr.addWidget(QLabel("<b>Attached Companions</b>"))
        lhdr.addStretch()
        self.btn_play_comp_manage = QPushButton("Manage")
        self.btn_play_comp_manage.setObjectName("CompactCardBtn")
        self.btn_play_comp_manage.clicked.connect(self._open_manage_companions_from_play)
        fit_button(self.btn_play_comp_manage)
        lhdr.addWidget(self.btn_play_comp_manage)
        left_l.addLayout(lhdr)

        self.lst_play_companions = QListWidget()
        self.lst_play_companions.currentRowChanged.connect(self._on_play_companion_selected)
        left_l.addWidget(self.lst_play_companions, 1)

        # Right pane: Live companion sheet
        right_w = QGroupBox("Live Companion Sheet")
        rl = QVBoxLayout(right_w)
        rl.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.lbl_play_comp_title = QLabel("Select a Companion")
        self.lbl_play_comp_title.setObjectName("TitleText")
        self.lbl_play_comp_sub = QLabel("")
        self.lbl_play_comp_sub.setObjectName("AccentText")
        self.lbl_play_comp_sub.setWordWrap(True)
        title_col.addWidget(self.lbl_play_comp_title)
        title_col.addWidget(self.lbl_play_comp_sub)
        hdr.addLayout(title_col, 1)

        self.btn_play_comp_open_editor = QPushButton("Open Full Sheet")
        self.btn_play_comp_open_editor.setObjectName("CompactCardBtn")
        self.btn_play_comp_open_editor.clicked.connect(self._open_selected_play_companion_editor)
        fit_button(self.btn_play_comp_open_editor)
        hdr.addWidget(self.btn_play_comp_open_editor)
        rl.addLayout(hdr)

        # HP Bar & Controls
        hp_card = QFrame()
        hp_card.setObjectName("SidebarCard")
        hp_v = QVBoxLayout(hp_card)
        hp_v.setContentsMargins(10, 8, 10, 8)
        hp_v.setSpacing(6)

        hp_top = QHBoxLayout()
        self.lbl_play_comp_hp = QLabel("HP: — / —")
        self.lbl_play_comp_hp.setObjectName("TitleText")
        self.lbl_play_comp_temp = QLabel("")
        self.lbl_play_comp_temp.setObjectName("TempHpText")
        hp_top.addWidget(self.lbl_play_comp_hp)
        hp_top.addWidget(self.lbl_play_comp_temp)
        hp_top.addStretch()
        hp_top.addWidget(QLabel("Temp:"))
        self.spn_play_comp_temp = QSpinBox()
        self.spn_play_comp_temp.setRange(0, 999)
        self.spn_play_comp_temp.setFixedWidth(70)
        self.spn_play_comp_temp.valueChanged.connect(self._on_play_comp_temp_changed)
        hp_top.addWidget(self.spn_play_comp_temp)
        hp_v.addLayout(hp_top)

        self.play_comp_hp_bar = _HpTempProgressBar()
        self.play_comp_hp_bar.setObjectName("HpBar")
        hp_v.addWidget(self.play_comp_hp_bar)

        hp_ctrl = QHBoxLayout()
        hp_ctrl.setSpacing(4)
        self.spn_play_comp_dmg = QSpinBox()
        self.spn_play_comp_dmg.setRange(1, 999)
        self.spn_play_comp_dmg.setValue(1)
        self.spn_play_comp_dmg.setMinimumWidth(68)
        self.btn_play_comp_dmg = QPushButton("Damage")
        self.btn_play_comp_dmg.setObjectName("DangerBtn")
        self.btn_play_comp_dmg.setProperty("compact", True)
        self.btn_play_comp_dmg.clicked.connect(
            lambda: self._apply_play_comp_damage(self.spn_play_comp_dmg.value())
        )
        self.spn_play_comp_heal = QSpinBox()
        self.spn_play_comp_heal.setRange(1, 999)
        self.spn_play_comp_heal.setValue(1)
        self.spn_play_comp_heal.setMinimumWidth(68)
        self.btn_play_comp_heal = QPushButton("Heal")
        self.btn_play_comp_heal.setObjectName("PrimaryBtn")
        self.btn_play_comp_heal.setProperty("compact", True)
        self.btn_play_comp_heal.clicked.connect(
            lambda: self._apply_play_comp_heal(self.spn_play_comp_heal.value())
        )
        self.btn_play_comp_full = QPushButton("Full")
        self.btn_play_comp_full.setObjectName("HpQuickBtn")
        self.btn_play_comp_full.clicked.connect(self._restore_play_comp_full_hp)
        for btn in (self.btn_play_comp_dmg, self.btn_play_comp_heal, self.btn_play_comp_full):
            fit_button(btn)
        hp_ctrl.addWidget(self.spn_play_comp_dmg)
        hp_ctrl.addWidget(self.btn_play_comp_dmg)
        hp_ctrl.addWidget(self.spn_play_comp_heal)
        hp_ctrl.addWidget(self.btn_play_comp_heal)
        hp_ctrl.addWidget(self.btn_play_comp_full)
        hp_ctrl.addStretch()
        hp_v.addLayout(hp_ctrl)
        rl.addWidget(hp_card)

        # Vitals + Initiative + Saves row
        vit_row = QHBoxLayout()
        vit_row.setSpacing(6)
        self.lbl_play_comp_ac = QLabel("AC: —")
        self.lbl_play_comp_ac.setObjectName("RulesetPill")
        self.lbl_play_comp_speed = QLabel("Speed: —")
        self.lbl_play_comp_speed.setObjectName("RulesetPill")
        self.btn_play_comp_init = QPushButton("Init +0")
        self.btn_play_comp_init.setObjectName("PlayRollBtn")
        self.btn_play_comp_init.clicked.connect(self._roll_play_comp_initiative)
        fit_button(self.btn_play_comp_init)
        vit_row.addWidget(self.lbl_play_comp_ac)
        vit_row.addWidget(self.lbl_play_comp_speed)
        vit_row.addWidget(self.btn_play_comp_init)
        vit_row.addStretch()
        rl.addLayout(vit_row)

        saves_row = QHBoxLayout()
        saves_row.setSpacing(4)
        saves_row.addWidget(QLabel("Saves:"))
        self.play_comp_save_btns: dict[str, QPushButton] = {}
        for ab in ABILITIES:
            sb = QPushButton(f"{ABILITY_ABBR[ab]} +0")
            sb.setObjectName("CompactCardBtn")
            sb.clicked.connect(lambda _=False, _ab=ab: self._roll_play_comp_save(_ab))
            fit_button(sb)
            saves_row.addWidget(sb)
            self.play_comp_save_btns[ab] = sb
        saves_row.addStretch()
        rl.addLayout(saves_row)

        # Conditions row
        cond_row = QHBoxLayout()
        cond_row.setSpacing(6)
        cond_row.addWidget(QLabel("Conditions:"))
        self.cmb_play_comp_condition = QComboBox()
        self.cmb_play_comp_condition.addItem("+ Add…", "")
        for cname in _COMP_STANDARD_CONDITIONS:
            self.cmb_play_comp_condition.addItem(cname, cname)
        configure_dropdown_combo(self.cmb_play_comp_condition, max_visible=14)
        self.cmb_play_comp_condition.currentIndexChanged.connect(self._on_play_comp_add_condition)
        cond_row.addWidget(self.cmb_play_comp_condition)
        self.play_comp_cond_host = QWidget()
        self.play_comp_cond_layout = QHBoxLayout(self.play_comp_cond_host)
        self.play_comp_cond_layout.setContentsMargins(0, 0, 0, 0)
        self.play_comp_cond_layout.setSpacing(4)
        cond_row.addWidget(self.play_comp_cond_host, 1)
        rl.addLayout(cond_row)

        # Actions table
        self.tbl_play_comp_actions = QTableWidget(0, 3)
        self.tbl_play_comp_actions.setObjectName("CompactScoreTable")
        self.tbl_play_comp_actions.setHorizontalHeaderLabels(["Action", "To Hit", "Damage"])
        ah = self.tbl_play_comp_actions.horizontalHeader()
        ah.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ah.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_play_comp_actions.verticalHeader().setVisible(False)
        self.tbl_play_comp_actions.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_comp_actions.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_comp_actions.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_comp_actions.setMinimumHeight(110)
        rl.addWidget(self.tbl_play_comp_actions)

        self.play_comp_desc = QTextBrowser()
        self.play_comp_desc.setMinimumHeight(100)
        rl.addWidget(self.play_comp_desc, 1)

        self.play_comp_splitter.addWidget(left_w)
        self.play_comp_splitter.addWidget(right_w)
        self.play_comp_splitter.setSizes([240, 620])
        v.addWidget(self.play_comp_splitter, 1)
        return w

    def _open_manage_companions_from_play(self) -> None:
        if hasattr(self, "_switch_builder_tab"):
            self._switch_builder_tab(9)

    def _open_selected_play_companion_editor(self) -> None:
        idx = self._selected_play_companion_index()
        if idx < 0 or idx >= len(self.state.companions):
            return
        comp = CompanionState.from_dict(self.state.companions[idx])
        self._editing_attached_companion_idx = idx
        self.companion_view.set_characters_dir(self._characters_dir())
        from pathlib import Path
        path = Path(comp.file_path) if comp.file_path else None
        self.companion_view.load_companion(comp, path=path)
        self.screen_stack.setCurrentWidget(self.companion_view)
        self.title_bar.set_breadcrumb(f"Companion: {comp.name}")

    def _selected_play_companion_index(self) -> int:
        if not hasattr(self, "lst_play_companions"):
            return -1
        row = self.lst_play_companions.currentRow()
        if 0 <= row < len(self.state.companions):
            return row
        return 0 if self.state.companions else -1

    def _sync_playing_companions_tab(self) -> None:
        if not hasattr(self, "play_right_tabs") or not hasattr(self, "_play_companions_tab_widget"):
            return
        has_comps = bool(self.state.companions)
        cur_idx = self.play_right_tabs.indexOf(self._play_companions_tab_widget)
        if has_comps and cur_idx < 0:
            ws_idx = (
                self.play_right_tabs.indexOf(self._play_wildshape_tab_widget)
                if hasattr(self, "_play_wildshape_tab_widget")
                else -1
            )
            insert_at = (ws_idx + 1) if ws_idx >= 0 else min(2, self.play_right_tabs.count())
            self.play_right_tabs.insertTab(insert_at, self._play_companions_tab_widget, "Companions")
        elif not has_comps and cur_idx >= 0:
            was_on = self.play_right_tabs.currentWidget() is self._play_companions_tab_widget
            self.play_right_tabs.removeTab(cur_idx)
            if was_on and self.play_right_tabs.count() > 0:
                self.play_right_tabs.setCurrentIndex(0)
        if not has_comps:
            return

        prev_row = self.lst_play_companions.currentRow()
        self.lst_play_companions.blockSignals(True)
        self.lst_play_companions.clear()
        for idx, cdict in enumerate(self.state.companions):
            comp = CompanionState.from_dict(cdict)
            stats = compute_companion_stats(comp)
            max_hp = max(1, int(stats["max_hp"]))
            cur_hp = max(0, min(max_hp, int(comp.current_hp)))
            it = QListWidgetItem(
                f"{comp.name} — {comp.companion_type} • AC {stats['ac']} • HP {cur_hp}/{max_hp}"
            )
            it.setData(Qt.ItemDataRole.UserRole, idx)
            self.lst_play_companions.addItem(it)
        target_row = prev_row if 0 <= prev_row < len(self.state.companions) else 0
        self.lst_play_companions.setCurrentRow(target_row)
        self.lst_play_companions.blockSignals(False)
        self._render_play_companion_detail(target_row)

    def _on_play_companion_selected(self, row: int) -> None:
        if 0 <= row < len(self.state.companions):
            self._render_play_companion_detail(row)

    def _render_play_companion_detail(self, idx: int) -> None:
        if not (0 <= idx < len(self.state.companions)):
            return
        comp = CompanionState.from_dict(self.state.companions[idx])
        stats = compute_companion_stats(comp)
        max_hp = max(1, int(stats["max_hp"]))
        cur_hp = max(0, min(max_hp, int(comp.current_hp)))
        temp_hp = max(0, int(comp.temp_hp))
        theme = str(getattr(self.config, "theme", "dark")).lower()

        self.lbl_play_comp_title.setText(comp.name)
        self.lbl_play_comp_sub.setText(
            f"{comp.size} {comp.creature_type} • {comp.companion_type} • CR {comp.cr} • PB +{stats['proficiency']}"
        )
        self.lbl_play_comp_hp.setText(f"HP: {cur_hp} / {max_hp}")
        self.lbl_play_comp_temp.setText(f"+{temp_hp} Temp" if temp_hp > 0 else "")
        self.spn_play_comp_temp.blockSignals(True)
        self.spn_play_comp_temp.setValue(temp_hp)
        self.spn_play_comp_temp.blockSignals(False)
        self.play_comp_hp_bar.set_hp_values(cur_hp, max_hp, temp_hp, theme=theme)

        self.lbl_play_comp_ac.setText(f"AC: {stats['ac']}")
        self.lbl_play_comp_speed.setText(f"Speed: {comp.speed or '—'}")
        dex_mod = int(stats["mods"]["dexterity"])
        self.btn_play_comp_init.setText(f"Init {_fmt_mod(dex_mod)}")
        fit_button(self.btn_play_comp_init)

        for ab in ABILITIES:
            sv_val = int(stats["saves"][ab])
            self.play_comp_save_btns[ab].setText(f"{ABILITY_ABBR[ab]} {_fmt_mod(sv_val)}")
            fit_button(self.play_comp_save_btns[ab])

        clear_layout_widgets(self.play_comp_cond_layout)
        for cname in comp.conditions:
            chip = QPushButton(cname)
            chip.setObjectName("ConditionChip")
            apply_button_icon(chip, "x", theme=theme, size=11)
            chip.setToolTip(f"Remove {cname}")
            chip.clicked.connect(lambda _=False, _c=cname: self._remove_play_comp_condition(_c))
            fit_button(chip)
            self.play_comp_cond_layout.addWidget(chip)
        self.play_comp_cond_layout.addStretch()

        clear_table_cell_widgets(self.tbl_play_comp_actions, (1, 2))
        self.tbl_play_comp_actions.setRowCount(len(comp.actions))
        row_h = 30
        comp_pb = int(stats["proficiency"])
        comp_sp_atk = int(comp.owner_spell_attack)
        comp_conds = list(comp.conditions)
        for r_idx, act in enumerate(comp.actions):
            self.tbl_play_comp_actions.setItem(r_idx, 0, QTableWidgetItem(act.name or "Action"))
            atk_txt = _resolve_companion_pb_expr(str(act.attack_bonus or "").strip(), comp_pb, comp_sp_atk)
            if atk_txt:
                m_atk = re.search(r"([+-]?\d+)", atk_txt)
                btn_atk = QPushButton(atk_txt)
                btn_atk.setObjectName("PlayTableRollBtn")
                if m_atk:
                    ab_val = int(m_atk.group(1))
                    btn_atk.clicked.connect(
                        lambda _=False, cn=comp.name, an=act.name, bv=ab_val, cc=comp_conds: self._roll_and_log(
                            f"{cn}: {an} Attack",
                            f"1d20{_fmt_mod(bv)}",
                            roll_kind="attack",
                            apply_player_mods=False,
                            override_conditions=cc,
                        )
                    )
                else:
                    btn_atk.setEnabled(False)
                fit_button(btn_atk)
                row_h = max(row_h, btn_atk.sizeHint().height() + 6)
                self.tbl_play_comp_actions.setCellWidget(r_idx, 1, btn_atk)
            else:
                dash = QTableWidgetItem("—")
                dash.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_comp_actions.setItem(r_idx, 1, dash)

            dmg_txt = _resolve_companion_pb_expr(str(act.damage or "").strip(), comp_pb, comp_sp_atk)
            if dmg_txt:
                m_dmg = re.search(r"(\d+d\d+(?:\s*[+-]\s*\d+)*)", dmg_txt, re.IGNORECASE)
                btn_dmg = QPushButton(dmg_txt)
                btn_dmg.setObjectName("PlayTableDmgBtn")
                if m_dmg:
                    expr = m_dmg.group(1).replace(" ", "")
                    btn_dmg.clicked.connect(
                        lambda _=False, cn=comp.name, an=act.name, ex=expr, cc=comp_conds: self._roll_and_log(
                            f"{cn}: {an} Damage",
                            ex,
                            ignore_adv=True,
                            roll_kind="damage",
                            apply_player_mods=False,
                            override_conditions=cc,
                        )
                    )
                else:
                    btn_dmg.setEnabled(False)
                fit_button(btn_dmg)
                row_h = max(row_h, btn_dmg.sizeHint().height() + 6)
                self.tbl_play_comp_actions.setCellWidget(r_idx, 2, btn_dmg)
            else:
                dash_d = QTableWidgetItem("—")
                dash_d.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_comp_actions.setItem(r_idx, 2, dash_d)
        for r_idx in range(len(comp.actions)):
            self.tbl_play_comp_actions.setRowHeight(r_idx, row_h)

        self.play_comp_desc.setHtml(render_companion_sheet_html(comp, theme=theme))

    def _on_play_comp_temp_changed(self, value: int) -> None:
        if self._updating:
            return
        idx = self._selected_play_companion_index()
        if not (0 <= idx < len(self.state.companions)):
            return
        self.state.companions[idx]["temp_hp"] = max(0, int(value))
        self._mark_dirty()
        self._render_play_companion_detail(idx)
        if hasattr(self, "_sync_companions_tab"):
            self._sync_companions_tab()

    def _apply_play_comp_damage(self, amount: int) -> None:
        idx = self._selected_play_companion_index()
        dmg = max(0, int(amount))
        if not (0 <= idx < len(self.state.companions)) or dmg <= 0:
            return
        cdict = self.state.companions[idx]
        comp = CompanionState.from_dict(cdict)
        stats = compute_companion_stats(comp)
        max_hp = max(1, int(stats["max_hp"]))
        temp_hp = max(0, int(cdict.get("temp_hp", 0) or 0))
        absorbed = min(temp_hp, dmg)
        temp_hp -= absorbed
        rem = dmg - absorbed
        cur_hp = max(0, min(max_hp, int(cdict.get("current_hp", max_hp))))
        new_hp = max(0, cur_hp - rem)
        cdict["temp_hp"] = temp_hp
        cdict["current_hp"] = new_hp
        self._append_play_log(
            f"<b>{html.escape(comp.name)}</b> took <b>{dmg}</b> damage → HP {new_hp}/{max_hp}"
            + (f" (+{temp_hp} Temp)" if temp_hp else "")
        )
        self._mark_dirty()
        self._sync_playing_companions_tab()
        if hasattr(self, "_sync_companions_tab"):
            self._sync_companions_tab()

    def _apply_play_comp_heal(self, amount: int) -> None:
        idx = self._selected_play_companion_index()
        heal = max(0, int(amount))
        if not (0 <= idx < len(self.state.companions)) or heal <= 0:
            return
        cdict = self.state.companions[idx]
        comp = CompanionState.from_dict(cdict)
        stats = compute_companion_stats(comp)
        max_hp = max(1, int(stats["max_hp"]))
        cur_hp = max(0, min(max_hp, int(cdict.get("current_hp", max_hp))))
        new_hp = min(max_hp, cur_hp + heal)
        cdict["current_hp"] = new_hp
        self._append_play_log(
            f"<b>{html.escape(comp.name)}</b> healed <b>{heal}</b> → HP {new_hp}/{max_hp}"
        )
        self._mark_dirty()
        self._sync_playing_companions_tab()
        if hasattr(self, "_sync_companions_tab"):
            self._sync_companions_tab()

    def _restore_play_comp_full_hp(self) -> None:
        idx = self._selected_play_companion_index()
        if not (0 <= idx < len(self.state.companions)):
            return
        cdict = self.state.companions[idx]
        comp = CompanionState.from_dict(cdict)
        stats = compute_companion_stats(comp)
        max_hp = max(1, int(stats["max_hp"]))
        cdict["current_hp"] = max_hp
        self._append_play_log(
            f"<b>{html.escape(comp.name)}</b> restored to Full HP ({max_hp}/{max_hp})."
        )
        self._mark_dirty()
        self._sync_playing_companions_tab()
        if hasattr(self, "_sync_companions_tab"):
            self._sync_companions_tab()

    def _on_play_comp_add_condition(self, combo_idx: int) -> None:
        if self._updating or combo_idx <= 0:
            return
        cname = str(self.cmb_play_comp_condition.currentData() or "").strip()
        self.cmb_play_comp_condition.blockSignals(True)
        self.cmb_play_comp_condition.setCurrentIndex(0)
        self.cmb_play_comp_condition.blockSignals(False)
        idx = self._selected_play_companion_index()
        if not cname or not (0 <= idx < len(self.state.companions)):
            return
        conds = list(self.state.companions[idx].get("conditions") or [])
        if cname not in conds:
            conds.append(cname)
            self.state.companions[idx]["conditions"] = conds
            comp_name = str(self.state.companions[idx].get("name") or "Companion")
            self._append_play_log(
                f"<b>{html.escape(comp_name)}</b> gained condition: <b>{html.escape(cname)}</b>"
            )
            self._mark_dirty()
            self._render_play_companion_detail(idx)
            if hasattr(self, "_sync_companions_tab"):
                self._sync_companions_tab()

    def _remove_play_comp_condition(self, cname: str) -> None:
        idx = self._selected_play_companion_index()
        if not (0 <= idx < len(self.state.companions)):
            return
        conds = [c for c in (self.state.companions[idx].get("conditions") or []) if c != cname]
        self.state.companions[idx]["conditions"] = conds
        self._mark_dirty()
        self._render_play_companion_detail(idx)
        if hasattr(self, "_sync_companions_tab"):
            self._sync_companions_tab()

    def _roll_play_comp_initiative(self) -> None:
        idx = self._selected_play_companion_index()
        if not (0 <= idx < len(self.state.companions)):
            return
        comp = CompanionState.from_dict(self.state.companions[idx])
        stats = compute_companion_stats(comp)
        dex_mod = int(stats["mods"]["dexterity"])
        self._roll_and_log(
            f"{comp.name}: Initiative",
            f"1d20{_fmt_mod(dex_mod)}",
            roll_kind="initiative",
            ability="dexterity",
            apply_player_mods=False,
            override_conditions=list(comp.conditions),
        )

    def _roll_play_comp_save(self, ability: str) -> None:
        idx = self._selected_play_companion_index()
        if not (0 <= idx < len(self.state.companions)):
            return
        comp = CompanionState.from_dict(self.state.companions[idx])
        stats = compute_companion_stats(comp)
        sv = int(stats["saves"][ability])
        self._roll_and_log(
            f"{comp.name}: {ability.title()} Save",
            f"1d20{_fmt_mod(sv)}",
            roll_kind="save",
            ability=ability,
            apply_player_mods=False,
            override_conditions=list(comp.conditions),
        )
