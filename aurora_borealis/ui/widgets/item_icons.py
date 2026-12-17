"""Icon, rarity badge, and formatting helpers for equipment & spell tables."""

from __future__ import annotations

import functools
import html
import re
from typing import Optional

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ...models import Element
from ...persistence import default_character_extension
from ..icons import svg_pixmap


def _fmt_mod(val: int) -> str:
    return f"+{val}" if val >= 0 else str(val)


def _safe_filename(name: str, ruleset: str = "5e") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "character").strip().lower()).strip("_")
    ext = default_character_extension(ruleset)
    return f"{cleaned or 'character'}{ext}"


_RARITY_TABLE: dict[str, tuple[int, str, str, str, str]] = {
    "common": (1, "C", "Common", "#cbd5e1", "#1e293b"),
    "uncommon": (2, "U", "Uncommon", "#4ade80", "#052e16"),
    "rare": (3, "R", "Rare", "#60a5fa", "#0c2d48"),
    "very rare": (4, "V", "Very Rare", "#c084fc", "#2e1065"),
    "legendary": (5, "L", "Legendary", "#fbbf24", "#451a03"),
    "artifact": (6, "A", "Artifact", "#f87171", "#450a0a"),
}


def _item_rarity_info(el: Element) -> tuple[int, str, str, str, str]:
    """Return (rank, letter, label, fg_hex, bg_hex) for an equipment/magic item."""
    raw = (el.setters.get("rarity") or "").strip().lower()
    if raw in _RARITY_TABLE:
        return _RARITY_TABLE[raw]
    for key, info in _RARITY_TABLE.items():
        if key in raw:
            return info
    return _RARITY_TABLE["common"]


def _item_cost_gp(el: Element) -> float:
    raw = (el.setters.get("cost") or "").strip()
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", raw.replace(",", ""))
    if not m:
        return 0.0
    val = float(m.group(1))
    cur = (el.setters.get("currency") or "gp").strip().lower()
    mult = {"cp": 0.01, "sp": 0.1, "ep": 0.5, "gp": 1.0, "pp": 10.0}.get(cur, 1.0)
    return val * mult


def _make_magic_sparkles_pixmap(color_hex: str, size: int = 14) -> QPixmap:
    """Render crisp 4-pointed sparkle stars from the sparkles SVG asset."""
    return svg_pixmap("sparkles", color_hex, size)


SPELL_LEVEL_COLORS: dict[str, tuple[str, str]] = {
    "0": ("#94a3b8", "#1e293b"),
    "1": ("#38bdf8", "#0c2d48"),
    "2": ("#34d399", "#064e3b"),
    "3": ("#fb923c", "#3b1d0a"),
    "4": ("#f472b6", "#500724"),
    "5": ("#c084fc", "#2e1065"),
    "6": ("#facc15", "#422006"),
    "7": ("#f87171", "#450a0a"),
    "8": ("#2dd4bf", "#042f2e"),
    "9": ("#fbbf24", "#451a03"),
}


def spell_level_colors(lvl: object) -> tuple[str, str]:
    """Return (foreground_hex, background_hex) for a spell level (0..9)."""
    return SPELL_LEVEL_COLORS.get(str(lvl), ("#7dd3fc", "#1e3a5f"))


def _render_svg_xml_pixmap(svg_xml: str, w: int, h: int, dpr: int = 1) -> QPixmap:
    pix = QPixmap(w * dpr, h * dpr)
    pix.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    if renderer.isValid():
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(w * dpr), float(h * dpr)))
        painter.end()
    if dpr > 1:
        pix.setDevicePixelRatio(float(dpr))
    return pix


def _svg_xml_to_icon(
    svg_xml: str,
    w: int,
    h: int,
    overlays: Optional[tuple[tuple[str, str, int, int, int], ...]] = None,
) -> QIcon:
    """Render an inline SVG document (and optional custom SVG icon overlays) into a HiDPI QIcon."""
    icon = QIcon()
    for dpr in (1, 2):
        pix = _render_svg_xml_pixmap(svg_xml, w, h, dpr=dpr)
        if overlays:
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            for ov_name, ov_color, ox, oy, osize in overlays:
                ov_pix = svg_pixmap(ov_name, ov_color, osize * dpr)
                ov_pix.setDevicePixelRatio(float(dpr))
                painter.drawPixmap(ox, oy, ov_pix)
            painter.end()
        icon.addPixmap(pix)
    return icon


