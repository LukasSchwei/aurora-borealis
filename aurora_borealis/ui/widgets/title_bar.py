"""Custom integrated window title bar with zoom stage selector & theme toggle."""

from __future__ import annotations

from pathlib import Path

from typing import Optional

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from ...config import UI_ZOOM_STAGES, get_zoom_stage_index
from ...platform_utils import is_windows
from ..icons import apply_button_icon, refresh_themed_icons, svg_icon, svg_pixmap
from ..ui_helpers import configure_dropdown_combo


def _cursor_for_edges(edges: Qt.Edge) -> Qt.CursorShape:
    if edges in (
        Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
        Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
    ):
        return Qt.CursorShape.SizeFDiagCursor
    if edges in (
        Qt.Edge.RightEdge | Qt.Edge.TopEdge,
        Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
    ):
        return Qt.CursorShape.SizeBDiagCursor
    if edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge):
        return Qt.CursorShape.SizeHorCursor
    return Qt.CursorShape.SizeVerCursor


class _ResizeGrip(QWidget):
    """Invisible edge/corner overlay grip enabling frameless window resizing."""

    def __init__(self, parent_win: QMainWindow, edges: Qt.Edge) -> None:
        super().__init__(parent_win)
        self._win = parent_win
        self._edges = edges
        self._resizing = False
        self._press_global = QPoint()
        self._start_geo = QRect()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setCursor(_cursor_for_edges(edges))

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and not self._win.isMaximized():
            if not is_windows():
                wh = self._win.windowHandle()
                if wh is not None and wh.startSystemResize(self._edges):
                    event.accept()
                    return
            self._resizing = True
            self._press_global = event.globalPosition().toPoint()
            self._start_geo = QRect(self._win.geometry())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._resizing and (event.buttons() & Qt.MouseButton.LeftButton):
            delta = event.globalPosition().toPoint() - self._press_global
            min_w = max(self._win.minimumWidth(), self._win.minimumSizeHint().width(), 1)
            min_h = max(self._win.minimumHeight(), self._win.minimumSizeHint().height(), 1)
            max_w = self._win.maximumWidth()
            max_h = self._win.maximumHeight()

            geo = QRect(self._start_geo)
            if self._edges & Qt.Edge.LeftEdge:
                new_left = min(
                    geo.right() - min_w + 1,
                    max(geo.right() - max_w + 1, geo.left() + delta.x()),
                )
                geo.setLeft(new_left)
            if self._edges & Qt.Edge.RightEdge:
                geo.setWidth(max(min_w, min(max_w, self._start_geo.width() + delta.x())))
            if self._edges & Qt.Edge.TopEdge:
                new_top = min(
                    geo.bottom() - min_h + 1,
                    max(geo.bottom() - max_h + 1, geo.top() + delta.y()),
                )
                geo.setTop(new_top)
            if self._edges & Qt.Edge.BottomEdge:
                geo.setHeight(max(min_h, min(max_h, self._start_geo.height() + delta.y())))

            self._win.setGeometry(geo)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._resizing:
            self._resizing = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _ResizableStackedWidget(QStackedWidget):
    """QStackedWidget that lets the window shrink below inactive/wide page hints."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(0, 0)


_RESIZE_EDGE_ORDER: tuple[Qt.Edge, ...] = (
    Qt.Edge.LeftEdge,
    Qt.Edge.RightEdge,
    Qt.Edge.TopEdge,
    Qt.Edge.BottomEdge,
    Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
    Qt.Edge.RightEdge | Qt.Edge.TopEdge,
    Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
    Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
)


def create_resize_grips(win: QMainWindow) -> dict[Qt.Edge, _ResizeGrip]:
    """Create the 8 edge/corner resize grips for a frameless QMainWindow."""
    return {edge: _ResizeGrip(win, edge) for edge in _RESIZE_EDGE_ORDER}


def position_resize_grips(win: QMainWindow, grips: dict[Qt.Edge, _ResizeGrip]) -> None:
    """Position and stack the 8 frameless resize grips along the window border."""
    if not grips:
        return
    if win.isMaximized() or win.isFullScreen():
        for grip in grips.values():
            grip.hide()
        return
    w, h = win.width(), win.height()
    edge = 6
    top_edge = 5
    corner = 10
    top_right_corner = 6
    rects = {
        Qt.Edge.LeftEdge: (0, corner, edge, max(0, h - 2 * corner)),
        Qt.Edge.RightEdge: (max(0, w - edge), top_right_corner, edge, max(0, h - top_right_corner - corner)),
        Qt.Edge.TopEdge: (corner, 0, max(0, w - corner - top_right_corner), top_edge),
        Qt.Edge.BottomEdge: (corner, max(0, h - edge), max(0, w - 2 * corner), edge),
        Qt.Edge.LeftEdge | Qt.Edge.TopEdge: (0, 0, corner, corner),
        Qt.Edge.RightEdge | Qt.Edge.TopEdge: (max(0, w - top_right_corner), 0, top_right_corner, top_right_corner),
        Qt.Edge.LeftEdge | Qt.Edge.BottomEdge: (0, max(0, h - corner), corner, corner),
        Qt.Edge.RightEdge | Qt.Edge.BottomEdge: (max(0, w - corner), max(0, h - corner), corner, corner),
    }
    for key in _RESIZE_EDGE_ORDER:
        grip = grips.get(key)
        if grip is not None:
            grip.setGeometry(*rects[key])
            grip.show()
            grip.raise_()


def _make_kde_win_icon(kind: str, color_hex: str, size: int = 16) -> QIcon:
    """Render consistent SVG window control icons across Linux and Windows."""
    valid_kind = kind if kind in ("minimize", "maximize", "restore", "close") else "close"
    return svg_icon(f"window-{valid_kind}", color_hex, size)


class _WindowTitleBar(QFrame):
    """Custom integrated window bar with SVG window controls, 5-stage zoom selector & theme toggle."""

    def __init__(self, parent_win: QMainWindow, icon_path: Path) -> None:
        super().__init__(parent_win)
        self._win = parent_win
        self._press_global: Optional[QPoint] = None
        self._press_local_x_ratio: float = 0.5
        self._dragging: bool = False
        self._drag_offset: Optional[QPoint] = None
        self._theme = "dark"
        self.setObjectName("WindowTitleBar")
        self.setFixedHeight(34)

        hl = QHBoxLayout(self)
        hl.setContentsMargins(10, 0, 0, 0)
        hl.setSpacing(6)

        self.lbl_logo = QLabel()
        self.lbl_logo.setFixedSize(18, 18)
        self.lbl_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_logo.setToolTip("Aurora Borealis")
        self._refresh_logo_pixmap()
        hl.addWidget(self.lbl_logo)
        hl.addStretch()

        self.btn_scale_minus = QPushButton("")
        self.btn_scale_minus.setObjectName("StepperBtn")
        self.btn_scale_minus.setToolTip("Previous Zoom Stage")
        self.btn_scale_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_button_icon(self.btn_scale_minus, "minus", theme="dark", size=13)

        self.cmb_scale_stage = QComboBox()
        self.cmb_scale_stage.setObjectName("ScaleStageCombo")
        self.cmb_scale_stage.setToolTip("Select UI Zoom Stage")
        for val, name in UI_ZOOM_STAGES:
            self.cmb_scale_stage.addItem(f"{name} ({round(val * 100)}%)", val)
        configure_dropdown_combo(self.cmb_scale_stage, max_visible=len(UI_ZOOM_STAGES))
        self.cmb_scale_stage.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cmb_scale_stage.setFixedWidth(150)

        self.btn_scale_plus = QPushButton("")
        self.btn_scale_plus.setObjectName("StepperBtn")
        self.btn_scale_plus.setToolTip("Next Zoom Stage")
        self.btn_scale_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_button_icon(self.btn_scale_plus, "plus", theme="dark", size=13)

        hl.addWidget(self.btn_scale_minus)
        hl.addWidget(self.cmb_scale_stage)
        hl.addWidget(self.btn_scale_plus)

        self.btn_theme = QPushButton("")
        self.btn_theme.setObjectName("ThemeToggleBtn")
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.setToolTip("Switch to Light Mode")
        apply_button_icon(self.btn_theme, "sun", theme="dark", size=15)
        hl.addWidget(self.btn_theme)

        self.btn_min = QPushButton()
        self.btn_min.setObjectName("KdeWinBtn")
        self.btn_min.setToolTip("Minimize")
        self.btn_min.setIconSize(QSize(14, 14))
        self.btn_min.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.btn_min.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_min.clicked.connect(self._win.showMinimized)

        self.btn_max = QPushButton()
        self.btn_max.setObjectName("KdeWinBtn")
        self.btn_max.setToolTip("Maximize / Restore")
        self.btn_max.setIconSize(QSize(14, 14))
        self.btn_max.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.btn_max.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_max.clicked.connect(self._toggle_maximize)

        self.btn_close = QPushButton()
        self.btn_close.setObjectName("KdeCloseBtn")
        self.btn_close.setToolTip("Close")
        self.btn_close.setIconSize(QSize(14, 14))
        self.btn_close.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self._win.close)

        win_btns = QHBoxLayout()
        win_btns.setContentsMargins(0, 0, 0, 0)
        win_btns.setSpacing(0)
        win_btns.addWidget(self.btn_min)
        win_btns.addWidget(self.btn_max)
        win_btns.addWidget(self.btn_close)

        hl.addSpacing(4)
        hl.addLayout(win_btns)
        self._refresh_kde_icons()

    def _refresh_logo_pixmap(self) -> None:
        logo_color = "#6b7280" if self._theme == "light" else "#5b616b"
        self.lbl_logo.setPixmap(svg_pixmap("aurora-logo-subtle", logo_color, 18))

    def _refresh_kde_icons(self) -> None:
        fg = "#1f1f1f" if self._theme == "light" else "#e2e5ea"
        self.btn_min.setIcon(_make_kde_win_icon("minimize", fg, 14))
        self.btn_max.setIcon(_make_kde_win_icon("restore" if self._win.isMaximized() else "maximize", fg, 14))
        self.btn_close.setIcon(_make_kde_win_icon("close", fg, 14))

    def set_theme_icon(self, theme: str) -> None:
        self._theme = "light" if theme == "light" else "dark"
        if self._theme == "light":
            apply_button_icon(self.btn_theme, "moon", theme="light", size=15)
            self.btn_theme.setToolTip("Switch to Dark Mode")
        else:
            apply_button_icon(self.btn_theme, "sun", theme="dark", size=15)
            self.btn_theme.setToolTip("Switch to Light Mode")
        refresh_themed_icons(self, self._theme)
        self._refresh_logo_pixmap()
        self._refresh_kde_icons()

    def set_scale_value(self, scale: float) -> None:
        idx = get_zoom_stage_index(scale)
        s = UI_ZOOM_STAGES[idx][0]
        self.setFixedHeight(max(30, round(34 * s)))
        self.cmb_scale_stage.blockSignals(True)
        self.cmb_scale_stage.setCurrentIndex(idx)
        self.cmb_scale_stage.blockSignals(False)
        self.cmb_scale_stage.ensurePolished()
        self.cmb_scale_stage.setFixedWidth(
            max(150, round(166 * s), self.cmb_scale_stage.sizeHint().width() + 8)
        )
        self.btn_scale_minus.setEnabled(idx > 0)
        self.btn_scale_plus.setEnabled(idx < len(UI_ZOOM_STAGES) - 1)

    def set_breadcrumb(self, text: str) -> None:
        self.lbl_logo.setToolTip(f"Aurora Borealis — {text}" if text else "Aurora Borealis")

    def _toggle_maximize(self) -> None:
        if self._win.isMaximized():
            self._win.showNormal()
        else:
            self._win.showMaximized()
        self._refresh_kde_icons()

    def _snap_to_screen_edge(self, global_pos: QPoint) -> str:
        """Snap or maximize window when dragged to screen edges or corners."""
        screen = (
            QGuiApplication.screenAt(global_pos)
            or self._win.screen()
            or QGuiApplication.primaryScreen()
        )
        if screen is None:
            return ""
        avail = screen.availableGeometry()
        if not avail.isValid():
            return ""
        margin = 12
        corner_margin = 28
        x = global_pos.x()
        y = global_pos.y()
        half_w = avail.width() // 2
        half_h = avail.height() // 2
        rem_w = avail.width() - half_w
        rem_h = avail.height() - half_h

        if x <= avail.left() + corner_margin and y <= avail.top() + corner_margin:
            self._win.setGeometry(avail.left(), avail.top(), half_w, half_h)
            return "top-left"
        if x >= avail.right() - corner_margin and y <= avail.top() + corner_margin:
            self._win.setGeometry(avail.left() + half_w, avail.top(), rem_w, half_h)
            return "top-right"
        if x <= avail.left() + corner_margin and y >= avail.bottom() - corner_margin:
            self._win.setGeometry(avail.left(), avail.top() + half_h, half_w, rem_h)
            return "bottom-left"
        if x >= avail.right() - corner_margin and y >= avail.bottom() - corner_margin:
            self._win.setGeometry(avail.left() + half_w, avail.top() + half_h, rem_w, rem_h)
            return "bottom-right"

        if y <= avail.top() + margin:
            self._win.showMaximized()
            self._refresh_kde_icons()
            return "maximize"
        if x <= avail.left() + margin:
            self._win.setGeometry(avail.left(), avail.top(), half_w, avail.height())
            return "left"
        if x >= avail.right() - margin:
            self._win.setGeometry(avail.left() + half_w, avail.top(), rem_w, avail.height())
            return "right"
        return ""

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._press_local_x_ratio = max(
                0.05, min(0.95, float(event.position().x()) / max(1, self.width()))
            )
            self._dragging = False
            self._drag_offset = None
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if event.buttons() & Qt.MouseButton.LeftButton:
            cur_global = event.globalPosition().toPoint()
            if not self._dragging and self._press_global is not None:
                drag_dist = max(4, QApplication.startDragDistance())
                if (cur_global - self._press_global).manhattanLength() >= drag_dist:
                    wh = self._win.windowHandle()
                    if wh is not None and wh.startSystemMove():
                        self._press_global = None
                        self._dragging = False
                        self._drag_offset = None
                        event.accept()
                        return
                    self._dragging = True
                    if self._win.isMaximized():
                        self._win.showNormal()
                        self._refresh_kde_icons()
                        self._drag_offset = QPoint(
                            round(self._win.width() * self._press_local_x_ratio),
                            min(max(0, event.position().toPoint().y()), max(10, self.height() // 2)),
                        )
                    else:
                        self._drag_offset = self._press_global - self._win.frameGeometry().topLeft()
            if self._dragging and self._drag_offset is not None:
                self._win.move(cur_global - self._drag_offset)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging:
            self._snap_to_screen_edge(event.globalPosition().toPoint())
        self._press_global = None
        self._dragging = False
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
