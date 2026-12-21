"""Visual Homebrew XML Editor Widget & Dialog (GUI -> Aurora XML)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRegularExpression, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..homebrew import (
    HOMEBREW_ELEMENT_TYPES,
    HOMEBREW_STARTER_TEMPLATES,
    build_homebrew_element,
    delete_homebrew_pack,
    element_to_homebrew_spec,
    list_homebrew_files,
    make_homebrew_id,
    make_template_spec,
    parse_homebrew_file_to_specs,
    parse_homebrew_xml_to_specs,
    render_homebrew_preview_html,
    save_homebrew_pack,
    serialize_homebrew_elements,
    validate_homebrew_xml,
)
from ..loader import ContentRepository
from ..models import Element
from ..paths import get_os_downloads_dir
from .icons import apply_button_icon, refresh_themed_icons
from .ui_helpers import ensure_widgets_fit


_SUPPORTS_HINTS: dict[str, str] = {
    "Class": "Optional tags, e.g. Martial, Arcane, Divine",
    "Race": "e.g. Humanoid, Fey",
    "Subrace": "Parent race name, e.g. Elf, Dwarf, Gnome",
    "Archetype": "Parent class name, e.g. Fighter, Wizard, Paladin",
    "Feat": "Optional prerequisites or category tags",
    "Spell": "Class lists, e.g. Wizard, Sorcerer, Bard",
    "Magic Item": "e.g. Wondrous Item, Ring",
    "Weapon": "e.g. Martial, Melee, Finesse",
    "Armor": "e.g. Light Armor, Medium Armor, Heavy Armor",
    "Background": "Optional tags or campaign setting",
    "Language": "e.g. Standard, Exotic",
    "Deity": "Optional setting or pantheon tags",
    "Class Feature": "Parent class or feature slot",
    "Archetype Feature": "Parent archetype or feature slot",
    "Racial Trait": "Parent race name",
    "Item": "Item category tags",
}

_RULE_GRANT_TYPES = [
    "Feat",
    "Proficiency",
    "Language",
    "Vision",
    "Spell",
    "Racial Trait",
    "Class Feature",
    "Archetype Feature",
]

_RULE_SELECT_TYPES = [
    "Proficiency",
    "Language",
    "Spell",
    "Feat",
    "Archetype",
    "Class Feature",
]


class _XmlSyntaxHighlighter(QSyntaxHighlighter):
    """Lightweight theme-aware Aurora XML syntax highlighter."""

    def __init__(self, document, theme: str = "dark") -> None:
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self.set_theme(theme)

    def set_theme(self, theme: str) -> None:
        is_light = str(theme).lower() == "light"
        tag_fmt = QTextCharFormat()
        tag_fmt.setForeground(QColor("#0f766e" if is_light else "#34d399"))
        tag_fmt.setFontWeight(QFont.Weight.Bold)

        attr_fmt = QTextCharFormat()
        attr_fmt.setForeground(QColor("#1d4ed8" if is_light else "#60a5fa"))

        val_fmt = QTextCharFormat()
        val_fmt.setForeground(QColor("#b45309" if is_light else "#fbbf24"))

        comment_fmt = QTextCharFormat()
        comment_fmt.setForeground(QColor("#6b7280" if is_light else "#70757c"))
        comment_fmt.setFontItalic(True)

        self._rules = [
            (QRegularExpression(r"</?[A-Za-z0-9_:-]+|/?>"), tag_fmt),
            (QRegularExpression(r"\b[A-Za-z0-9_:-]+(?=\s*=)"), attr_fmt),
            (QRegularExpression(r'"[^"]*"|\'[^\']*\''), val_fmt),
            (QRegularExpression(r"<!--.*?-->"), comment_fmt),
        ]
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:  # type: ignore[override]
        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)


class CloneElementDialog(QDialog):
    """Search and pick any loaded ContentRepository element to clone as a homebrew template."""

    def __init__(self, repo: ContentRepository, parent=None) -> None:
        super().__init__(parent)
        self._repo = repo
        self._selected: Optional[Element] = None
        self.setWindowTitle("Clone Existing Element")
        self.setMinimumSize(640, 480)

        lay = QVBoxLayout(self)
        flt = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search element name, source, or ID…")
        self.txt_search.textChanged.connect(self._refresh)
        self.cmb_filter_type = QComboBox()
        self.cmb_filter_type.addItem("All Types", "")
        for et in HOMEBREW_ELEMENT_TYPES:
            self.cmb_filter_type.addItem(et, et)
        self.cmb_filter_type.currentIndexChanged.connect(self._refresh)
        flt.addWidget(self.txt_search, 2)
        flt.addWidget(self.cmb_filter_type, 1)
        lay.addLayout(flt)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.lst_elems = QListWidget()
        self.lst_elems.currentRowChanged.connect(self._on_selected)
        self.lst_elems.itemDoubleClicked.connect(lambda _it: self.accept())
        self.preview = QTextBrowser()
        split.addWidget(self.lst_elems)
        split.addWidget(self.preview)
        split.setSizes([280, 340])
        lay.addWidget(split, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Clone Element")
            ok_btn.setObjectName("PrimaryBtn")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._refresh()
        ensure_widgets_fit(self)

    def _refresh(self) -> None:
        q = self.txt_search.text().strip().lower()
        tfilter = str(self.cmb_filter_type.currentData() or "")
        self.lst_elems.blockSignals(True)
        self.lst_elems.clear()
        elems = [
            el for el in self._repo.by_id.values()
            if el.type in HOMEBREW_ELEMENT_TYPES
            and (not tfilter or el.type == tfilter)
            and (not q or q in f"{el.name} {el.source} {el.id}".lower())
        ]
        elems.sort(key=lambda e: (e.name.lower(), e.type.lower()))
        for el in elems[:400]:
            it = QListWidgetItem(f"{el.name} [{el.type}] — {el.source}")
            it.setData(Qt.ItemDataRole.UserRole, el.id)
            self.lst_elems.addItem(it)
        self.lst_elems.blockSignals(False)
        if self.lst_elems.count() > 0:
            self.lst_elems.setCurrentRow(0)
            self._on_selected(0)
        else:
            self._selected = None
            self.preview.setHtml("<p>No matching elements found.</p>")

    def _on_selected(self, row: int) -> None:
        if 0 <= row < self.lst_elems.count():
            eid = str(self.lst_elems.item(row).data(Qt.ItemDataRole.UserRole) or "")
            el = self._repo.get(eid)
            self._selected = el
            if el is not None:
                spec = element_to_homebrew_spec(el)
                self.preview.setHtml(render_homebrew_preview_html(spec))
                return
        self._selected = None

    def selected_element(self) -> Optional[Element]:
        return self._selected


class HomebrewEditorWidget(QWidget):
    """Embeddable GUI wizard & XML studio for creating Aurora XML homebrew packs."""

    pack_saved = Signal(Path)

    def __init__(
        self,
        custom_dir: Path,
        show_save_button: bool = True,
        repo: Optional[ContentRepository] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.custom_dir = Path(custom_dir)
        self._repo = repo
        self.saved_path: Optional[Path] = None
        self._specs: list[dict] = []
        self._current_idx: int = -1
        self._syncing = False
        self._dirty = False
        self._theme: str = "dark"
        self._show_save_button = bool(show_save_button)
        self._xml_validate_timer = QTimer(self)
        self._xml_validate_timer.setSingleShot(True)
        self._xml_validate_timer.setInterval(260)
        self._xml_validate_timer.timeout.connect(self._validate_current)

        self._build_ui()
        self._add_new_element()
        self._set_dirty(False)
        ensure_widgets_fit(self)
        for cmb in (self.cmb_existing, self.cmb_template):
            cmb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            cmb.setMinimumWidth(0)

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        refresh_themed_icons(self, self._theme)
        if hasattr(self, "_xml_highlighter"):
            self._xml_highlighter.set_theme(self._theme)
        self._refresh_live_preview()

    def set_repository(self, repo: Optional[ContentRepository]) -> None:
        self._repo = repo
        if hasattr(self, "btn_clone_existing"):
            self.btn_clone_existing.setEnabled(bool(repo and repo.by_id))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Pack Toolbar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        top_bar.addWidget(QLabel("Pack File:"))
        self.txt_filename = QLineEdit("my_homebrew")
        self.txt_filename.setPlaceholderText("filename (saved as custom/homebrew/<name>.xml)")
        self.txt_filename.textChanged.connect(lambda: self._set_dirty(True))

        self.cmb_existing = QComboBox()
        self.refresh_packs()

        self.btn_load_pack = QPushButton("Load")
        apply_button_icon(self.btn_load_pack, "folder", theme=self._theme, size=14)
        self.btn_load_pack.clicked.connect(self._load_selected_pack)

        self.btn_new_pack = QPushButton("New Pack")
        apply_button_icon(self.btn_new_pack, "plus", theme=self._theme, size=14)
        self.btn_new_pack.clicked.connect(self._new_pack)

        self.btn_import_xml = QPushButton("Import XML")
        apply_button_icon(self.btn_import_xml, "file", theme=self._theme, size=14)
        self.btn_import_xml.clicked.connect(self._import_xml_file)

        self.btn_delete_pack = QPushButton("")
        self.btn_delete_pack.setObjectName("TrashBtn")
        self.btn_delete_pack.setToolTip("Delete selected pack file from disk")
        apply_button_icon(self.btn_delete_pack, "trash", theme=self._theme, size=14)
        self.btn_delete_pack.clicked.connect(self._delete_selected_pack)

        self.lbl_pack_status = QLabel("Saved")
        self.lbl_pack_status.setObjectName("SaveStatusPill")
        self.lbl_pack_status.setProperty("status", "saved")

        top_bar.addWidget(self.txt_filename, 1)
        top_bar.addWidget(self.cmb_existing, 1)
        top_bar.addWidget(self.btn_load_pack)
        top_bar.addWidget(self.btn_new_pack)
        top_bar.addWidget(self.btn_import_xml)
        top_bar.addWidget(self.btn_delete_pack)
        top_bar.addWidget(self.lbl_pack_status)

        if self._show_save_button:
            self.btn_save_pack = QPushButton("Save && Reload")
            self.btn_save_pack.setToolTip("Save homebrew pack and reload content")
            self.btn_save_pack.setObjectName("PrimaryBtn")
            apply_button_icon(self.btn_save_pack, "save", theme=self._theme, size=14)
            self.btn_save_pack.clicked.connect(self._on_save_clicked)
            top_bar.addWidget(self.btn_save_pack)
        root.addLayout(top_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left: Element List + Search + Templates
        left_w = QWidget()
        left_w.setMinimumWidth(220)
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.setSpacing(6)

        lhdr = QHBoxLayout()
        lhdr.addWidget(QLabel("<b>Pack Elements</b>"))
        self.lbl_elem_count = QLabel("1")
        self.lbl_elem_count.setObjectName("RulesetPill")
        lhdr.addWidget(self.lbl_elem_count)
        lhdr.addStretch()
        ll.addLayout(lhdr)

        self.txt_elem_search = QLineEdit()
        self.txt_elem_search.setPlaceholderText("Filter elements")
        self.txt_elem_search.textChanged.connect(lambda: self._refresh_list(select_row=self._current_idx))
        ll.addWidget(self.txt_elem_search)

        self.lst_elements = QListWidget()
        self.lst_elements.currentRowChanged.connect(self._on_list_row_changed)
        ll.addWidget(self.lst_elements, 1)

        tpl_col = QVBoxLayout()
        tpl_col.setSpacing(4)
        self.cmb_template = QComboBox()
        self.cmb_template.addItem("Blank Feat", "")
        for tkey, (tlabel, _spec) in HOMEBREW_STARTER_TEMPLATES.items():
            self.cmb_template.addItem(tlabel, tkey)
        btn_add = QPushButton("New Element")
        btn_add.setObjectName("PrimaryBtn")
        apply_button_icon(btn_add, "plus", theme=self._theme, size=14)
        btn_add.clicked.connect(self._add_element_from_picker)
        tpl_col.addWidget(self.cmb_template)
        tpl_col.addWidget(btn_add)
        self.btn_clone_existing = QPushButton("Clone Existing")
        apply_button_icon(self.btn_clone_existing, "copy", theme=self._theme, size=14)
        self.btn_clone_existing.setToolTip("Clone any loaded element as a starting template")
        self.btn_clone_existing.setEnabled(bool(self._repo and self._repo.by_id))
        self.btn_clone_existing.clicked.connect(self._clone_existing_element)
        tpl_col.addWidget(self.btn_clone_existing)
        ll.addLayout(tpl_col)

        l_btns = QHBoxLayout()
        l_btns.setSpacing(4)
        btn_dup = QPushButton("")
        btn_dup.setObjectName("IconActionBtn")
        btn_dup.setToolTip("Duplicate selected element")
        apply_button_icon(btn_dup, "copy", theme=self._theme, size=14)
        btn_dup.clicked.connect(self._duplicate_current_element)

        btn_up = QPushButton("")
        btn_up.setObjectName("IconActionBtn")
        btn_up.setToolTip("Move element up")
        apply_button_icon(btn_up, "chevron-up", theme=self._theme, size=14)
        btn_up.clicked.connect(lambda: self._move_current_element(-1))

        btn_dn = QPushButton("")
        btn_dn.setObjectName("IconActionBtn")
        btn_dn.setToolTip("Move element down")
        apply_button_icon(btn_dn, "chevron-down", theme=self._theme, size=14)
        btn_dn.clicked.connect(lambda: self._move_current_element(1))

        btn_del = QPushButton("")
        btn_del.setObjectName("TrashBtn")
        btn_del.setToolTip("Remove selected element")
        apply_button_icon(btn_del, "trash", theme=self._theme, size=14)
        btn_del.clicked.connect(self._remove_current_element)

        l_btns.addWidget(btn_dup)
        l_btns.addWidget(btn_up)
        l_btns.addWidget(btn_dn)
        l_btns.addStretch()
        l_btns.addWidget(btn_del)
        ll.addLayout(l_btns)
        splitter.addWidget(left_w)

        # Middle: Structured Tabbed Form
        mid_tabs = QTabWidget()

        # Mid Tab 1: Details & Properties
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_host = QWidget()
        ml = QVBoxLayout(details_host)
        ml.setContentsMargins(6, 8, 6, 8)
        ml.setSpacing(10)

        base_grp = QGroupBox("Element Identity")
        form = QFormLayout(base_grp)
        form.setSpacing(8)
        self.cmb_type = QComboBox()
        self.cmb_type.addItems(list(HOMEBREW_ELEMENT_TYPES))
        self.cmb_type.currentIndexChanged.connect(self._on_form_edited)
        self.txt_name = QLineEdit()
        self.txt_name.textChanged.connect(self._on_form_edited)
        self.txt_source = QLineEdit("Homebrew")
        self.txt_source.textChanged.connect(self._on_form_edited)

        id_row = QHBoxLayout()
        id_row.setSpacing(6)
        self.txt_id = QLineEdit()
        self.txt_id.setPlaceholderText("Auto-generated if left blank")
        self.txt_id.textChanged.connect(self._on_form_edited)
        self.btn_regen_id = QPushButton("")
        self.btn_regen_id.setObjectName("IconActionBtn")
        self.btn_regen_id.setToolTip("Regenerate ID from Type, Name, and Source")
        apply_button_icon(self.btn_regen_id, "refresh", theme=self._theme, size=14)
        self.btn_regen_id.clicked.connect(self._regenerate_id)
        id_row.addWidget(self.txt_id, 1)
        id_row.addWidget(self.btn_regen_id)

        self.txt_supports = QLineEdit()
        self.txt_supports.setPlaceholderText("e.g. Wizard, Ritual  or  Fighter (for Archetype)")
        self.txt_supports.textChanged.connect(self._on_form_edited)
        form.addRow("Element Type:", self.cmb_type)
        form.addRow("Name:", self.txt_name)
        form.addRow("Source:", self.txt_source)
        form.addRow("Element ID:", id_row)
        form.addRow("Supports:", self.txt_supports)
        ml.addWidget(base_grp)

        # Type-specific setters group
        set_grp = QGroupBox("Type Properties && Setters")
        sf = QVBoxLayout(set_grp)
        sf.setSpacing(8)

        # Spell setters widget
        self._spell_row_w = QWidget()
        sp_grid = QGridLayout(self._spell_row_w)
        sp_grid.setContentsMargins(0, 0, 0, 0)
        sp_grid.setSpacing(6)
        self.spn_spell_lvl = QSpinBox()
        self.spn_spell_lvl.setRange(0, 9)
        self.spn_spell_lvl.valueChanged.connect(self._on_form_edited)
        self.cmb_spell_school = QComboBox()
        self.cmb_spell_school.addItems(
            ["Evocation", "Abjuration", "Conjuration", "Divination", "Enchantment", "Illusion", "Necromancy", "Transmutation"]
        )
        self.cmb_spell_school.currentIndexChanged.connect(self._on_form_edited)
        self.txt_spell_time = QLineEdit()
        self.txt_spell_time.setPlaceholderText("1 action")
        self.txt_spell_range = QLineEdit()
        self.txt_spell_range.setPlaceholderText("60 feet")
        self.txt_spell_duration = QLineEdit()
        self.txt_spell_duration.setPlaceholderText("Instantaneous")
        self.txt_spell_material = QLineEdit()
        self.txt_spell_material.setPlaceholderText("Optional material component")
        for w in (self.txt_spell_time, self.txt_spell_range, self.txt_spell_duration, self.txt_spell_material):
            w.textChanged.connect(self._on_form_edited)

        self.chk_spell_v = QCheckBox("V")
        self.chk_spell_s = QCheckBox("S")
        self.chk_spell_m = QCheckBox("M")
        self.chk_ritual = QCheckBox("Ritual")
        self.chk_concentration = QCheckBox("Concentration")
        for chk in (self.chk_spell_v, self.chk_spell_s, self.chk_spell_m, self.chk_ritual, self.chk_concentration):
            chk.stateChanged.connect(self._on_form_edited)

        sp_grid.addWidget(QLabel("Level:"), 0, 0)
        sp_grid.addWidget(self.spn_spell_lvl, 0, 1)
        sp_grid.addWidget(QLabel("School:"), 0, 2)
        sp_grid.addWidget(self.cmb_spell_school, 0, 3)
        sp_grid.addWidget(QLabel("Cast Time:"), 1, 0)
        sp_grid.addWidget(self.txt_spell_time, 1, 1)
        sp_grid.addWidget(QLabel("Range:"), 1, 2)
        sp_grid.addWidget(self.txt_spell_range, 1, 3)
        sp_grid.addWidget(QLabel("Duration:"), 2, 0)
        sp_grid.addWidget(self.txt_spell_duration, 2, 1)
        sp_grid.addWidget(QLabel("Material:"), 2, 2)
        sp_grid.addWidget(self.txt_spell_material, 2, 3)
        comp_row = QHBoxLayout()
        comp_row.addWidget(self.chk_spell_v)
        comp_row.addWidget(self.chk_spell_s)
        comp_row.addWidget(self.chk_spell_m)
        comp_row.addWidget(self.chk_ritual)
        comp_row.addWidget(self.chk_concentration)
        comp_row.addStretch()
        sp_grid.addLayout(comp_row, 3, 0, 1, 4)
        sf.addWidget(self._spell_row_w)

        # Equipment setters widget
        self._equip_row_w = QWidget()
        eq_grid = QGridLayout(self._equip_row_w)
        eq_grid.setContentsMargins(0, 0, 0, 0)
        eq_grid.setSpacing(6)
        self.txt_damage = QLineEdit()
        self.txt_damage.setPlaceholderText("e.g. 1d8")
        self.cmb_damage_type = QComboBox()
        self.cmb_damage_type.setEditable(True)
        self.cmb_damage_type.addItems(["", "slashing", "piercing", "bludgeoning", "fire", "cold", "lightning", "radiant", "necrotic", "force", "psychic", "acid", "poison", "thunder"])
        self.txt_versatile = QLineEdit()
        self.txt_versatile.setPlaceholderText("e.g. 1d10")
        self.txt_ac = QLineEdit()
        self.txt_ac.setPlaceholderText("AC e.g. 15")
        self.cmb_enhancement = QComboBox()
        self.cmb_enhancement.addItems(["", "1", "2", "3"])
        self.cmb_rarity = QComboBox()
        self.cmb_rarity.addItems(["", "Common", "Uncommon", "Rare", "Very Rare", "Legendary", "Artifact"])
        self.txt_item_category = QLineEdit()
        self.txt_item_category.setPlaceholderText("e.g. Martial Melee Weapons")
        self.txt_weight = QLineEdit()
        self.txt_weight.setPlaceholderText("e.g. 3 lb.")
        self.txt_cost = QLineEdit()
        self.txt_cost.setPlaceholderText("e.g. 500 gp")
        self.chk_attunement = QCheckBox("Requires Attunement")
        self.chk_stealth = QCheckBox("Stealth Disadvantage")

        for w in (self.txt_damage, self.txt_versatile, self.txt_ac, self.txt_item_category, self.txt_weight, self.txt_cost):
            w.textChanged.connect(self._on_form_edited)
        self.cmb_damage_type.currentTextChanged.connect(self._on_form_edited)
        self.cmb_enhancement.currentIndexChanged.connect(self._on_form_edited)
        self.cmb_rarity.currentIndexChanged.connect(self._on_form_edited)
        self.chk_attunement.stateChanged.connect(self._on_form_edited)
        self.chk_stealth.stateChanged.connect(self._on_form_edited)

        eq_grid.addWidget(QLabel("Damage:"), 0, 0)
        eq_grid.addWidget(self.txt_damage, 0, 1)
        eq_grid.addWidget(QLabel("Dmg Type:"), 0, 2)
        eq_grid.addWidget(self.cmb_damage_type, 0, 3)
        eq_grid.addWidget(QLabel("Versatile:"), 1, 0)
        eq_grid.addWidget(self.txt_versatile, 1, 1)
        eq_grid.addWidget(QLabel("AC:"), 1, 2)
        eq_grid.addWidget(self.txt_ac, 1, 3)
        eq_grid.addWidget(QLabel("Bonus (+):"), 2, 0)
        eq_grid.addWidget(self.cmb_enhancement, 2, 1)
        eq_grid.addWidget(QLabel("Rarity:"), 2, 2)
        eq_grid.addWidget(self.cmb_rarity, 2, 3)
        eq_grid.addWidget(QLabel("Category:"), 3, 0)
        eq_grid.addWidget(self.txt_item_category, 3, 1, 1, 3)
        eq_grid.addWidget(QLabel("Weight:"), 4, 0)
        eq_grid.addWidget(self.txt_weight, 4, 1)
        eq_grid.addWidget(QLabel("Cost:"), 4, 2)
        eq_grid.addWidget(self.txt_cost, 4, 3)
        eq_chk_row = QHBoxLayout()
        eq_chk_row.addWidget(self.chk_attunement)
        eq_chk_row.addWidget(self.chk_stealth)
        eq_chk_row.addStretch()
        eq_grid.addLayout(eq_chk_row, 5, 0, 1, 4)
        sf.addWidget(self._equip_row_w)

        # Race setters widget
        self._race_row_w = QWidget()
        rc_grid = QHBoxLayout(self._race_row_w)
        rc_grid.setContentsMargins(0, 0, 0, 0)
        rc_grid.setSpacing(8)
        self.cmb_race_size = QComboBox()
        self.cmb_race_size.addItems(["", "Tiny", "Small", "Medium", "Large"])
        self.cmb_race_size.currentIndexChanged.connect(self._on_form_edited)
        self.spn_race_speed = QSpinBox()
        self.spn_race_speed.setRange(0, 120)
        self.spn_race_speed.setSingleStep(5)
        self.spn_race_speed.valueChanged.connect(self._on_form_edited)
        rc_grid.addWidget(QLabel("Size:"))
        rc_grid.addWidget(self.cmb_race_size, 1)
        rc_grid.addWidget(QLabel("Base Speed (ft):"))
        rc_grid.addWidget(self.spn_race_speed)
        sf.addWidget(self._race_row_w)

        # Class setters widget
        self._class_row_w = QWidget()
        cl_grid = QGridLayout(self._class_row_w)
        cl_grid.setContentsMargins(0, 0, 0, 0)
        cl_grid.setSpacing(6)
        self.cmb_class_hd = QComboBox()
        self.cmb_class_hd.addItems(["d6", "d8", "d10", "d12"])
        self.cmb_class_hd.currentIndexChanged.connect(self._on_form_edited)
        self.txt_class_primary = QLineEdit()
        self.txt_class_primary.setPlaceholderText("e.g. Strength or Dexterity")
        self.txt_class_primary.textChanged.connect(self._on_form_edited)
        self.txt_class_short = QLineEdit()
        self.txt_class_short.setPlaceholderText("Short one-line class summary")
        self.txt_class_short.textChanged.connect(self._on_form_edited)
        cl_grid.addWidget(QLabel("Hit Die:"), 0, 0)
        cl_grid.addWidget(self.cmb_class_hd, 0, 1)
        cl_grid.addWidget(QLabel("Primary Ability:"), 0, 2)
        cl_grid.addWidget(self.txt_class_primary, 0, 3)
        cl_grid.addWidget(QLabel("Summary:"), 1, 0)
        cl_grid.addWidget(self.txt_class_short, 1, 1, 1, 3)
        sf.addWidget(self._class_row_w)

        # Deity setters widget
        self._deity_row_w = QWidget()
        dt_grid = QGridLayout(self._deity_row_w)
        dt_grid.setContentsMargins(0, 0, 0, 0)
        dt_grid.setSpacing(6)
        self.txt_deity_align = QLineEdit()
        self.txt_deity_align.setPlaceholderText("e.g. NG, LG, CN")
        self.txt_deity_domains = QLineEdit()
        self.txt_deity_domains.setPlaceholderText("e.g. Light, Life, Tempest")
        self.txt_deity_symbol = QLineEdit()
        self.txt_deity_symbol.setPlaceholderText("Holy symbol description")
        self.txt_deity_pantheon = QLineEdit()
        self.txt_deity_pantheon.setPlaceholderText("e.g. Forgotten Realms, Homebrew")
        for w in (self.txt_deity_align, self.txt_deity_domains, self.txt_deity_symbol, self.txt_deity_pantheon):
            w.textChanged.connect(self._on_form_edited)
        dt_grid.addWidget(QLabel("Alignment:"), 0, 0)
        dt_grid.addWidget(self.txt_deity_align, 0, 1)
        dt_grid.addWidget(QLabel("Domains:"), 0, 2)
        dt_grid.addWidget(self.txt_deity_domains, 0, 3)
        dt_grid.addWidget(QLabel("Symbol:"), 1, 0)
        dt_grid.addWidget(self.txt_deity_symbol, 1, 1)
        dt_grid.addWidget(QLabel("Pantheon:"), 1, 2)
        dt_grid.addWidget(self.txt_deity_pantheon, 1, 3)
        sf.addWidget(self._deity_row_w)

        # Language setters widget
        self._lang_row_w = QWidget()
        lg_grid = QGridLayout(self._lang_row_w)
        lg_grid.setContentsMargins(0, 0, 0, 0)
        lg_grid.setSpacing(6)
        self.txt_lang_script = QLineEdit()
        self.txt_lang_script.setPlaceholderText("e.g. Common, Elvish, Dwarvish")
        self.txt_lang_speakers = QLineEdit()
        self.txt_lang_speakers.setPlaceholderText("e.g. Elves, merchants")
        self.chk_lang_exotic = QCheckBox("Exotic Language")
        self.txt_lang_script.textChanged.connect(self._on_form_edited)
        self.txt_lang_speakers.textChanged.connect(self._on_form_edited)
        self.chk_lang_exotic.stateChanged.connect(self._on_form_edited)
        lg_grid.addWidget(QLabel("Script:"), 0, 0)
        lg_grid.addWidget(self.txt_lang_script, 0, 1)
        lg_grid.addWidget(QLabel("Speakers:"), 0, 2)
        lg_grid.addWidget(self.txt_lang_speakers, 0, 3)
        lg_grid.addWidget(self.chk_lang_exotic, 1, 0, 1, 4)
        sf.addWidget(self._lang_row_w)

        # Quick Primary Stat Bonus (synced with Rules Tab row 0)
        row_stat = QHBoxLayout()
        row_stat.setSpacing(6)
        self.cmb_stat_name = QComboBox()
        self.cmb_stat_name.setEditable(True)
        self.cmb_stat_name.addItems(
            ["", "ac:misc", "initiative", "innate speed", "strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma", "hp"]
        )
        self.cmb_stat_name.currentTextChanged.connect(self._on_form_edited)
        self.txt_stat_val = QLineEdit()
        self.txt_stat_val.setPlaceholderText("Value e.g. 2 or 30")
        self.txt_stat_val.textChanged.connect(self._on_form_edited)
        row_stat.addWidget(QLabel("Primary Stat:"))
        row_stat.addWidget(self.cmb_stat_name, 1)
        row_stat.addWidget(self.txt_stat_val, 1)
        sf.addLayout(row_stat)
        ml.addWidget(set_grp)
        ml.addStretch()
        details_scroll.setWidget(details_host)
        mid_tabs.addTab(details_scroll, "Details && Properties")

        # Mid Tab 2: Rules (Stats, Grants, Selects)
        rules_scroll = QScrollArea()
        rules_scroll.setWidgetResizable(True)
        rules_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rules_host = QWidget()
        rul_l = QVBoxLayout(rules_host)
        rul_l.setContentsMargins(6, 8, 6, 8)
        rul_l.setSpacing(10)

        # Stats table
        st_box = QGroupBox("Stat Bonuses (<stat>)")
        st_l = QVBoxLayout(st_box)
        self.tbl_stats = QTableWidget(0, 5)
        self.tbl_stats.setHorizontalHeaderLabels(["Stat Name", "Value", "Bonus Type", "Level", "Max"])
        self.tbl_stats.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col_i in (1, 2, 3, 4):
            self.tbl_stats.horizontalHeader().setSectionResizeMode(col_i, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_stats.verticalHeader().setVisible(False)
        self.tbl_stats.setMinimumHeight(110)
        self.tbl_stats.itemChanged.connect(self._on_rules_tables_edited)
        st_l.addWidget(self.tbl_stats)
        st_btns = QHBoxLayout()
        b_add_st = QPushButton("Add Stat")
        apply_button_icon(b_add_st, "plus", theme=self._theme, size=14)
        b_add_st.clicked.connect(self._add_stat_row)
        b_rem_st = QPushButton("")
        b_rem_st.setObjectName("TrashBtn")
        b_rem_st.setToolTip("Remove selected stat rule")
        apply_button_icon(b_rem_st, "trash", theme=self._theme, size=14)
        b_rem_st.clicked.connect(self._remove_stat_row)
        st_btns.addWidget(b_add_st)
        st_btns.addStretch()
        st_btns.addWidget(b_rem_st)
        st_l.addLayout(st_btns)
        rul_l.addWidget(st_box)

        # Grants table
        gr_box = QGroupBox("Granted Elements (<grant>)")
        gr_l = QVBoxLayout(gr_box)
        self.tbl_grants = QTableWidget(0, 4)
        self.tbl_grants.setHorizontalHeaderLabels(["Type", "Element ID", "Level", "Requirements"])
        self.tbl_grants.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_grants.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_grants.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_grants.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_grants.verticalHeader().setVisible(False)
        self.tbl_grants.setMinimumHeight(110)
        self.tbl_grants.itemChanged.connect(self._on_rules_tables_edited)
        gr_l.addWidget(self.tbl_grants)
        gr_btns = QHBoxLayout()
        b_add_gr = QPushButton("Add Grant")
        apply_button_icon(b_add_gr, "plus", theme=self._theme, size=14)
        b_add_gr.clicked.connect(self._add_grant_row)
        b_rem_gr = QPushButton("")
        b_rem_gr.setObjectName("TrashBtn")
        b_rem_gr.setToolTip("Remove selected grant rule")
        apply_button_icon(b_rem_gr, "trash", theme=self._theme, size=14)
        b_rem_gr.clicked.connect(self._remove_grant_row)
        gr_btns.addWidget(b_add_gr)
        gr_btns.addStretch()
        gr_btns.addWidget(b_rem_gr)
        gr_l.addLayout(gr_btns)
        rul_l.addWidget(gr_box)

        # Selects table
        sl_box = QGroupBox("Player Choices (<select>)")
        sl_l = QVBoxLayout(sl_box)
        self.tbl_selects = QTableWidget(0, 5)
        self.tbl_selects.setHorizontalHeaderLabels(["Type", "Label", "Supports", "Count", "Level"])
        self.tbl_selects.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_selects.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_selects.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_selects.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_selects.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_selects.verticalHeader().setVisible(False)
        self.tbl_selects.setMinimumHeight(110)
        self.tbl_selects.itemChanged.connect(self._on_rules_tables_edited)
        sl_l.addWidget(self.tbl_selects)
        sl_btns = QHBoxLayout()
        b_add_sl = QPushButton("Add Choice")
        apply_button_icon(b_add_sl, "plus", theme=self._theme, size=14)
        b_add_sl.clicked.connect(self._add_select_row)
        b_rem_sl = QPushButton("")
        b_rem_sl.setObjectName("TrashBtn")
        b_rem_sl.setToolTip("Remove selected choice rule")
        apply_button_icon(b_rem_sl, "trash", theme=self._theme, size=14)
        b_rem_sl.clicked.connect(self._remove_select_row)
        sl_btns.addWidget(b_add_sl)
        sl_btns.addStretch()
        sl_btns.addWidget(b_rem_sl)
        sl_l.addLayout(sl_btns)
        rul_l.addWidget(sl_box)
        rul_l.addStretch()
        rules_scroll.setWidget(rules_host)
        mid_tabs.addTab(rules_scroll, "Rules && Grants")

        # Mid Tab 3: Description & Sheet Card
        desc_w = QWidget()
        dl = QVBoxLayout(desc_w)
        dl.setContentsMargins(6, 8, 6, 8)
        dl.setSpacing(8)

        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(6)
        fmt_row.addWidget(QLabel("<b>Description</b>"))
        fmt_row.addStretch()
        for label, open_tag, close_tag in (
            ("Bold", "<b>", "</b>"),
            ("Italic", "<i>", "</i>"),
            ("Paragraph", "<p>", "</p>"),
            ("Bullet List", "<ul>\n  <li>", "</li>\n</ul>"),
        ):
            bf = QPushButton(label)
            bf.setObjectName("CompactCardBtn")
            bf.clicked.connect(lambda _=False, ot=open_tag, ct=close_tag: self._wrap_desc_selection(ot, ct))
            fmt_row.addWidget(bf)
        dl.addLayout(fmt_row)

        self.txt_desc = QPlainTextEdit()
        self.txt_desc.setPlaceholderText("Describe the race, feat, spell, subclass, or item")
        self.txt_desc.textChanged.connect(self._on_form_edited)
        dl.addWidget(self.txt_desc, 2)

        sheet_grp = QGroupBox("Character Sheet Card (<sheet>)")
        sgl = QVBoxLayout(sheet_grp)
        sgl.setSpacing(6)
        row_sheet = QHBoxLayout()
        self.cmb_sheet_action = QComboBox()
        self.cmb_sheet_action.addItems(["", "Action", "Bonus Action", "Reaction", "Special"])
        self.cmb_sheet_action.currentIndexChanged.connect(self._on_form_edited)
        self.txt_sheet_usage = QLineEdit()
        self.txt_sheet_usage.setPlaceholderText("Usage e.g. 1/Short Rest")
        self.txt_sheet_usage.textChanged.connect(self._on_form_edited)
        row_sheet.addWidget(QLabel("Action:"))
        row_sheet.addWidget(self.cmb_sheet_action)
        row_sheet.addWidget(QLabel("Usage:"))
        row_sheet.addWidget(self.txt_sheet_usage, 1)
        sgl.addLayout(row_sheet)

        self.txt_sheet_desc = QPlainTextEdit()
        self.txt_sheet_desc.setMaximumHeight(80)
        self.txt_sheet_desc.setPlaceholderText("Concise summary shown on exported character sheets")
        self.txt_sheet_desc.textChanged.connect(self._on_form_edited)
        sgl.addWidget(self.txt_sheet_desc)
        dl.addWidget(sheet_grp, 1)
        mid_tabs.addTab(desc_w, "Description && Sheet")

        splitter.addWidget(mid_tabs)

        # Right: Tabbed XML Studio + Live Card Preview
        right_tabs = QTabWidget()

        xml_w = QWidget()
        rl = QVBoxLayout(xml_w)
        rl.setContentsMargins(6, 8, 6, 6)
        rl.setSpacing(6)

        xml_tools = QHBoxLayout()
        xml_tools.setSpacing(6)
        self.btn_sync_from_xml = QPushButton("Sync XML to Form")
        apply_button_icon(self.btn_sync_from_xml, "refresh", theme=self._theme, size=14)
        self.btn_sync_from_xml.setToolTip("Parse manual XML edits back into the form fields")
        self.btn_sync_from_xml.clicked.connect(self._sync_form_from_xml)

        btn_copy_xml = QPushButton("")
        btn_copy_xml.setObjectName("IconActionBtn")
        btn_copy_xml.setToolTip("Copy XML to clipboard")
        apply_button_icon(btn_copy_xml, "copy", theme=self._theme, size=14)
        btn_copy_xml.clicked.connect(self._copy_xml_to_clipboard)

        btn_validate = QPushButton("Validate XML")
        apply_button_icon(btn_validate, "check", theme=self._theme, size=14)
        btn_validate.clicked.connect(self._validate_current)

        xml_tools.addWidget(self.btn_sync_from_xml)
        xml_tools.addWidget(btn_copy_xml)
        xml_tools.addStretch()
        xml_tools.addWidget(btn_validate)
        rl.addLayout(xml_tools)

        self.txt_xml = QPlainTextEdit()
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.StyleHint.TypeWriter)
        self.txt_xml.setFont(mono)
        self._xml_highlighter = _XmlSyntaxHighlighter(self.txt_xml.document(), theme=self._theme)
        self.txt_xml.textChanged.connect(self._on_xml_manually_edited)
        rl.addWidget(self.txt_xml, 1)

        self.lbl_valid = QLabel("Ready")
        self.lbl_valid.setWordWrap(True)
        rl.addWidget(self.lbl_valid)
        right_tabs.addTab(xml_w, "Aurora XML")

        prev_w = QWidget()
        pvl = QVBoxLayout(prev_w)
        pvl.setContentsMargins(6, 8, 6, 6)
        self.preview_browser = QTextBrowser()
        self.preview_browser.setOpenExternalLinks(True)
        pvl.addWidget(self.preview_browser, 1)
        right_tabs.addTab(prev_w, "Live Preview")

        splitter.addWidget(right_tabs)
        splitter.setSizes([230, 440, 390])
        root.addWidget(splitter, 1)

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = bool(dirty)
        if not hasattr(self, "lbl_pack_status"):
            return
        if self._dirty:
            self.lbl_pack_status.setText("• Unsaved")
            self.lbl_pack_status.setProperty("status", "unsaved")
        else:
            self.lbl_pack_status.setText("Saved")
            self.lbl_pack_status.setProperty("status", "saved")
        self.lbl_pack_status.style().unpolish(self.lbl_pack_status)
        self.lbl_pack_status.style().polish(self.lbl_pack_status)

    def refresh_packs(self) -> None:
        prev = self.cmb_existing.currentData() or ""
        self.cmb_existing.blockSignals(True)
        self.cmb_existing.clear()
        self.cmb_existing.addItem("— Load Existing Pack —", "")
        for p in list_homebrew_files(self.custom_dir):
            self.cmb_existing.addItem(p.name, str(p))
        idx = self.cmb_existing.findData(prev)
        self.cmb_existing.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_existing.blockSignals(False)

    def _new_pack(self) -> None:
        self._specs = []
        self._current_idx = -1
        self.txt_filename.setText("my_homebrew")
        self._add_new_element()
        self._set_dirty(True)

    def _add_new_element(self, spec: Optional[dict] = None) -> None:
        if spec is None:
            spec = {
                "type": "Feat",
                "name": f"Custom Element {len(self._specs) + 1}",
                "source": "Homebrew",
                "id": "",
                "supports": "",
                "description": "",
                "sheet_description": "",
                "sheet_action": "",
                "sheet_usage": "",
                "setters": {},
                "stats": [],
                "grants": [],
                "selects": [],
            }
        self._specs.append(spec)
        self._refresh_list(select_row=len(self._specs) - 1)
        self._set_dirty(True)

    def _add_element_from_picker(self) -> None:
        tkey = self.cmb_template.currentData() or ""
        if not tkey:
            self._add_new_element()
            return
        spec = make_template_spec(tkey)
        existing_names = {s.get("name", "") for s in self._specs}
        base_name = spec["name"]
        suffix = 2
        while spec["name"] in existing_names:
            spec["name"] = f"{base_name} {suffix}"
            suffix += 1
        self._add_new_element(spec)

    def _duplicate_current_element(self) -> None:
        if not (0 <= self._current_idx < len(self._specs)):
            return
        dup = copy.deepcopy(self._specs[self._current_idx])
        dup["name"] = f"{dup.get('name', 'Element')} (Copy)"
        dup["id"] = ""
        self._specs.insert(self._current_idx + 1, dup)
        self._refresh_list(select_row=self._current_idx + 1)
        self._set_dirty(True)

    def _move_current_element(self, delta: int) -> None:
        idx = self._current_idx
        nxt = idx + delta
        if 0 <= idx < len(self._specs) and 0 <= nxt < len(self._specs):
            self._specs[idx], self._specs[nxt] = self._specs[nxt], self._specs[idx]
            self._refresh_list(select_row=nxt)
            self._set_dirty(True)

    def _remove_current_element(self) -> None:
        if 0 <= self._current_idx < len(self._specs) and len(self._specs) > 1:
            self._specs.pop(self._current_idx)
            self._refresh_list(select_row=max(0, self._current_idx - 1))
            self._set_dirty(True)

    def _refresh_list(self, select_row: int = 0) -> None:
        q = self.txt_elem_search.text().strip().lower() if hasattr(self, "txt_elem_search") else ""
        self.lst_elements.blockSignals(True)
        self.lst_elements.clear()
        target_list_row = 0
        for idx, sp in enumerate(self._specs):
            label = f"[{sp.get('type', 'Feat')}] {sp.get('name', 'Unnamed')}"
            hay = f"{label} {sp.get('source', '')} {sp.get('id', '')}".lower()
            if q and q not in hay:
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, idx)
            self.lst_elements.addItem(item)
            if idx == select_row:
                target_list_row = self.lst_elements.count() - 1
        self.lst_elements.blockSignals(False)

        if hasattr(self, "lbl_elem_count"):
            if q:
                self.lbl_elem_count.setText(f"{self.lst_elements.count()} / {len(self._specs)}")
            else:
                self.lbl_elem_count.setText(str(len(self._specs)))

        if self.lst_elements.count() > 0:
            self.lst_elements.setCurrentRow(target_list_row)
            real_idx = int(self.lst_elements.item(target_list_row).data(Qt.ItemDataRole.UserRole))
            self._on_row_selected(real_idx)

    def _on_list_row_changed(self, list_row: int) -> None:
        if list_row < 0:
            return
        item = self.lst_elements.item(list_row)
        if item is None:
            return
        real_idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(real_idx, int):
            self._on_row_selected(real_idx)

    def _set_line_edit_safe(self, widget: QLineEdit, value: str) -> None:
        if widget.hasFocus():
            return
        if widget.text() != value:
            widget.setText(value)

    def _on_row_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._specs):
            return
        self._current_idx = row
        sp = self._specs[row]
        self._syncing = True
        try:
            self.cmb_type.setCurrentText(sp.get("type", "Feat"))
            self._set_line_edit_safe(self.txt_name, sp.get("name", ""))
            self._set_line_edit_safe(self.txt_source, sp.get("source", "Homebrew"))
            self._set_line_edit_safe(self.txt_id, sp.get("id", ""))
            self._set_line_edit_safe(self.txt_supports, sp.get("supports", ""))
            if not self.txt_desc.hasFocus():
                self.txt_desc.setPlainText(sp.get("description", ""))
            self.cmb_sheet_action.setCurrentText(sp.get("sheet_action", ""))
            self._set_line_edit_safe(self.txt_sheet_usage, sp.get("sheet_usage", ""))
            if not self.txt_sheet_desc.hasFocus():
                self.txt_sheet_desc.setPlainText(sp.get("sheet_description", ""))

            setters = sp.get("setters") or {}
            lvl_raw = str(setters.get("level", "0"))
            self.spn_spell_lvl.setValue(int(lvl_raw) if lvl_raw.isdigit() else 0)
            if setters.get("school"):
                self.cmb_spell_school.setCurrentText(str(setters["school"]))
            self.txt_spell_time.setText(str(setters.get("time", "")))
            self.txt_spell_range.setText(str(setters.get("range", "")))
            self.txt_spell_duration.setText(str(setters.get("duration", "")))
            self.txt_spell_material.setText(str(setters.get("materialCost", "")))
            self.chk_spell_v.setChecked(str(setters.get("hasVerbalComponent", "")).lower() == "true")
            self.chk_spell_s.setChecked(str(setters.get("hasSomaticComponent", "")).lower() == "true")
            self.chk_spell_m.setChecked(str(setters.get("hasMaterialComponent", "")).lower() == "true")
            self.chk_ritual.setChecked(str(setters.get("isRitual", "")).lower() == "true")
            self.chk_concentration.setChecked(str(setters.get("isConcentration", "")).lower() == "true")

            self.txt_damage.setText(str(setters.get("damage", "")))
            self.cmb_damage_type.setCurrentText(str(setters.get("damage_type", "")))
            self.txt_versatile.setText(str(setters.get("versatile", "")))
            self.txt_ac.setText(str(setters.get("armorClass", "")))
            self.cmb_enhancement.setCurrentText(str(setters.get("enhancement", "")))
            self.cmb_rarity.setCurrentText(str(setters.get("rarity", "")))
            self.txt_item_category.setText(str(setters.get("category", "")))
            self.txt_weight.setText(str(setters.get("weight", "")))
            self.txt_cost.setText(str(setters.get("cost", "")))
            self.chk_attunement.setChecked(str(setters.get("attunement", "")).lower() == "true")
            self.chk_stealth.setChecked(str(setters.get("stealth", "")).lower() == "true")

            self.cmb_race_size.setCurrentText(str(setters.get("size", "")))
            spd_raw = str(setters.get("speed", "0"))
            self.spn_race_speed.setValue(int(spd_raw) if spd_raw.isdigit() else 0)

            self.cmb_class_hd.setCurrentText(str(setters.get("hd", "d8")))
            self.txt_class_primary.setText(str(setters.get("primary", "")))
            self.txt_class_short.setText(str(setters.get("short", "")))

            self.txt_deity_align.setText(str(setters.get("alignment", "")))
            self.txt_deity_domains.setText(str(setters.get("domains", "")))
            self.txt_deity_symbol.setText(str(setters.get("symbol", "")))
            self.txt_deity_pantheon.setText(str(setters.get("pantheon", "")))

            self.txt_lang_script.setText(str(setters.get("script", "")))
            self.txt_lang_speakers.setText(str(setters.get("speakers", "")))
            self.chk_lang_exotic.setChecked(str(setters.get("exotic", "")).lower() == "true")

            stats = sp.get("stats") or []
            if stats and isinstance(stats[0], dict):
                self.cmb_stat_name.setCurrentText(str(stats[0].get("name", "")))
                self.txt_stat_val.setText(str(stats[0].get("value", "")))
            else:
                self.cmb_stat_name.setCurrentText("")
                self.txt_stat_val.setText("")

            self._populate_rules_tables(sp)
            self._update_visibility()
        finally:
            self._syncing = False
        self._rebuild_xml_preview()

    def _populate_rules_tables(self, sp: dict) -> None:
        stats = sp.get("stats") or []
        self.tbl_stats.setRowCount(len(stats))
        for r, st in enumerate(stats):
            self.tbl_stats.setItem(r, 0, QTableWidgetItem(str(st.get("name", ""))))
            self.tbl_stats.setItem(r, 1, QTableWidgetItem(str(st.get("value", ""))))
            self.tbl_stats.setItem(r, 2, QTableWidgetItem(str(st.get("bonus", ""))))
            self.tbl_stats.setItem(r, 3, QTableWidgetItem(str(st.get("level", "1"))))
            self.tbl_stats.setItem(r, 4, QTableWidgetItem(str(st.get("maximum", ""))))

        grants = sp.get("grants") or []
        self.tbl_grants.setRowCount(len(grants))
        for r, gr in enumerate(grants):
            self.tbl_grants.setItem(r, 0, QTableWidgetItem(str(gr.get("type", "Feat"))))
            self.tbl_grants.setItem(r, 1, QTableWidgetItem(str(gr.get("id", ""))))
            self.tbl_grants.setItem(r, 2, QTableWidgetItem(str(gr.get("level", "1"))))
            self.tbl_grants.setItem(r, 3, QTableWidgetItem(str(gr.get("requirements", ""))))

        selects = sp.get("selects") or []
        self.tbl_selects.setRowCount(len(selects))
        for r, sl in enumerate(selects):
            self.tbl_selects.setItem(r, 0, QTableWidgetItem(str(sl.get("type", "Proficiency"))))
            self.tbl_selects.setItem(r, 1, QTableWidgetItem(str(sl.get("name", ""))))
            self.tbl_selects.setItem(r, 2, QTableWidgetItem(str(sl.get("supports", ""))))
            self.tbl_selects.setItem(r, 3, QTableWidgetItem(str(sl.get("number", "1"))))
            self.tbl_selects.setItem(r, 4, QTableWidgetItem(str(sl.get("level", "1"))))

    def _update_visibility(self) -> None:
        et = self.cmb_type.currentText()
        self._spell_row_w.setVisible(et == "Spell")
        self._equip_row_w.setVisible(et in ("Weapon", "Armor", "Magic Item", "Item"))
        self._race_row_w.setVisible(et == "Race")
        self._class_row_w.setVisible(et == "Class")
        self._deity_row_w.setVisible(et == "Deity")
        self._lang_row_w.setVisible(et == "Language")
        hint = _SUPPORTS_HINTS.get(et)
        if hint:
            self.txt_supports.setPlaceholderText(hint)

    def _clone_existing_element(self) -> None:
        if self._repo is None or not self._repo.by_id:
            return
        dlg = CloneElementDialog(self._repo, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            el = dlg.selected_element()
            if el is not None:
                spec = element_to_homebrew_spec(el)
                self._specs.append(spec)
                new_idx = len(self._specs) - 1
                self._refresh_list(select_row=new_idx)
                self._on_row_selected(new_idx)
                self._set_dirty(True)

    def _regenerate_id(self) -> None:
        et = self.cmb_type.currentText()
        name = self.txt_name.text().strip() or "Custom Element"
        src = self.txt_source.text().strip() or "Homebrew"
        self.txt_id.setText(make_homebrew_id(et, name, src))

    def _wrap_desc_selection(self, open_tag: str, close_tag: str) -> None:
        cursor = self.txt_desc.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        if selected:
            cursor.insertText(f"{open_tag}{selected}{close_tag}")
        else:
            cursor.insertText(f"{open_tag}Text{close_tag}")
        self.txt_desc.setTextCursor(cursor)

    def _on_form_edited(self) -> None:
        if self._syncing or not (0 <= self._current_idx < len(self._specs)):
            return
        self._update_visibility()
        cur = copy.deepcopy(self._specs[self._current_idx])
        et = self.cmb_type.currentText()
        name = self.txt_name.text().strip() or "Custom Element"
        src = self.txt_source.text().strip() or "Homebrew"
        eid = self.txt_id.text().strip() or make_homebrew_id(et, name, src)

        # Preserve unknown custom setters while updating UI-controlled fields
        setters: dict = dict(cur.get("setters") or {})
        spell_keys = (
            "level", "school", "time", "range", "duration", "materialCost",
            "hasVerbalComponent", "hasSomaticComponent", "hasMaterialComponent",
            "isRitual", "isConcentration",
        )
        equip_keys = (
            "damage", "damage_type", "versatile", "armorClass", "enhancement",
            "rarity", "category", "weight", "cost", "attunement", "stealth",
        )
        race_keys = ("size", "speed")
        class_keys = ("hd", "primary", "short")
        deity_keys = ("alignment", "domains", "symbol", "pantheon")
        lang_keys = ("script", "speakers", "exotic")

        for k in spell_keys + equip_keys + race_keys + class_keys + deity_keys + lang_keys:
            setters.pop(k, None)

        if et == "Spell":
            setters["level"] = str(self.spn_spell_lvl.value())
            setters["school"] = self.cmb_spell_school.currentText()
            setters["isRitual"] = "true" if self.chk_ritual.isChecked() else "false"
            if self.chk_concentration.isChecked():
                setters["isConcentration"] = "true"
            if self.txt_spell_time.text().strip():
                setters["time"] = self.txt_spell_time.text().strip()
            if self.txt_spell_range.text().strip():
                setters["range"] = self.txt_spell_range.text().strip()
            if self.txt_spell_duration.text().strip():
                setters["duration"] = self.txt_spell_duration.text().strip()
            if self.txt_spell_material.text().strip():
                setters["materialCost"] = self.txt_spell_material.text().strip()
            if self.chk_spell_v.isChecked():
                setters["hasVerbalComponent"] = "true"
            if self.chk_spell_s.isChecked():
                setters["hasSomaticComponent"] = "true"
            if self.chk_spell_m.isChecked():
                setters["hasMaterialComponent"] = "true"

        if et in ("Weapon", "Armor", "Magic Item", "Item"):
            if self.txt_damage.text().strip():
                setters["damage"] = self.txt_damage.text().strip()
            if self.cmb_damage_type.currentText().strip():
                setters["damage_type"] = self.cmb_damage_type.currentText().strip()
            if self.txt_versatile.text().strip():
                setters["versatile"] = self.txt_versatile.text().strip()
            if self.txt_ac.text().strip():
                setters["armorClass"] = self.txt_ac.text().strip()
            if self.cmb_enhancement.currentText():
                setters["enhancement"] = self.cmb_enhancement.currentText()
            if self.cmb_rarity.currentText():
                setters["rarity"] = self.cmb_rarity.currentText()
            if self.txt_item_category.text().strip():
                setters["category"] = self.txt_item_category.text().strip()
            if self.txt_weight.text().strip():
                setters["weight"] = self.txt_weight.text().strip()
            if self.txt_cost.text().strip():
                setters["cost"] = self.txt_cost.text().strip()
            if self.chk_attunement.isChecked():
                setters["attunement"] = "true"
            if self.chk_stealth.isChecked():
                setters["stealth"] = "true"

        if et == "Race":
            if self.cmb_race_size.currentText():
                setters["size"] = self.cmb_race_size.currentText()
            if self.spn_race_speed.value() > 0:
                setters["speed"] = str(self.spn_race_speed.value())

        if et == "Class":
            setters["hd"] = self.cmb_class_hd.currentText()
            if self.txt_class_primary.text().strip():
                setters["primary"] = self.txt_class_primary.text().strip()
            if self.txt_class_short.text().strip():
                setters["short"] = self.txt_class_short.text().strip()

        if et == "Deity":
            if self.txt_deity_align.text().strip():
                setters["alignment"] = self.txt_deity_align.text().strip()
            if self.txt_deity_domains.text().strip():
                setters["domains"] = self.txt_deity_domains.text().strip()
            if self.txt_deity_symbol.text().strip():
                setters["symbol"] = self.txt_deity_symbol.text().strip()
            if self.txt_deity_pantheon.text().strip():
                setters["pantheon"] = self.txt_deity_pantheon.text().strip()

        if et == "Language":
            if self.txt_lang_script.text().strip():
                setters["script"] = self.txt_lang_script.text().strip()
            if self.txt_lang_speakers.text().strip():
                setters["speakers"] = self.txt_lang_speakers.text().strip()
            if self.chk_lang_exotic.isChecked():
                setters["exotic"] = "true"

        # Preserve rows 1+ of stats while keeping row 0 synced with quick stat bonus fields
        stats = [dict(st) for st in (cur.get("stats") or []) if isinstance(st, dict)]
        st_name = self.cmb_stat_name.currentText().strip()
        st_val = self.txt_stat_val.text().strip()
        if st_name and st_val:
            row0 = dict(stats[0]) if stats else {}
            row0["name"] = st_name
            row0["value"] = st_val
            if stats:
                stats[0] = row0
            else:
                stats.append(row0)
        elif stats and (not st_name or not st_val):
            # Only drop row 0 if user cleared the quick stat fields intentionally
            if len(stats) == 1:
                stats = []

        cur.update(
            {
                "type": et,
                "name": name,
                "source": src,
                "id": eid,
                "supports": self.txt_supports.text().strip(),
                "description": self.txt_desc.toPlainText(),
                "sheet_action": self.cmb_sheet_action.currentText(),
                "sheet_usage": self.txt_sheet_usage.text().strip(),
                "sheet_description": self.txt_sheet_desc.toPlainText(),
                "setters": setters,
                "stats": stats,
            }
        )
        self._specs[self._current_idx] = cur

        self._syncing = True
        try:
            self._populate_rules_tables(cur)
        finally:
            self._syncing = False

        cur_list_row = self.lst_elements.currentRow()
        if cur_list_row >= 0:
            cur_item = self.lst_elements.item(cur_list_row)
            if cur_item is not None:
                cur_item.setText(f"[{et}] {name}")
        self._set_dirty(True)
        self._rebuild_xml_preview()

    def _cell_text(self, tbl: QTableWidget, r: int, c: int) -> str:
        it = tbl.item(r, c)
        return it.text().strip() if it is not None else ""

    def _on_rules_tables_edited(self) -> None:
        if self._syncing or not (0 <= self._current_idx < len(self._specs)):
            return
        cur = self._specs[self._current_idx]
        stats: list[dict] = []
        for r in range(self.tbl_stats.rowCount()):
            n = self._cell_text(self.tbl_stats, r, 0)
            v = self._cell_text(self.tbl_stats, r, 1)
            b = self._cell_text(self.tbl_stats, r, 2)
            lv = self._cell_text(self.tbl_stats, r, 3)
            mx = self._cell_text(self.tbl_stats, r, 4)
            stats.append({"name": n, "value": v, "bonus": b, "level": int(lv) if lv.isdigit() else 1, "maximum": mx})

        grants: list[dict] = []
        for r in range(self.tbl_grants.rowCount()):
            t = self._cell_text(self.tbl_grants, r, 0) or "Feat"
            gid = self._cell_text(self.tbl_grants, r, 1)
            lv = self._cell_text(self.tbl_grants, r, 2)
            req = self._cell_text(self.tbl_grants, r, 3)
            grants.append({"type": t, "id": gid, "level": int(lv) if lv.isdigit() else 1, "requirements": req})

        selects: list[dict] = []
        for r in range(self.tbl_selects.rowCount()):
            t = self._cell_text(self.tbl_selects, r, 0) or "Proficiency"
            nm = self._cell_text(self.tbl_selects, r, 1)
            sup = self._cell_text(self.tbl_selects, r, 2)
            cnt = self._cell_text(self.tbl_selects, r, 3)
            lv = self._cell_text(self.tbl_selects, r, 4)
            selects.append(
                {
                    "type": t,
                    "name": nm,
                    "supports": sup,
                    "number": int(cnt) if cnt.isdigit() else 1,
                    "level": int(lv) if lv.isdigit() else 1,
                }
            )

        cur["stats"] = stats
        cur["grants"] = grants
        cur["selects"] = selects

        self._syncing = True
        try:
            if stats:
                self.cmb_stat_name.setCurrentText(stats[0]["name"])
                self.txt_stat_val.setText(stats[0]["value"])
            else:
                self.cmb_stat_name.setCurrentText("")
                self.txt_stat_val.setText("")
        finally:
            self._syncing = False

        self._set_dirty(True)
        self._rebuild_xml_preview()

    def _add_stat_row(self) -> None:
        if not (0 <= self._current_idx < len(self._specs)):
            return
        self._specs[self._current_idx].setdefault("stats", []).append(
            {"name": "ac:misc", "value": "1", "bonus": "", "level": 1, "maximum": ""}
        )
        self._syncing = True
        try:
            self._populate_rules_tables(self._specs[self._current_idx])
        finally:
            self._syncing = False
        self._on_rules_tables_edited()

    def _remove_stat_row(self) -> None:
        r = self.tbl_stats.currentRow()
        if 0 <= self._current_idx < len(self._specs) and 0 <= r < self.tbl_stats.rowCount():
            self.tbl_stats.removeRow(r)
            self._on_rules_tables_edited()

    def _add_grant_row(self) -> None:
        if not (0 <= self._current_idx < len(self._specs)):
            return
        self._specs[self._current_idx].setdefault("grants", []).append(
            {"type": "Vision", "id": "ID_VISION_DARKVISION", "level": 1, "requirements": ""}
        )
        self._syncing = True
        try:
            self._populate_rules_tables(self._specs[self._current_idx])
        finally:
            self._syncing = False
        self._on_rules_tables_edited()

    def _remove_grant_row(self) -> None:
        r = self.tbl_grants.currentRow()
        if 0 <= self._current_idx < len(self._specs) and 0 <= r < self.tbl_grants.rowCount():
            self.tbl_grants.removeRow(r)
            self._on_rules_tables_edited()

    def _add_select_row(self) -> None:
        if not (0 <= self._current_idx < len(self._specs)):
            return
        self._specs[self._current_idx].setdefault("selects", []).append(
            {"type": "Proficiency", "name": "Bonus Skill", "supports": "Skill", "number": 1, "level": 1}
        )
        self._syncing = True
        try:
            self._populate_rules_tables(self._specs[self._current_idx])
        finally:
            self._syncing = False
        self._on_rules_tables_edited()

    def _remove_select_row(self) -> None:
        r = self.tbl_selects.currentRow()
        if 0 <= self._current_idx < len(self._specs) and 0 <= r < self.tbl_selects.rowCount():
            self.tbl_selects.removeRow(r)
            self._on_rules_tables_edited()

    def _rebuild_xml_preview(self) -> None:
        nodes = [build_homebrew_element(sp) for sp in self._specs]
        self._syncing = True
        try:
            self.txt_xml.setPlainText(serialize_homebrew_elements(nodes))
        finally:
            self._syncing = False
        self._validate_current()
        self._refresh_live_preview()

    def _on_xml_manually_edited(self) -> None:
        if self._syncing:
            return
        self._set_dirty(True)
        self._xml_validate_timer.start()

    def _sync_form_from_xml(self) -> None:
        xml_text = self.txt_xml.toPlainText()
        ok, errs = validate_homebrew_xml(xml_text)
        if not ok:
            QMessageBox.warning(self, "Invalid XML", "Fix XML errors before syncing back to form:\n\n" + "\n".join(errs))
            return
        specs = parse_homebrew_xml_to_specs(xml_text)
        if not specs:
            QMessageBox.warning(self, "Sync Failed", "No valid <element> entries found in XML.")
            return
        self._specs = specs
        target = min(max(0, self._current_idx), len(self._specs) - 1)
        self._refresh_list(select_row=target)

    def _copy_xml_to_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.txt_xml.toPlainText())
            self.lbl_valid.setText("XML copied to clipboard")

    def _refresh_live_preview(self) -> None:
        if not hasattr(self, "preview_browser"):
            return
        if 0 <= self._current_idx < len(self._specs):
            self.preview_browser.setHtml(
                render_homebrew_preview_html(self._specs[self._current_idx], theme=self._theme)
            )
        else:
            self.preview_browser.setHtml("")

    def _validate_current(self) -> bool:
        ok, errs = validate_homebrew_xml(self.txt_xml.toPlainText())
        if ok:
            self.lbl_valid.setText(f"Valid Aurora XML ({len(self._specs)} element(s))")
            self.lbl_valid.setStyleSheet("color:#4ade80; font-weight:bold;")
        else:
            self.lbl_valid.setText("; ".join(errs))
            self.lbl_valid.setStyleSheet("color:#f87171; font-weight:bold;")
        return ok

    def _load_selected_pack(self) -> None:
        raw_p = self.cmb_existing.currentData() or ""
        if not raw_p:
            return
        p = Path(raw_p)
        if not p.is_file():
            return
        specs = parse_homebrew_file_to_specs(p)
        if specs:
            self._specs = specs
            self.txt_filename.setText(p.stem)
            self._refresh_list(select_row=0)
            self._set_dirty(False)

    def _import_xml_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Aurora Homebrew XML", str(get_os_downloads_dir()), "XML Files (*.xml);;All Files (*)"
        )
        if not path:
            return
        p = Path(path)
        specs = parse_homebrew_file_to_specs(p)
        if not specs:
            QMessageBox.warning(self, "Import Failed", f"Could not parse any <element> entries from {p.name}.")
            return
        self._specs = specs
        self.txt_filename.setText(p.stem)
        self._refresh_list(select_row=0)
        self._set_dirty(True)

    def _delete_selected_pack(self) -> None:
        raw_p = self.cmb_existing.currentData() or ""
        if not raw_p:
            return
        p = Path(raw_p)
        reply = QMessageBox.question(
            self,
            "Delete Homebrew Pack",
            f"Delete {p.name} from {p.parent}?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            if delete_homebrew_pack(p, self.custom_dir):
                self.refresh_packs()
                self._new_pack()

    def save_pack(self) -> bool:
        xml_text = self.txt_xml.toPlainText()
        ok, errs = validate_homebrew_xml(xml_text)
        if not ok:
            QMessageBox.warning(self, "Invalid Homebrew XML", "\n".join(errs))
            return False
        fname = self.txt_filename.text().strip() or "my_homebrew"
        try:
            self.saved_path = save_homebrew_pack(xml_text, self.custom_dir, fname)
            self.refresh_packs()
            idx = self.cmb_existing.findData(str(self.saved_path))
            if idx >= 0:
                self.cmb_existing.setCurrentIndex(idx)
            self._set_dirty(False)
            self.pack_saved.emit(self.saved_path)
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
            return False

    def _on_save_clicked(self) -> None:
        self.save_pack()


class HomebrewEditorDialog(QDialog):
    """Modal dialog wrapper around HomebrewEditorWidget for in-editor access."""

    def __init__(
        self,
        custom_dir: Path,
        repo: Optional[ContentRepository] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.custom_dir = Path(custom_dir)
        self.setWindowTitle("Visual Homebrew XML Studio")
        self.setMinimumSize(1020, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 10)
        self.editor = HomebrewEditorWidget(
            self.custom_dir, show_save_button=False, repo=repo, parent=self
        )
        root.addWidget(self.editor, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Save && Reload Content")
        buttons.accepted.connect(self._on_save_clicked)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        ensure_widgets_fit(self)

    @property
    def saved_path(self) -> Optional[Path]:
        return self.editor.saved_path

    def __getattr__(self, name: str):
        return getattr(self.editor, name)

    def _on_save_clicked(self) -> None:
        if self.editor.save_pack():
            self.accept()
