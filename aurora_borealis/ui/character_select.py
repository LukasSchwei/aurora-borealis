"""Character Library screen backed by a configurable folder."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..config import snap_ui_scale
from ..library import CharacterSummary
from .dialogs import pixmap_from_portrait
from .icons import apply_button_icon, refresh_themed_icons
from .ui_helpers import configure_dropdown_combo, ensure_widgets_fit, fit_button, refit_buttons


class _ClickableCard(QFrame):
    clicked = Signal()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def _round_top_pixmap(pix: QPixmap, radius: float) -> QPixmap:
    """Return a copy of pix with rounded top-left and top-right corners inside transparent background."""
    if pix.isNull() or radius <= 0:
        return pix
    out = QPixmap(pix.size())
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    w = float(pix.width())
    h = float(pix.height())
    r = min(float(radius), w * 0.5, h * 0.5)
    path = QPainterPath()
    path.moveTo(0.0, h)
    path.lineTo(0.0, r)
    path.quadTo(0.0, 0.0, r, 0.0)
    path.lineTo(w - r, 0.0)
    path.quadTo(w, 0.0, w, r)
    path.lineTo(w, h)
    path.closeSubpath()
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pix)
    painter.end()
    return out


class CharacterSelectView(QWidget):
    """Library hub tab: Folder-based character & companion selection grid with filters."""

    open_character_requested = Signal(Path)
    open_companion_requested = Signal(Path)
    new_character_requested = Signal()
    new_companion_requested = Signal()
    import_dnd5e_requested = Signal()
    export_pdf_requested = Signal(Path)
    export_companion_pdf_requested = Signal(Path)
    duplicate_character_requested = Signal(Path)
    delete_character_requested = Signal(Path)
    toggle_favorite_requested = Signal(str)
    change_folder_requested = Signal()
    refresh_requested = Signal()
    open_github_requested = Signal()
    open_homebrew_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._summaries: list[CharacterSummary] = []
        self._filter_mode = "all"
        self._theme: str = "dark"
        self._ui_scale: float = 1.0
        self._last_cols: int = 4
        self._cards: list[QWidget] = []
        self._card_cache: dict[tuple, QFrame] = {}
        self._last_render_sig: Optional[tuple] = None
        self._folder_path: str = ""
        self._element_count: int = 0
        self._dup_count: int = 0
        self._index_count: int = 0
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(50)
        self._resize_timer.timeout.connect(self._relayout_cards)
        self._build_ui()

    def _clear_card_cache(self, keep_keys: Optional[set[tuple]] = None) -> None:
        if keep_keys is None:
            for card in self._card_cache.values():
                card.hide()
                card.setParent(None)
                card.deleteLater()
            self._card_cache.clear()
        else:
            stale = [k for k in self._card_cache if k not in keep_keys]
            for k in stale:
                card = self._card_cache.pop(k)
                card.hide()
                card.setParent(None)
                card.deleteLater()
        self._last_render_sig = None

    def set_theme(self, theme: str) -> None:
        next_theme = "light" if str(theme).lower() == "light" else "dark"
        if next_theme != self._theme:
            self._theme = next_theme
            self._last_render_sig = None
        refresh_themed_icons(self, self._theme)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Clean Library Toolbar (Row 1: Search, Quick Pills, ☰ Menu; Row 2: Filters)
        sub_bar = QFrame()
        sub_bar.setObjectName("SubBar")
        sub_vbox = QVBoxLayout(sub_bar)
        sub_vbox.setContentsMargins(14, 8, 14, 8)
        sub_vbox.setSpacing(6)

        sub_layout = QHBoxLayout()
        sub_layout.setSpacing(6)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search name, race, class, campaign…")
        self.txt_search.setMinimumWidth(140)
        self.txt_search.textChanged.connect(self._render_cards)

        self.btn_all = QPushButton("All (0)")
        self.btn_all.setObjectName("PrimaryBtn")
        self.btn_all.clicked.connect(lambda: self._set_filter("all"))
        self.btn_fav = QPushButton("Favorites (0)")
        apply_button_icon(self.btn_fav, "star-filled", theme=self._theme, size=15)
        self.btn_fav.clicked.connect(lambda: self._set_filter("fav"))
        self.btn_comp = QPushButton("Companions (0)")
        apply_button_icon(self.btn_comp, "paw", theme=self._theme, size=15)
        self.btn_comp.clicked.connect(lambda: self._set_filter("comp"))

        sub_layout.addWidget(self.txt_search, 1)
        sub_layout.addWidget(self.btn_all)
        sub_layout.addWidget(self.btn_fav)
        sub_layout.addWidget(self.btn_comp)

        # Library Filters (Ruleset, Class, Campaign, Sort)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)

        self.cmb_filter_ruleset = QComboBox()
        self.cmb_filter_ruleset.setToolTip("Filter by Ruleset")
        self.cmb_filter_ruleset.addItem("All Rulesets", "")
        self.cmb_filter_ruleset.addItem("5e (2014)", "5e")
        self.cmb_filter_ruleset.addItem("5.5e (2024)", "5.5e")
        self.cmb_filter_ruleset.addItem("Companion", "Companion")
        configure_dropdown_combo(self.cmb_filter_ruleset, max_visible=8)
        self.cmb_filter_ruleset.currentIndexChanged.connect(self._render_cards)

        self.cmb_filter_class = QComboBox()
        self.cmb_filter_class.setToolTip("Filter by Class")
        self.cmb_filter_class.addItem("All Classes", "")
        configure_dropdown_combo(self.cmb_filter_class, max_visible=14)
        self.cmb_filter_class.currentIndexChanged.connect(self._render_cards)

        self.cmb_filter_campaign = QComboBox()
        self.cmb_filter_campaign.setToolTip("Filter by Campaign / Group")
        self.cmb_filter_campaign.addItem("All Campaigns", "")
        configure_dropdown_combo(self.cmb_filter_campaign, max_visible=14)
        self.cmb_filter_campaign.currentIndexChanged.connect(self._render_cards)

        self.cmb_sort = QComboBox()
        self.cmb_sort.setToolTip("Sort Library")
        self.cmb_sort.addItem("Sort: Default", "default")
        self.cmb_sort.addItem("Name (A–Z)", "name_asc")
        self.cmb_sort.addItem("Level (High → Low)", "level_desc")
        self.cmb_sort.addItem("Level (Low → High)", "level_asc")
        self.cmb_sort.addItem("Recently Modified", "recent")
        configure_dropdown_combo(self.cmb_sort, max_visible=8)
        self.cmb_sort.currentIndexChanged.connect(self._render_cards)

        self.btn_reset_filters = QPushButton("Clear")
        self.btn_reset_filters.setToolTip("Reset all library filters")
        self.btn_reset_filters.clicked.connect(self._reset_filters)
        self.btn_reset_filters.hide()

        self.lbl_filter_count = QLabel("")
        self.lbl_filter_count.setObjectName("MutedText")
        self.lbl_filter_count.hide()

        filter_row.addWidget(self.cmb_filter_ruleset)
        filter_row.addWidget(self.cmb_filter_class)
        filter_row.addWidget(self.cmb_filter_campaign)
        filter_row.addWidget(self.cmb_sort)
        filter_row.addWidget(self.btn_reset_filters)
        filter_row.addWidget(self.lbl_filter_count)
        filter_row.addStretch()

        # Three-lines (☰) Dropdown Menu (Create Character, Create Companion, Import, Refresh)
        self.btn_library_menu = QPushButton("")
        self.btn_library_menu.setObjectName("IconMenuBtn")
        self.btn_library_menu.setToolTip("Library Menu")
        self.btn_library_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_button_icon(self.btn_library_menu, "menu", theme=self._theme, size=17)

        self.library_menu = QMenu(self)
        self.act_create_char = QAction("Create Character", self)
        self.act_create_char.triggered.connect(self.new_character_requested.emit)
        self.act_create_comp = QAction("Create Companion", self)
        self.act_create_comp.triggered.connect(self.new_companion_requested.emit)
        self.act_import = QAction("Import", self)
        self.act_import.triggered.connect(self.import_dnd5e_requested.emit)
        self.act_refresh = QAction("Refresh", self)
        self.act_refresh.triggered.connect(self.refresh_requested.emit)

        self.library_menu.addAction(self.act_create_char)
        self.library_menu.addAction(self.act_create_comp)
        self.library_menu.addSeparator()
        self.library_menu.addAction(self.act_import)
        self.library_menu.addSeparator()
        self.library_menu.addAction(self.act_refresh)

        self.btn_library_menu.clicked.connect(self._open_library_menu)
        sub_layout.addWidget(self.btn_library_menu)
        sub_vbox.addLayout(sub_layout)
        sub_vbox.addLayout(filter_row)

        root.addWidget(sub_bar)

        # Scrollable Character Grid
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(18, 18, 18, 18)
        self.grid.setSpacing(14)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll_area.setWidget(self.grid_host)
        root.addWidget(self.scroll_area, 1)
        ensure_widgets_fit(self)

    def _open_library_menu(self) -> None:
        pos = self.btn_library_menu.mapToGlobal(QPoint(0, self.btn_library_menu.height() + 4))
        self.library_menu.exec(pos)

    def _reset_filters(self) -> None:
        self.txt_search.blockSignals(True)
        self.txt_search.clear()
        self.txt_search.blockSignals(False)
        self.cmb_filter_ruleset.blockSignals(True)
        self.cmb_filter_ruleset.setCurrentIndex(0)
        self.cmb_filter_ruleset.blockSignals(False)
        self.cmb_filter_class.blockSignals(True)
        self.cmb_filter_class.setCurrentIndex(0)
        self.cmb_filter_class.blockSignals(False)
        self.cmb_filter_campaign.blockSignals(True)
        self.cmb_filter_campaign.setCurrentIndex(0)
        self.cmb_filter_campaign.blockSignals(False)
        self.cmb_sort.blockSignals(True)
        self.cmb_sort.setCurrentIndex(0)
        self.cmb_sort.blockSignals(False)
        self._set_filter("all")

    def set_header_info(
        self,
        folder_path: str,
        element_count: int,
        dup_count: int,
        index_count: int,
    ) -> None:
        self._folder_path = folder_path
        self._element_count = element_count
        self._dup_count = dup_count
        self._index_count = index_count

    def _refresh_class_filter_options(self) -> None:
        prev = self.cmb_filter_class.currentData() or ""
        classes: set[str] = set()
        for s in self._summaries:
            if s.entry_kind == "companion" or not s.class_name:
                continue
            for part in s.class_name.split("/"):
                tok = part.strip()
                if not tok:
                    continue
                # Strip trailing level numbers like "Fighter 3" -> "Fighter"
                tokens = tok.split()
                if len(tokens) > 1 and tokens[-1].isdigit():
                    tok = " ".join(tokens[:-1])
                if tok:
                    classes.add(tok)
        self.cmb_filter_class.blockSignals(True)
        self.cmb_filter_class.clear()
        self.cmb_filter_class.addItem("All Classes", "")
        for cname in sorted(classes, key=str.lower):
            self.cmb_filter_class.addItem(cname, cname.lower())
        idx = self.cmb_filter_class.findData(prev)
        self.cmb_filter_class.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_filter_class.blockSignals(False)

    def _refresh_campaign_filter_options(self) -> None:
        prev = self.cmb_filter_campaign.currentData() or ""
        campaigns: dict[str, str] = {}
        for s in self._summaries:
            tag = (getattr(s, "campaign", "") or "").strip()
            if tag:
                campaigns.setdefault(tag.lower(), tag)
        self.cmb_filter_campaign.blockSignals(True)
        self.cmb_filter_campaign.clear()
        self.cmb_filter_campaign.addItem("All Campaigns", "")
        for key in sorted(campaigns.keys()):
            self.cmb_filter_campaign.addItem(campaigns[key], key)
        idx = self.cmb_filter_campaign.findData(prev)
        self.cmb_filter_campaign.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_filter_campaign.blockSignals(False)

    def set_characters(self, summaries: list[CharacterSummary]) -> None:
        self._summaries = list(summaries)
        fav_count = sum(1 for s in summaries if s.favorite)
        comp_count = sum(1 for s in summaries if s.entry_kind == "companion")
        self.btn_all.setText(f"All ({len(summaries)})")
        self.btn_fav.setText(f"Favorites ({fav_count})")
        self.btn_comp.setText(f"Companions ({comp_count})")
        fit_button(self.btn_all)
        fit_button(self.btn_fav)
        fit_button(self.btn_comp)
        self._refresh_class_filter_options()
        self._refresh_campaign_filter_options()
        self._render_cards()

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        self.btn_all.setObjectName("PrimaryBtn" if mode == "all" else "")
        self.btn_fav.setObjectName("PrimaryBtn" if mode == "fav" else "")
        self.btn_comp.setObjectName("PrimaryBtn" if mode == "comp" else "")
        for btn in (self.btn_all, self.btn_fav, self.btn_comp):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            refresh_themed_icons(btn, self._theme)
        self._render_cards()

    def set_ui_scale(self, scale: float) -> None:
        clamped = snap_ui_scale(scale)
        if abs(clamped - self._ui_scale) < 1e-4:
            return
        self._ui_scale = clamped
        self._clear_card_cache()
        self._render_cards()

    def _card_size(self) -> int:
        return round(284 * self._ui_scale)

    def _compute_columns(self) -> int:
        card_sz = self._card_size()
        spacing = self.grid.horizontalSpacing()
        if spacing < 0:
            spacing = 16
        avail = max(card_sz, self.scroll_area.viewport().width() - 36)
        return max(1, (avail + spacing) // (card_sz + spacing))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        cols = self._compute_columns()
        if cols != self._last_cols:
            self._resize_timer.start()

    def _relayout_cards(self) -> None:
        cols = self._compute_columns()
        if cols == self._last_cols and self.grid.count() == len(self._cards):
            return
        self._last_cols = cols
        self.grid_host.setUpdatesEnabled(False)
        while self.grid.count():
            self.grid.takeAt(0)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for idx, card in enumerate(self._cards):
            r, c = divmod(idx, cols)
            self.grid.addWidget(card, r, c)
        refit_buttons(self.grid_host)
        self.grid_host.setUpdatesEnabled(True)

    def _render_cards(self) -> None:
        q = self.txt_search.text().strip().lower()
        rs_filter = (self.cmb_filter_ruleset.currentData() or "").strip().lower()
        cls_filter = (self.cmb_filter_class.currentData() or "").strip().lower()
        camp_filter = (self.cmb_filter_campaign.currentData() or "").strip().lower()
        sort_mode = self.cmb_sort.currentData() or "default"

        filtered: list[CharacterSummary] = []
        for s in self._summaries:
            s_camp = (getattr(s, "campaign", "") or "").strip()
            if self._filter_mode == "fav" and not s.favorite:
                continue
            if self._filter_mode == "comp" and s.entry_kind != "companion":
                continue
            if rs_filter:
                s_rs = (s.ruleset or ("Companion" if s.entry_kind == "companion" else "5e")).strip().lower()
                if rs_filter == "companion":
                    if s.entry_kind != "companion":
                        continue
                elif s.entry_kind == "companion" or s_rs != rs_filter:
                    continue
            if cls_filter:
                if s.entry_kind == "companion" or cls_filter not in (s.class_name or "").lower():
                    continue
            if camp_filter and s_camp.lower() != camp_filter:
                continue
            if q and q not in f"{s.name} {s.race} {s.class_name} {s.background} {s.ruleset} {s_camp}".lower():
                continue
            filtered.append(s)

        if sort_mode == "name_asc":
            filtered.sort(key=lambda s: s.name.lower())
        elif sort_mode == "level_desc":
            filtered.sort(key=lambda s: (-s.level, s.name.lower()))
        elif sort_mode == "level_asc":
            filtered.sort(key=lambda s: (s.level, s.name.lower()))
        elif sort_mode == "recent":
            filtered.sort(key=lambda s: (-s.modified_ts, s.name.lower()))

        has_active_filter = bool(
            q or rs_filter or cls_filter or camp_filter or self._filter_mode != "all" or sort_mode != "default"
        )
        self.btn_reset_filters.setVisible(has_active_filter)
        if has_active_filter:
            self.lbl_filter_count.setText(f"{len(filtered)} / {len(self._summaries)}")
            self.lbl_filter_count.show()
        else:
            self.lbl_filter_count.hide()

        card_sz = self._card_size()
        cols = self._compute_columns()
        is_companion_filter = self._filter_mode == "comp" or rs_filter == "companion"

        def _summary_key(s: CharacterSummary) -> tuple:
            return (
                str(s.path),
                s.modified_ts,
                bool(s.favorite),
                s.name,
                int(s.level),
                s.class_name,
                s.race,
                s.ruleset,
                (getattr(s, "campaign", "") or "").strip(),
                s.portrait_path,
                len(s.portrait_base64 or ""),
                s.entry_kind,
                card_sz,
                self._theme,
            )

        filtered_keys = [_summary_key(s) for s in filtered]
        render_sig = (tuple(filtered_keys), card_sz, cols, self._theme, is_companion_filter)
        if render_sig == self._last_render_sig:
            return
        self._last_render_sig = render_sig
        self._last_cols = cols

        valid_all_keys = {_summary_key(s) for s in self._summaries}
        cached_widgets = set(self._card_cache.values())

        self.grid_host.setUpdatesEnabled(False)
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                if w not in cached_widgets:
                    w.deleteLater()
        self._cards.clear()

        # Prune stale cached cards no longer present in summaries
        for stale_key in [k for k in self._card_cache if k not in valid_all_keys]:
            stale_card = self._card_cache.pop(stale_key)
            stale_card.hide()
            stale_card.setParent(None)
            stale_card.deleteLater()

        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        for summary, key in zip(filtered, filtered_keys):
            card = self._card_cache.get(key)
            if card is None:
                card = self._make_card(summary, card_sz)
                refit_buttons(card)
                self._card_cache[key] = card
            card.show()
            self._cards.append(card)

        # Dashed "+" only card at the end (no text)
        new_btn = QPushButton("")
        new_btn.setObjectName("NewCharDashedCard")
        new_btn.setToolTip(
            "Create New Companion" if is_companion_filter else "Create New Character"
        )
        new_btn.setFixedSize(card_sz, card_sz)
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_button_icon(
            new_btn,
            "plus",
            theme=self._theme,
            size=max(36, round(46 * self._ui_scale)),
        )
        new_btn.clicked.connect(
            self.new_companion_requested.emit
            if is_companion_filter
            else self.new_character_requested.emit
        )
        self._cards.append(new_btn)

        for idx, card in enumerate(self._cards):
            r, c = divmod(idx, cols)
            self.grid.addWidget(card, r, c)
        self.grid_host.setUpdatesEnabled(True)

    def _make_card(self, s: CharacterSummary, card_sz: int) -> QFrame:
        is_comp = s.entry_kind == "companion"
        open_sig = self.open_companion_requested if is_comp else self.open_character_requested
        pdf_sig = self.export_companion_pdf_requested if is_comp else self.export_pdf_requested

        card = _ClickableCard()
        card.setObjectName("CharCard")
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.clicked.connect(lambda: open_sig.emit(s.path))
        card.setFixedSize(card_sz, card_sz)

        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(2, 2, 2, 10)
        vbox.setSpacing(6)

        # Main portrait square-ish area (~60% of the card height)
        portrait_w = max(40, card_sz - 4)
        portrait_h = round(card_sz * 0.58)
        portrait_btn = QPushButton()
        portrait_btn.setObjectName("CharPortraitBtn")
        portrait_btn.setFixedHeight(portrait_h)
        portrait_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        portrait_btn.clicked.connect(lambda: open_sig.emit(s.path))

        pix = pixmap_from_portrait(s.portrait_base64, s.portrait_path, size=card_sz)
        if pix:
            scaled = pix.scaled(
                portrait_w,
                portrait_h,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x_off = max(0, (scaled.width() - portrait_w) // 2)
            y_off = max(0, (scaled.height() - portrait_h) // 2)
            cropped = scaled.copy(x_off, y_off, portrait_w, portrait_h)
            rounded = _round_top_pixmap(cropped, max(8.0, 12.0 * self._ui_scale))
            portrait_btn.setIcon(QIcon(rounded))
            portrait_btn.setIconSize(QSize(portrait_w, portrait_h))
        else:
            initials = (s.name[:2] or "AB").upper()
            portrait_btn.setText(initials)

        # Overlay top bar inside portrait area (Ruleset pill + Favorite star)
        overlay = QHBoxLayout(portrait_btn)
        overlay.setContentsMargins(8, 8, 8, 8)
        overlay.setAlignment(Qt.AlignmentFlag.AlignTop)

        pill = QLabel(s.ruleset or "5e")
        pill.setObjectName("RulesetPill")
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_fav = QPushButton("")
        btn_fav.setObjectName("FavBtn")
        btn_fav.setProperty("fav", "true" if s.favorite else "false")
        btn_fav.setFixedSize(28, 28)
        apply_button_icon(
            btn_fav,
            "star-filled" if s.favorite else "star-outline",
            size=18,
            fixed_color="#f59e0b" if s.favorite else "#9aa0a6",
        )
        btn_fav.clicked.connect(lambda: self.toggle_favorite_requested.emit(s.filename))

        overlay.addWidget(pill)
        s_camp = (getattr(s, "campaign", "") or "").strip()
        if s_camp:
            camp_pill = QLabel(s_camp)
            camp_pill.setObjectName("CampaignPill")
            camp_pill.setMaximumWidth(round(125 * self._ui_scale))
            camp_pill.setToolTip(f"Campaign: {s_camp}")
            overlay.addWidget(camp_pill)
        overlay.addStretch()
        overlay.addWidget(btn_fav)
        vbox.addWidget(portrait_btn)

        # Compact info + actions footer
        body = QWidget()
        body.setObjectName("CharCardBody")
        body.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(10, 0, 10, 0)
        body_l.setSpacing(4)

        lbl_name = QLabel(s.name)
        lbl_name.setObjectName("TitleText")
        lbl_name.setWordWrap(False)
        subtitle = f"Lv {s.level} {s.race or '—'} {s.class_name or '—'}".strip()
        lbl_sub = QLabel(subtitle)
        lbl_sub.setObjectName("MutedText")
        body_l.addWidget(lbl_name)
        body_l.addWidget(lbl_sub)

        footer = QHBoxLayout()
        footer.setSpacing(4)

        btn_open = QPushButton("Open")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.clicked.connect(lambda: open_sig.emit(s.path))

        btn_pdf = QPushButton("PDF")
        btn_pdf.setObjectName("CompactCardBtn")
        btn_pdf.clicked.connect(lambda: pdf_sig.emit(s.path))

        btn_dup = QPushButton("Copy")
        btn_dup.setObjectName("CompactCardBtn")
        btn_dup.clicked.connect(lambda: self.duplicate_character_requested.emit(s.path))

        btn_del = QPushButton()
        btn_del.setObjectName("TrashBtn")
        btn_del.setToolTip("Delete Character")
        icon_px = max(16, round(18 * self._ui_scale))
        apply_button_icon(btn_del, "trash", theme=self._theme, size=icon_px, fixed_color="#f87171")
        btn_del.clicked.connect(lambda: self.delete_character_requested.emit(s.path))

        footer.addWidget(btn_open, 1)
        footer.addWidget(btn_pdf)
        footer.addWidget(btn_dup)
        footer.addWidget(btn_del)
        body_l.addLayout(footer)
        vbox.addWidget(body, 1)
        return card
