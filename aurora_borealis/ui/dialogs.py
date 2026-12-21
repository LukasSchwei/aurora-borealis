"""Dialogs and portrait helpers for Aurora Borealis."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEasingCurve, QRectF, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..animal_forms import (
    AnimalForm,
    parse_cr_label,
)
from ..engine import is_equipment_proficient, parse_weight_lb
from ..equipment import (
    build_starting_equipment,
    get_character_containers,
    roll_starting_gold,
)
from ..loader import ContentRepository
from ..models import ABILITIES, ABILITY_ABBR, CharacterState, ComputedCharacter, DuplicateEntry, Element, InventoryItem
from ..paths import get_os_downloads_dir
from ..persistence import encode_portrait_file
from .icons import apply_button_icon
from .ui_helpers import ensure_widgets_fit


_PORTRAIT_PIXMAP_CACHE: dict[tuple[str, str, int, int], QPixmap] = {}


def pixmap_from_portrait(
    portrait_base64: str,
    portrait_path: str = "",
    size: int = 64,
    rounded_radius: float = 0.0,
) -> Optional[QPixmap]:
    """Build a center-cropped square QPixmap from base64 portrait data or fallback file path (cached)."""
    b64_key = (
        hashlib.sha1(portrait_base64.encode("ascii", errors="ignore")).hexdigest()
        if portrait_base64
        else ""
    )
    radius_key = round(max(0.0, float(rounded_radius)) * 10)
    cache_key = (b64_key, portrait_path or "", size, radius_key)
    cached = _PORTRAIT_PIXMAP_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached

    pix = QPixmap()
    if portrait_base64:
        try:
            raw = base64.b64decode(portrait_base64)
            pix.loadFromData(raw)
        except Exception:
            pix = QPixmap()
    if pix.isNull() and portrait_path and Path(portrait_path).is_file():
        pix.load(portrait_path)
    if pix.isNull():
        return None
    scaled = pix.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    if scaled.width() != size or scaled.height() != size:
        cx = max(0, (scaled.width() - size) // 2)
        cy = max(0, (scaled.height() - size) // 2)
        scaled = scaled.copy(cx, cy, size, size)

    if rounded_radius > 0.0:
        rounded = QPixmap(size, size)
        rounded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0.0, 0.0, float(size), float(size), float(rounded_radius), float(rounded_radius))
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, scaled)
        painter.end()
        scaled = rounded

    if len(_PORTRAIT_PIXMAP_CACHE) >= 128:
        _PORTRAIT_PIXMAP_CACHE.clear()
    _PORTRAIT_PIXMAP_CACHE[cache_key] = scaled
    return scaled


class _ClickablePortraitBox(QLabel):
    """Clickable square portrait frame that picks an image on left-click and clears on right-click."""

    def __init__(self, on_pick, on_clear, has_image_fn, parent=None) -> None:
        super().__init__("No Image", parent)
        self._on_pick = on_pick
        self._on_clear = on_clear
        self._has_image_fn = has_image_fn
        self.setObjectName("CreateCharPortraitBox")
        self.setFixedSize(116, 116)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to choose portrait (right-click to clear)")

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_pick()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton and self._has_image_fn():
            menu = QMenu(self)
            act_clear = QAction("Clear Portrait", menu)
            act_clear.triggered.connect(self._on_clear)
            menu.addAction(act_clear)
            menu.exec(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)


class _ClickableLabel(QLabel):
    """QLabel that invokes a callback on left-click."""

    def __init__(self, text: str, on_click, parent=None) -> None:
        super().__init__(text, parent)
        self._on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
            event.accept()
            return
        super().mousePressEvent(event)


class RulesetToggleSwitch(QWidget):
    """Smooth pill-shaped toggle switch for binary 5e (0) vs 5.5e (1) selection."""

    valueChanged = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._value: int = 0
        self._knob_pos: float = 0.0
        self._hovered: bool = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)
        self.setObjectName("RulesetToggleSwitch")
        self.setFixedSize(54, 28)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Toggle between D&D 5e and D&D 5.5e")

    def value(self) -> int:
        return self._value

    def setValue(self, val: int) -> None:
        target = 1 if int(val) else 0
        if target == self._value:
            return
        self._value = target
        target_pos = 1.0 if target else 0.0
        self._anim.stop()
        if self.isVisible():
            self._anim.setStartValue(self._knob_pos)
            self._anim.setEndValue(target_pos)
            self._anim.start()
        else:
            self._knob_pos = target_pos
            self.update()
        self.valueChanged.emit(target)

    def toggle(self) -> None:
        self.setValue(0 if self._value else 1)

    def _on_anim_step(self, pos) -> None:
        self._knob_pos = float(pos)
        self.update()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggle()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Left:
            self.setValue(0)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Right:
            self.setValue(1)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        app = QApplication.instance()
        is_light = (
            str(app.property("_aurora_theme") or "dark").lower() == "light"
            if app is not None
            else False
        )
        t = max(0.0, min(1.0, float(self._knob_pos)))

        w = float(self.width())
        h = float(self.height())
        radius = h / 2.0

        accent = QColor("#0f766e" if is_light else "#34d399")
        track_off = QColor("#e2e8f0" if is_light else "#1b1f24")
        track_on = QColor("#ccebe4" if is_light else "#18332b")
        track_color = QColor(
            round(track_off.red() + (track_on.red() - track_off.red()) * t),
            round(track_off.green() + (track_on.green() - track_off.green()) * t),
            round(track_off.blue() + (track_on.blue() - track_off.blue()) * t),
        )
        if self._hovered or self.hasFocus():
            border_color = accent
        else:
            border_color = (
                QColor("#99d5c9" if is_light else "#245446")
                if t > 0.5
                else QColor("#cbd5e1" if is_light else "#2e343d")
            )

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Pill Track
        track_rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        painter.setBrush(track_color)
        painter.setPen(QPen(border_color, 1.5))
        painter.drawRoundedRect(track_rect, radius - 1.0, radius - 1.0)

        # Smooth Sliding Circular Knob
        inset = 3.5
        knob_d = h - 2.0 * inset
        knob_x = inset + t * (w - 2.0 * inset - knob_d)
        knob_rect = QRectF(knob_x, inset, knob_d, knob_d)

        shadow_color = QColor(0, 0, 0, 38 if is_light else 90)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow_color)
        painter.drawEllipse(knob_rect.translated(0.0, 1.0))

        painter.setBrush(accent)
        painter.setPen(QPen(QColor(255, 255, 255, 70 if is_light else 45), 1.0))
        painter.drawEllipse(knob_rect)
        painter.end()


class NewCharacterDialog(QDialog):
    """Minimal modal dialog for creating a new character: portrait, name, and 5e/5.5e slider."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Character")
        self.setMinimumWidth(360)
        self.portrait_path = ""
        self.portrait_base64 = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        # 1. Portrait (click "No Image" directly — zero extra buttons)
        self.lbl_preview = _ClickablePortraitBox(
            self._pick_portrait,
            self._clear_portrait,
            lambda: bool(self.portrait_base64 or self.portrait_path),
            self,
        )
        layout.addWidget(self.lbl_preview, 0, Qt.AlignmentFlag.AlignHCenter)

        # 2. Name input
        lbl_name = QLabel("Character Name")
        lbl_name.setObjectName("SectionHeading")
        self.txt_name = QLineEdit("New Adventurer")
        self.txt_name.setPlaceholderText("Enter character name…")
        self.txt_name.selectAll()
        layout.addWidget(lbl_name)
        layout.addWidget(self.txt_name)

        # 3. Binary 5e <-> 5.5e slider
        rs_row = QHBoxLayout()
        rs_row.setSpacing(10)
        rs_row.addStretch()
        self.lbl_rs_5e = _ClickableLabel("5e", lambda: self.set_ruleset("5e"), self)
        self.lbl_rs_5e.setObjectName("RulesetSliderLabel")
        self.sld_ruleset = RulesetToggleSwitch(self)
        self.sld_ruleset.valueChanged.connect(self._sync_ruleset_labels)
        self.lbl_rs_55e = _ClickableLabel("5.5e", lambda: self.set_ruleset("5.5e"), self)
        self.lbl_rs_55e.setObjectName("RulesetSliderLabel")
        rs_row.addWidget(self.lbl_rs_5e)
        rs_row.addWidget(self.sld_ruleset)
        rs_row.addWidget(self.lbl_rs_55e)
        rs_row.addStretch()
        layout.addLayout(rs_row)
        self._sync_ruleset_labels()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Create")
        ok_btn.setObjectName("PrimaryBtn")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ensure_widgets_fit(self)

    def _sync_ruleset_labels(self) -> None:
        is_55e = self.sld_ruleset.value() == 1
        self.lbl_rs_5e.setProperty("active", not is_55e)
        self.lbl_rs_55e.setProperty("active", is_55e)
        for lbl in (self.lbl_rs_5e, self.lbl_rs_55e):
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def _pick_portrait(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Character Portrait",
            str(get_os_downloads_dir()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)",
        )
        if not path:
            return
        self.portrait_path = path
        self.portrait_base64 = encode_portrait_file(Path(path))
        pix = pixmap_from_portrait(
            self.portrait_base64,
            self.portrait_path,
            size=116,
            rounded_radius=14.0,
        )
        if pix:
            self.lbl_preview.setText("")
            self.lbl_preview.setPixmap(pix)

    def _clear_portrait(self) -> None:
        self.portrait_path = ""
        self.portrait_base64 = ""
        self.lbl_preview.clear()
        self.lbl_preview.setText("No Image")

    def set_ruleset(self, ruleset: str) -> None:
        self.sld_ruleset.setValue(1 if str(ruleset).strip() == "5.5e" else 0)
        self._sync_ruleset_labels()

    def selected_name(self) -> str:
        return self.txt_name.text().strip() or "New Adventurer"

    def selected_ruleset(self) -> str:
        return "5.5e" if self.sld_ruleset.value() == 1 else "5e"


