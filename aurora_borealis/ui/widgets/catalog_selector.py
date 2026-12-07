"""Reusable clickable catalog selector tab with source filter and scoped choices."""

from __future__ import annotations

from typing import Iterable, Optional

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...loader import ContentRepository
from ...models import Element
from ..ui_helpers import configure_dropdown_combo

_ROLE_STATE = Qt.ItemDataRole.UserRole + 1


class _CatalogItemDelegate(QStyledItemDelegate):
    """Draw clear selection/active highlights and a Selected/Multiclass pill badge."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._is_light = False
        app = QApplication.instance()
        self._scale = float(app.property("_aurora_ui_scale") or 1.0) if app is not None else 1.0

    def set_theme(self, theme: str) -> None:
        self._is_light = str(theme).lower() == "light"

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.8, min(1.2, float(scale)))

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        base = super().sizeHint(option, index)
        return QSize(base.width(), max(base.height(), round(34 * self._scale)))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = option.rect.adjusted(3, 2, -3, -2)
        state_tag = str(index.data(_ROLE_STATE) or "")
        is_active = state_tag == "selected"
        is_mc = state_tag == "multiclass"
        is_focused = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if self._is_light:
            accent = QColor("#0f766e")
            mc_accent = QColor("#0369a1")
            active_bg = QColor("#d1fae5")
            mc_bg = QColor("#e0f2fe")
            focus_bg = QColor("#e2e8f0")
            hover_bg = QColor("#f1f5f9")
            text_fg = QColor("#111827")
            badge_fg = QColor("#ffffff")
            focus_border = QColor("#0f766e")
        else:
            accent = QColor("#34d399")
            mc_accent = QColor("#38bdf8")
            active_bg = QColor("#15342b")
            mc_bg = QColor("#15283a")
            focus_bg = QColor("#2a313c")
            hover_bg = QColor("#232730")
            text_fg = QColor("#f3f4f6")
            badge_fg = QColor("#0e0f11")
            focus_border = QColor("#34d399")

        bg: Optional[QColor] = None
        border: Optional[QColor] = None
        border_w = 1.0
        if is_active:
            bg = active_bg
            border = accent if is_focused else QColor(accent.red(), accent.green(), accent.blue(), 170)
            border_w = 1.8 if is_focused else 1.2
        elif is_mc:
            bg = mc_bg
            border = mc_accent if is_focused else QColor(mc_accent.red(), mc_accent.green(), mc_accent.blue(), 150)
            border_w = 1.6 if is_focused else 1.0
        elif is_focused:
            bg = focus_bg
            border = focus_border
            border_w = 1.4
        elif is_hover:
            bg = hover_bg

        if bg is not None:
            painter.setBrush(bg)
            if border is not None:
                painter.setPen(QPen(border, border_w))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 7.0, 7.0)

        if is_active or is_mc:
            bar_color = accent if is_active else mc_accent
            painter.setBrush(bar_color)
            painter.setPen(Qt.PenStyle.NoPen)
            bar_rect = QRect(rect.left() + 2, rect.top() + 5, 4, max(8, rect.height() - 10))
            painter.drawRoundedRect(bar_rect, 2.0, 2.0)

        badge_text = "Selected" if is_active else ("Multiclass" if is_mc else "")
        right_pad = 10
        badge_w = 0
        if badge_text:
            badge_font = QFont(option.font)
            badge_font.setPointSizeF(max(7.5, option.font.pointSizeF() * 0.82))
            badge_font.setBold(True)
            bfm = QFontMetrics(badge_font)
            badge_w = bfm.horizontalAdvance(badge_text) + 14
            badge_h = min(rect.height() - 8, bfm.height() + 6)
            badge_rect = QRect(
                rect.right() - badge_w - 8,
                rect.top() + (rect.height() - badge_h) // 2,
                badge_w,
                badge_h,
            )
            painter.setBrush(accent if is_active else mc_accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, badge_h / 2.0, badge_h / 2.0)
            painter.setFont(badge_font)
            painter.setPen(badge_fg)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
            right_pad = badge_w + 18

        text_font = QFont(option.font)
        if is_active or is_mc or is_focused:
            text_font.setBold(True)
        painter.setFont(text_font)
        painter.setPen(accent if is_active else (mc_accent if is_mc else text_fg))
        left_pad = 14 if (is_active or is_mc) else 10
        text_rect = rect.adjusted(left_pad, 2, -right_pad, -2)
        title = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        fm = QFontMetrics(text_font)
        elided = fm.elidedText(title, Qt.TextElideMode.ElideRight, max(20, text_rect.width()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        painter.restore()


class _CatalogSelectorTab(QWidget):
    """Reusable clickable search + list + Select/Clear + HTML inspector + scoped choices tab."""

    def __init__(
        self,
        repo: ContentRepository,
        element_type: str,
        title: str,
        on_select_id,
        on_clear_id,
        extra_top_widget: Optional[QWidget] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self.element_type = element_type
        self.title = title
        self._on_select_id = on_select_id
        self._on_clear_id = on_clear_id
        self._current_selected_id = ""
        self._extra_selected_ids: set[str] = set()
        self._preview_id = ""
        self._ruleset = "5e"
        self._last_filter_sig: Optional[tuple[str, str, str]] = None
        self._last_item_ids: list[str] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(0, 0, 0, 0)

        self.selected_banner = QFrame()
        self.selected_banner.setObjectName("SelectedBanner")
        self.selected_banner.setProperty("selected", False)
        hdr = QHBoxLayout(self.selected_banner)
        hdr.setContentsMargins(10, 6, 8, 6)
        self.lbl_current = QLabel(f"Selected {title}: None")
        self.lbl_current.setObjectName("AccentText")
        self.lbl_current.setWordWrap(True)
        self.lbl_current.setMinimumWidth(0)
        self.lbl_current.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_clicked)
        hdr.addWidget(self.lbl_current, 1)
        hdr.addWidget(btn_clear)
        left_l.addWidget(self.selected_banner)

        if extra_top_widget is not None:
            left_l.addWidget(extra_top_widget)

        filter_row = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(f"Search {title.lower()}…")
        self.txt_search.textChanged.connect(self.refresh_list)
        self.cmb_source = QComboBox()
        self.cmb_source.addItem("All Sources", "")
        self.cmb_source.currentIndexChanged.connect(self.refresh_list)
        filter_row.addWidget(self.txt_search, 2)
        filter_row.addWidget(self.cmb_source, 1)
        left_l.addLayout(filter_row)

        self.lst_items = QListWidget()
        self._item_delegate = _CatalogItemDelegate(self.lst_items)
        self.lst_items.setItemDelegate(self._item_delegate)
        self.lst_items.setUniformItemSizes(True)
        self.lst_items.setMouseTracking(True)
        self.lst_items.currentItemChanged.connect(self._on_preview)
        self.lst_items.itemDoubleClicked.connect(lambda _: self._select_preview())
        left_l.addWidget(self.lst_items, 1)

        btn_select = QPushButton(f"Select {title}")
        btn_select.setObjectName("PrimaryBtn")
        btn_select.clicked.connect(self._select_preview)
        left_l.addWidget(btn_select)

        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(0, 0, 0, 0)

        desc_box = QGroupBox(f"{title} Details")
        dl = QVBoxLayout(desc_box)
        self.desc_browser = QTextBrowser()
        self.desc_browser.setOpenExternalLinks(True)
        dl.addWidget(self.desc_browser)
        right_l.addWidget(desc_box, 1)

        self.choices_group = QGroupBox(f"{title} Choices")
        cl_outer = QVBoxLayout(self.choices_group)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.choices_scroll = scroll
        self.choices_container = QWidget()
        self.choices_layout = QVBoxLayout(self.choices_container)
        self.choices_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.choices_container)
        cl_outer.addWidget(scroll)
        right_l.addWidget(self.choices_group, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([420, 580])
        layout.addWidget(splitter)

        self.refresh_sources()
        self.refresh_list()

    def set_theme(self, theme: str) -> None:
        self._item_delegate.set_theme(theme)
        self.lst_items.viewport().update()

    def set_title(self, title: str) -> None:
        self.title = title
        self.choices_group.setTitle(f"{title} Choices")
        self.txt_search.setPlaceholderText(f"Search {title.lower()}…")

    def reset_view(self) -> None:
        self._preview_id = ""
        self._last_filter_sig = None
        self.lst_items.verticalScrollBar().setValue(0)

    def set_ruleset(self, ruleset: str) -> None:
        rs = (ruleset or "5e").strip() or "5e"
        if rs == self._ruleset:
            return
        self._ruleset = rs
        self._last_filter_sig = None
        self.refresh_sources()
        self.refresh_list()

    def refresh_sources(self) -> None:
        prev = self.cmb_source.currentData() or ""
        sources = sorted(
            {
                (el.source or "").strip()
                for el in self.repo.of_type(self.element_type, ruleset=self._ruleset)
                if (el.source or "").strip()
            }
        )
        self.cmb_source.blockSignals(True)
        self.cmb_source.clear()
        self.cmb_source.addItem("All Sources", "")
        for s in sources:
            self.cmb_source.addItem(s, s)
        idx = self.cmb_source.findData(prev)
        self.cmb_source.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_source.blockSignals(False)

    def _item_state_tag(self, eid: str) -> str:
        if eid == self._current_selected_id:
            return "selected"
        if eid in self._extra_selected_ids:
            return "multiclass"
        return ""

    def refresh_list(self) -> None:
        q = self.txt_search.text()
        src_filter = (self.cmb_source.currentData() or "").strip().lower()
        filter_sig = (q, src_filter, self._ruleset)
        items = self.repo.search(q, [self.element_type], ruleset=self._ruleset)
        if src_filter:
            items = [el for el in items if (el.source or "").strip().lower() == src_filter]

        new_ids = [el.id for el in items]
        sb = self.lst_items.verticalScrollBar()
        prev_scroll = sb.value()
        target_id = self._preview_id or self._current_selected_id

        if new_ids == self._last_item_ids and self.lst_items.count() == len(items):
            self.lst_items.blockSignals(True)
            for row, el in enumerate(items):
                it = self.lst_items.item(row)
                if it is None:
                    continue
                if it.text() != el.name:
                    it.setText(el.name)
                it.setData(Qt.ItemDataRole.UserRole, el.id)
                it.setData(_ROLE_STATE, self._item_state_tag(el.id))
                it.setToolTip(f"{el.name} ({el.source})" if el.source else el.name)
                if el.id == target_id and self.lst_items.currentRow() != row:
                    self.lst_items.setCurrentRow(row)
            self.lst_items.blockSignals(False)
            self.lst_items.viewport().update()
            sb.setValue(min(prev_scroll, sb.maximum()))
            self._last_filter_sig = filter_sig
            return

        self._last_item_ids = new_ids
        self.lst_items.setUpdatesEnabled(False)
        self.lst_items.blockSignals(True)
        self.lst_items.clear()
        current_target_item: Optional[QListWidgetItem] = None
        for el in items:
            it = QListWidgetItem(el.name)
            it.setData(Qt.ItemDataRole.UserRole, el.id)
            it.setData(_ROLE_STATE, self._item_state_tag(el.id))
            if el.source:
                it.setToolTip(f"{el.name} ({el.source})")
            self.lst_items.addItem(it)
            if el.id == target_id:
                current_target_item = it
        if current_target_item is not None:
            self.lst_items.setCurrentItem(current_target_item)
        self.lst_items.blockSignals(False)
        self.lst_items.setUpdatesEnabled(True)

        if self._last_filter_sig == filter_sig:
            sb.setValue(min(prev_scroll, sb.maximum()))
        self._last_filter_sig = filter_sig

    def sync_selected(
        self,
        selected_id: str,
        extra_selected_ids: Optional[Iterable[str]] = None,
    ) -> None:
        self._current_selected_id = selected_id
        self._extra_selected_ids = {eid for eid in (extra_selected_ids or []) if eid and eid != selected_id}
        el = self.repo.get(selected_id) if selected_id else None
        is_selected = el is not None
        self.lbl_current.setText(
            f"Selected {self.title}: {el.name}" if el else f"Selected {self.title}: None (click to choose)"
        )
        self.selected_banner.setProperty("selected", is_selected)
        self.selected_banner.style().unpolish(self.selected_banner)
        self.selected_banner.style().polish(self.selected_banner)
        self.refresh_list()
        if el and not self._preview_id:
            self._show_desc(el)
        elif not el and not self._preview_id:
            self.desc_browser.setHtml(
                f"<p>No {self.title.lower()} selected yet. Click one on the left to inspect and select it.</p>"
            )

    def _on_preview(self, current: Optional[QListWidgetItem]) -> None:
        if current is None:
            return
        eid = current.data(Qt.ItemDataRole.UserRole) or ""
        self._preview_id = eid
        el = self.repo.get(eid)
        if el:
            self._show_desc(el)

    def _show_desc(self, el: Element) -> None:
        body = el.description_html or el.sheet_description or "<p>No description available.</p>"
        self.desc_browser.setHtml(
            f"<h3>{el.name}</h3><p style='color:#7dd3fc;'>{el.type} — {el.source}</p>{body}"
        )

    def _select_preview(self) -> None:
        cur = self.lst_items.currentItem()
        if cur is None:
            return
        eid = cur.data(Qt.ItemDataRole.UserRole) or ""
        if eid:
            self._preview_id = eid
            self._on_select_id(eid)

    def _clear_clicked(self) -> None:
        self._preview_id = ""
        self._on_clear_id()


class ChoiceCatalogCombo(QComboBox):
    """QComboBox whose popup opens an inline catalog-style ChoiceCatalogPanel."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._panel: Optional[ChoiceCatalogPanel] = None
        configure_dropdown_combo(self, max_visible=14)

    def attach_panel(self, panel: Optional[ChoiceCatalogPanel]) -> None:
        self._panel = panel

    def showPopup(self) -> None:
        if self._panel is not None:
            self._panel.toggle_expanded()
            return
        super().showPopup()

    def hidePopup(self) -> None:
        if self._panel is not None:
            self._panel.set_expanded(False)
        super().hidePopup()


