"""Skills, Saving Throws, Senses, Resistances, Sheet Actions, and Features tab mixin."""

from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..icons import apply_button_icon
from ..ui_helpers import configure_dropdown_combo
from ..widgets.item_icons import _fmt_mod
from ...models import ABILITIES, ABILITY_ABBR
from ...pdf_export import categorize_proficiencies, format_proficiency_label

_FEATURE_TYPE_ORDER: dict[str, int] = {
    "Class Feature": 0,
    "Archetype": 1,
    "Archetype Feature": 2,
    "Racial Trait": 3,
    "Background Feature": 4,
    "Feat": 5,
    "Vision": 6,
    "Size": 7,
    "Proficiency": 8,
    "Language": 9,
}

_FEATURE_CORE_TYPES: frozenset[str] = frozenset({
    "Class Feature",
    "Archetype",
    "Archetype Feature",
    "Racial Trait",
    "Background Feature",
    "Feat",
    "Vision",
})


class SkillsFeaturesTabMixin:
    def _build_tab_skills_features(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        row_h = 22
        header_h = 24
        saves_group = QGroupBox("Saving Throws")
        saves_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        saves_layout = QVBoxLayout(saves_group)
        saves_layout.setContentsMargins(6, 6, 6, 6)
        self.tbl_saves = QTableWidget(6, 4)
        self.tbl_saves.setObjectName("CompactScoreTable")
        self.tbl_saves.setHorizontalHeaderLabels(["Ability", "Prof", "Score", "Bonus"])
        saves_hdr = self.tbl_saves.horizontalHeader()
        saves_hdr.setMinimumHeight(header_h)
        saves_hdr.setFixedHeight(header_h)
        saves_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        saves_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        saves_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        saves_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl_saves.setColumnWidth(1, 46)
        self.tbl_saves.setColumnWidth(2, 72)
        self.tbl_saves.setColumnWidth(3, 58)
        self.tbl_saves.verticalHeader().setVisible(False)
        self.tbl_saves.verticalHeader().setMinimumSectionSize(row_h)
        self.tbl_saves.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.tbl_saves.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(6):
            self.tbl_saves.setRowHeight(r, row_h)
        self.tbl_saves.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_saves.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_saves.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_saves.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tbl_saves.setFixedHeight(header_h + 6 * row_h + 2 * self.tbl_saves.frameWidth() + 2)
        self.tbl_saves.cellClicked.connect(self._on_save_cell_clicked)
        saves_layout.addWidget(self.tbl_saves)
        left_layout.addWidget(saves_group)

        skills_group = QGroupBox("Skills")
        skills_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        skills_layout = QVBoxLayout(skills_group)
        skills_layout.setContentsMargins(6, 6, 6, 6)
        self.tbl_skills = QTableWidget(18, 5)
        self.tbl_skills.setObjectName("CompactScoreTable")
        self.tbl_skills.setHorizontalHeaderLabels(["Skill", "Attr", "Prof", "Score", "Bonus"])
        skills_hdr = self.tbl_skills.horizontalHeader()
        skills_hdr.setMinimumHeight(header_h)
        skills_hdr.setFixedHeight(header_h)
        skills_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        skills_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        skills_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        skills_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        skills_hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_skills.setColumnWidth(1, 48)
        self.tbl_skills.setColumnWidth(2, 54)
        self.tbl_skills.setColumnWidth(3, 52)
        self.tbl_skills.setColumnWidth(4, 58)
        self.tbl_skills.verticalHeader().setVisible(False)
        self.tbl_skills.verticalHeader().setMinimumSectionSize(row_h)
        self.tbl_skills.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.tbl_skills.verticalHeader().setDefaultSectionSize(row_h)
        for r in range(18):
            self.tbl_skills.setRowHeight(r, row_h)
        self.tbl_skills.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_skills.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_skills.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_skills.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tbl_skills.setFixedHeight(header_h + 18 * row_h + 2 * self.tbl_skills.frameWidth() + 2)
        self.tbl_skills.cellClicked.connect(self._on_skill_cell_clicked)
        skills_layout.addWidget(self.tbl_skills)
        left_layout.addWidget(skills_group)

        self.lbl_passives_summary = QLabel("Passives — Perc: 10 | Inv: 10 | Ins: 10")
        self.lbl_passives_summary.setObjectName("AccentText")
        self.lbl_passives_summary.setWordWrap(True)
        left_layout.addWidget(self.lbl_passives_summary)
        left_layout.addStretch()

        self.skills_left_scroll = QScrollArea()
        self.skills_left_scroll.setWidgetResizable(True)
        self.skills_left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.skills_left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.skills_left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.skills_left_scroll.setMinimumWidth(415)
        self.skills_left_scroll.setWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.tab6_right_tabs = QTabWidget()
        self.tab6_right_tabs.setElideMode(Qt.TextElideMode.ElideNone)

        feat_group = QWidget()
        feat_layout = QVBoxLayout(feat_group)
        feat_layout.setContentsMargins(8, 8, 8, 8)
        feat_layout.setSpacing(8)

        # Clean categorized Proficiencies & Languages summary card
        prof_card = QFrame()
        prof_card.setObjectName("ProfSummaryCard")
        prof_card_l = QVBoxLayout(prof_card)
        prof_card_l.setContentsMargins(10, 8, 10, 8)
        prof_card_l.setSpacing(6)
        self.lbl_prof_lang_summary = QLabel(
            "<b>Languages:</b> None<br/><b>Armor:</b> None &nbsp;|&nbsp; <b>Weapons:</b> None &nbsp;|&nbsp; <b>Tools:</b> None"
        )
        self.lbl_prof_lang_summary.setWordWrap(True)
        self.lbl_prof_lang_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        prof_card_l.addWidget(self.lbl_prof_lang_summary)

        self.manual_prof_bar = QWidget()
        mp_row = QHBoxLayout(self.manual_prof_bar)
        mp_row.setContentsMargins(0, 0, 0, 0)
        self.cmb_manual_prof = QComboBox()
        self.cmb_manual_prof.setEditable(True)
        for p_opt in (
            "Light Armor",
            "Medium Armor",
            "Heavy Armor",
            "Shields",
            "Simple Weapons",
            "Martial Weapons",
            "Thieves' Tools",
            "Herbalism Kit",
            "Disguise Kit",
            "Poisoner's Kit",
        ):
            self.cmb_manual_prof.addItem(p_opt)
        configure_dropdown_combo(self.cmb_manual_prof, max_visible=12)
        btn_add_mp = QPushButton("Add Prof")
        apply_button_icon(btn_add_mp, "plus", size=14)
        btn_add_mp.clicked.connect(self._add_manual_proficiency)
        btn_rem_mp = QPushButton("Remove")
        btn_rem_mp.clicked.connect(self._remove_manual_proficiency)
        mp_row.addWidget(self.cmb_manual_prof, 1)
        mp_row.addWidget(btn_add_mp)
        mp_row.addWidget(btn_rem_mp)
        prof_card_l.addWidget(self.manual_prof_bar)
        feat_layout.addWidget(prof_card)

        # Search & Category Filter Bar
        feat_filter_row = QHBoxLayout()
        feat_filter_row.setSpacing(6)
        self.txt_feature_search = QLineEdit()
        self.txt_feature_search.setPlaceholderText("Search features, traits, feats, proficiencies…")
        self.txt_feature_search.textChanged.connect(self._refresh_features_list)
        self.cmb_feature_filter = QComboBox()
        self.cmb_feature_filter.addItem("Features & Traits", "features")
        self.cmb_feature_filter.addItem("Class & Subclass", "class")
        self.cmb_feature_filter.addItem("Race / Species & Background", "race_bg")
        self.cmb_feature_filter.addItem("Feats", "feats")
        self.cmb_feature_filter.addItem("Proficiencies & Languages", "profs")
        self.cmb_feature_filter.addItem("All Elements", "all")
        configure_dropdown_combo(self.cmb_feature_filter, max_visible=10)
        self.cmb_feature_filter.currentIndexChanged.connect(self._refresh_features_list)
        self.lbl_feature_count = QLabel("0 items")
        self.lbl_feature_count.setObjectName("MutedText")
        feat_filter_row.addWidget(self.txt_feature_search, 2)
        feat_filter_row.addWidget(self.cmb_feature_filter, 1)
        feat_filter_row.addWidget(self.lbl_feature_count)
        feat_layout.addLayout(feat_filter_row)

        feat_splitter = QSplitter(Qt.Orientation.Vertical)
        self.lst_features = QListWidget()
        self.lst_features.currentItemChanged.connect(self._on_feature_selected)
        self.feat_desc_browser = QTextBrowser()
        self.feat_desc_browser.setOpenExternalLinks(True)
        feat_splitter.addWidget(self.lst_features)
        feat_splitter.addWidget(self.feat_desc_browser)
        feat_splitter.setSizes([280, 260])
        feat_layout.addWidget(feat_splitter, 1)
        self.tab6_right_tabs.addTab(feat_group, "Features, Proficiencies && Languages")

        # Sub-tab: Senses, Speeds, Defenses & Sheet Actions (1.F)
        traits_w = QWidget()
        tw_l = QVBoxLayout(traits_w)
        self.traits_summary_browser = QTextBrowser()
        tw_l.addWidget(self.traits_summary_browser)
        self.tab6_right_tabs.addTab(traits_w, "Traits, Senses && Actions")

        # Sub-tab: Animal Forms / Wild Shape
        self.tab6_right_tabs.addTab(self._build_animal_forms_subtab(), "Animal Forms")

        # Sub-tab: Companions
        self.tab6_right_tabs.addTab(self._build_companions_subtab(), "Companions")

        right_layout.addWidget(self.tab6_right_tabs)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.skills_splitter = splitter
        splitter.addWidget(self.skills_left_scroll)
        splitter.addWidget(right)
        splitter.setSizes([455, 585])
        layout.addWidget(splitter)
        return tab

    def _sync_skills_features_tab(self) -> None:
        ov_profs = self.state.has_override("override_proficiencies")
        self.manual_prof_bar.setVisible(ov_profs)

        for row, ab in enumerate(ABILITIES):
            sv = self.computed.saving_throws[ab]
            tot = self.computed.ability_totals[ab]
            mod = self.computed.ability_modifiers[ab]
            save_tip = (
                f"{ab.capitalize()} Score {tot} ({_fmt_mod(mod)}) • Save {_fmt_mod(sv.bonus)}"
                + (" (Proficient)" if sv.proficient else "")
            )
            ab_it = QTableWidgetItem(ab.capitalize())
            ab_it.setToolTip(save_tip)
            prof_it = QTableWidgetItem("●" if sv.proficient else "○")
            prof_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ov_profs:
                prof_it.setToolTip("Click to toggle Saving Throw proficiency override")
            else:
                prof_it.setToolTip(save_tip)
            score_it = QTableWidgetItem(f"{tot} ({_fmt_mod(mod)})")
            score_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            score_it.setToolTip(save_tip)
            bonus_it = QTableWidgetItem(_fmt_mod(sv.bonus))
            bonus_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            bonus_font = bonus_it.font()
            bonus_font.setBold(True)
            bonus_it.setFont(bonus_font)
            bonus_it.setToolTip(save_tip)
            self.tbl_saves.setItem(row, 0, ab_it)
            self.tbl_saves.setItem(row, 1, prof_it)
            self.tbl_saves.setItem(row, 2, score_it)
            self.tbl_saves.setItem(row, 3, bonus_it)

        for row, (skill_name, sk) in enumerate(self.computed.skills.items()):
            mark = "◆ 2x" if sk.expertise else ("●" if sk.proficient else "○")
            ab_tot = self.computed.ability_totals[sk.ability]
            ab_mod = self.computed.ability_modifiers[sk.ability]
            passive = 10 + sk.bonus
            skill_tip = (
                f"{skill_name} ({sk.ability.capitalize()} {ab_tot}, {_fmt_mod(ab_mod)}) • "
                f"Bonus {_fmt_mod(sk.bonus)} • Passive {passive}"
            )
            sk_it = QTableWidgetItem(skill_name)
            sk_it.setToolTip(skill_tip)
            attr_it = QTableWidgetItem(ABILITY_ABBR[sk.ability])
            attr_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            attr_it.setToolTip(skill_tip)
            prof_it = QTableWidgetItem(mark)
            prof_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ov_profs:
                prof_it.setToolTip("Click to cycle manual override: None → Proficient → Expertise")
            else:
                prof_it.setToolTip(skill_tip)
            score_it = QTableWidgetItem(str(ab_tot))
            score_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            score_it.setToolTip(skill_tip)
            bonus_it = QTableWidgetItem(_fmt_mod(sk.bonus))
            bonus_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            bonus_font = bonus_it.font()
            bonus_font.setBold(True)
            bonus_it.setFont(bonus_font)
            bonus_it.setToolTip(skill_tip)
            self.tbl_skills.setItem(row, 0, sk_it)
            self.tbl_skills.setItem(row, 1, attr_it)
            self.tbl_skills.setItem(row, 2, prof_it)
            self.tbl_skills.setItem(row, 3, score_it)
            self.tbl_skills.setItem(row, 4, bonus_it)

        c = self.computed
        if hasattr(self, "lbl_passives_summary"):
            self.lbl_passives_summary.setText(
                f"Passives — Perception: {c.passive_perception}  •  "
                f"Investigation: {c.passive_investigation}  •  "
                f"Insight: {c.passive_insight}"
            )

        if hasattr(self, "lbl_prof_lang_summary"):
            cats = categorize_proficiencies(c.proficiencies)
            langs = ", ".join(c.languages) or "None"
            armor = ", ".join(cats["armor"]) or "None"
            weapons = ", ".join(cats["weapons"]) or "None"
            tools = ", ".join(cats["tools"]) or "None"
            self.lbl_prof_lang_summary.setText(
                f"<b>Languages:</b> {html.escape(langs)}<br/>"
                f"<b>Armor:</b> {html.escape(armor)} &nbsp;|&nbsp; "
                f"<b>Weapons:</b> {html.escape(weapons)} &nbsp;|&nbsp; "
                f"<b>Tools &amp; Other:</b> {html.escape(tools)}"
            )

        self._refresh_features_list()

        if hasattr(self, "traits_summary_browser"):
            self.traits_summary_browser.setHtml(self._render_traits_senses_html())

        self._sync_animal_forms_tab()
        self._sync_companions_tab()

    def _matches_feature_filter(self, el_type: str, mode: str) -> bool:
        if mode == "all":
            return True
        if mode == "features":
            return el_type in _FEATURE_CORE_TYPES
        if mode == "class":
            return el_type in ("Class Feature", "Archetype", "Archetype Feature")
        if mode == "race_bg":
            return el_type in ("Racial Trait", "Background Feature")
        if mode == "feats":
            return el_type == "Feat"
        if mode == "profs":
            return el_type in ("Proficiency", "Language")
        return True

    def _refresh_features_list(self) -> None:
        if not hasattr(self, "lst_features"):
            return
        c = self.computed
        ov_profs = self.state.has_override("override_proficiencies")
        query = (self.txt_feature_search.text() if hasattr(self, "txt_feature_search") else "").strip().lower()
        mode = (self.cmb_feature_filter.currentData() if hasattr(self, "cmb_feature_filter") else "features") or "features"

        sb = self.lst_features.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        cur_item = self.lst_features.currentItem()
        cur_id = cur_item.data(Qt.ItemDataRole.UserRole) if cur_item is not None else None

        entries: list[tuple[int, str, str, str, str]] = []
        for el in c.granted_elements:
            if el.type in ("Level", "Grants", "Support"):
                continue
            if not self._matches_feature_filter(el.type, mode):
                continue
            disp_name = format_proficiency_label(el.name) if el.type == "Proficiency" else el.name
            if el.type == "Proficiency" and disp_name.lower() in ("unarmed strike", "unarmed strikes"):
                continue
            if query and query not in disp_name.lower() and query not in el.type.lower() and query not in (el.source or "").lower():
                continue
            order = _FEATURE_TYPE_ORDER.get(el.type, 50)
            label = f"{disp_name}  —  {el.type}"
            tip = f"{disp_name} ({el.type})" + (f" — {el.source}" if el.source else "")
            entries.append((order, disp_name.lower(), label, el.id, tip))

        if ov_profs and mode in ("features", "profs", "all"):
            for mp in self.state.manual_proficiencies:
                if query and query not in mp.lower() and "manual" not in query:
                    continue
                entries.append((90, mp.lower(), f"{mp}  —  Manual Proficiency", f"manual_prof::{mp}", f"Manual Proficiency: {mp}"))

        entries.sort(key=lambda row: (row[0], row[1]))

        self.lst_features.setUpdatesEnabled(False)
        self.lst_features.blockSignals(True)
        self.lst_features.clear()
        restore_item: Optional[QListWidgetItem] = None
        for _ord, _sort_n, label, eid, tip in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, eid)
            item.setToolTip(tip)
            self.lst_features.addItem(item)
            if cur_id and eid == cur_id:
                restore_item = item

        if restore_item is not None:
            self.lst_features.setCurrentItem(restore_item)
        elif self.lst_features.count() > 0 and cur_id is None:
            self.lst_features.setCurrentRow(0)
        self.lst_features.blockSignals(False)
        self.lst_features.setUpdatesEnabled(True)

        if sb is not None:
            sb.setValue(min(prev_scroll, sb.maximum()))
        if hasattr(self, "lbl_feature_count"):
            cnt = self.lst_features.count()
            self.lbl_feature_count.setText(f"{cnt} item" if cnt == 1 else f"{cnt} items")

        active_item = self.lst_features.currentItem()
        if active_item is not None:
            self._on_feature_selected(active_item)
        elif hasattr(self, "feat_desc_browser"):
            self.feat_desc_browser.setHtml(
                "<p style='color:#9aa0a6;'>Select a feature, trait, feat, or proficiency above to inspect its details.</p>"
            )

    def _render_traits_senses_html(self) -> str:
        c = self.computed
        spd_parts = [f"<b>{k.title()}:</b> {v} ft." for k, v in c.speeds.items()] or [f"<b>Walk:</b> {c.speed} ft."]
        sns_parts = [f"<b>{k.title()}:</b> {v} ft." for k, v in c.senses.items()] or ["None"]
        actions_html = "".join(
            f"<p><b>{html.escape(sa.name)}</b>"
            + (f" <span style='color:#34d399;'>[{html.escape(sa.action)}]</span>" if sa.action else "")
            + (f" <span style='color:#fbbf24;'>({html.escape(sa.usage)})</span>" if sa.usage else "")
            + (f"<br/>{sa.description}" if sa.description else "")
            + "</p>"
            for sa in c.sheet_actions
        ) or "<p style='color:#94a3b8;'>No active sheet actions detected.</p>"
        return f"""
        <h3>Speeds &amp; Senses</h3>
        <p><b>Speeds:</b> {' | '.join(spd_parts)}</p>
        <p><b>Senses:</b> {' | '.join(sns_parts)}</p>
        <p><b>Passives:</b> Perception {c.passive_perception} | Investigation {c.passive_investigation} | Insight {c.passive_insight}</p>
        <h3>Defenses &amp; Traits</h3>
        <p><b>Damage Resistances:</b> {html.escape(', '.join(c.damage_resistances) or 'None')}</p>
        <p><b>Damage Immunities:</b> {html.escape(', '.join(c.damage_immunities) or 'None')}</p>
        <p><b>Damage Vulnerabilities:</b> {html.escape(', '.join(c.damage_vulnerabilities) or 'None')}</p>
        <p><b>Condition Immunities:</b> {html.escape(', '.join(c.condition_immunities) or 'None')}</p>
        <h3>Sheet Actions &amp; Limited Uses</h3>
        {actions_html}
        """

    def _on_save_cell_clicked(self, row: int, col: int) -> None:
        if not self.state.has_override("override_proficiencies") or col != 1 or not (0 <= row < len(ABILITIES)):
            return
        ab = ABILITIES[row]
        cur = list(self.state.manual_save_profs)
        if ab in cur:
            cur.remove(ab)
        else:
            cur.append(ab)
        self.state.manual_save_profs = cur
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _on_skill_cell_clicked(self, row: int, col: int) -> None:
        if not self.state.has_override("override_proficiencies") or col != 2:
            return
        item = self.tbl_skills.item(row, 0)
        if item is None:
            return
        skill_name = item.text()
        if skill_name in self.state.manual_skill_expertise:
            self.state.manual_skill_expertise.remove(skill_name)
        elif skill_name in self.state.manual_skill_profs:
            self.state.manual_skill_profs.remove(skill_name)
            self.state.manual_skill_expertise.append(skill_name)
        else:
            self.state.manual_skill_profs.append(skill_name)
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _add_manual_proficiency(self) -> None:
        txt = self.cmb_manual_prof.currentText().strip()
        if not txt or txt in self.state.manual_proficiencies:
            return
        self.state.set_override("override_proficiencies", True)
        self.state.manual_proficiencies.append(txt)
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _remove_manual_proficiency(self) -> None:
        cur_item = self.lst_features.currentItem()
        data = cur_item.data(Qt.ItemDataRole.UserRole) if cur_item else ""
        if isinstance(data, str) and data.startswith("manual_prof::"):
            target = data.split("::", 1)[1]
            if target in self.state.manual_proficiencies:
                self.state.manual_proficiencies.remove(target)
                self._mark_dirty()
                self._recalculate_and_refresh()
                return
        txt = self.cmb_manual_prof.currentText().strip()
        if txt in self.state.manual_proficiencies:
            self.state.manual_proficiencies.remove(txt)
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _on_feature_selected(self, current: Optional[QListWidgetItem]) -> None:
        if current is None:
            return
        eid = current.data(Qt.ItemDataRole.UserRole)
        if isinstance(eid, str) and eid.startswith("manual_prof::"):
            mp_name = eid.split("::", 1)[1]
            self.feat_desc_browser.setHtml(
                f"<h3>{html.escape(mp_name)}</h3>"
                "<p style='color:#7dd3fc;'>Manual Proficiency Override</p>"
                "<p>Granted via manual proficiency override on this character.</p>"
            )
            return
        el = self.repo.get(eid)
        if el:
            resolved = getattr(self.computed, "resolved_descriptions", {}).get(el.id, "")
            body = resolved or el.description_html or el.sheet_description or "<p>No description available.</p>"
            meta_bits = [f"{html.escape(el.type)} — {html.escape(el.source or 'Core')}"]
            for sa in getattr(self.computed, "sheet_actions", []):
                if sa.source_element_id == el.id:
                    if sa.action:
                        meta_bits.append(f"<span style='color:#34d399;'>Action: {html.escape(sa.action)}</span>")
                    if sa.usage:
                        meta_bits.append(f"<span style='color:#fbbf24;'>Usage: {html.escape(sa.usage)}</span>")
                    break
            self.feat_desc_browser.setHtml(
                f"<h3>{html.escape(el.name)}</h3>"
                f"<p style='color:#7dd3fc;'>{' &nbsp;•&nbsp; '.join(meta_bits)}</p>"
                f"{body}"
            )
