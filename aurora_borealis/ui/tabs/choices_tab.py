"""Choices & Feats tab mixin."""

from __future__ import annotations

import html
import re
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...engine import (
    ASI_CHILD_SUFFIXES,
    ASI_MODE_FEAT_ID,
    ASI_MODE_PLUS1_PLUS1_ID,
    ASI_MODE_PLUS2_ID,
    effective_selection_slot_count,
    get_synthetic_asi_element,
    is_selection_optional,
    is_synthetic_asi_id,
    selection_filled_count,
)
from ...loader import ContentRepository
from ...models import ABILITIES, ABILITY_ABBR, SKILLS, SKILL_ID_MAP, ActiveSelection, ComputedCharacter
from ..icons import apply_button_icon
from ..ui_helpers import ensure_widgets_fit
from ..widgets.catalog_selector import ChoiceCatalogCombo, ChoiceCatalogPanel
from ..widgets.item_icons import _fmt_mod

_SKILL_BY_LOWER: dict[str, tuple[str, str]] = {name.lower(): (name, ab) for name, ab in SKILLS}
_SKILL_BY_ID: dict[str, tuple[str, str]] = {
    sid: (name, ab) for (name, ab), sid in ((pair, SKILL_ID_MAP[pair[0]]) for pair in SKILLS)
}
_ABILITY_SET = frozenset(ABILITIES)


def _match_skill_option(opt_id: str, opt_name: str, repo: Optional[ContentRepository]) -> Optional[tuple[str, str]]:
    if opt_id in _SKILL_BY_ID:
        return _SKILL_BY_ID[opt_id]
    oid_up = (opt_id or "").strip().upper()
    if oid_up.startswith("ID_INTERNAL_EXPERTISE_SKILL_"):
        raw = oid_up[len("ID_INTERNAL_EXPERTISE_SKILL_") :].replace("_", " ").lower()
        if raw in _SKILL_BY_LOWER:
            return _SKILL_BY_LOWER[raw]
    if oid_up.startswith("ID_PROFICIENCY_SKILL_"):
        raw = oid_up[len("ID_PROFICIENCY_SKILL_") :].replace("_", " ").lower()
        if raw in _SKILL_BY_LOWER:
            return _SKILL_BY_LOWER[raw]

    el = repo.get(opt_id) if repo is not None and opt_id else None
    candidates = [opt_name or ""]
    if el is not None and el.name:
        candidates.append(el.name)
    for cand in candidates:
        low = cand.strip().lower()
        if low in _SKILL_BY_LOWER:
            return _SKILL_BY_LOWER[low]
        m = re.match(r"^(?:skill|expertise|skill expertise)\s*\((.+)\)$", low)
        if m and m.group(1).strip() in _SKILL_BY_LOWER:
            return _SKILL_BY_LOWER[m.group(1).strip()]
        m = re.match(r"^(.+?)\s+expertise$", low)
        if m and m.group(1).strip() in _SKILL_BY_LOWER:
            return _SKILL_BY_LOWER[m.group(1).strip()]
    return None


def _is_expertise_option(opt_id: str, opt_name: str, repo: Optional[ContentRepository]) -> bool:
    if "expertise" in (opt_id or "").lower() or "expertise" in (opt_name or "").lower():
        return True
    el = repo.get(opt_id) if repo is not None and opt_id else None
    if el is not None and "expertise" in (el.name or "").lower():
        return True
    return False


def _match_saving_throw_option(opt_id: str, opt_name: str, repo: Optional[ContentRepository]) -> Optional[str]:
    oid_up = (opt_id or "").strip().upper()
    if oid_up.startswith("ID_PROFICIENCY_SAVINGTHROW_"):
        ab = oid_up[len("ID_PROFICIENCY_SAVINGTHROW_") :].lower()
        if ab in _ABILITY_SET:
            return ab
    el = repo.get(opt_id) if repo is not None and opt_id else None
    candidates = [opt_name or ""]
    if el is not None and el.name:
        candidates.append(el.name)
    for cand in candidates:
        low = cand.strip().lower()
        if "saving throw" in low or "save" in low:
            for ab in ABILITIES:
                if re.search(rf"\b{ab}\b", low):
                    return ab
    return None