class DuplicateReportDialog(QDialog):
    """Displays duplicate elements detected when loading Aurora XML sources."""

    def __init__(self, duplicates: list[DuplicateEntry], parent=None) -> None:
        super().__init__(parent)
        self.duplicates = duplicates
        self.setWindowTitle(f"Duplicate Content Check ({len(duplicates)} found)")
        self.resize(860, 480)

        layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        summary = QLabel(
            f"Detected {len(duplicates)} duplicate element entries across loaded XML files. "
            "Higher-priority sources (e.g., official books over SRD) are kept automatically."
        )
        summary.setWordWrap(True)
        top_row.addWidget(summary, 1)

        self.cmb_type = QComboBox()
        self.cmb_type.addItem("All Types", "")
        for t in sorted({d.element_type for d in duplicates}):
            self.cmb_type.addItem(t, t)
        self.cmb_type.currentIndexChanged.connect(self._populate)
        top_row.addWidget(self.cmb_type)
        layout.addLayout(top_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Kind", "Type", "Name", "Kept Source", "Duplicate Source"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self._populate()
        ensure_widgets_fit(self)

    def _populate(self) -> None:
        filter_type = self.cmb_type.currentData() or ""
        rows = [
            d
            for d in self.duplicates
            if not filter_type or d.element_type == filter_type
        ]
        self.table.setRowCount(len(rows))
        for r, d in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(d.kind.upper()))
            self.table.setItem(r, 1, QTableWidgetItem(d.element_type))
            self.table.setItem(r, 2, QTableWidgetItem(d.name))
            self.table.setItem(r, 3, QTableWidgetItem(d.kept_source or "—"))
            self.table.setItem(r, 4, QTableWidgetItem(d.duplicate_source or "—"))


_ARMOR_TEMPLATES: list[tuple[str, int]] = [
    ("Magic Armor / Shield (+1)", 1),
    ("Magic Armor / Shield (+2)", 2),
    ("Magic Armor / Shield (+3)", 3),
    ("Artificer Infusion: Enhanced Defense (+1 AC)", 1),
    ("Artificer Infusion: Enhanced Defense Lv 10+ (+2 AC)", 2),
    ("Artificer Infusion: Repulsion Shield (+1 AC)", 1),
    ("Artificer Infusion: Resistant Armor", 0),
    ("Artificer Infusion: Armor of Magical Strength", 0),
    ("Adamantine Armor", 0),
    ("Mithral Armor", 0),
    ("Armor of Gleaming", 0),
    ("Cast-Off Armor", 0),
    ("Mariner's Armor", 0),
    ("Mizzium Armor", 0),
    ("Sentinel Shield", 0),
    ("Custom Enchantment / Infusion", 0),
]