_SCHOOL_META: dict[str, tuple[str, str, str]] = {
    "abjuration": ("#60a5fa", "#0c2d48", "school-abjuration"),
    "conjuration": ("#fbbf24", "#451a03", "school-conjuration"),
    "divination": ("#38bdf8", "#082f49", "school-divination"),
    "enchantment": ("#f472b6", "#500724", "school-enchantment"),
    "evocation": ("#f87171", "#450a0a", "school-evocation"),
    "illusion": ("#c084fc", "#2e1065", "school-illusion"),
    "necromancy": ("#4ade80", "#052e16", "school-necromancy"),
    "transmutation": ("#fb923c", "#431407", "school-transmutation"),
}


@functools.lru_cache(maxsize=64)
def _spell_level_icon(lvl: str) -> QIcon:
    fg, bg = spell_level_colors(lvl)
    label = html.escape(str(lvl))
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<circle cx="12" cy="12" r="10" fill="{bg}" stroke="{fg}" stroke-width="1.5"/>'
        f'<text x="12" y="15.8" text-anchor="middle" fill="{fg}" '
        'font-family="Sans Serif, sans-serif" font-size="11" font-weight="700">'
        f"{label}</text></svg>"
    )
    return _svg_xml_to_icon(svg_xml, 24, 24)


@functools.lru_cache(maxsize=32)
def _spell_school_icon(school: str) -> QIcon:
    fg, bg, icon_name = _SCHOOL_META.get(
        (school or "").strip().lower(), ("#94a3b8", "#1e293b", "sparkles")
    )
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<rect x="2" y="2" width="20" height="20" rx="5" ry="5" '
        f'fill="{bg}" stroke="{fg}" stroke-width="1.4"/>'
        "</svg>"
    )
    return _svg_xml_to_icon(svg_xml, 24, 24, overlays=((icon_name, fg, 5, 5, 14),))


@functools.lru_cache(maxsize=8)
def _spell_tags_icon(is_ritual: bool, is_conc: bool) -> QIcon:
    if not is_ritual and not is_conc:
        return QIcon()
    w = 46 if (is_ritual and is_conc) else 24
    parts: list[str] = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} 24">']
    overlays: list[tuple[str, str, int, int, int]] = []
    x = 2
    if is_ritual:
        parts.append(
            f'<circle cx="{x + 10}" cy="12" r="10" fill="#083344" stroke="#22d3ee" stroke-width="1.3"/>'
        )
        overlays.append(("badge-ritual", "#22d3ee", x + 3, 5, 14))
        x += 22
    if is_conc:
        cx = x + 10
        parts.append(
            f'<polygon points="{cx},2 {cx + 10},12 {cx},22 {cx - 10},12" '
            'fill="#451a03" stroke="#fbbf24" stroke-width="1.3" stroke-linejoin="round"/>'
        )
        overlays.append(("badge-concentration", "#fbbf24", x + 4, 6, 12))
    parts.append("</svg>")
    return _svg_xml_to_icon("".join(parts), w, 24, overlays=tuple(overlays))


@functools.lru_cache(maxsize=16)
def _equip_type_icon(el_type: str) -> QIcon:
    icon_map = {
        "Magic Item": ("sparkles", "#f472b6", "#331829", "#f472b6"),
        "Weapon": ("sword", "#e2e8f0", "#292524", "#a8a29e"),
        "Armor": ("shield", "#67e8f9", "#162c36", "#22d3ee"),
        "Item": ("backpack", "#9ca3af", "#1f2937", "#6b7280"),
    }
    icon_name, fg, bg, border = icon_map.get(el_type, ("backpack", "#9ca3af", "#1f2937", "#6b7280"))
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 28">'
        f'<circle cx="14" cy="14" r="13" fill="{bg}" stroke="{border}" stroke-width="1.6"/>'
        "</svg>"
    )
    return _svg_xml_to_icon(svg_xml, 28, 28, overlays=((icon_name, fg, 6, 6, 16),))


@functools.lru_cache(maxsize=16)
def _equip_rarity_icon(r_letter: str, r_fg: str, r_bg: str) -> QIcon:
    letter = html.escape(str(r_letter))
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 28 28">'
        f'<circle cx="14" cy="14" r="13" fill="{r_bg}" stroke="{r_fg}" stroke-width="1.6"/>'
        f'<text x="14" y="18.6" text-anchor="middle" fill="{r_fg}" '
        'font-family="Sans Serif, sans-serif" font-size="13" font-weight="700">'
        f"{letter}</text></svg>"
    )
    return _svg_xml_to_icon(svg_xml, 28, 28)