def _match_asi_deltas(opt_id: str) -> list[tuple[str, int]]:
    oid_up = (opt_id or "").strip().upper()
    if oid_up.startswith("ID_AURORA_ASI_PLUS2_"):
        ab = oid_up[len("ID_AURORA_ASI_PLUS2_") :].lower()
        if ab in _ABILITY_SET:
            return [(ab, 2)]
    if oid_up.startswith("ID_AURORA_ASI_PLUS1_"):
        tail = oid_up[len("ID_AURORA_ASI_PLUS1_") :].lower()
        if tail in _ABILITY_SET:
            return [(tail, 1)]
        parts = tail.split("_")
        if len(parts) == 2 and parts[0] in _ABILITY_SET and parts[1] in _ABILITY_SET:
            return [(parts[0], 1), (parts[1], 1)]
    return []


def format_choice_option_label(
    opt_id: str,
    opt_name: str,
    computed: Optional[ComputedCharacter],
    repo: Optional[ContentRepository],
    *,
    is_selected: bool = False,
    asi_cap: int = 20,
) -> str:
    """Append current and projected score/bonus info to skill, save, and ASI choices."""
    if computed is None or not opt_id:
        return opt_name

    pb = computed.proficiency_bonus
    asi_deltas = _match_asi_deltas(opt_id)
    if asi_deltas:
        if len(asi_deltas) == 1:
            ab, delta = asi_deltas[0]
            cur_s = computed.ability_totals.get(ab, 10)
            cur_m = computed.ability_modifiers.get(ab, 0)
            if is_selected:
                return f"{opt_name}  (Current {cur_s}, {_fmt_mod(cur_m)})"
            new_s = min(asi_cap, cur_s + delta)
            new_m = (new_s - 10) // 2
            return f"{opt_name}  ({cur_s} → {new_s}, {_fmt_mod(cur_m)} → {_fmt_mod(new_m)})"
        parts = []
        for ab, delta in asi_deltas:
            cur_s = computed.ability_totals.get(ab, 10)
            if is_selected:
                parts.append(f"{ABILITY_ABBR[ab]} {cur_s}")
            else:
                new_s = min(asi_cap, cur_s + delta)
                parts.append(f"{ABILITY_ABBR[ab]} {cur_s}→{new_s}")
        return f"{opt_name}  ({', '.join(parts)})"

    sk_match = _match_skill_option(opt_id, opt_name, repo)
    if sk_match is not None:
        sk_name, ab = sk_match
        sk = computed.skills.get(sk_name)
        if sk is not None:
            abbr = ABILITY_ABBR[ab]
            ab_tot = computed.ability_totals.get(ab, 10)
            cur = sk.bonus
            if _is_expertise_option(opt_id, opt_name, repo):
                if sk.expertise or is_selected:
                    return f"{opt_name}  ({abbr} {ab_tot} • {_fmt_mod(cur)})"
                delta = pb if sk.proficient else 2 * pb
                return f"{opt_name}  ({abbr} {ab_tot} • {_fmt_mod(cur)} → {_fmt_mod(cur + delta)})"
            if sk.proficient or is_selected:
                return f"{opt_name}  ({abbr} {ab_tot} • {_fmt_mod(cur)})"
            return f"{opt_name}  ({abbr} {ab_tot} • {_fmt_mod(cur)} → {_fmt_mod(cur + pb)})"

    save_ab = _match_saving_throw_option(opt_id, opt_name, repo)
    if save_ab is not None:
        sv = computed.saving_throws.get(save_ab)
        if sv is not None:
            ab_tot = computed.ability_totals.get(save_ab, 10)
            cur = sv.bonus
            if sv.proficient or is_selected:
                return f"{opt_name}  (Score {ab_tot} • {_fmt_mod(cur)})"
            return f"{opt_name}  (Score {ab_tot} • {_fmt_mod(cur)} → {_fmt_mod(cur + pb)})"

    return opt_name