_WEAPON_TEMPLATES: list[tuple[str, int]] = [
    ("Magic Weapon (+1)", 1),
    ("Magic Weapon (+2)", 2),
    ("Magic Weapon (+3)", 3),
    ("Artificer Infusion: Enhanced Weapon (+1)", 1),
    ("Artificer Infusion: Enhanced Weapon Lv 10+ (+2)", 2),
    ("Artificer Infusion: Repeating Shot (+1)", 1),
    ("Artificer Infusion: Returning Weapon (+1)", 1),
    ("Artificer Infusion: Radiant Weapon (+1)", 1),
    ("Silvered Weapon", 0),
    ("Adamantine Weapon", 0),
    ("Vicious Weapon", 0),
    ("Weapon of Warning", 0),
    ("Flame Tongue", 0),
    ("Frost Brand", 0),
    ("Moon-Touched Weapon", 0),
    ("Custom Enchantment / Infusion", 0),
]


class MagicGearDialog(QDialog):
    """Create a magic / Artificer-infused variant of any Armor, Shield, or Weapon."""

    def __init__(
        self,
        repo: ContentRepository,
        initial_element: Optional[Element] = None,
        computed: Optional[ComputedCharacter] = None,
        ruleset: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.repo = repo
        self.computed = computed
        self._ruleset = ruleset
        self._selected_base: Optional[Element] = None
        self.setWindowTitle("Create Magic / Infused Armor or Weapon")
        self.setMinimumSize(620, 480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        top_filter = QHBoxLayout()
        self.cmb_kind = QComboBox()
        self.cmb_kind.addItems(["All (Armor & Weapons)", "Armor", "Weapon"])
        if initial_element and initial_element.type in ("Armor", "Weapon"):
            self.cmb_kind.setCurrentText(initial_element.type)
        self.cmb_kind.currentIndexChanged.connect(self._refresh_base_list)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search base armor, shield, or weapon…")
        self.txt_search.textChanged.connect(self._refresh_base_list)
        self.chk_proficient_only = QCheckBox("Proficient Only")
        self.chk_proficient_only.setVisible(computed is not None)
        self.chk_proficient_only.stateChanged.connect(self._refresh_base_list)
        top_filter.addWidget(self.cmb_kind, 1)
        top_filter.addWidget(self.txt_search, 2)
        top_filter.addWidget(self.chk_proficient_only)
        layout.addLayout(top_filter)

        self.lst_base = QListWidget()
        self.lst_base.currentItemChanged.connect(self._on_base_changed)
        layout.addWidget(self.lst_base, 1)

        form = QFormLayout()
        self.cmb_template = QComboBox()
        self.cmb_template.currentIndexChanged.connect(self._on_template_changed)
        form.addRow("Magic / Infusion:", self.cmb_template)

        self.spn_bonus = QSpinBox()
        self.spn_bonus.setRange(0, 3)
        self.spn_bonus.setPrefix("+")
        self.spn_bonus.valueChanged.connect(self._update_preview_name)
        form.addRow("Magic Bonus:", self.spn_bonus)

        self.txt_name = QLineEdit()
        self.txt_name.setPlaceholderText("Resulting item name…")
        form.addRow("Item Name:", self.txt_name)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add to Inventory")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ensure_widgets_fit(self)

        self._refresh_base_list(initial_id=initial_element.id if initial_element else "")
        ensure_widgets_fit(self)

    def _refresh_base_list(self, _idx: int = 0, initial_id: str = "") -> None:
        q = self.txt_search.text().strip()
        kind = self.cmb_kind.currentText()
        types = ["Armor", "Weapon"] if kind.startswith("All") else [kind]
        items = self.repo.search(q, types, ruleset=self._ruleset or None)
        if self.computed is not None and self.chk_proficient_only.isChecked():
            items = [e for e in items if is_equipment_proficient(e, self.computed, self.repo) is True]
        items.sort(key=lambda e: (e.type, e.name.lower()))
        self.lst_base.clear()
        target_row = 0
        for i, el in enumerate(items[:400]):
            it = QListWidgetItem(f"[{el.type}] {el.name}")
            it.setData(Qt.ItemDataRole.UserRole, el.id)
            self.lst_base.addItem(it)
            if initial_id and el.id == initial_id:
                target_row = i
        if self.lst_base.count() > 0:
            self.lst_base.setCurrentRow(target_row)

    def _on_base_changed(self, current: Optional[QListWidgetItem]) -> None:
        if current is None:
            self._selected_base = None
            return
        eid = current.data(Qt.ItemDataRole.UserRole) or ""
        self._selected_base = self.repo.get(eid)
        if self._selected_base is None:
            return
        templates = _ARMOR_TEMPLATES if self._selected_base.type == "Armor" else _WEAPON_TEMPLATES
        self.cmb_template.blockSignals(True)
        self.cmb_template.clear()
        for label, bonus in templates:
            self.cmb_template.addItem(label, bonus)
        self.cmb_template.blockSignals(False)
        self._on_template_changed(0)

    def _on_template_changed(self, _idx: int) -> None:
        bonus = self.cmb_template.currentData()
        if bonus is not None:
            self.spn_bonus.blockSignals(True)
            self.spn_bonus.setValue(int(bonus))
            self.spn_bonus.blockSignals(False)
        self._update_preview_name()

    def _update_preview_name(self) -> None:
        if self._selected_base is None:
            return
        base_name = self._selected_base.name
        tpl_label = self.cmb_template.currentText()
        bonus = self.spn_bonus.value()
        short = tpl_label.replace("Artificer Infusion: ", "").split("(")[0].strip()
        if short in ("Magic Armor / Shield", "Magic Weapon"):
            self.txt_name.setText(f"{base_name} (+{bonus})" if bonus > 0 else base_name)
        elif short == "Custom Enchantment / Infusion":
            self.txt_name.setText(f"Magic {base_name} (+{bonus})" if bonus > 0 else f"Magic {base_name}")
        else:
            suffix = f" +{bonus}" if bonus > 0 else ""
            self.txt_name.setText(f"{base_name} ({short}{suffix})")

    def build_inventory_item(self) -> Optional[InventoryItem]:
        if self._selected_base is None:
            return None
        el = self._selected_base
        name = self.txt_name.text().strip() or el.name
        return InventoryItem(
            element_id=el.id,
            name=name,
            quantity=1,
            equipped=True,
            weight=parse_weight_lb(el),
            category=el.type,
            magic_bonus=self.spn_bonus.value(),
            enchantment=self.cmb_template.currentText(),
        )


RULE_OVERRIDE_SPECS: list[tuple[str, str, str]] = [
    (
        "allow_extra_spells",
        "Allow Extra / Off-List Spells",
        "Ignore class/subclass spell lists, max spell level, and known/prepared limits.",
    ),
    (
        "allow_all_animal_forms",
        "Allow All Animal Forms / Wild Shape Forms",
        "Ignore Druid level, CR, swim/fly speed, and known-form restrictions.",
    ),
    (
        "override_multiclass_prereqs",
        "Ignore Multiclassing Ability Prerequisites",
        "Allow multiclassing into or out of any class regardless of ability scores.",
    ),
    (
        "override_weapon_mastery",
        "Override 5.5e Weapon Mastery Limits",
        "Allow any class to assign any number of Weapon Masteries.",
    ),
    (
        "override_55e_subclass_level",
        "Allow Early Subclass Selection in 5.5e (Lv 1–2)",
        "Keep legacy level 1–2 subclass choices instead of standardizing to level 3.",
    ),
    (
        "override_asi_cap",
        "Allow Ability Scores Above 20",
        "Bypass the standard ability score cap of 20 during character customization.",
    ),
    (
        "override_point_buy",
        "Override Point Buy Limit (27 pts / 8–15 Base Scores)",
        "Allow rolled or custom base ability scores outside the standard 27-point Point Buy budget.",
    ),
    (
        "override_proficiencies",
        "Enable Manual Proficiency Overrides",
        "Manually toggle Saving Throw / Skill proficiencies, Expertise, and add custom Armor/Weapon/Tool proficiencies.",
    ),
    (
        "override_heavy_weapon_req",
        "Ignore 5.5e Heavy Weapon STR/DEX 13 Requirement",
        "Suppress warnings/restrictions when wielding Heavy weapons below 13 STR/DEX.",
    ),
    (
        "override_companion_limits",
        "Allow All Companion Templates",
        "Attach any companion (Beast, Steel Defender, Drake, Steed, Familiar) regardless of class.",
    ),
]


class RuleOverridesDialog(QDialog):
    """Centralized manual rule overrides dialog for the active character."""

    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manual Rule Overrides")
        self.setMinimumWidth(560)
        self._checkboxes: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            "Enable manual overrides to relax D&D 5e / 5.5e restrictions for this character "
            "(homebrew campaigns, magic items, or DM rulings)."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grp = QGroupBox("Character Rule Overrides")
        gl = QVBoxLayout(grp)
        gl.setSpacing(8)
        for key, label, desc in RULE_OVERRIDE_SPECS:
            chk = QCheckBox(label)
            chk.setChecked(state.has_override(key))
            chk.setStyleSheet("font-weight:bold;")
            hint = QLabel(desc)
            hint.setObjectName("MutedText")
            hint.setWordWrap(True)
            hint.setContentsMargins(22, 0, 0, 4)
            gl.addWidget(chk)
            gl.addWidget(hint)
            self._checkboxes[key] = chk
        layout.addWidget(grp)

        quick_row = QHBoxLayout()
        btn_all = QPushButton("Enable All")
        btn_all.clicked.connect(lambda: self._set_all(True))
        btn_none = QPushButton("Reset All to Rules-Legal")
        btn_none.clicked.connect(lambda: self._set_all(False))
        quick_row.addWidget(btn_all)
        quick_row.addWidget(btn_none)
        quick_row.addStretch()
        layout.addLayout(quick_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.ensurePolished()
        ensure_widgets_fit(self)
        self.adjustSize()
        self.setMinimumWidth(max(560, self.sizeHint().width() + 12))

    def _set_all(self, val: bool) -> None:
        for chk in self._checkboxes.values():
            chk.setChecked(val)

    def selected_overrides(self) -> dict[str, bool]:
        return {k: chk.isChecked() for k, chk in self._checkboxes.items()}


class CustomAnimalFormDialog(QDialog):
    """Dialog to create or edit a custom Animal / Wild Shape / Polymorph form."""

    def __init__(
        self,
        initial_form: Optional[AnimalForm] = None,
        existing_ids: Optional[set[str]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._initial_form = initial_form
        self._existing_ids = set(existing_ids or set())
        self.setWindowTitle(
            f"Edit Custom Animal Form — {initial_form.name}"
            if initial_form
            else "Create Custom Animal Form"
        )
        self.setMinimumSize(520, 620)

        layout = QVBoxLayout(self)
        form_l = QFormLayout()

        self.txt_name = QLineEdit(initial_form.name if initial_form else "")
        self.txt_name.setPlaceholderText("e.g. Frost Wolf, Giant Badger (Moon), Winter Stag…")
        form_l.addRow("Form Name:", self.txt_name)

        self.cmb_category = QComboBox()
        for cat in ("Beast", "Elemental", "Monstrosity", "Fey", "Custom"):
            self.cmb_category.addItem(cat, cat)
        if initial_form:
            idx = self.cmb_category.findData(initial_form.category)
            if idx >= 0:
                self.cmb_category.setCurrentIndex(idx)
        form_l.addRow("Category:", self.cmb_category)

        self.txt_creature_type = QLineEdit(initial_form.creature_type if initial_form else "Beast")
        form_l.addRow("Creature Type:", self.txt_creature_type)

        row_sz_cr = QHBoxLayout()
        self.cmb_size = QComboBox()
        for sz in ("Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"):
            self.cmb_size.addItem(sz, sz)
        self.cmb_size.setCurrentText(initial_form.size if initial_form else "Medium")
        self.cmb_cr = QComboBox()
        self.cmb_cr.setEditable(True)
        for cr_opt in ("0", "1/8", "1/4", "1/2", *(str(i) for i in range(1, 21))):
            self.cmb_cr.addItem(cr_opt)
        self.cmb_cr.setCurrentText(initial_form.cr_label if initial_form else "1/4")
        row_sz_cr.addWidget(self.cmb_size, 1)
        row_sz_cr.addWidget(QLabel("CR:"))
        row_sz_cr.addWidget(self.cmb_cr, 1)
        form_l.addRow("Size / CR:", row_sz_cr)

        row_def = QHBoxLayout()
        self.spn_ac = QSpinBox()
        self.spn_ac.setRange(1, 30)
        self.spn_ac.setValue(initial_form.ac if initial_form else 13)
        self.spn_hp = QSpinBox()
        self.spn_hp.setRange(1, 999)
        self.spn_hp.setValue(initial_form.hp if initial_form else 15)
        row_def.addWidget(QLabel("AC:"))
        row_def.addWidget(self.spn_ac)
        row_def.addWidget(QLabel("HP:"))
        row_def.addWidget(self.spn_hp)
        row_def.addStretch()
        form_l.addRow("Armor & HP:", row_def)

        row_spd = QHBoxLayout()
        self.spn_walk = QSpinBox()
        self.spn_walk.setRange(0, 200)
        self.spn_walk.setSingleStep(5)
        self.spn_walk.setValue(initial_form.walk_speed if initial_form else 40)
        self.spn_swim = QSpinBox()
        self.spn_swim.setRange(0, 200)
        self.spn_swim.setSingleStep(5)
        self.spn_swim.setValue(initial_form.swim_speed if initial_form else 0)
        self.spn_fly = QSpinBox()
        self.spn_fly.setRange(0, 200)
        self.spn_fly.setSingleStep(5)
        self.spn_fly.setValue(initial_form.fly_speed if initial_form else 0)
        row_spd.addWidget(QLabel("Walk:"))
        row_spd.addWidget(self.spn_walk)
        row_spd.addWidget(QLabel("Swim:"))
        row_spd.addWidget(self.spn_swim)
        row_spd.addWidget(QLabel("Fly:"))
        row_spd.addWidget(self.spn_fly)
        form_l.addRow("Speeds (ft.):", row_spd)

        self.txt_speed = QLineEdit(initial_form.speed if initial_form else "")
        self.txt_speed.setPlaceholderText("Optional speed override (e.g. 40 ft., climb 30 ft.) — auto-built if blank")
        form_l.addRow("Speed Display:", self.txt_speed)

        self.txt_senses = QLineEdit(initial_form.senses if initial_form else "Darkvision 60 ft., PP 12")
        form_l.addRow("Senses:", self.txt_senses)
        layout.addLayout(form_l)

        ab_box = QGroupBox("Ability Scores")
        ab_grid = QGridLayout(ab_box)
        self.ab_spins: dict[str, QSpinBox] = {}
        defaults = initial_form.abilities if initial_form else {
            "strength": 14,
            "dexterity": 14,
            "constitution": 12,
            "intelligence": 3,
            "wisdom": 12,
            "charisma": 6,
        }
        for idx, ab in enumerate(ABILITIES):
            r, c = divmod(idx, 3)
            spn = QSpinBox()
            spn.setRange(1, 30)
            spn.setValue(int(defaults.get(ab, 10)))
            ab_grid.addWidget(QLabel(f"{ABILITY_ABBR[ab]}:"), r, c * 2)
            ab_grid.addWidget(spn, r, c * 2 + 1)
            self.ab_spins[ab] = spn
        layout.addWidget(ab_box)

        layout.addWidget(QLabel("Traits (one per line):"))
        self.txt_traits = QPlainTextEdit()
        self.txt_traits.setMaximumHeight(80)
        self.txt_traits.setPlaceholderText("Pack Tactics: Advantage on attack rolls while an ally is within 5 ft.\nKeen Smell")
        if initial_form and initial_form.traits:
            self.txt_traits.setPlainText("\n".join(initial_form.traits))
        layout.addWidget(self.txt_traits)

        layout.addWidget(QLabel("Actions (one per line):"))
        self.txt_actions = QPlainTextEdit()
        self.txt_actions.setMaximumHeight(90)
        self.txt_actions.setPlaceholderText("Bite (+5 to hit, 2d6+3 piercing)\nClaws (+5 to hit, 1d8+3 slashing)")
        if initial_form and initial_form.actions:
            self.txt_actions.setPlainText("\n".join(initial_form.actions))
        layout.addWidget(self.txt_actions)

        self.chk_add_known = QCheckBox("Add directly to Known / Saved Forms")
        self.chk_add_known.setChecked(True)
        layout.addWidget(self.chk_add_known)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ensure_widgets_fit(self)

    def _on_accept(self) -> None:
        if not self.txt_name.text().strip():
            QMessageBox.warning(self, "Missing Name", "Please enter a name for the custom animal form.")
            return
        self.accept()

    def build_animal_form(self) -> AnimalForm:
        import re as _re

        name = self.txt_name.text().strip() or "Custom Animal Form"
        if self._initial_form is not None:
            fid = self._initial_form.id
        else:
            slug = _re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "form"
            base_id = f"custom_{slug}"
            fid = base_id
            idx = 2
            while fid in self._existing_ids:
                fid = f"{base_id}_{idx}"
                idx += 1

        cr_label = self.cmb_cr.currentText().strip() or "0"
        walk = self.spn_walk.value()
        swim = self.spn_swim.value()
        fly = self.spn_fly.value()
        speed_txt = self.txt_speed.text().strip()
        if not speed_txt:
            parts = [f"{walk} ft."]
            if swim > 0:
                parts.append(f"swim {swim} ft.")
            if fly > 0:
                parts.append(f"fly {fly} ft.")
            speed_txt = ", ".join(parts)

        traits = [ln.strip() for ln in self.txt_traits.toPlainText().splitlines() if ln.strip()]
        actions = [ln.strip() for ln in self.txt_actions.toPlainText().splitlines() if ln.strip()]
        return AnimalForm(
            id=fid,
            name=name,
            cr=parse_cr_label(cr_label),
            cr_label=cr_label,
            size=self.cmb_size.currentText() or "Medium",
            creature_type=self.txt_creature_type.text().strip() or "Beast",
            ac=self.spn_ac.value(),
            hp=self.spn_hp.value(),
            speed=speed_txt,
            walk_speed=walk,
            swim_speed=swim,
            fly_speed=fly,
            abilities={ab: spn.value() for ab, spn in self.ab_spins.items()},
            senses=self.txt_senses.text().strip() or "PP 10",
            traits=traits,
            actions=actions,
            category=self.cmb_category.currentData() or "Beast",
        )


class CustomItemDialog(QDialog):
    """Create or edit an inventory item with container, weight, charges, and notes (1.C)."""

    def __init__(
        self,
        containers: list[dict],
        initial_item: Optional[InventoryItem] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._initial = initial_item
        self.setWindowTitle("Edit Inventory Item" if initial_item else "Add Custom Item")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.txt_name = QLineEdit(initial_item.name if initial_item else "")
        self.txt_name.setPlaceholderText("e.g. Healing Potion, Rope (Silk, 50 ft), Cloak of Billowing")
        form.addRow("Item Name:", self.txt_name)

        self.cmb_cat = QComboBox()
        for cat in ("Item", "Weapon", "Armor", "Magic Item", "Consumable", "Tool", "Treasure"):
            self.cmb_cat.addItem(cat, cat)
        if initial_item and initial_item.category:
            idx = self.cmb_cat.findText(initial_item.category)
            if idx >= 0:
                self.cmb_cat.setCurrentIndex(idx)
            else:
                self.cmb_cat.addItem(initial_item.category, initial_item.category)
                self.cmb_cat.setCurrentText(initial_item.category)
        form.addRow("Category:", self.cmb_cat)

        row_qw = QHBoxLayout()
        self.spn_qty = QSpinBox()
        self.spn_qty.setRange(1, 9999)
        self.spn_qty.setValue(initial_item.quantity if initial_item else 1)
        self.spn_weight = QDoubleSpinBox()
        self.spn_weight.setRange(0.0, 10000.0)
        self.spn_weight.setDecimals(2)
        self.spn_weight.setSuffix(" lb")
        self.spn_weight.setValue(initial_item.weight if initial_item else 1.0)
        row_qw.addWidget(QLabel("Qty:"))
        row_qw.addWidget(self.spn_qty)
        row_qw.addWidget(QLabel("Unit Weight:"))
        row_qw.addWidget(self.spn_weight)
        form.addRow("Quantity / Weight:", row_qw)

        self.cmb_container = QComboBox()
        for c in containers:
            cname = str(c.get("name") or "").strip()
            if cname:
                self.cmb_container.addItem(cname, cname)
        if initial_item and initial_item.container:
            if self.cmb_container.findText(initial_item.container) < 0:
                self.cmb_container.addItem(initial_item.container, initial_item.container)
            self.cmb_container.setCurrentText(initial_item.container)
        form.addRow("Container:", self.cmb_container)

        self.chk_ignore_weight = QCheckBox("Ignore item weight (e.g. stored elsewhere / extradimensional)")
        self.chk_ignore_weight.setChecked(bool(initial_item.ignore_weight) if initial_item else False)
        form.addRow(self.chk_ignore_weight)

        row_mag = QHBoxLayout()
        self.spn_bonus = QSpinBox()
        self.spn_bonus.setRange(0, 5)
        self.spn_bonus.setPrefix("+")
        self.spn_bonus.setValue(initial_item.magic_bonus if initial_item else 0)
        self.txt_enchant = QLineEdit(initial_item.enchantment if initial_item else "")
        self.txt_enchant.setPlaceholderText("Optional enchantment / property")
        row_mag.addWidget(self.spn_bonus)
        row_mag.addWidget(self.txt_enchant, 1)
        form.addRow("Magic Bonus:", row_mag)

        row_chg = QHBoxLayout()
        self.spn_charges = QSpinBox()
        self.spn_charges.setRange(0, 999)
        self.spn_charges.setValue(initial_item.charges if initial_item else 0)
        self.spn_max_charges = QSpinBox()
        self.spn_max_charges.setRange(0, 999)
        self.spn_max_charges.setValue(initial_item.max_charges if initial_item else 0)
        row_chg.addWidget(QLabel("Current:"))
        row_chg.addWidget(self.spn_charges)
        row_chg.addWidget(QLabel("Max:"))
        row_chg.addWidget(self.spn_max_charges)
        form.addRow("Charges:", row_chg)

        self.txt_notes = QPlainTextEdit(initial_item.notes if initial_item else "")
        self.txt_notes.setMaximumHeight(76)
        self.txt_notes.setPlaceholderText("Item notes, activation conditions, etc.")
        form.addRow("Notes:", self.txt_notes)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ensure_widgets_fit(self)

    def _on_accept(self) -> None:
        if not self.txt_name.text().strip():
            QMessageBox.warning(self, "Missing Name", "Please enter an item name.")
            return
        self.accept()

    def build_item(self) -> InventoryItem:
        base = self._initial
        return InventoryItem(
            element_id=base.element_id if base else "",
            name=self.txt_name.text().strip(),
            quantity=self.spn_qty.value(),
            equipped=base.equipped if base else False,
            weight=float(self.spn_weight.value()),
            category=self.cmb_cat.currentText(),
            magic_bonus=self.spn_bonus.value(),
            enchantment=self.txt_enchant.text().strip(),
            attuned=base.attuned if base else False,
            container=self.cmb_container.currentText() or "On Person",
            ignore_weight=self.chk_ignore_weight.isChecked(),
            notes=self.txt_notes.toPlainText().strip(),
            charges=self.spn_charges.value(),
            max_charges=self.spn_max_charges.value(),
            custom=base.custom if base else True,
        )


class ManageContainersDialog(QDialog):
    """Manage storage containers (Backpack, Bag of Holding, Mount, Camp Storage) (1.C)."""

    def __init__(self, state: CharacterState, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manage Storage Containers")
        self.setMinimumSize(500, 360)
        self._containers = [dict(c) for c in get_character_containers(state)]

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Configure containers and whether their contents count toward carried weight:"))

        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(["Container Name", "Weightless", "Notes"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(1, 90)
        self.tbl.verticalHeader().setVisible(False)
        layout.addWidget(self.tbl, 1)

        add_row = QHBoxLayout()
        self.txt_new_name = QLineEdit()
        self.txt_new_name.setPlaceholderText("New container name (e.g. Cart, Saddlebags, Camp Chest)…")
        self.chk_new_weightless = QCheckBox("Ignore Weight")
        app = QApplication.instance()
        theme = str(app.property("_aurora_theme") or "dark") if app is not None else "dark"
        btn_add = QPushButton("Add")
        apply_button_icon(btn_add, "plus", theme=theme, size=14)
        btn_add.clicked.connect(self._add_container)
        btn_rem = QPushButton("Remove Selected")
        btn_rem.clicked.connect(self._remove_selected)
        add_row.addWidget(self.txt_new_name, 1)
        add_row.addWidget(self.chk_new_weightless)
        add_row.addWidget(btn_add)
        add_row.addWidget(btn_rem)
        layout.addLayout(add_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh_table()
        ensure_widgets_fit(self)

    def _refresh_table(self) -> None:
        self.tbl.setRowCount(len(self._containers))
        vh = self.tbl.verticalHeader()
        vh.setMinimumSectionSize(36)
        vh.setDefaultSectionSize(36)
        for r, c in enumerate(self._containers):
            self.tbl.setItem(r, 0, QTableWidgetItem(str(c.get("name") or "")))
            chk = QCheckBox()
            chk.setChecked(bool(c.get("ignore_weight", False)))
            chk.stateChanged.connect(lambda st, idx=r: self._toggle_weightless(idx, st))
            self.tbl.setCellWidget(r, 1, chk)
            self.tbl.setItem(r, 2, QTableWidgetItem(str(c.get("notes") or "")))
            self.tbl.setRowHeight(r, 36)

    def _toggle_weightless(self, idx: int, st: int) -> None:
        if 0 <= idx < len(self._containers):
            self._containers[idx]["ignore_weight"] = bool(st)

    def _add_container(self) -> None:
        name = self.txt_new_name.text().strip()
        if not name:
            return
        if any(str(c.get("name") or "").lower() == name.lower() for c in self._containers):
            return
        self._containers.append(
            {
                "name": name,
                "ignore_weight": self.chk_new_weightless.isChecked(),
                "notes": "Custom container",
            }
        )
        self.txt_new_name.clear()
        self._refresh_table()

    def _remove_selected(self) -> None:
        r = self.tbl.currentRow()
        if 0 <= r < len(self._containers):
            if str(self._containers[r].get("name") or "").lower() == "on person":
                return
            self._containers.pop(r)
            self._refresh_table()

    def containers(self) -> list[dict]:
        out: list[dict] = []
        for r in range(self.tbl.rowCount()):
            name_it = self.tbl.item(r, 0)
            notes_it = self.tbl.item(r, 2)
            cname = (name_it.text() if name_it else "").strip()
            if not cname:
                continue
            out.append(
                {
                    "name": cname,
                    "ignore_weight": bool(self._containers[r].get("ignore_weight", False)),
                    "notes": (notes_it.text() if notes_it else "").strip(),
                }
            )
        return out


class StartingEquipmentDialog(QDialog):
    """Apply standard Class & Background starting equipment or rolled starting gold (1.C)."""

    def __init__(self, state: CharacterState, repo: ContentRepository, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.repo = repo
        self.setWindowTitle("Starting Equipment && Wealth")
        self.setMinimumSize(480, 380)

        cls_el = repo.get(state.class_id)
        bg_el = repo.get(state.background_id)
        self._class_name = cls_el.name if cls_el else ""
        self._bg_name = bg_el.name if bg_el else ""
        self._items, self._bg_gold = build_starting_equipment(self._class_name, self._bg_name, repo)
        self._rolled_gold = roll_starting_gold(self._class_name)

        layout = QVBoxLayout(self)
        hdr = QLabel(
            f"<b>Class:</b> {self._class_name or 'None'}  •  <b>Background:</b> {self._bg_name or 'None'}"
        )
        layout.addWidget(hdr)

        self.rad_pkg = QRadioButton(f"Standard Equipment Package ({len(self._items)} items + {self._bg_gold} gp)")
        self.rad_gold = QRadioButton(f"Starting Gold Only ({self._rolled_gold} gp)")
        self.rad_pkg.setChecked(True)
        layout.addWidget(self.rad_pkg)

        self.lst_preview = QListWidget()
        for it in self._items:
            self.lst_preview.addItem(f"{it.name} ×{it.quantity} ({it.container})")
        layout.addWidget(self.lst_preview, 1)

        gold_row = QHBoxLayout()
        gold_row.addWidget(self.rad_gold, 1)
        btn_reroll = QPushButton("Re-roll Gold")
        btn_reroll.clicked.connect(self._reroll_gold)
        gold_row.addWidget(btn_reroll)
        layout.addLayout(gold_row)

        self.chk_replace = QCheckBox("Replace existing inventory items (uncheck to append)")
        self.chk_replace.setChecked(False)
        layout.addWidget(self.chk_replace)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply to Character")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        ensure_widgets_fit(self)

    def _reroll_gold(self) -> None:
        self._rolled_gold = roll_starting_gold(self._class_name)
        self.rad_gold.setText(f"Starting Gold Only ({self._rolled_gold} gp)")

    def selected_result(self) -> tuple[list[InventoryItem], int, bool]:
        if self.rad_gold.isChecked():
            return [], self._rolled_gold, self.chk_replace.isChecked()
        return list(self._items), self._bg_gold, self.chk_replace.isChecked()


class SpellSwapDialog(QDialog):
    """Swap an existing known spell for another eligible spell of up to the same caster level (2.4)."""

    def __init__(
        self,
        old_spell: Element,
        candidates: list[Element],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._candidates = candidates
        self.setWindowTitle(f"Swap Spell — {old_spell.name}")
        self.setMinimumSize(460, 420)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                f"Replace <b>{old_spell.name}</b> (Level {old_spell.setters.get('level', '0')}) with:"
            )
        )
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Filter replacement spells…")
        self.txt_search.textChanged.connect(self._refresh)
        layout.addWidget(self.txt_search)

        self.lst = QListWidget()
        self.lst.itemDoubleClicked.connect(lambda _it: self.accept())
        layout.addWidget(self.lst, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Swap Spell")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()
        ensure_widgets_fit(self)

    def _refresh(self) -> None:
        q = self.txt_search.text().strip().lower()
        self.lst.clear()
        for sp in self._candidates:
            if q and q not in sp.name.lower():
                continue
            lvl = sp.setters.get("level", "0")
            lbl = f"{sp.name} ({'Cantrip' if lvl == '0' else f'Lv {lvl}'})"
            it = QListWidgetItem(lbl)
            it.setData(Qt.ItemDataRole.UserRole, sp.id)
            self.lst.addItem(it)
        if self.lst.count() > 0:
            self.lst.setCurrentRow(0)

    def selected_spell_id(self) -> str:
        cur = self.lst.currentItem()
        return str(cur.data(Qt.ItemDataRole.UserRole) or "") if cur else ""


class CurrencyConverterDialog(QDialog):
    """Convert coins or consolidate up using the configured Settings conversion rates."""

    def __init__(
        self,
        currency: dict[str, int],
        rates: Optional[dict[str, int]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        from ..config import normalize_currency_rates
        from ..equipment import coin_values_in_cp, consolidate_currency, convert_currency, currency_total_gp

        self._normalize = normalize_currency_rates
        self._coin_vals = coin_values_in_cp
        self._consolidate = consolidate_currency
        self._convert = convert_currency
        self._total_gp = currency_total_gp

        self._rates = normalize_currency_rates(rates)
        self._currency = {
            coin: max(0, int(currency.get(coin, 0))) for coin in ("cp", "sp", "ep", "gp", "pp")
        }
        self.setWindowTitle("Currency Converter")
        self.setMinimumWidth(440)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        self.lbl_balances = QLabel("")
        self.lbl_balances.setObjectName("AccentText")
        self.lbl_balances.setWordWrap(True)
        lay.addWidget(self.lbl_balances)

        rate_txt = (
            f"Active Rates (Settings): 1 SP = {self._rates['cp_per_sp']} CP • "
            f"1 GP = {self._rates['sp_per_gp']} SP • "
            f"1 GP = {self._rates['ep_per_gp']} EP • "
            f"1 PP = {self._rates['gp_per_pp']} GP"
        )
        lbl_rates = QLabel(rate_txt)
        lbl_rates.setObjectName("MutedText")
        lbl_rates.setWordWrap(True)
        lay.addWidget(lbl_rates)

        conv_row = QHBoxLayout()
        conv_row.setSpacing(6)
        self.spn_amount = QSpinBox()
        self.spn_amount.setRange(1, 999999)
        self.spn_amount.setValue(10)
        self.spn_amount.valueChanged.connect(self._update_preview)

        self.cmb_from = QComboBox()
        self.cmb_from.addItems(["CP", "SP", "EP", "GP", "PP"])
        self.cmb_from.setCurrentText("SP")
        self.cmb_from.currentIndexChanged.connect(self._update_preview)

        self.cmb_to = QComboBox()
        self.cmb_to.addItems(["CP", "SP", "EP", "GP", "PP"])
        self.cmb_to.setCurrentText("GP")
        self.cmb_to.currentIndexChanged.connect(self._update_preview)

        self.btn_convert = QPushButton("Convert")
        self.btn_convert.setObjectName("PrimaryBtn")
        self.btn_convert.clicked.connect(self._do_convert)
        conv_row.addWidget(self.spn_amount)
        conv_row.addWidget(self.cmb_from)
        conv_row.addWidget(QLabel("→"))
        conv_row.addWidget(self.cmb_to)
        conv_row.addWidget(self.btn_convert)
        lay.addLayout(conv_row)

        self.lbl_preview = QLabel("")
        self.lbl_preview.setWordWrap(True)
        lay.addWidget(self.lbl_preview)

        cons_row = QHBoxLayout()
        self.chk_keep_ep = QCheckBox("Keep EP")
        self.btn_consolidate = QPushButton("Consolidate Up (Larger Coins)")
        self.btn_consolidate.clicked.connect(self._do_consolidate)
        cons_row.addWidget(self.chk_keep_ep)
        cons_row.addWidget(self.btn_consolidate, 1)
        lay.addLayout(cons_row)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Apply")
            ok_btn.setObjectName("PrimaryBtn")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._refresh_balances()
        self._update_preview()
        ensure_widgets_fit(self)

    def _refresh_balances(self) -> None:
        parts = [f"{self._currency[c]} {c.upper()}" for c in ("pp", "gp", "ep", "sp", "cp")]
        tot = self._total_gp(self._currency, rates=self._rates)
        self.lbl_balances.setText(f"Current: {' • '.join(parts)}  (Total ≈ {tot:.2f} GP)")

    def _update_preview(self) -> None:
        fc = self.cmb_from.currentText().lower()
        tc = self.cmb_to.currentText().lower()
        amt = self.spn_amount.value()
        vals = self._coin_vals(self._rates)
        if fc == tc:
            self.lbl_preview.setText("Choose two different coin types.")
            return
        total_cp = amt * vals[fc]
        gained = total_cp // vals[tc]
        rem_cp = total_cp % vals[tc]
        if gained <= 0:
            needed = (vals[tc] + vals[fc] - 1) // vals[fc]
            self.lbl_preview.setText(
                f"Need at least {needed} {fc.upper()} for 1 {tc.upper()}."
            )
        else:
            rem_s = f" (+ {rem_cp} cp remainder)" if rem_cp else ""
            self.lbl_preview.setText(
                f"Preview: {amt} {fc.upper()} → {gained} {tc.upper()}{rem_s}"
            )

    def _do_convert(self) -> None:
        ok, new_cur, msg = self._convert(
            self._currency,
            self.cmb_from.currentText().lower(),
            self.cmb_to.currentText().lower(),
            self.spn_amount.value(),
            rates=self._rates,
        )
        self.lbl_status.setText(msg)
        if ok:
            self._currency = new_cur
            self._refresh_balances()
            self._update_preview()

    def _do_consolidate(self) -> None:
        self._currency = self._consolidate(
            self._currency,
            rates=self._rates,
            keep_ep=self.chk_keep_ep.isChecked(),
        )
        self._refresh_balances()
        self._update_preview()
        self.lbl_status.setText("Consolidated coins into larger denominations.")

    def updated_currency(self) -> dict[str, int]:
        return dict(self._currency)
