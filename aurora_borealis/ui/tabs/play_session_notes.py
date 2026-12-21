"""Reusable structured Session Notes panel & sync mixin."""

from __future__ import annotations

import datetime
import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..icons import apply_button_icon, refresh_themed_icons
from ..ui_helpers import configure_dropdown_combo, fit_button

SESSION_NOTE_CATEGORIES: tuple[str, ...] = (
    "Session",
    "NPC",
    "Quest",
    "Location",
    "Loot",
    "Other",
)


class SessionNotesPanel(QWidget):
    """Structured dated session log / NPC / quest notes editor with search & category filter."""

    notes_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries: list[dict] = []
        self._selected_id: str = ""
        self._syncing: bool = False
        self._theme: str = "dark"
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search session notes, NPCs, quests…")
        self.txt_search.textChanged.connect(self._refresh_list)
        self.cmb_filter_cat = QComboBox()
        self.cmb_filter_cat.addItem("All Categories", "")
        for cat in SESSION_NOTE_CATEGORIES:
            self.cmb_filter_cat.addItem(cat, cat)
        configure_dropdown_combo(self.cmb_filter_cat, max_visible=8)
        self.cmb_filter_cat.currentIndexChanged.connect(self._refresh_list)
        self.btn_new_entry = QPushButton("New Entry")
        self.btn_new_entry.setObjectName("PrimaryBtn")
        apply_button_icon(self.btn_new_entry, "plus", theme=self._theme, size=14)
        self.btn_new_entry.clicked.connect(self._add_entry)
        self.btn_del_entry = QPushButton("")
        self.btn_del_entry.setObjectName("TrashBtn")
        self.btn_del_entry.setToolTip("Delete selected note entry")
        apply_button_icon(self.btn_del_entry, "trash", theme=self._theme, size=14)
        self.btn_del_entry.clicked.connect(self._delete_selected)
        fit_button(self.btn_new_entry)
        bar.addWidget(self.txt_search, 2)
        bar.addWidget(self.cmb_filter_cat, 1)
        bar.addWidget(self.btn_new_entry)
        bar.addWidget(self.btn_del_entry)
        root.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.lst_entries = QListWidget()
        self.lst_entries.currentRowChanged.connect(self._on_row_selected)
        split.addWidget(self.lst_entries)

        editor = QWidget()
        el = QVBoxLayout(editor)
        el.setContentsMargins(6, 0, 0, 0)
        el.setSpacing(6)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("Entry title…")
        self.txt_title.textChanged.connect(self._on_editor_changed)
        self.cmb_category = QComboBox()
        for cat in SESSION_NOTE_CATEGORIES:
            self.cmb_category.addItem(cat, cat)
        configure_dropdown_combo(self.cmb_category, max_visible=8)
        self.cmb_category.currentIndexChanged.connect(self._on_editor_changed)
        self.txt_date = QLineEdit()
        self.txt_date.setPlaceholderText("YYYY-MM-DD")
        self.txt_date.setFixedWidth(104)
        self.txt_date.textChanged.connect(self._on_editor_changed)
        meta_row.addWidget(self.txt_title, 2)
        meta_row.addWidget(self.cmb_category)
        meta_row.addWidget(self.txt_date)
        el.addLayout(meta_row)

        self.txt_body = QPlainTextEdit()
        self.txt_body.setPlaceholderText("Write session summary, NPC details, quest clues, loot…")
        self.txt_body.textChanged.connect(self._on_editor_changed)
        el.addWidget(self.txt_body, 1)

        split.addWidget(editor)
        split.setSizes([240, 480])
        root.addWidget(split, 1)
        self._set_editor_enabled(False)

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        refresh_themed_icons(self, self._theme)

    def load_entries(self, entries: list[dict]) -> None:
        self._syncing = True
        try:
            self._entries = entries
            self._refresh_list()
        finally:
            self._syncing = False

    def _set_editor_enabled(self, enabled: bool) -> None:
        self.txt_title.setEnabled(enabled)
        self.cmb_category.setEnabled(enabled)
        self.txt_date.setEnabled(enabled)
        self.txt_body.setEnabled(enabled)
        self.btn_del_entry.setEnabled(enabled)

    def _entry_by_id(self, eid: str):
        for entry in self._entries:
            if isinstance(entry, dict) and str(entry.get("id") or "") == eid:
                return entry
        return None

    def _refresh_list(self) -> None:
        q = self.txt_search.text().strip().lower()
        cat_filter = str(self.cmb_filter_cat.currentData() or "").strip()
        prev_id = self._selected_id

        self.lst_entries.blockSignals(True)
        self.lst_entries.clear()
        restore_row = -1
        for entry in self._entries:
            if not isinstance(entry, dict):
                continue
            eid = str(entry.get("id") or "")
            if not eid:
                eid = f"sn_{uuid.uuid4().hex[:8]}"
                entry["id"] = eid
            etitle = str(entry.get("title") or "Untitled").strip() or "Untitled"
            edate = str(entry.get("date") or "").strip()
            ecat = str(entry.get("category") or "Session").strip() or "Session"
            econtent = str(entry.get("content") or "")
            if cat_filter and ecat != cat_filter:
                continue
            if q and q not in f"{etitle} {ecat} {edate} {econtent}".lower():
                continue
            prefix = f"[{ecat}] "
            suffix = f" ({edate})" if edate else ""
            it = QListWidgetItem(f"{prefix}{etitle}{suffix}")
            it.setData(Qt.ItemDataRole.UserRole, eid)
            self.lst_entries.addItem(it)
            if eid == prev_id:
                restore_row = self.lst_entries.count() - 1

        if restore_row >= 0:
            self.lst_entries.setCurrentRow(restore_row)
            self.lst_entries.blockSignals(False)
            self._load_selected_to_editor(self._entry_by_id(prev_id))
        elif self.lst_entries.count() > 0:
            self.lst_entries.setCurrentRow(0)
            self.lst_entries.blockSignals(False)
            first_id = str(self.lst_entries.item(0).data(Qt.ItemDataRole.UserRole) or "")
            self._selected_id = first_id
            self._load_selected_to_editor(self._entry_by_id(first_id))
        else:
            self.lst_entries.blockSignals(False)
            self._selected_id = ""
            self._load_selected_to_editor(None)

    def _on_row_selected(self, row: int) -> None:
        if row < 0 or row >= self.lst_entries.count():
            self._selected_id = ""
            self._load_selected_to_editor(None)
            return
        eid = str(self.lst_entries.item(row).data(Qt.ItemDataRole.UserRole) or "")
        self._selected_id = eid
        self._load_selected_to_editor(self._entry_by_id(eid))

    def _load_selected_to_editor(self, entry) -> None:
        was_sync = self._syncing
        self._syncing = True
        try:
            if entry is None:
                self._set_editor_enabled(False)
                self.txt_title.clear()
                self.txt_date.clear()
                self.txt_body.clear()
                return
            self._set_editor_enabled(True)
            title = str(entry.get("title") or "")
            if self.txt_title.text() != title:
                self.txt_title.setText(title)
            date_s = str(entry.get("date") or "")
            if self.txt_date.text() != date_s:
                self.txt_date.setText(date_s)
            cat = str(entry.get("category") or "Session")
            cidx = self.cmb_category.findData(cat)
            self.cmb_category.setCurrentIndex(cidx if cidx >= 0 else 0)
            body = str(entry.get("content") or "")
            if self.txt_body.toPlainText() != body:
                self.txt_body.setPlainText(body)
        finally:
            self._syncing = was_sync

    def _on_editor_changed(self) -> None:
        if self._syncing or not self._selected_id:
            return
        entry = self._entry_by_id(self._selected_id)
        if entry is None:
            return
        entry["title"] = self.txt_title.text()
        entry["category"] = str(self.cmb_category.currentData() or "Session")
        entry["date"] = self.txt_date.text().strip()
        entry["content"] = self.txt_body.toPlainText()
        row = self.lst_entries.currentRow()
        if 0 <= row < self.lst_entries.count():
            etitle = entry["title"].strip() or "Untitled"
            suffix = f" ({entry['date']})" if entry["date"] else ""
            self.lst_entries.item(row).setText(f"[{entry['category']}] {etitle}{suffix}")
        self.notes_changed.emit()

    def _add_entry(self) -> None:
        new_id = f"sn_{uuid.uuid4().hex[:8]}"
        cat = str(self.cmb_filter_cat.currentData() or "Session") or "Session"
        entry = {
            "id": new_id,
            "title": f"{cat} Note {len(self._entries) + 1}",
            "date": datetime.date.today().isoformat(),
            "category": cat,
            "content": "",
        }
        self._entries.insert(0, entry)
        self._selected_id = new_id
        self._refresh_list()
        self.txt_title.setFocus()
        self.txt_title.selectAll()
        self.notes_changed.emit()

    def _delete_selected(self) -> None:
        if not self._selected_id:
            return
        self._entries[:] = [
            e for e in self._entries if not (isinstance(e, dict) and str(e.get("id") or "") == self._selected_id)
        ]
        self._selected_id = ""
        self._refresh_list()
        self.notes_changed.emit()


class PlaySessionNotesMixin:
    """Keeps Playing → Notes and Notes → Session Log synchronized with state.session_notes."""

    def _sync_play_session_notes(self) -> None:
        if hasattr(self, "play_session_notes_panel"):
            self.play_session_notes_panel.load_entries(self.state.session_notes)

    def _on_session_notes_changed(self, source: str = "") -> None:
        if self._updating:
            return
        self._updating = True
        try:
            if source != "play" and hasattr(self, "play_session_notes_panel"):
                self.play_session_notes_panel.load_entries(self.state.session_notes)
            if source != "notes" and hasattr(self, "notes_session_panel"):
                self.notes_session_panel.load_entries(self.state.session_notes)
        finally:
            self._updating = False
        self._mark_dirty()