def build_choice_score_banner_html(
    opt_id: str,
    opt_name: str,
    computed: Optional[ComputedCharacter],
    repo: Optional[ContentRepository],
    *,
    asi_cap: int = 20,
) -> str:
    """Return an HTML score/bonus summary block for skill, save, or ASI choice options."""
    if computed is None or not opt_id:
        return ""

    pb = computed.proficiency_bonus
    asi_deltas = _match_asi_deltas(opt_id)
    if asi_deltas:
        rows = []
        for ab, delta in asi_deltas:
            cur_s = computed.ability_totals.get(ab, 10)
            cur_m = computed.ability_modifiers.get(ab, 0)
            new_s = min(asi_cap, cur_s + delta)
            new_m = (new_s - 10) // 2
            rows.append(
                f"<b>{ab.title()} ({ABILITY_ABBR[ab]}):</b> "
                f"Current {cur_s} ({_fmt_mod(cur_m)}) &rarr; "
                f"After +{delta}: <b>{new_s} ({_fmt_mod(new_m)})</b> (cap {asi_cap})"
            )
        return (
            "<div style='padding:6px 10px; margin:6px 0; border-left:3px solid #34d399; "
            "background:rgba(52,211,153,0.10); border-radius:6px;'>"
            + "<br/>".join(rows)
            + "</div>"
        )

    sk_match = _match_skill_option(opt_id, opt_name, repo)
    if sk_match is not None:
        sk_name, ab = sk_match
        sk = computed.skills.get(sk_name)
        if sk is not None:
            ab_tot = computed.ability_totals.get(ab, 10)
            ab_mod = computed.ability_modifiers.get(ab, 0)
            cur = sk.bonus
            is_exp = _is_expertise_option(opt_id, opt_name, repo)
            if is_exp:
                proj = cur if sk.expertise else cur + (pb if sk.proficient else 2 * pb)
                role_lbl = "With Expertise"
            else:
                proj = cur if sk.proficient else cur + pb
                role_lbl = "With Proficiency"
            return (
                "<div style='padding:6px 10px; margin:6px 0; border-left:3px solid #34d399; "
                "background:rgba(52,211,153,0.10); border-radius:6px;'>"
                f"<b>{html.escape(sk_name)}</b> ({ab.title()} {ab_tot}, {_fmt_mod(ab_mod)})<br/>"
                f"Current Bonus: <b>{_fmt_mod(cur)}</b> (Passive {10 + cur}) &nbsp;|&nbsp; "
                f"{role_lbl}: <b>{_fmt_mod(proj)}</b> (Passive {10 + proj})"
                "</div>"
            )

    save_ab = _match_saving_throw_option(opt_id, opt_name, repo)
    if save_ab is not None:
        sv = computed.saving_throws.get(save_ab)
        if sv is not None:
            ab_tot = computed.ability_totals.get(save_ab, 10)
            ab_mod = computed.ability_modifiers.get(save_ab, 0)
            cur = sv.bonus
            proj = cur if sv.proficient else cur + pb
            return (
                "<div style='padding:6px 10px; margin:6px 0; border-left:3px solid #34d399; "
                "background:rgba(52,211,153,0.10); border-radius:6px;'>"
                f"<b>{save_ab.title()} Saving Throw</b> (Score {ab_tot}, {_fmt_mod(ab_mod)})<br/>"
                f"Current Save: <b>{_fmt_mod(cur)}</b> &nbsp;|&nbsp; "
                f"With Proficiency: <b>{_fmt_mod(proj)}</b>"
                "</div>"
            )

    return ""


