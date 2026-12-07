"""Cross-platform UI helpers (wheel-scroll forwarding and bounded ComboBox popups)."""

from __future__ import annotations

import contextlib
from typing import Iterable, Iterator, Optional

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QToolButton,
    QWidget,
)


from .icons import style_dialog_button_boxes


_STYLE_EVENTS = frozenset(
    (
        QEvent.Type.Polish,
        QEvent.Type.Show,
        QEvent.Type.StyleChange,
        QEvent.Type.EnabledChange,
    )
)
_WHEEL_EVENT = QEvent.Type.Wheel
_ENABLED_EVENT = QEvent.Type.EnabledChange
_HANDLED_EVENTS = _STYLE_EVENTS | frozenset((_WHEEL_EVENT,))


class _NoWheelScrollFilter(QObject):
    """Prevent hovered QComboBox / QAbstractSpinBox widgets from stealing scroll-wheel events."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._suspend_depth = 0
        self._app = parent if isinstance(parent, QApplication) else QApplication.instance()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # type: ignore[override]
        et = event.type()
        if self._suspend_depth > 0 and et != _WHEEL_EVENT:
            return False
        if et not in _HANDLED_EVENTS:
            return False

        if et != _WHEEL_EVENT:
            if isinstance(obj, QAbstractSpinBox):
                if et != _ENABLED_EVENT:
                    app = self._app or QApplication.instance()
                    scale = float(app.property("_aurora_ui_scale") or 1.0) if app is not None else 1.0
                    configure_spinbox_margins(obj, scale)
            elif isinstance(obj, (QPushButton, QToolButton)):
                configure_button_cursor(obj)
            return False

        if not isinstance(event, QWheelEvent):
            return False

        target: Optional[QWidget] = obj if isinstance(obj, QWidget) else None
        # Walk up if the wheel event lands on a QSpinBox's internal QLineEdit
        if target is not None and not isinstance(target, (QComboBox, QAbstractSpinBox)):
            parent = target.parentWidget()
            if isinstance(parent, (QComboBox, QAbstractSpinBox)):
                target = parent

        if isinstance(target, (QComboBox, QAbstractSpinBox)):
            if isinstance(target, QComboBox) and target.view().isVisible():
                return False

            scroll_area = self._find_ancestor_scroll_area(target)
            if scroll_area is not None:
                vp = scroll_area.viewport()
                local_pos = vp.mapFromGlobal(event.globalPosition().toPoint())
                forwarded = QWheelEvent(
                    local_pos,
                    event.globalPosition(),
                    event.pixelDelta(),
                    event.angleDelta(),
                    event.buttons(),
                    event.modifiers(),
                    event.phase(),
                    event.inverted(),
                    event.source(),
                )
                QApplication.sendEvent(vp, forwarded)
                event.accept()
                return True

            if not target.hasFocus():
                event.ignore()
                return True
        return False

    @staticmethod
    def _find_ancestor_scroll_area(widget: QWidget) -> Optional[QAbstractScrollArea]:
        cur = widget.parentWidget()
        while cur is not None:
            if isinstance(cur, QAbstractScrollArea):
                sb = cur.verticalScrollBar()
                if sb is not None and (sb.maximum() > sb.minimum() or cur.metaObject().className() == "QScrollArea"):
                    return cur
            cur = cur.parentWidget()
        return None


def install_global_wheel_filter(app: Optional[QApplication]) -> None:
    """Idempotently install the global wheel-scroll filter on the QApplication."""
    if app is None:
        return
    if app.property("_aurora_wheel_filter") is not None:
        return
    flt = _NoWheelScrollFilter(app)
    app.installEventFilter(flt)
    app.setProperty("_aurora_wheel_filter", flt)


@contextlib.contextmanager
def suspend_style_events(app: Optional[QApplication]) -> Iterator[None]:
    """Temporarily pause Polish/Show/StyleChange hooks in the global filter during bulk QSS updates."""
    flt = app.property("_aurora_wheel_filter") if app is not None else None
    if isinstance(flt, _NoWheelScrollFilter):
        flt._suspend_depth += 1
    try:
        yield
    finally:
        if isinstance(flt, _NoWheelScrollFilter):
            flt._suspend_depth = max(0, flt._suspend_depth - 1)


def apply_widget_stylesheet(widget: QWidget, stylesheet: str) -> None:
    """Apply a Qt stylesheet while suspending style-event filter overhead."""
    with suspend_style_events(QApplication.instance()):
        widget.setStyleSheet(stylesheet)


class _PopupWidthFilter(QObject):
    """Ensure QComboBox popup views widen cleanly so dropdown items never elide with '...'."""

    def __init__(self, combo: QComboBox, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._combo = combo

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.Show:
            view = self._combo.view()
            if view is not None:
                needed = max(self._combo.width(), view.sizeHintForColumn(0) + 36)
                screen = self._combo.screen() or QApplication.primaryScreen()
                if screen is not None:
                    max_w = max(self._combo.width(), screen.availableGeometry().width() - 40)
                    needed = min(needed, max_w)
                view.setMinimumWidth(needed)
        return False


def configure_dropdown_combo(cmb: QComboBox, max_visible: int = 14) -> None:
    """Keep long QComboBox dropdowns bounded on-screen, non-eliding, and wheel-safe."""
    cmb.setMaxVisibleItems(max_visible)
    cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
    cmb.setMinimumContentsLength(0)
    if cmb.objectName() == "ScaleStageCombo":
        cmb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    else:
        cmb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cmb.setMinimumWidth(0)
    cmb.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    view = cmb.view()
    view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.setTextElideMode(Qt.TextElideMode.ElideNone)
    if view.property("_aurora_popup_w_filter") is None:
        pf = _PopupWidthFilter(cmb, view)
        view.installEventFilter(pf)
        view.setProperty("_aurora_popup_w_filter", pf)


_FIXED_BUTTON_OBJECT_NAMES = frozenset(
    {
        "ThemeToggleBtn",
        "KdeWinBtn",
        "KdeCloseBtn",
        "StepperBtn",
        "TrashBtn",
        "FavBtn",
        "RailPortraitBtn",
        "CharPortraitBtn",
        "NewCharDashedCard",
        "OverviewCard",
        "IconMenuBtn",
        "IconActionBtn",
        "SplitBtnArrow",
        "CreateCharPortraitBtn",
        "DeathSaveBox",
        "TableStepperBtn",
    }
)


def configure_button_cursor(btn: QAbstractButton) -> None:
    """Use pointing-hand cursor on enabled clickable buttons and arrow cursor when disabled."""
    target = Qt.CursorShape.PointingHandCursor if btn.isEnabled() else Qt.CursorShape.ArrowCursor
    if btn.cursor().shape() != target:
        btn.setCursor(target)


def fit_button(btn: QPushButton) -> None:
    """Ensure a QPushButton's minimum width always fits its current label text."""
    configure_button_cursor(btn)
    if btn.objectName() in _FIXED_BUTTON_OBJECT_NAMES:
        return
    if not btn.text().strip():
        return
    btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    btn.setMinimumWidth(0)
    btn.ensurePolished()
    btn.updateGeometry()
    btn.setMinimumWidth(btn.sizeHint().width())


