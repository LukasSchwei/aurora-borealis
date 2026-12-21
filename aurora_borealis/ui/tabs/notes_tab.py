"""Details, Portrait, Appearance & Notes tab mixin."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...paths import get_os_downloads_dir
from ...persistence import encode_portrait_file
from ..dialogs import pixmap_from_portrait
from ..ui_helpers import configure_dropdown_combo
from .play_session_notes import SessionNotesPanel


class NotesTabMixin:
    def _build_tab_notes(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)

        details_box = QGroupBox("Character Details, Alignment, Deity && Portrait")
        outer_details = QHBoxLayout(details_box)

        port_col = QVBoxLayout()
        self.lbl_notes_portrait = QLabel("No Image")
        self.lbl_notes_portrait.setObjectName("PortraitFrame")
        self.lbl_notes_portrait.setFixedSize(110, 110)
        self.lbl_notes_portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_choose_p = QPushButton("Choose Portrait")
        btn_choose_p.clicked.connect(self._pick_character_portrait)
        btn_clear_p = QPushButton("Clear Portrait")
        btn_clear_p.clicked.connect(self._clear_character_portrait)
        port_col.addWidget(self.lbl_notes_portrait)
        port_col.addWidget(btn_choose_p)
        port_col.addWidget(btn_clear_p)
        port_col.addStretch()
        outer_details.addLayout(port_col)

        form = QGridLayout()
        self.txt_name = QLineEdit()
        self.txt_player = QLineEdit()
        self.cmb_align = QComboBox()
        self.cmb_deity = QComboBox()
        self.cmb_deity.setEditable(True)
        self.cmb_deity.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        configure_dropdown_combo(self.cmb_deity, max_visible=14)
        if self.cmb_deity.lineEdit() is not None:
            self.cmb_deity.lineEdit().setPlaceholderText("Select deity or type custom…")
        self._populate_element_combo(self.cmb_align, "Alignment", allow_none=True)
        self._populate_element_combo(self.cmb_deity, "Deity", allow_none=True)
        self.cmb_align.currentIndexChanged.connect(self._on_align_deity_changed)
        self.cmb_deity.currentIndexChanged.connect(self._on_align_deity_changed)
        self.cmb_deity.editTextChanged.connect(self._on_deity_text_changed)

        self.txt_gender = QLineEdit()
        self.txt_faith = QLineEdit()
        self.txt_age = QLineEdit()
        self.txt_height = QLineEdit()
        self.txt_weight = QLineEdit()
        self.txt_eyes = QLineEdit()
        self.txt_skin = QLineEdit()
        self.txt_hair = QLineEdit()
        self.txt_campaign = QLineEdit()
        self.txt_campaign.setPlaceholderText("Optional campaign or party tag…")

        fields = [
            ("Character Name:", self.txt_name, 0, 0),
            ("Player Name:", self.txt_player, 0, 2),
            ("Alignment:", self.cmb_align, 1, 0),
            ("Deity:", self.cmb_deity, 1, 2),
            ("Gender:", self.txt_gender, 2, 0),
            ("Faith:", self.txt_faith, 2, 2),
            ("Age:", self.txt_age, 3, 0),
            ("Height:", self.txt_height, 3, 2),
            ("Weight:", self.txt_weight, 4, 0),
            ("Eyes:", self.txt_eyes, 4, 2),
            ("Skin:", self.txt_skin, 5, 0),
            ("Hair:", self.txt_hair, 5, 2),
            ("Campaign / Group:", self.txt_campaign, 6, 0),
        ]
        for label, widget, r, c in fields:
            form.addWidget(QLabel(label), r, c)
            form.addWidget(widget, r, c + 1)
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(self._on_notes_changed)

        outer_details.addLayout(form, 1)
        layout.addWidget(details_box)

        bg_box = QGroupBox("Backstory")
        bg_l = QVBoxLayout(bg_box)
        self.txt_backstory = QPlainTextEdit()
        self.txt_backstory.textChanged.connect(self._on_notes_changed)
        bg_l.addWidget(self.txt_backstory)
        layout.addWidget(bg_box, 1)

        notes_box = QGroupBox("Session Notes")
        n_l = QVBoxLayout(notes_box)
        ntabs = QTabWidget()
        log_wrap = QWidget()
        ll = QVBoxLayout(log_wrap)
        ll.setContentsMargins(6, 6, 6, 6)
        self.notes_session_panel = SessionNotesPanel()
        self.notes_session_panel.notes_changed.connect(
            lambda: self._on_session_notes_changed("notes")
        )
        ll.addWidget(self.notes_session_panel, 1)
        ntabs.addTab(log_wrap, "Structured Log")

        self.txt_notes = QPlainTextEdit()
        self.txt_notes.textChanged.connect(self._on_notes_changed)
        ntabs.addTab(self.txt_notes, "Quick Notes")
        n_l.addWidget(ntabs, 1)
        layout.addWidget(notes_box, 1)
        return tab

    def _sync_notes_tab(self) -> None:
        rs_now = self.state.ruleset or "5e"
        if getattr(self, "_notes_combo_ruleset", None) != rs_now:
            self._notes_combo_ruleset = rs_now
            self._populate_element_combo(self.cmb_align, "Alignment", allow_none=True, ruleset=rs_now)
            self._populate_element_combo(self.cmb_deity, "Deity", allow_none=True, ruleset=rs_now)
        pix = pixmap_from_portrait(self.state.portrait_base64, self.state.portrait_path, size=110)
        if pix:
            self.lbl_notes_portrait.setPixmap(pix)
        else:
            self.lbl_notes_portrait.clear()
            self.lbl_notes_portrait.setText("No Image")

        self._set_combo_by_data(self.cmb_align, self.state.alignment_id)
        le = self.cmb_deity.lineEdit()
        deity_focused = le is not None and le.hasFocus()
        target_deity_text = ""
        if self.state.deity_id:
            deity_el = self.repo.get(self.state.deity_id)
            target_deity_text = deity_el.name if deity_el else self.state.deity_id
        elif self.state.deity_custom:
            target_deity_text = self.state.deity_custom

        if not (deity_focused and le is not None and le.text().strip() == target_deity_text.strip()):
            self.cmb_deity.blockSignals(True)
            if self.state.deity_id:
                idx = self.cmb_deity.findData(self.state.deity_id)
                if idx >= 0:
                    self.cmb_deity.setCurrentIndex(idx)
                else:
                    self.cmb_deity.setCurrentIndex(-1)
                    self.cmb_deity.setEditText(target_deity_text)
            elif self.state.deity_custom:
                self.cmb_deity.setCurrentIndex(-1)
                self.cmb_deity.setEditText(self.state.deity_custom)
            else:
                self.cmb_deity.setCurrentIndex(0)
            self.cmb_deity.blockSignals(False)
        self.txt_name.setText(self.state.name)
        self.txt_player.setText(self.state.player_name)
        self.txt_gender.setText(self.state.gender)
        self.txt_faith.setText(self.state.faith)
        self.txt_age.setText(self.state.age)
        self.txt_height.setText(self.state.height)
        self.txt_weight.setText(self.state.weight)
        self.txt_eyes.setText(self.state.eyes)
        self.txt_skin.setText(self.state.skin)
        self.txt_hair.setText(self.state.hair)
        self.txt_campaign.setText(self.state.campaign)
        if self.txt_backstory.toPlainText() != self.state.backstory:
            self.txt_backstory.setPlainText(self.state.backstory)
        if self.txt_notes.toPlainText() != self.state.notes:
            self.txt_notes.setPlainText(self.state.notes)
        if hasattr(self, "notes_session_panel"):
            self.notes_session_panel.load_entries(self.state.session_notes)

    def _on_align_deity_changed(self) -> None:
        if self._updating:
            return
        self.state.alignment_id = self.cmb_align.currentData() or ""
        idx = self.cmb_deity.currentIndex()
        if idx >= 0:
            sel_id = self.cmb_deity.itemData(idx) or ""
            self.state.deity_id = sel_id
            self.state.deity_custom = ""
        else:
            raw_txt = self.cmb_deity.currentText().strip()
            self._apply_deity_text(raw_txt)
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _apply_deity_text(self, text: str) -> bool:
        """Apply deity text (matching a preset or setting deity_custom); return True if deity_id changed."""
        cleaned = (text or "").strip()
        prev_id = self.state.deity_id
        if not cleaned or cleaned in ("— None —", "None"):
            self.state.deity_id = ""
            self.state.deity_custom = ""
            return prev_id != self.state.deity_id

        low = cleaned.lower()
        for i in range(self.cmb_deity.count()):
            item_id = self.cmb_deity.itemData(i) or ""
            if item_id and self.cmb_deity.itemText(i).strip().lower() == low:
                self.state.deity_id = item_id
                self.state.deity_custom = ""
                return prev_id != self.state.deity_id

        self.state.deity_id = ""
        self.state.deity_custom = cleaned
        return prev_id != self.state.deity_id

    def _on_deity_text_changed(self, text: str) -> None:
        if self._updating:
            return
        id_changed = self._apply_deity_text(text)
        self._mark_dirty()
        if id_changed:
            self._recalculate_and_refresh()
        elif hasattr(self, "_sync_overview_identity_labels"):
            self._sync_overview_identity_labels()

    def _on_notes_changed(self) -> None:
        if self._updating:
            return
        self.state.name = self.txt_name.text()
        self.state.player_name = self.txt_player.text()
        self.state.gender = self.txt_gender.text()
        self.state.faith = self.txt_faith.text()
        self.state.age = self.txt_age.text()
        self.state.height = self.txt_height.text()
        self.state.weight = self.txt_weight.text()
        self.state.eyes = self.txt_eyes.text()
        self.state.skin = self.txt_skin.text()
        self.state.hair = self.txt_hair.text()
        self.state.campaign = self.txt_campaign.text().strip()
        self.state.backstory = self.txt_backstory.toPlainText()
        self.state.notes = self.txt_notes.toPlainText()
        self.lbl_char_name.setText(self.state.name or "New Adventurer")
        self.lbl_top_name.setText(self.state.name or "New Adventurer")
        self.title_bar.set_breadcrumb(self.state.name or "New Adventurer")
        self._updating = True
        try:
            self.txt_overview_name.setText(self.state.name)
        finally:
            self._updating = False
        self._mark_dirty()

    def _pick_character_portrait(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Character Portrait",
            str(get_os_downloads_dir()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)",
        )
        if not path:
            return
        self.state.portrait_path = path
        self.state.portrait_base64 = encode_portrait_file(Path(path))
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _clear_character_portrait(self) -> None:
        self.state.portrait_path = ""
        self.state.portrait_base64 = ""
        self._mark_dirty()
        self._recalculate_and_refresh()
