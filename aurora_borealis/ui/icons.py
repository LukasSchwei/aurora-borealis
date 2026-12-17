"""Unified SVG icon loader and theme-aware tinting for Aurora Borealis."""

from __future__ import annotations

import functools
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QByteArray, QEvent, QObject, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QProxyStyle, QPushButton, QStyle, QWidget

from ..paths import get_assets_dir

ICONS_DIR = get_assets_dir() / "icons"


def _resolve_icon_path(name: str) -> Path:
    cand = get_assets_dir() / "icons" / f"{name}.svg"
    if cand.is_file():
        return cand
    fallback = ICONS_DIR / f"{name}.svg"
    return fallback


@functools.lru_cache(maxsize=128)
def _read_svg_template(name: str) -> str:
    path = _resolve_icon_path(name)
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


@functools.lru_cache(maxsize=512)
def svg_pixmap(name: str, color: str = "#eef0f3", size: int = 18) -> QPixmap:
    """Render an SVG asset tinted to `color` into an exact `(size, size)` QPixmap."""
    px = max(1, int(size))
    pix = QPixmap(px, px)
    pix.fill(Qt.GlobalColor.transparent)
    tmpl = _read_svg_template(name)
    if not tmpl:
        return pix
    svg_xml = tmpl.replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    if not renderer.isValid():
        return pix
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0.0, 0.0, float(px), float(px)))
    painter.end()
    return pix


@functools.lru_cache(maxsize=16)
def _svg_file_pixmap_cached(resolved_path: str, size: int = 24) -> QPixmap:
    px = max(1, int(size))
    pix = QPixmap(px, px)
    pix.fill(Qt.GlobalColor.transparent)
    path = Path(resolved_path)
    if not path.is_file():
        return pix
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        return pix
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0.0, 0.0, float(px), float(px)))
    painter.end()
    return pix


def svg_file_pixmap(path: Path, size: int = 24) -> QPixmap:
    """Render a standalone SVG file directly via QSvgRenderer into a transparent QPixmap."""
    return _svg_file_pixmap_cached(str(Path(path).resolve()), max(1, int(size)))


@functools.lru_cache(maxsize=512)
def svg_icon(name: str, color: str = "#eef0f3", size: int = 18) -> QIcon:
    """Render a crisp multi-DPI QIcon (1x and 2x) from an SVG asset."""
    px = max(1, int(size))
    icon = QIcon()
    pix1 = svg_pixmap(name, color, px)
    icon.addPixmap(pix1)
    pix2 = svg_pixmap(name, color, px * 2)
    pix2.setDevicePixelRatio(2.0)
    icon.addPixmap(pix2)
    return icon


def theme_icon_color(theme: str, role: str = "default") -> str:
    """Return the foreground hex color for SVG icons matching the active theme & role."""
    is_light = str(theme).lower() == "light"
    if role == "primary":
        return "#ffffff" if is_light else "#111214"
    if role == "danger":
        return "#b91c1c" if is_light else "#fca5a5"
    if role == "warning":
        return "#92400e" if is_light else "#fcd34d"
    if role == "muted":
        return "#5f6368" if is_light else "#9aa0a6"
    if role == "accent":
        return "#0f766e" if is_light else "#34d399"
    return "#1f1f1f" if is_light else "#eef0f3"


def _button_role(btn: QPushButton) -> str:
    obj = btn.objectName()
    if obj == "PrimaryBtn":
        return "primary"
    if obj in ("DangerBtn", "TrashBtn"):
        return "danger"
    if obj == "ConditionChip":
        return "warning"
    if obj == "SaveStatusBtn":
        return "accent" if str(btn.property("save_state") or "") == "saved" else "primary"
    if obj == "NavTabBtn":
        if bool(btn.property("active")):
            return "primary"
        if bool(btn.property("_aurora_hovered")):
            return "default"
        return "muted"
    return "default"