class ChoicesTabMixin:
    def _build_tab_choices_feats(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)

        sel_group = QGroupBox("All Character Choices")
        sel_outer = QVBoxLayout(sel_group)
        self.lbl_choices_pending = QLabel("")
        self.lbl_choices_pending.setObjectName("WarnText")
        sel_outer.addWidget(self.lbl_choices_pending)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.selections_scroll = scroll
        self.selections_container = QWidget()
        self.selections_layout = QVBoxLayout(self.selections_container)
        self.selections_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.selections_container)
        sel_outer.addWidget(scroll)

        right = QGroupBox("Feat Browser && Description Inspector")
        rl = QVBoxLayout(right)
        self.txt_feat_search = QLineEdit()
        self.txt_feat_search.setPlaceholderText("Search feats…")
        self.txt_feat_search.textChanged.connect(self._refresh_feat_browser)
        rl.addWidget(self.txt_feat_search)
        self.lst_feats_browser = QListWidget()
        self.lst_feats_browser.setUniformItemSizes(True)
        self.lst_feats_browser.currentItemChanged.connect(self._on_feat_browser_selected)
        rl.addWidget(self.lst_feats_browser, 1)
        self.choice_desc_browser = QTextBrowser()
        self.choice_desc_browser.setOpenExternalLinks(True)
        rl.addWidget(self.choice_desc_browser, 2)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(sel_group)
        splitter.addWidget(right)
        splitter.setSizes([540, 480])
        layout.addWidget(splitter)
        return tab

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _sync_choices_tab(self) -> None:
        self._refresh_feat_browser()
        choices_sig = (
            self.state.ruleset,
            self.state.level,
            self.state.race_id,
            self.state.class_id,
            self.state.background_id,
            tuple((c.class_id, c.level) for c in self.state.normalized_classes()),
            tuple((k, tuple(v)) for k, v in sorted(self.state.selections.items())),
            tuple((k, v) for k, v in sorted(self.state.rule_overrides.items()) if v),
            tuple(
                (s.key, s.source_element_id, s.rule.type, s.rule.number, s.rule.level, tuple(s.options))
                for s in self.computed.active_selections
            ),
            tuple(
                effective_selection_slot_count(s, self.state, self.computed)
                for s in self.computed.active_selections
            ),
            tuple(sorted(e.id for e in self.computed.granted_elements if e.type not in ("Level", "Grants", "Support"))),
            tuple(self.computed.ability_totals.get(ab, 10) for ab in ABILITIES),
            tuple(
                (self.computed.saving_throws[ab].bonus, self.computed.saving_throws[ab].proficient)
                for ab in ABILITIES
            ),
            tuple(
                (sk_name, sk.bonus, sk.proficient, sk.expertise)
                for sk_name, sk in self.computed.skills.items()
            ),
            len(self.repo.by_id),
        )
        if choices_sig == self._choices_sig:
            return
        self._choices_sig = choices_sig

        scroll_areas = [
            self.selections_scroll,
            self.tab_race.choices_scroll,
            self.tab_class.choices_scroll,
            self.tab_background.choices_scroll,
        ]
        saved_scroll_vals = [sa.verticalScrollBar().value() for sa in scroll_areas]
        containers = [
            self.selections_container,
            self.tab_race.choices_container,
            self.tab_class.choices_container,
            self.tab_background.choices_container,
        ]
        for c in containers:
            c.setUpdatesEnabled(False)

        self._active_choice_panel = None
        self._clear_layout(self.selections_layout)
        self._clear_layout(self.tab_race.choices_layout)
        self._clear_layout(self.tab_class.choices_layout)
        self._clear_layout(self.tab_background.choices_layout)

        pending_total = 0
        active_class_ids = {c.class_id for c in self.state.normalized_classes()}
        for active_sel in self.computed.active_selections:
            eff_num = effective_selection_slot_count(active_sel, self.state, self.computed)
            filled = selection_filled_count(active_sel, self.state, eff_num)
            if not is_selection_optional(active_sel.rule) and filled < eff_num:
                pending_total += eff_num - filled
            self._add_selection_widget(
                active_sel,
                filled,
                eff_num,
                self.selections_layout,
                target_browser=self.choice_desc_browser,
            )

            src_el = self.repo.get(active_sel.source_element_id)
            if active_sel.source_element_id == self.state.race_id or (src_el and src_el.type in ("Race", "Sub Race", "Racial Trait")):
                self._add_selection_widget(
                    active_sel,
                    filled,
                    eff_num,
                    self.tab_race.choices_layout,
                    target_browser=self.tab_race.desc_browser,
                )
            elif active_sel.source_element_id in active_class_ids or (src_el and src_el.type in ("Class", "Archetype", "Class Feature", "Archetype Feature")):
                self._add_selection_widget(
                    active_sel,
                    filled,
                    eff_num,
                    self.tab_class.choices_layout,
                    target_browser=self.tab_class.desc_browser,
                )
            elif active_sel.source_element_id == self.state.background_id or (src_el and src_el.type in ("Background", "Background Feature")):
                self._add_selection_widget(
                    active_sel,
                    filled,
                    eff_num,
                    self.tab_background.choices_layout,
                    target_browser=self.tab_background.desc_browser,
                )

        for c in containers:
            ensure_widgets_fit(c)
            c.setUpdatesEnabled(True)

        def _restore_scrolls() -> None:
            for sa, pos in zip(scroll_areas, saved_scroll_vals):
                sb = sa.verticalScrollBar()
                sb.setValue(min(pos, sb.maximum()))

        _restore_scrolls()
        QTimer.singleShot(0, _restore_scrolls)

        if pending_total > 0:
            self.lbl_choices_pending.setText(f"{pending_total} choice(s) remaining")
            self.btn_card_choices.setText(f"4. Choices && Feats\n\n{pending_total} choice(s) pending — click to resolve")
            apply_button_icon(self.btn_card_choices, "warning", theme=self.config.theme, size=18, fixed_color="#f59e0b")
        else:
            self.lbl_choices_pending.setText("All required choices selected")
            self.btn_card_choices.setText("4. Choices && Feats\n\nAll required choices resolved")
            apply_button_icon(self.btn_card_choices, "check", theme=self.config.theme, size=18, fixed_color="#34d399")

    def _on_choice_panel_expanding(self, panel: ChoiceCatalogPanel) -> None:
        prev = getattr(self, "_active_choice_panel", None)
        if prev is not None and prev is not panel:
            try:
                prev.set_expanded(False)
            except RuntimeError:
                pass
        self._active_choice_panel = panel

    def _preview_choice_option(
        self,
        opt_id: str,
        opt_name: str,
        target_browser: Optional[QTextBrowser],
        rule_name: str = "",
    ) -> None:
        browser = target_browser or self.choice_desc_browser
        if browser is None or not opt_id:
            return
        asi_cap = 30 if self.state.has_override("override_asi_cap") else 20
        score_banner = build_choice_score_banner_html(
            opt_id,
            opt_name,
            self.computed,
            self.repo,
            asi_cap=asi_cap,
        )
        desc_el = self.repo.get(opt_id) or get_synthetic_asi_element(opt_id)
        if desc_el is not None:
            resolved = getattr(self.computed, "resolved_descriptions", {}).get(desc_el.id, "")
            body = resolved or desc_el.description_html or desc_el.sheet_description or "<p>No description available.</p>"
            prereq_html = (
                f"<p style='color:#fbbf24;'><b>Prerequisite:</b> {html.escape(desc_el.prerequisite)}</p>"
                if desc_el.prerequisite
                else ""
            )
            browser.setHtml(
                f"<h3>{html.escape(desc_el.name)}</h3>"
                f"<p style='color:#7dd3fc;'>{html.escape(desc_el.type)} — {html.escape(desc_el.source)}</p>"
                f"{score_banner}{prereq_html}{body}"
            )
            return

        if opt_id == ASI_MODE_PLUS2_ID:
            body = "<p>Increase one ability score of your choice by 2 (maximum 20).</p>"
        elif opt_id == ASI_MODE_PLUS1_PLUS1_ID:
            body = "<p>Increase two different ability scores of your choice by 1 each (maximum 20).</p>"
        elif opt_id == ASI_MODE_FEAT_ID:
            body = "<p>Forgo the Ability Score Improvement to gain a Feat of your choice.</p>"
        else:
            ctx = f"Choice: {html.escape(rule_name)}" if rule_name else "Character Choice Option"
            body = f"<p>{ctx}</p>"
        browser.setHtml(f"<h3>{html.escape(opt_name or opt_id)}</h3>{score_banner}{body}")

    def _add_selection_widget(
        self,
        active_sel: ActiveSelection,
        filled: int,
        eff_num: int,
        target_layout: QVBoxLayout,
        target_browser: Optional[QTextBrowser] = None,
    ) -> None:
        is_opt = is_selection_optional(active_sel.rule)
        is_complete = filled >= eff_num or is_opt
        card = QFrame()
        card.setObjectName("ChoiceCard" if is_complete else "ChoiceCardPending")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(10, 8, 10, 8)
        vbox.setSpacing(6)

        hdr = QHBoxLayout()
        lbl_title = QLabel(
            f"<b>{active_sel.rule.name}</b> <span style='color:#94a3b8;'>({active_sel.source_element_name})</span>"
        )
        lbl_title.setWordWrap(True)
        if filled >= eff_num:
            status_color = "#4ade80"
            status_text = f"✓ {filled}/{eff_num} (Optional)" if is_opt else f"✓ {filled}/{eff_num}"
        elif is_opt:
            status_color = "#94a3b8"
            status_text = f"Optional ({filled}/{eff_num})" if filled > 0 else "Optional"
        else:
            status_color = "#facc15"
            status_text = f"• {filled}/{eff_num}"
        lbl_status = QLabel(status_text)
        lbl_status.setStyleSheet(f"color:{status_color}; font-weight:bold;")
        hdr.addWidget(lbl_title, 1)
        hdr.addWidget(lbl_status)
        vbox.addLayout(hdr)

        if eff_num == 0:
            lbl_empty = QLabel("All available options are already granted.")
            lbl_empty.setObjectName("MutedText")
            vbox.addWidget(lbl_empty)
            target_layout.addWidget(card)
            return

        chosen = list(self.state.selections.get(active_sel.key, []))
        slot_vals = list(chosen[:eff_num])
        if any(chosen[eff_num:]):
            compacted = [v for v in chosen if v]
            slot_vals = (compacted + [""] * eff_num)[:eff_num]
        else:
            while len(slot_vals) < eff_num:
                slot_vals.append("")

        all_granted_ids = {el.id for el in self.computed.granted_elements}
        other_sel_ids: set[str] = set()
        for skey, svals in self.state.selections.items():
            if skey != active_sel.key:
                for sv in svals:
                    if sv:
                        other_sel_ids.add(sv)

        is_distinct_asi = active_sel.rule.supports == "AURORA_ASI_DISTINCT"
        preview_browser = target_browser or self.choice_desc_browser
        for slot_idx in range(eff_num):
            cmb = ChoiceCatalogCombo()
            cmb.addItem("— Choose —", "")
            current_val = slot_vals[slot_idx]
            same_sel_other = {
                slot_vals[i]
                for i in range(eff_num)
                if i != slot_idx and slot_vals[i]
            }
            taken_ids = set(same_sel_other)
            if active_sel.rule.type != "List":
                taken_ids |= all_granted_ids
                taken_ids |= other_sel_ids
            taken_ids.discard(current_val)

            asi_cap = 30 if self.state.has_override("override_asi_cap") else 20
            seen_opts: set[str] = set()
            for opt_id, opt_name in active_sel.options:
                if opt_id in seen_opts:
                    continue
                if is_synthetic_asi_id(opt_id):
                    if is_distinct_asi and opt_id in same_sel_other:
                        continue
                elif opt_id in taken_ids:
                    continue
                seen_opts.add(opt_id)
                disp_name = format_choice_option_label(
                    opt_id,
                    opt_name,
                    self.computed,
                    self.repo,
                    is_selected=(opt_id == current_val),
                    asi_cap=asi_cap,
                )
                cmb.addItem(disp_name, opt_id)
            if current_val:
                idx = cmb.findData(current_val)
                if idx < 0:
                    legacy_el = self.repo.get(current_val) or get_synthetic_asi_element(current_val)
                    legacy_name = format_choice_option_label(
                        current_val,
                        legacy_el.name if legacy_el else current_val,
                        self.computed,
                        self.repo,
                        is_selected=True,
                        asi_cap=asi_cap,
                    )
                    cmb.addItem(legacy_name, current_val)
                    idx = cmb.findData(current_val)
                if idx >= 0:
                    cmb.setCurrentIndex(idx)

            panel = ChoiceCatalogPanel(
                cmb,
                repo=self.repo,
                theme=self.config.theme,
                scale=self.config.ui_scale,
                on_preview=lambda oid, oname, tb=preview_browser, rname=active_sel.rule.name: self._preview_choice_option(
                    oid, oname, tb, rname
                ),
                on_before_expand=self._on_choice_panel_expanding,
                parent=card,
            )
            cmb.attach_panel(panel)

            def make_handler(
                skey: str,
                sidx: int,
                count: int,
                combo_ref: QComboBox,
                seed_vals: list[str],
                distinct_asi: bool = is_distinct_asi,
                tb_ref: Optional[QTextBrowser] = preview_browser,
                rname_ref: str = active_sel.rule.name,
            ):
                def _on_changed(_idx: int) -> None:
                    if self._updating:
                        return
                    val = combo_ref.currentData() or ""
                    lst = list(seed_vals)
                    raw_lst = self.state.selections.get(skey, [])
                    if len(raw_lst) >= count and not any(raw_lst[count:]):
                        lst = list(raw_lst[:count])
                    while len(lst) < count:
                        lst.append("")
                    if (
                        val
                        and (not is_synthetic_asi_id(val) or distinct_asi)
                        and any(i != sidx and v == val for i, v in enumerate(lst))
                    ):
                        return
                    lst[sidx] = val
                    self.state.selections[skey] = lst
                    keep_suffix = {
                        ASI_MODE_PLUS2_ID: "::asi_plus2",
                        ASI_MODE_PLUS1_PLUS1_ID: "::asi_plus1_plus1",
                        ASI_MODE_FEAT_ID: "::asi_feat",
                    }.get(val, "")
                    for sfx in ASI_CHILD_SUFFIXES:
                        if sfx != keep_suffix:
                            self.state.selections.pop(f"{skey}{sfx}", None)
                    self._mark_dirty()
                    if val:
                        self._preview_choice_option(val, combo_ref.currentText(), tb_ref, rname_ref)
                    self._recalculate_and_refresh()

                return _on_changed

            cmb.currentIndexChanged.connect(
                make_handler(active_sel.key, slot_idx, eff_num, cmb, slot_vals)
            )
            vbox.addWidget(cmb)
            vbox.addWidget(panel)

        target_layout.addWidget(card)

    def _refresh_feat_browser(self) -> None:
        q = self.txt_feat_search.text()
        feats = self.repo.search(q, ["Feat"], ruleset=self.state.ruleset)[:250]
        feat_sig = (self.state.ruleset, tuple(el.id for el in feats))
        if getattr(self, "_feat_browser_sig", None) == feat_sig:
            return
        self._feat_browser_sig = feat_sig

        sb = self.lst_feats_browser.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        cur_item = self.lst_feats_browser.currentItem()
        cur_id = cur_item.data(Qt.ItemDataRole.UserRole) if cur_item else ""

        self.lst_feats_browser.blockSignals(True)
        self.lst_feats_browser.setUpdatesEnabled(False)
        self.lst_feats_browser.clear()
        restore_item: Optional[QListWidgetItem] = None
        for el in feats:
            it = QListWidgetItem(el.name)
            it.setData(Qt.ItemDataRole.UserRole, el.id)
            self.lst_feats_browser.addItem(it)
            if cur_id and el.id == cur_id:
                restore_item = it
        if restore_item is not None:
            self.lst_feats_browser.setCurrentItem(restore_item)
        self.lst_feats_browser.setUpdatesEnabled(True)
        self.lst_feats_browser.blockSignals(False)
        if sb is not None:
            sb.setValue(min(prev_scroll, sb.maximum()))

    def _on_feat_browser_selected(self, current: Optional[QListWidgetItem]) -> None:
        if current is None:
            return
        el = self.repo.get(current.data(Qt.ItemDataRole.UserRole) or "")
        if el:
            self._show_element_description(el, self.choice_desc_browser)