def set_global_ui_scale(app: Optional[QApplication], scale: float) -> None:
    """Persist the active UI scale factor on the QApplication for global widget helpers."""
    if app is not None:
        app.setProperty("_aurora_ui_scale", float(scale))


def configure_spinbox_margins(spin: QAbstractSpinBox, scale: float = 1.0) -> None:
    """Give left-aligned spinboxes the same left text padding as QLineEdit while preserving centered steppers."""
    le = spin.lineEdit()
    if le is None:
        return
    is_centered_or_right = spin.objectName() == "StepperSpin" or bool(
        spin.alignment() & (Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignRight)
    )
    if is_centered_or_right:
        le.setTextMargins(0, 0, 0, 0)
        return
    s = max(0.8, min(1.2, float(scale)))
    left_px = max(8, round(10 * s))
    le.setTextMargins(left_px, 0, 2, 0)


def refresh_spinbox_margins(root: QWidget, scale: float = 1.0) -> None:
    """Update text margins on all QAbstractSpinBox descendants."""
    for spn in root.findChildren(QAbstractSpinBox):
        configure_spinbox_margins(spn, scale)


def refit_buttons(root: QWidget) -> None:
    """Lightweight button width and spinbox margin refresh used during zoom stage changes."""
    for btn in root.findChildren(QPushButton):
        fit_button(btn)
    for tb in root.findChildren(QToolButton):
        configure_button_cursor(tb)
    app = QApplication.instance()
    scale = float(app.property("_aurora_ui_scale") or 1.0) if app is not None else 1.0
    refresh_spinbox_margins(root, scale)