class ChoiceCatalogPanel(QFrame):
    """Expandable catalog-style option picker paired with a ChoiceCatalogCombo."""

    def __init__(
        self,
        combo: ChoiceCatalogCombo,
        *,
        repo: ContentRepository,
        theme: str = "dark",
        scale: float = 1.0,
        on_preview=None,
        on_before_expand=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ChoicePickerPanel")
        self._combo = combo
        self._repo = repo
        self._on_preview = on_preview
        self._on_before_expand = on_before_expand
        self._scale = max(0.8, min(1.2, float(scale)))
        self._all_options: list[tuple[str, str]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search options…")
        self.txt_search.textChanged.connect(self._refresh_list)
        self.txt_search.returnPressed.connect(self._commit_highlighted)
        self.txt_search.installEventFilter(self)
        layout.addWidget(self.txt_search)

        self.lst_options = QListWidget()
        self._item_delegate = _CatalogItemDelegate(self.lst_options)
        self._item_delegate.set_theme(theme)
        self._item_delegate.set_scale(self._scale)
        self.lst_options.setItemDelegate(self._item_delegate)
        self.lst_options.setUniformItemSizes(True)
        self.lst_options.setMouseTracking(True)
        self.lst_options.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.lst_options.currentItemChanged.connect(self._handle_preview)
        self.lst_options.itemClicked.connect(self._handle_preview)
        self.lst_options.itemDoubleClicked.connect(lambda _item: self._commit_highlighted())
        self.lst_options.installEventFilter(self)
        layout.addWidget(self.lst_options)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_select = QPushButton("Select")
        self.btn_select.setObjectName("PrimaryBtn")
        self.btn_select.clicked.connect(self._commit_highlighted)
        self.btn_clear = QPushButton("Clear")
        self.btn_clear.clicked.connect(self._clear_selection)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(lambda: self.set_expanded(False))
        btn_row.addWidget(self.btn_select)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        self._combo.currentIndexChanged.connect(lambda _i: self.set_expanded(False))
        self.setVisible(False)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and obj in (self.txt_search, self.lst_options):
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.set_expanded(False)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and obj is self.lst_options:
                self._commit_highlighted()
                return True
        return super().eventFilter(obj, event)

    def is_expanded(self) -> bool:
        return not self.isHidden()

    def toggle_expanded(self) -> None:
        self.set_expanded(not self.is_expanded())

    def set_theme(self, theme: str) -> None:
        self._item_delegate.set_theme(theme)
        self.lst_options.viewport().update()

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.8, min(1.2, float(scale)))
        self._item_delegate.set_scale(self._scale)
        self._update_list_height()
        self.lst_options.viewport().update()

    def set_expanded(self, expanded: bool) -> None:
        if expanded:
            if self._on_before_expand is not None:
                self._on_before_expand(self)
            self._all_options = []
            for idx in range(self._combo.count()):
                opt_id = self._combo.itemData(idx) or ""
                if not opt_id:
                    continue
                self._all_options.append((str(opt_id), self._combo.itemText(idx)))
            self.txt_search.blockSignals(True)
            self.txt_search.clear()
            self.txt_search.blockSignals(False)
            self._refresh_list()
            self.setVisible(True)
            cur = self.lst_options.currentItem()
            if cur is not None:
                self._handle_preview(cur)
            if len(self._all_options) > 6:
                self.txt_search.setFocus()
            else:
                self.lst_options.setFocus()
        else:
            if not self.isHidden():
                self.setVisible(False)

    def _update_list_height(self) -> None:
        row_h = round(34 * self._scale)
        cnt = max(1, min(7, self.lst_options.count()))
        self.lst_options.setFixedHeight(min(240, max(84, cnt * row_h + 12)))

    def _refresh_list(self) -> None:
        query = self.txt_search.text().strip().lower()
        current_id = str(self._combo.currentData() or "")
        self.lst_options.blockSignals(True)
        self.lst_options.clear()
        selected_item: Optional[QListWidgetItem] = None
        for opt_id, opt_name in self._all_options:
            if query and query not in opt_name.lower() and query not in opt_id.lower():
                continue
            it = QListWidgetItem(opt_name)
            it.setData(Qt.ItemDataRole.UserRole, opt_id)
            it.setData(_ROLE_STATE, "selected" if opt_id == current_id else "")
            el = self._repo.get(opt_id)
            if el and el.source:
                it.setToolTip(f"{opt_name} ({el.source})")
            self.lst_options.addItem(it)
            if opt_id == current_id:
                selected_item = it
        if selected_item is not None:
            self.lst_options.setCurrentItem(selected_item)
        elif self.lst_options.count() > 0:
            self.lst_options.setCurrentRow(0)
        self.lst_options.blockSignals(False)
        self._update_list_height()
        if not self.isHidden():
            self._handle_preview(self.lst_options.currentItem())

    def _handle_preview(self, current: Optional[QListWidgetItem], *_args) -> None:
        if current is None or self._on_preview is None:
            return
        opt_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        if opt_id:
            self._on_preview(opt_id, current.text())

    def _commit_highlighted(self) -> None:
        cur = self.lst_options.currentItem()
        if cur is None:
            self.set_expanded(False)
            return
        opt_id = str(cur.data(Qt.ItemDataRole.UserRole) or "")
        self.set_expanded(False)
        if opt_id:
            idx = self._combo.findData(opt_id)
            if idx >= 0:
                self._combo.setCurrentIndex(idx)

    def _clear_selection(self) -> None:
        self.set_expanded(False)
        if self._combo.count() > 0:
            self._combo.setCurrentIndex(0)