class _NavTabHoverIconFilter(QObject):
    """Update NavTabBtn themed SVG icon color on hover enter/leave to match text color."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # type: ignore[override]
        if isinstance(obj, QPushButton):
            et = event.type()
            if et in (QEvent.Type.Enter, QEvent.Type.HoverEnter):
                if not bool(obj.property("_aurora_hovered")):
                    obj.setProperty("_aurora_hovered", True)
                    app = QApplication.instance()
                    theme = str(app.property("_aurora_theme") or "dark") if app is not None else "dark"
                    refresh_themed_icons(obj, theme)
            elif et in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                if bool(obj.property("_aurora_hovered")):
                    obj.setProperty("_aurora_hovered", False)
                    app = QApplication.instance()
                    theme = str(app.property("_aurora_theme") or "dark") if app is not None else "dark"
                    refresh_themed_icons(obj, theme)
        return False


def apply_button_icon(
    btn: QPushButton,
    name: str,
    *,
    theme: str = "dark",
    size: int = 16,
    fixed_color: Optional[str] = None,
) -> None:
    """Attach a themed SVG icon to a QPushButton and track metadata for live theme updates."""
    size_i = int(size)
    btn.setProperty("_aurora_icon_name", name)
    btn.setProperty("_aurora_icon_size", size_i)
    btn.setProperty("_aurora_icon_color", fixed_color or "")
    if btn.objectName() == "NavTabBtn" and not bool(btn.property("_aurora_hover_filter_installed")):
        btn.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        flt = _NavTabHoverIconFilter(btn)
        btn.installEventFilter(flt)
        btn.setProperty("_aurora_hover_filter_installed", True)
    color = fixed_color if fixed_color else theme_icon_color(theme, _button_role(btn))
    applied = (name, color, size_i)
    if btn.property("_aurora_icon_applied") == applied and not btn.icon().isNull():
        return
    btn.setProperty("_aurora_icon_applied", applied)
    btn.setIcon(svg_icon(name, color, size_i))
    btn.setIconSize(QSize(size_i, size_i))


def make_icon_button(
    icon_name: str,
    text: str = "",
    *,
    object_name: str = "",
    tooltip: str = "",
    theme: str = "dark",
    size: int = 14,
    fixed_color: Optional[str] = None,
) -> QPushButton:
    """Create a QPushButton configured with a themed custom SVG icon."""
    btn = QPushButton(text)
    if object_name:
        btn.setObjectName(object_name)
    if tooltip:
        btn.setToolTip(tooltip)
    apply_button_icon(btn, icon_name, theme=theme, size=size, fixed_color=fixed_color)
    return btn


@functools.lru_cache(maxsize=4)
def _build_app_icon_cached(resolved_dir: str) -> QIcon:
    """Build and cache a multi-size QIcon prioritizing aurora-borealis.svg over .ico/.png fallbacks."""
    assets_dir = Path(resolved_dir)
    icon = QIcon()
    populated_sizes: set[int] = set()
    target_sizes = (16, 24, 32, 48, 64, 128, 256)

    svg_path = assets_dir / "aurora-borealis.svg"
    if svg_path.is_file():
        renderer = QSvgRenderer(str(svg_path))
        if renderer.isValid():
            for sz in target_sizes:
                pix = QPixmap(sz, sz)
                pix.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pix)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                renderer.render(painter, QRectF(0.0, 0.0, float(sz), float(sz)))
                painter.end()
                if not pix.isNull():
                    icon.addPixmap(pix)
                    populated_sizes.add(sz)

    ico_path = assets_dir / "aurora-borealis.ico"
    if ico_path.is_file() and len(populated_sizes) < len(target_sizes):
        ico_icon = QIcon(str(ico_path))
        if not ico_icon.isNull():
            for sz in ico_icon.availableSizes():
                w = int(sz.width())
                h = int(sz.height())
                if w > 0 and h > 0 and w not in populated_sizes:
                    pix = ico_icon.pixmap(w, h)
                    if not pix.isNull():
                        icon.addPixmap(pix)
                        populated_sizes.add(w)
            for sz in target_sizes:
                if sz in populated_sizes:
                    continue
                pix = ico_icon.pixmap(sz, sz)
                if not pix.isNull():
                    icon.addPixmap(pix)
                    populated_sizes.add(sz)

    png_path = assets_dir / "aurora-borealis.png"
    if png_path.is_file() and len(populated_sizes) < len(target_sizes):
        png_pix = QPixmap(str(png_path))
        if not png_pix.isNull():
            for sz in target_sizes:
                if sz in populated_sizes:
                    continue
                scaled = png_pix.scaled(
                    sz,
                    sz,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                if not scaled.isNull():
                    icon.addPixmap(scaled)
                    populated_sizes.add(sz)

    return icon


def build_app_icon(assets_dir: Path) -> QIcon:
    """Build a multi-size QIcon from .ico, .svg, and .png assets for window and taskbar use."""
    return _build_app_icon_cached(str(Path(assets_dir).resolve()))


_STANDARD_PIXMAP_SVGS: dict[QStyle.StandardPixmap, tuple[str, int, Optional[str]]] = {
    QStyle.StandardPixmap.SP_DialogOkButton: ("check", 15, None),
    QStyle.StandardPixmap.SP_DialogApplyButton: ("check", 15, None),
    QStyle.StandardPixmap.SP_DialogYesButton: ("check", 15, None),
    QStyle.StandardPixmap.SP_DialogYesToAllButton: ("check", 15, None),
    QStyle.StandardPixmap.SP_DialogCancelButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogCloseButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogNoButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogNoToAllButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogAbortButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogDiscardButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_DialogIgnoreButton: ("x", 15, None),
    QStyle.StandardPixmap.SP_BrowserStop: ("x", 15, None),
    QStyle.StandardPixmap.SP_LineEditClearButton: ("x", 14, None),
    QStyle.StandardPixmap.SP_DockWidgetCloseButton: ("x", 14, None),
    QStyle.StandardPixmap.SP_DialogSaveButton: ("save", 15, None),
    QStyle.StandardPixmap.SP_DialogSaveAllButton: ("save", 15, None),
    QStyle.StandardPixmap.SP_DialogOpenButton: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DirIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DirOpenIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DirClosedIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DirHomeIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DirLinkIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_FileDialogNewFolder: ("folder", 15, None),
    QStyle.StandardPixmap.SP_DialogResetButton: ("refresh", 15, None),
    QStyle.StandardPixmap.SP_DialogRetryButton: ("refresh", 15, None),
    QStyle.StandardPixmap.SP_BrowserReload: ("refresh", 15, None),
    QStyle.StandardPixmap.SP_DialogHelpButton: ("help-circle", 15, None),
    QStyle.StandardPixmap.SP_TitleBarContextHelpButton: ("help-circle", 15, None),
    QStyle.StandardPixmap.SP_ArrowLeft: ("arrow-left", 15, None),
    QStyle.StandardPixmap.SP_ArrowBack: ("arrow-left", 15, None),
    QStyle.StandardPixmap.SP_ArrowRight: ("arrow-right", 15, None),
    QStyle.StandardPixmap.SP_ArrowForward: ("arrow-right", 15, None),
    QStyle.StandardPixmap.SP_ArrowUp: ("chevron-up", 14, None),
    QStyle.StandardPixmap.SP_ArrowDown: ("chevron-down", 14, None),
    QStyle.StandardPixmap.SP_FileIcon: ("file", 15, None),
    QStyle.StandardPixmap.SP_FileLinkIcon: ("file", 15, None),
    QStyle.StandardPixmap.SP_TrashIcon: ("trash", 15, None),
    QStyle.StandardPixmap.SP_TitleBarMinButton: ("window-minimize", 14, None),
    QStyle.StandardPixmap.SP_TitleBarMaxButton: ("window-maximize", 14, None),
    QStyle.StandardPixmap.SP_TitleBarNormalButton: ("window-restore", 14, None),
    QStyle.StandardPixmap.SP_TitleBarCloseButton: ("window-close", 14, None),
    QStyle.StandardPixmap.SP_TitleBarMenuButton: ("menu", 14, None),
    QStyle.StandardPixmap.SP_TitleBarShadeButton: ("chevron-up", 14, None),
    QStyle.StandardPixmap.SP_TitleBarUnshadeButton: ("chevron-down", 14, None),
    QStyle.StandardPixmap.SP_DesktopIcon: ("monitor", 15, None),
    QStyle.StandardPixmap.SP_ComputerIcon: ("monitor", 15, None),
    QStyle.StandardPixmap.SP_DriveFDIcon: ("hard-drive", 15, None),
    QStyle.StandardPixmap.SP_DriveHDIcon: ("hard-drive", 15, None),
    QStyle.StandardPixmap.SP_DriveCDIcon: ("hard-drive", 15, None),
    QStyle.StandardPixmap.SP_DriveDVDIcon: ("hard-drive", 15, None),
    QStyle.StandardPixmap.SP_DriveNetIcon: ("hard-drive", 15, None),
    QStyle.StandardPixmap.SP_DirLinkOpenIcon: ("folder", 15, None),
    QStyle.StandardPixmap.SP_ToolBarHorizontalExtensionButton: ("chevron-right", 14, None),
    QStyle.StandardPixmap.SP_ToolBarVerticalExtensionButton: ("chevron-down", 14, None),
    QStyle.StandardPixmap.SP_FileDialogStart: ("chevron-left", 14, None),
    QStyle.StandardPixmap.SP_FileDialogEnd: ("chevron-right", 14, None),
    QStyle.StandardPixmap.SP_FileDialogToParent: ("chevron-up", 14, None),
    QStyle.StandardPixmap.SP_FileDialogDetailedView: ("list", 15, None),
    QStyle.StandardPixmap.SP_FileDialogListView: ("list", 15, None),
    QStyle.StandardPixmap.SP_FileDialogContentsView: ("list", 15, None),
    QStyle.StandardPixmap.SP_FileDialogInfoView: ("info", 15, None),
    QStyle.StandardPixmap.SP_FileDialogBack: ("arrow-left", 15, None),
    QStyle.StandardPixmap.SP_CommandLink: ("arrow-right", 15, None),
    QStyle.StandardPixmap.SP_VistaShield: ("shield", 15, None),
    QStyle.StandardPixmap.SP_MediaPlay: ("play", 15, None),
    QStyle.StandardPixmap.SP_MediaStop: ("stop", 15, None),
    QStyle.StandardPixmap.SP_MediaPause: ("pause", 15, None),
    QStyle.StandardPixmap.SP_MediaSkipForward: ("skip-forward", 15, None),
    QStyle.StandardPixmap.SP_MediaSkipBackward: ("skip-back", 15, None),
    QStyle.StandardPixmap.SP_MediaSeekForward: ("fast-forward", 15, None),
    QStyle.StandardPixmap.SP_MediaSeekBackward: ("rewind", 15, None),
    QStyle.StandardPixmap.SP_MediaVolume: ("volume", 15, None),
    QStyle.StandardPixmap.SP_MediaVolumeMuted: ("volume-x", 15, None),
    QStyle.StandardPixmap.SP_RestoreDefaultsButton: ("refresh", 15, None),
    QStyle.StandardPixmap.SP_TabCloseButton: ("x", 14, None),
    QStyle.StandardPixmap.SP_TabScrollLeftButton: ("chevron-left", 14, None),
    QStyle.StandardPixmap.SP_TabScrollRightButton: ("chevron-right", 14, None),
    QStyle.StandardPixmap.SP_TabScrollUpButton: ("chevron-up", 14, None),
    QStyle.StandardPixmap.SP_TabScrollDownButton: ("chevron-down", 14, None),
}

_DIALOG_BUTTON_SVGS: tuple[tuple[QDialogButtonBox.StandardButton, str], ...] = (
    (QDialogButtonBox.StandardButton.Ok, "check"),
    (QDialogButtonBox.StandardButton.Apply, "check"),
    (QDialogButtonBox.StandardButton.Yes, "check"),
    (QDialogButtonBox.StandardButton.YesToAll, "check"),
    (QDialogButtonBox.StandardButton.Cancel, "x"),
    (QDialogButtonBox.StandardButton.Close, "x"),
    (QDialogButtonBox.StandardButton.No, "x"),
    (QDialogButtonBox.StandardButton.NoToAll, "x"),
    (QDialogButtonBox.StandardButton.Abort, "x"),
    (QDialogButtonBox.StandardButton.Discard, "x"),
    (QDialogButtonBox.StandardButton.Save, "save"),
    (QDialogButtonBox.StandardButton.SaveAll, "save"),
    (QDialogButtonBox.StandardButton.Open, "folder"),
    (QDialogButtonBox.StandardButton.Reset, "refresh"),
    (QDialogButtonBox.StandardButton.RestoreDefaults, "refresh"),
    (QDialogButtonBox.StandardButton.Retry, "refresh"),
    (QDialogButtonBox.StandardButton.Help, "help-circle"),
)


class AuroraProxyStyle(QProxyStyle):
    """Application proxy style replacing all Qt/OS standard icons with Aurora custom SVGs."""

    def __init__(self, base_style_name: Optional[str] = None, theme: str = "dark") -> None:
        if base_style_name:
            super().__init__(base_style_name)
        else:
            super().__init__()
        self._theme = "light" if str(theme).lower() == "light" else "dark"

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"

    def _resolve_standard_svg(
        self,
        standard_pixmap: QStyle.StandardPixmap,
        widget: Optional[QWidget] = None,
    ) -> tuple[str, int, str]:
        is_light = self._theme == "light"
        if standard_pixmap == QStyle.StandardPixmap.SP_MessageBoxWarning:
            return ("warning", 32, "#d97706" if is_light else "#f59e0b")
        if standard_pixmap == QStyle.StandardPixmap.SP_MessageBoxInformation:
            return ("info", 32, "#0f766e" if is_light else "#34d399")
        if standard_pixmap == QStyle.StandardPixmap.SP_MessageBoxQuestion:
            return ("help-circle", 32, "#2563eb" if is_light else "#60a5fa")
        if standard_pixmap == QStyle.StandardPixmap.SP_MessageBoxCritical:
            return ("x-circle", 32, "#dc2626" if is_light else "#f87171")

        spec = _STANDARD_PIXMAP_SVGS.get(standard_pixmap)
        if spec is None:
            role = _button_role(widget) if isinstance(widget, QPushButton) else "default"
            return ("file", 15, theme_icon_color(self._theme, role))
        icon_name, size, fixed_color = spec
        if fixed_color:
            return (icon_name, size, fixed_color)
        role = _button_role(widget) if isinstance(widget, QPushButton) else "default"
        return (icon_name, size, theme_icon_color(self._theme, role))

    def standardIcon(self, standardPixmap, option=None, widget=None) -> QIcon:  # type: ignore[override]
        name, size, color = self._resolve_standard_svg(standardPixmap, widget)
        return svg_icon(name, color, size)

    def standardPixmap(self, standardPixmap, option=None, widget=None) -> QPixmap:  # type: ignore[override]
        name, size, color = self._resolve_standard_svg(standardPixmap, widget)
        return svg_pixmap(name, color, size)


def install_aurora_proxy_style(app: Optional[QApplication], theme: str = "dark") -> None:
    """Idempotently install AuroraProxyStyle on QApplication so all standard Qt icons use custom SVGs."""
    if app is None:
        return
    normalized = "light" if str(theme).lower() == "light" else "dark"
    app.setProperty("_aurora_theme", normalized)
    cur_style = app.style()
    if isinstance(cur_style, AuroraProxyStyle):
        cur_style.set_theme(normalized)
        return
    app.setStyle(AuroraProxyStyle("Fusion", theme=normalized))


def set_aurora_proxy_theme(app: Optional[QApplication], theme: str) -> None:
    """Update the active AuroraProxyStyle theme on QApplication."""
    if app is None:
        return
    normalized = "light" if str(theme).lower() == "light" else "dark"
    app.setProperty("_aurora_theme", normalized)
    cur_style = app.style()
    if isinstance(cur_style, AuroraProxyStyle):
        cur_style.set_theme(normalized)


def style_dialog_button_boxes(root: QWidget, theme: Optional[str] = None) -> None:
    """Apply custom themed SVG icons to all QDialogButtonBox buttons inside `root`."""
    if theme is None:
        app = QApplication.instance()
        theme = str(app.property("_aurora_theme") or "dark") if app is not None else "dark"
    normalized = "light" if str(theme).lower() == "light" else "dark"
    boxes: list[QDialogButtonBox] = []
    if isinstance(root, QDialogButtonBox):
        boxes.append(root)
    boxes.extend(root.findChildren(QDialogButtonBox))
    for box in boxes:
        for std_btn, icon_name in _DIALOG_BUTTON_SVGS:
            btn = box.button(std_btn)
            if btn is not None:
                apply_button_icon(btn, icon_name, theme=normalized, size=14)


def refresh_themed_icons(root: QWidget, theme: str = "dark") -> None:
    """Re-tint all SVG icons on QPushButtons and QDialogButtonBoxes inside `root`."""
    style_dialog_button_boxes(root, theme)
    buttons: list[QPushButton] = []
    if isinstance(root, QPushButton):
        buttons.append(root)
    buttons.extend(root.findChildren(QPushButton))
    for btn in buttons:
        name = btn.property("_aurora_icon_name")
        if not name:
            continue
        size = int(btn.property("_aurora_icon_size") or 16)
        fixed_color = str(btn.property("_aurora_icon_color") or "")
        color = fixed_color if fixed_color else theme_icon_color(theme, _button_role(btn))
        applied = (str(name), color, size)
        if btn.property("_aurora_icon_applied") == applied and not btn.icon().isNull():
            continue
        btn.setProperty("_aurora_icon_applied", applied)
        btn.setIcon(svg_icon(str(name), color, size))
        btn.setIconSize(QSize(size, size))