def ensure_widgets_fit(root: QWidget, include_buttons: bool = True) -> None:
    """Size buttons, combos, tabs, and tables to fit their labels without '...' truncation."""
    style_dialog_button_boxes(root)
    if include_buttons:
        for btn in root.findChildren(QPushButton):
            fit_button(btn)
        for tb in root.findChildren(QToolButton):
            configure_button_cursor(tb)

        app = QApplication.instance()
        scale = float(app.property("_aurora_ui_scale") or 1.0) if app is not None else 1.0
        refresh_spinbox_margins(root, scale)

    for cmb in root.findChildren(QComboBox):
        mv = cmb.maxVisibleItems()
        configure_dropdown_combo(cmb, max_visible=min(14, max(8, mv if mv > 0 else 14)))

    for tw in root.findChildren(QTabWidget):
        tw.setElideMode(Qt.TextElideMode.ElideNone)
        tw.setUsesScrollButtons(True)

    for tbl in root.findChildren(QTableWidget):
        tbl.setTextElideMode(Qt.TextElideMode.ElideNone)
        tbl.horizontalHeader().setTextElideMode(Qt.TextElideMode.ElideNone)

    for lst in root.findChildren(QListWidget):
        lst.setTextElideMode(Qt.TextElideMode.ElideNone)

    for sp in root.findChildren(QSplitter):
        sp.setChildrenCollapsible(False)


def clear_table_cell_widgets(tbl: QTableWidget, cols: Iterable[int]) -> None:
    """Safely remove and delete cell widgets so repopulating rows leaves no orphan widgets at (0, 0)."""
    col_list = tuple(cols)
    for r in range(tbl.rowCount()):
        for c in col_list:
            w = tbl.cellWidget(r, c)
            if w is not None:
                tbl.removeCellWidget(r, c)
                w.hide()
                w.setParent(None)
                w.deleteLater()


def clear_layout_widgets(layout) -> None:
    """Safely remove and delete all widgets inside a QLayout without leaving stale children visible."""
    if layout is None:
        return
    while layout.count():
        it = layout.takeAt(0)
        if it is None:
            continue
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        sub = it.layout()
        if sub is not None:
            clear_layout_widgets(sub)


def rescale_table_cell_widget_rows(
    tbl: QTableWidget,
    col: int,
    min_row_h: int,
    *,
    min_col_w: int = 0,
    cell_min_w: int = 0,
) -> None:
    """Re-polish cell widgets in *col* and expand row heights (and optional column width) to fit."""
    row_h = min_row_h
    col_w = min_col_w
    for r in range(tbl.rowCount()):
        cw = tbl.cellWidget(r, col)
        if cw is None:
            continue
        if cell_min_w > 0:
            cw.setMinimumWidth(cell_min_w)
        cw.ensurePolished()
        cw.updateGeometry()
        row_h = max(row_h, cw.sizeHint().height() + 6)
        if min_col_w > 0:
            col_w = max(col_w, cw.sizeHint().width() + 8)
    vh = tbl.verticalHeader()
    vh.setMinimumSectionSize(row_h)
    vh.setDefaultSectionSize(row_h)
    if min_col_w > 0:
        tbl.setColumnWidth(col, col_w)
    for r in range(tbl.rowCount()):
        tbl.setRowHeight(r, row_h)
