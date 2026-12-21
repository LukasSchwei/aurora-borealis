"""Dice parsing, rolling, animated SVG dice, roll popup toast, and rest dialogs."""

from __future__ import annotations

import html
import math
import random
import re
from typing import Callable, Optional

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QObject,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...models import ABILITIES, ABILITY_ABBR, ComputedCharacter
from ...paths import get_assets_dir
from ..icons import apply_button_icon, svg_pixmap
from ..ui_helpers import ensure_widgets_fit, fit_button
from ..widgets.item_icons import _fmt_mod

_DICE_TERM_RE = re.compile(r"([+-]?)\s*(?:(\d*)[dD](\d+)|(\d+))")
_DICE_IN_TEXT_RE = re.compile(r"\b(\d+d\d+(?:\s*[+-]\s*\d+)?)\b", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_UPCAST_SECTION_RE = re.compile(
    r"(?:at higher levels|using a higher-level spell slot|when you cast this spell using a)\b.*",
    re.IGNORECASE | re.DOTALL,
)
_UPCAST_DICE_RE = re.compile(
    r"(?:increases?\s+by|roll\s+(?:an\s+)?(?:extra|additional)|(?:an\s+)?(?:extra|additional))\s+"
    r"(?:of\s+)?(\d+d\d+(?:\s*[+-]\s*\d+)?)"
    r"(?:(?![.;]).)*?\bfor\s+(?:each|every)\s+(?:(two|2|three|3)\s+)?(?:spell\s+)?slot\s+levels?\s+above(?:\s+level)?\s+(\d+)(?:st|nd|rd|th)?",
    re.IGNORECASE,
)
_UPCAST_DICE_REV_RE = re.compile(
    r"\bfor\s+(?:each|every)\s+(?:(two|2|three|3)\s+)?(?:spell\s+)?slot\s+levels?\s+above(?:\s+level)?\s+(\d+)(?:st|nd|rd|th)?"
    r"(?:(?![.;]).)*?(?:increases?\s+by|additional|extra)\s+(\d+d\d+(?:\s*[+-]\s*\d+)?)",
    re.IGNORECASE,
)
_UPCAST_DICE_DIRECT_RE = re.compile(
    r"(\d+d\d+(?:\s*[+-]\s*\d+)?)\s+(?:\w+\s+){0,4}(?:damage|healing|hit\s+points?)\s+"
    r"for\s+(?:each|every)\s+(?:(two|2|three|3)\s+)?(?:spell\s+)?slot\s+levels?\s+above(?:\s+level)?\s+(\d+)(?:st|nd|rd|th)?",
    re.IGNORECASE,
)
_UPCAST_FLAT_RE = re.compile(
    r"(?:increases?\s+by|(?:an\s+)?(?:additional|extra))\s+(\d+)\b(?:\s+(?:additional|extra))?\s*(?:temporary\s+)?(?:hit\s+points?|damage|healing)"
    r"(?:(?![.;]).)*?\bfor\s+(?:each|every)\s+(?:(two|2|three|3)\s+)?(?:spell\s+)?slot\s+levels?\s+above(?:\s+level)?\s+(\d+)(?:st|nd|rd|th)?",
    re.IGNORECASE,
)


def _normalize_dice_expr(expr: str) -> str:
    s = (expr or "").replace("−", "-").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", "", s.strip())
    while any(seq in s for seq in ("++", "+-", "-+", "--")):
        s = s.replace("++", "+").replace("+-", "-").replace("-+", "-").replace("--", "+")
    if s and s[0] in ("+", "-") and "d" not in s.lower():
        s = f"1d20{s}"
    return s or "1d20"


def roll_dice_expression(
    expr: str,
    mode: str = "normal",
    rng: Optional[random.Random] = None,
) -> dict:
    """Parse and roll a dice expression like '1d20+5', '2d6+3', or 'd8-1'."""
    gen = rng if rng is not None else random
    cleaned = _normalize_dice_expr(expr)
    pos = 0
    terms: list[tuple[int, int, int]] = []  # (sign, count, sides) ; sides<=0 means flat mod
    while pos < len(cleaned):
        m = _DICE_TERM_RE.match(cleaned, pos)
        if not m:
            raise ValueError(f"Invalid dice expression: {expr!r}")
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3) is not None:
            cnt = int(m.group(2)) if m.group(2) else 1
            sides = int(m.group(3))
            if cnt < 1 or cnt > 100 or sides < 1 or sides > 1000:
                raise ValueError(f"Dice out of range: {expr!r}")
            terms.append((sign, cnt, sides))
        else:
            terms.append((sign, 1, 0 if m.group(4) is None else -int(m.group(4))))
        pos = m.end()

    roll_mode = mode if mode in ("normal", "adv", "dis") else "normal"
    is_single_d20 = (
        roll_mode in ("adv", "dis")
        and sum(cnt for _s, cnt, sd in terms if sd == 20) == 1
    )

    detail_parts: list[str] = []
    raw_d20_detail = ""
    raw_d20: Optional[int] = None
    raw_primary_die: Optional[int] = None
    dice_term_count = sum(1 for _s, _cnt, sd in terms if sd > 0)
    total = 0
    nat_tag = ""

    if is_single_d20:
        for idx, (sign, cnt, sd) in enumerate(terms):
            if sd == 20 and cnt == 1:
                r1 = gen.randint(1, 20)
                r2 = gen.randint(1, 20)
                chosen = max(r1, r2) if roll_mode == "adv" else min(r1, r2)
                raw_d20 = chosen
                raw_primary_die = chosen
                total += sign * chosen
                lbl = "Adv" if roll_mode == "adv" else "Dis"
                token = f"[{lbl}: {r1}, {r2} → {chosen}]"
                detail_parts.append(token)
                raw_d20_detail = token
                if chosen == 20:
                    nat_tag = "Nat 20!"
                elif chosen == 1:
                    nat_tag = "Nat 1!"
            elif sd > 0:
                rolls = [gen.randint(1, sd) for _ in range(cnt)]
                sub = sum(rolls)
                total += sign * sub
                prefix = "" if (idx == 0 and sign > 0) else ("+" if sign > 0 else "-")
                detail_parts.append(f"{prefix}{rolls}")
            else:
                flat = -sd
                total += sign * flat
                detail_parts.append(f"{'+' if sign > 0 else '-'}{flat}")
    else:
        for idx, (sign, cnt, sd) in enumerate(terms):
            if sd > 0:
                rolls = [gen.randint(1, sd) for _ in range(cnt)]
                sub = sum(rolls)
                total += sign * sub
                prefix = "" if (idx == 0 and sign > 0) else ("+" if sign > 0 else "-")
                token = f"{prefix}{rolls}"
                detail_parts.append(token)
                if dice_term_count == 1 and cnt == 1:
                    raw_primary_die = rolls[0]
                if cnt == 1 and sd == 20:
                    raw_d20 = rolls[0]
                    raw_d20_detail = f"[{rolls[0]}]"
                    if rolls[0] == 20:
                        nat_tag = "Nat 20!"
                    elif rolls[0] == 1:
                        nat_tag = "Nat 1!"
            else:
                flat = -sd
                total += sign * flat
                prefix = "" if (idx == 0 and sign > 0) else ("+" if sign > 0 else "-")
                detail_parts.append(f"{prefix}{flat}")

    display_total = 20 if nat_tag == "Nat 20!" else (1 if nat_tag == "Nat 1!" else total)
    display_detail = raw_d20_detail if (nat_tag and raw_d20_detail) else " ".join(detail_parts)

    return {
        "expression": cleaned,
        "mode": roll_mode,
        "total": total,
        "display_total": display_total,
        "raw_d20": raw_d20,
        "raw_primary_die": raw_primary_die,
        "detail": " ".join(detail_parts),
        "display_detail": display_detail,
        "nat": nat_tag,
    }


def _resolve_textual_dice_bonus(trailing: str, computed: Optional[ComputedCharacter]) -> int:
    """Resolve trailing '+ your <ability/spellcasting/proficiency/level>' text into an integer."""
    if computed is None or not trailing:
        return 0
    bonus = 0
    for ab in ABILITIES:
        if re.search(rf"\+\s*your\s+{ab}\s+modifier\b", trailing, re.IGNORECASE):
            bonus += int(computed.ability_modifiers.get(ab, 0))
    if re.search(r"\+\s*your\s+spellcasting\s+(?:ability\s+)?modifier\b", trailing, re.IGNORECASE):
        sc = computed.spellcasting
        if sc is not None and sc.ability:
            ab_key = sc.ability.strip().lower()
            if ab_key not in computed.ability_modifiers:
                ab_key = next((k for k, v in ABILITY_ABBR.items() if v.lower() == ab_key), ab_key)
            bonus += int(computed.ability_modifiers.get(ab_key, 0))
    if re.search(r"\+\s*your\s+proficiency\s+bonus\b", trailing, re.IGNORECASE):
        bonus += int(computed.proficiency_bonus or 0)
    if re.search(r"\+\s*your\s+(?:[a-z]+\s+)?level\b", trailing, re.IGNORECASE):
        bonus += int(computed.total_level or 0)
    return bonus


def extract_first_dice_formula(
    html_text: str,
    computed: Optional[ComputedCharacter] = None,
) -> str:
    """Extract the first dice formula (e.g. '8d6' or '1d8+3') from spell/action HTML."""
    plain = html.unescape(_HTML_TAG_RE.sub(" ", html_text or ""))
    m = _DICE_IN_TEXT_RE.search(plain)
    if not m:
        return ""
    base = _normalize_dice_expr(m.group(1))
    if computed is not None:
        tail = plain[m.end() : m.end() + 90].split(".")[0]
        extra = _resolve_textual_dice_bonus(tail, computed)
        if extra:
            terms = _parse_formula_terms(base)
            if terms:
                terms.append([extra, 0])
                formatted = _format_formula_terms(terms)
                if formatted:
                    return formatted
    return base


def _parse_step_word(raw_step: Optional[str]) -> int:
    if not raw_step:
        return 1
    s = raw_step.strip().lower()
    if s in ("2", "two"):
        return 2
    if s in ("3", "three"):
        return 3
    return 1


def _parse_formula_terms(expr: str) -> list[list[int]]:
    """Parse a dice formula into [[signed_count, sides], ...] (sides=0 for flat modifier)."""
    cleaned = (expr or "").strip().replace(" ", "")
    pos = 0
    terms: list[list[int]] = []
    while pos < len(cleaned):
        m = _DICE_TERM_RE.match(cleaned, pos)
        if not m:
            return []
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3) is not None:
            cnt = int(m.group(2)) if m.group(2) else 1
            sides = int(m.group(3))
            terms.append([sign * cnt, sides])
        else:
            val = int(m.group(4) or 0)
            terms.append([sign * val, 0])
        pos = m.end()
    return terms


def _format_formula_terms(terms: list[list[int]]) -> str:
    dice_terms = [[cnt, sd] for cnt, sd in terms if sd > 0 and cnt != 0]
    flat_total = sum(cnt for cnt, sd in terms if sd == 0)
    parts: list[str] = []
    for idx, (cnt, sd) in enumerate(dice_terms):
        if idx == 0:
            parts.append(f"{cnt}d{sd}")
        elif cnt > 0:
            parts.append(f"+{cnt}d{sd}")
        else:
            parts.append(f"{cnt}d{sd}")
    if flat_total > 0:
        parts.append(f"+{flat_total}" if parts else str(flat_total))
    elif flat_total < 0:
        parts.append(str(flat_total))
    return "".join(parts)


def compute_upcast_spell_formula(
    html_text: str,
    base_level: int,
    cast_level: int,
    computed: Optional[ComputedCharacter] = None,
) -> str:
    """Return the base or upcast-scaled dice formula for a spell description."""
    base_formula = extract_first_dice_formula(html_text, computed=computed)
    if not base_formula:
        return ""
    if base_level <= 0 or cast_level <= base_level:
        return base_formula

    plain = re.sub(r"\s+", " ", html.unescape(_HTML_TAG_RE.sub(" ", html_text or ""))).strip()
    sec_m = _UPCAST_SECTION_RE.search(plain)
    search_text = sec_m.group(0) if sec_m else (plain if "slot level" in plain.lower() else "")
    if not search_text:
        return base_formula

    per_step_expr = ""
    step_size = 1
    above_level = base_level

    m = _UPCAST_DICE_RE.search(search_text)
    if m:
        per_step_expr = m.group(1).replace(" ", "")
        step_size = _parse_step_word(m.group(2))
        above_level = int(m.group(3))
    else:
        m = _UPCAST_DICE_REV_RE.search(search_text)
        if m:
            step_size = _parse_step_word(m.group(1))
            above_level = int(m.group(2))
            per_step_expr = m.group(3).replace(" ", "")
        else:
            m = _UPCAST_DICE_DIRECT_RE.search(search_text)
            if m:
                per_step_expr = m.group(1).replace(" ", "")
                step_size = _parse_step_word(m.group(2))
                above_level = int(m.group(3))
            else:
                m = _UPCAST_FLAT_RE.search(search_text)
                if m:
                    per_step_expr = m.group(1)
                    step_size = _parse_step_word(m.group(2))
                    above_level = int(m.group(3))

    if not per_step_expr:
        return base_formula

    steps = max(0, (int(cast_level) - above_level) // max(1, step_size))
    if steps <= 0:
        return base_formula

    base_terms = _parse_formula_terms(base_formula)
    add_terms = _parse_formula_terms(per_step_expr)
    if not base_terms or not add_terms:
        return base_formula

    for add_cnt, add_sd in add_terms:
        scaled_cnt = add_cnt * steps
        merged = False
        for term in base_terms:
            if term[1] == add_sd:
                term[0] += scaled_cnt
                merged = True
                break
        if not merged:
            base_terms.append([scaled_cnt, add_sd])

    return _format_formula_terms(base_terms) or base_formula


def detect_primary_die_sides(expr: str) -> int:
    """Extract the primary die side count (4, 6, 8, 10, 12, 20, 100) from a dice formula."""
    m = re.search(r"[dD](\d+)", expr or "")
    if not m:
        return 20
    sides = int(m.group(1))
    return sides if sides in (4, 6, 8, 10, 12, 20, 100) else 20


def die_icon_name(expr_or_sides: object) -> str:
    """Return the icon asset name ('d4'..'d100') for a die side count or dice expression."""
    if isinstance(expr_or_sides, int):
        sides = expr_or_sides if expr_or_sides in (4, 6, 8, 10, 12, 20, 100) else 20
    else:
        sides = detect_primary_die_sides(str(expr_or_sides or ""))
    return f"d{sides}"


def _active_ui_theme(widget: Optional[QWidget] = None) -> str:
    if widget is not None:
        win = widget.window()
        cfg = getattr(win, "config", None)
        if cfg is not None:
            return "light" if str(getattr(cfg, "theme", "dark")).lower() == "light" else "dark"
    app = QApplication.instance()
    if app is not None:
        return "light" if str(app.property("_aurora_theme") or "dark").lower() == "light" else "dark"
    return "dark"


def _apply_roll_button_die(
    btn: QPushButton,
    formula: str,
    theme: str = "dark",
    size: int = 15,
) -> None:
    apply_button_icon(btn, die_icon_name(formula) if formula else "d20", theme=theme, size=size)
    fit_button(btn)


_FALLBACK_DIE_SVG_TEMPLATES: dict[int, str] = {
    4: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32,5 57,49 32,56 7,49" fill="currentColor" fill-opacity="0.16" '
        'stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>'
        '<polygon points="32,13 49,46 15,46" fill="currentColor" fill-opacity="0.08" '
        'stroke="currentColor" stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="7" y1="49" x2="57" y2="49" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="32" y1="5" x2="32" y2="13" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="57" y1="49" x2="49" y2="46" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="7" y1="49" x2="15" y2="46" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '</svg>'
    ),
    6: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="14,8 50,8 56,14 56,50 50,56 14,56 8,50 8,14" fill="currentColor" fill-opacity="0.16" '
        'stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>'
        '<polygon points="17,17 47,17 47,47 17,47" fill="currentColor" fill-opacity="0.08" '
        'stroke="currentColor" stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="14" y1="8" x2="17" y2="17" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="50" y1="8" x2="47" y2="17" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="56" y1="14" x2="47" y2="17" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="56" y1="50" x2="47" y2="47" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="50" y1="56" x2="47" y2="47" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="14" y1="56" x2="17" y2="47" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="8" y1="50" x2="17" y2="47" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="8" y1="14" x2="17" y2="17" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '</svg>'
    ),
    8: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32,4 57,32 32,60 7,32" fill="currentColor" fill-opacity="0.16" '
        'stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>'
        '<polygon points="32,4 50,41 14,41" fill="currentColor" fill-opacity="0.08" '
        'stroke="currentColor" stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="57" y1="32" x2="50" y2="41" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="7" y1="32" x2="14" y2="41" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="50" y1="41" x2="32" y2="60" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="14" y1="41" x2="32" y2="60" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '</svg>'
    ),
    10: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32,4 57,26 57,36 32,60 7,36 7,26" fill="currentColor" fill-opacity="0.16" '
        'stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>'
        '<polygon points="32,4 46,31 32,46 18,31" fill="currentColor" fill-opacity="0.08" '
        'stroke="currentColor" stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="46" y1="31" x2="57" y2="26" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="46" y1="31" x2="57" y2="36" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="18" y1="31" x2="7" y2="26" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="18" y1="31" x2="7" y2="36" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="32" y1="46" x2="32" y2="60" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '</svg>'
    ),
    12: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32,5 47.9,10.2 57.7,23.7 57.7,40.3 47.9,53.8 32,59 16.1,53.8 6.3,40.3 6.3,23.7 16.1,10.2" '
        'fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="2.9" stroke-linejoin="round"/>'
        '<polygon points="32,16.8 46.5,27.3 40.9,44.3 23.1,44.3 17.5,27.3" fill="currentColor" fill-opacity="0.08" '
        'stroke="currentColor" stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="32" y1="5" x2="32" y2="16.8" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="57.7" y1="23.7" x2="46.5" y2="27.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="47.9" y1="53.8" x2="40.9" y2="44.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="16.1" y1="53.8" x2="23.1" y2="44.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '<line x1="6.3" y1="23.7" x2="17.5" y2="27.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.4" stroke-linecap="round"/>'
        '</svg>'
    ),
    20: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32,5 55.4,18.5 55.4,45.5 32,59 8.6,45.5 8.6,18.5" '
        'fill="currentColor" fill-opacity="0.16" stroke="currentColor" '
        'stroke-width="2.8" stroke-linejoin="round"/>'
        '<polygon points="32,15.3 46.5,40.3 17.5,40.3" '
        'fill="currentColor" fill-opacity="0.08" stroke="currentColor" '
        'stroke-opacity="0.58" stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="32" y1="5" x2="32" y2="15.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="55.4" y1="18.5" x2="32" y2="15.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="8.6" y1="18.5" x2="32" y2="15.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="55.4" y1="18.5" x2="46.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="55.4" y1="45.5" x2="46.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="32" y1="59" x2="46.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="32" y1="59" x2="17.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="8.6" y1="45.5" x2="17.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="8.6" y1="18.5" x2="17.5" y2="40.3" stroke="currentColor" stroke-opacity="0.45" stroke-width="1.35" stroke-linecap="round"/>'
        '</svg>'
    ),
    100: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<polygon points="32.0,5.0 42.3,7.1 51.1,12.9 56.9,21.7 59.0,32.0 56.9,42.3 51.1,51.1 '
        '42.3,56.9 32.0,59.0 21.7,56.9 12.9,51.1 7.1,42.3 5.0,32.0 7.1,21.7 12.9,12.9 21.7,7.1" '
        'fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="2.8" stroke-linejoin="round"/>'
        '<polygon points="32.0,12.5 45.8,18.2 51.5,32.0 45.8,45.8 32.0,51.5 18.2,45.8 12.5,32.0 18.2,18.2" '
        'fill="none" stroke="currentColor" stroke-opacity="0.48" stroke-width="1.25" stroke-linejoin="round"/>'
        '<polygon points="36.0,22.3 41.7,28.0 41.7,36.0 36.0,41.7 28.0,41.7 22.3,36.0 22.3,28.0 28.0,22.3" '
        'fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.58" stroke-width="1.45" stroke-linejoin="round"/>'
        '<line x1="32.0" y1="12.5" x2="32.0" y2="5.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="32.0" y1="12.5" x2="36.0" y2="22.3" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="32.0" y1="12.5" x2="28.0" y2="22.3" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="18.2" x2="51.1" y2="12.9" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="18.2" x2="41.7" y2="28.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="18.2" x2="36.0" y2="22.3" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="51.5" y1="32.0" x2="59.0" y2="32.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="51.5" y1="32.0" x2="41.7" y2="36.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="51.5" y1="32.0" x2="41.7" y2="28.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="45.8" x2="51.1" y2="51.1" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="45.8" x2="36.0" y2="41.7" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="45.8" y1="45.8" x2="41.7" y2="36.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="32.0" y1="51.5" x2="32.0" y2="59.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="32.0" y1="51.5" x2="28.0" y2="41.7" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="32.0" y1="51.5" x2="36.0" y2="41.7" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="45.8" x2="12.9" y2="51.1" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="45.8" x2="22.3" y2="36.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="45.8" x2="28.0" y2="41.7" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="12.5" y1="32.0" x2="5.0" y2="32.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="12.5" y1="32.0" x2="22.3" y2="28.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="12.5" y1="32.0" x2="22.3" y2="36.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="18.2" x2="12.9" y2="12.9" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="18.2" x2="28.0" y2="22.3" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '<line x1="18.2" y1="18.2" x2="22.3" y2="28.0" stroke="currentColor" stroke-opacity="0.42" stroke-width="1.2" stroke-linecap="round"/>'
        '</svg>'
    ),
}


def _load_die_svg_template(sides: int) -> str:
    """Load the polyhedral die SVG from bundled assets/icons, falling back to inline templates."""
    path = get_assets_dir() / "icons" / f"d{sides}.svg"
    if path.is_file():
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            pass
    return _FALLBACK_DIE_SVG_TEMPLATES.get(sides, _FALLBACK_DIE_SVG_TEMPLATES[20])


_DIE_SVG_TEMPLATES: dict[int, str] = {
    sides: _load_die_svg_template(sides)
    for sides in (4, 6, 8, 10, 12, 20, 100)
}

_DIE_TEXT_OFFSETS: dict[int, tuple[float, float]] = {
    4: (0.0, 3.5),
    8: (0.0, -2.0),
    10: (0.0, -2.0),
}


class _AnimatedDiceWidget(QWidget):
    """Smooth SVG polyhedral die roll animation with spin, bounce, and result reveal."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(56, 56)
        self._sides: int = 20
        self._final_value: int = 20
        self._nat_state: str = ""
        self._color_hex: str = "#34d399"
        self._glow_hex: str = "#eab308"
        self._progress: float = 1.0
        self._renderer: Optional[QSvgRenderer] = None

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(480)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)
        self._rebuild_renderer()

    @property
    def is_animating(self) -> bool:
        return self._anim.state() == QVariantAnimation.State.Running

    def _rebuild_renderer(self) -> None:
        svg_tmpl = _DIE_SVG_TEMPLATES.get(self._sides, _DIE_SVG_TEMPLATES[20])
        tinted = svg_tmpl.replace("currentColor", self._color_hex)
        self._renderer = QSvgRenderer(QByteArray(tinted.encode("utf-8")), self)

    def _on_anim_step(self, value: object) -> None:
        self._progress = float(value) if value is not None else 1.0
        self.update()

    def start_roll(
        self,
        sides: int,
        final_value: int,
        nat_state: str = "",
        accent_color: str = "#34d399",
        is_light: bool = False,
    ) -> None:
        self._sides = sides if sides in _DIE_SVG_TEMPLATES else 20
        self._final_value = int(final_value)
        self._nat_state = nat_state
        if nat_state == "crit":
            self._color_hex = "#b45309" if is_light else "#facc15"
            self._glow_hex = "#d97706" if is_light else "#eab308"
        elif nat_state == "fumble":
            self._color_hex = "#dc2626" if is_light else "#f87171"
            self._glow_hex = "#dc2626" if is_light else "#ef4444"
        else:
            self._color_hex = accent_color or "#34d399"
            self._glow_hex = self._color_hex
        self._rebuild_renderer()
        self._anim.stop()
        self._progress = 0.0
        self._anim.start()
        self.update()

    def stop_animation(self) -> None:
        self._anim.stop()
        self._progress = 1.0
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        p = max(0.0, min(1.0, self._progress))
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        angle = 720.0 * p
        hop = -abs(math.sin(p * 2.0 * math.pi)) * (1.0 - p) * 9.0
        scale = 0.84 + 0.24 * math.sin(min(1.0, p * 1.15) * math.pi) if p < 0.92 else 1.0

        if p >= 0.85 and self._nat_state in ("crit", "fumble"):
            glow = QColor(self._glow_hex)
            glow.setAlpha(110)
            painter.setPen(QPen(glow, 2.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(4.0, 4.0, self.width() - 8.0, self.height() - 8.0))

        painter.save()
        painter.translate(cx, cy + hop)
        painter.scale(scale, scale)
        painter.rotate(angle)
        if self._renderer is not None and self._renderer.isValid():
            self._renderer.render(painter, QRectF(-22.0, -22.0, 44.0, 44.0))
        painter.restore()

        # Draw crisp center number: fast face cycling during spin, final result at rest
        if p < 0.85:
            step = int(p * 18)
            shown_num = ((abs(self._final_value) + step * 7) % max(2, self._sides)) + 1
        else:
            shown_num = self._final_value

        f = QFont(self.font())
        f.setBold(True)
        txt = str(shown_num)
        f.setPointSizeF(9.0 if len(txt) >= 3 else 11.0)
        painter.setFont(f)
        painter.setPen(QColor(self._color_hex))
        dx, dy = _DIE_TEXT_OFFSETS.get(self._sides, (0.0, 0.0))
        painter.drawText(
            QRectF(dx, hop + dy, float(self.width()), float(self.height())),
            Qt.AlignmentFlag.AlignCenter,
            txt,
        )
        painter.end()


class _PlayingToastAnchorFilter(QObject):
    """Keep the floating roll popup anchored to the bottom-right corner on resize."""

    def __init__(self, host: QWidget, toast: "_RollPopupToast") -> None:
        super().__init__(host)
        self._host = host
        self._toast = toast

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # type: ignore[override]
        if obj is self._host and event.type() == QEvent.Type.Resize and not self._toast.isHidden():
            self._toast.reposition()
        return False


class _RollPopupToast(QFrame):
    """Non-blocking D&D Beyond-style floating dice roll & rest notification popup."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("RollPopupCard")
        self.setMinimumWidth(290)
        self.setMaximumWidth(380)
        self._reroll_cb: Optional[Callable[[], None]] = None
        self._insp_reroll_cb: Optional[Callable[[], None]] = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(6500)
        self._timer.timeout.connect(self.hide)

        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 10, 14, 10)
        vl.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_title = QLabel("Roll")
        self.lbl_title.setObjectName("TitleText")
        self.lbl_title.setWordWrap(True)
        self.btn_close = QPushButton("")
        self.btn_close.setObjectName("CompactCardBtn")
        self.btn_close.setToolTip("Dismiss")
        apply_button_icon(self.btn_close, "x", size=12)
        self.btn_close.clicked.connect(self.hide)
        fit_button(self.btn_close)
        hdr.addWidget(self.lbl_title, 1)
        hdr.addWidget(self.btn_close)
        vl.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(10)
        self.dice_anim = _AnimatedDiceWidget(self)
        self.lbl_total = QLabel("0")
        self.lbl_total.setObjectName("RollPopupTotal")
        self.lbl_total.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_total.setMinimumWidth(46)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(2)
        self.lbl_expr = QLabel("")
        self.lbl_expr.setObjectName("RollPopupExpr")
        self.lbl_expr.setWordWrap(True)
        self.lbl_detail = QLabel("")
        self.lbl_detail.setObjectName("MutedText")
        self.lbl_detail.setWordWrap(True)
        meta_col.addWidget(self.lbl_expr)
        meta_col.addWidget(self.lbl_detail)

        body.addWidget(self.dice_anim)
        body.addWidget(self.lbl_total)
        body.addLayout(meta_col, 1)
        vl.addLayout(body)

        foot = QHBoxLayout()
        foot.addStretch()
        self.btn_insp_reroll = QPushButton("Re-roll")
        self.btn_insp_reroll.setObjectName("CompactCardBtn")
        self.btn_insp_reroll.setToolTip("Spend 1 Inspiration to Re-roll")
        apply_button_icon(self.btn_insp_reroll, "sparkles", size=13)
        self.btn_insp_reroll.clicked.connect(self._on_insp_reroll_clicked)
        fit_button(self.btn_insp_reroll)
        self.btn_insp_reroll.hide()
        foot.addWidget(self.btn_insp_reroll)

        self.btn_reroll = QPushButton("Re-roll")
        self.btn_reroll.setObjectName("CompactCardBtn")
        apply_button_icon(self.btn_reroll, "dice", size=13)
        self.btn_reroll.clicked.connect(self._on_reroll_clicked)
        fit_button(self.btn_reroll)
        foot.addWidget(self.btn_reroll)
        vl.addLayout(foot)
        self.hide()

    def _set_nat_style(self, nat_state: str) -> None:
        self.setProperty("nat", nat_state)
        self.lbl_total.setProperty("nat", nat_state)
        self.lbl_expr.setProperty("nat", nat_state)
        for w in (self, self.lbl_total, self.lbl_expr):
            w.style().unpolish(w)
            w.style().polish(w)

    def _on_reroll_clicked(self) -> None:
        if callable(self._reroll_cb):
            self._reroll_cb()

    def _on_insp_reroll_clicked(self) -> None:
        if callable(self._insp_reroll_cb):
            self._insp_reroll_cb()

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        self.adjustSize()
        margin = 16
        w = max(self.minimumWidth(), min(self.maximumWidth(), self.sizeHint().width()))
        h = self.sizeHint().height()
        x = max(margin, p.width() - w - margin)
        y = max(margin, p.height() - h - margin)
        self.setGeometry(x, y, w, h)

    def show_roll(
        self,
        label: str,
        res: dict,
        on_reroll: Optional[Callable[[], None]] = None,
        on_insp_reroll: Optional[Callable[[], None]] = None,
    ) -> None:
        self._reroll_cb = on_reroll
        self._insp_reroll_cb = on_insp_reroll
        self.btn_reroll.setVisible(callable(on_reroll))
        self.lbl_total.show()
        self.lbl_title.setText(label)

        if res.get("auto_fail"):
            self.btn_insp_reroll.hide()
            self.dice_anim.stop_animation()
            self.dice_anim.hide()
            self._set_nat_style("fumble")
            self.lbl_total.setText("FAIL")
            self.lbl_expr.setText("Auto-Fail")
            notes = res.get("condition_notes") or []
            self.lbl_detail.setText(" | ".join(str(n) for n in notes) if notes else "Automatic Failure")
            self.show()
            self.raise_()
            self.reposition()
            self._timer.start()
            return

        self.dice_anim.show()
        nat = res.get("nat", "")
        nat_state = "crit" if nat == "Nat 20!" else ("fumble" if nat == "Nat 1!" else "")
        self._set_nat_style(nat_state)
        shown_total = int(res.get("display_total", res["total"]))
        shown_detail = str(res.get("display_detail", res.get("detail", "")))
        self.lbl_total.setText(str(shown_total))
        mode_lbl = {"adv": "Advantage", "dis": "Disadvantage"}.get(res.get("mode", "normal"), "")
        expr_parts = [res.get("expression", "")]
        if mode_lbl:
            expr_parts.append(mode_lbl)
        if nat:
            expr_parts.append(nat)
        self.lbl_expr.setText(" • ".join(p for p in expr_parts if p))
        cond_notes = res.get("condition_notes") or []
        if cond_notes:
            note_txt = " | ".join(str(n) for n in cond_notes)
            self.lbl_detail.setText(f"{shown_detail} • {note_txt}" if shown_detail else note_txt)
        else:
            self.lbl_detail.setText(shown_detail)
        sides = detect_primary_die_sides(str(res.get("expression", "")))
        raw_die = res.get("raw_d20") if res.get("raw_d20") is not None else res.get("raw_primary_die")
        die_value = int(raw_die) if raw_die is not None else shown_total
        win = self.window()
        cfg = getattr(win, "config", None)
        is_light = bool(cfg and str(getattr(cfg, "theme", "dark")).lower() == "light")
        theme = "light" if is_light else "dark"
        accent = "#0f766e" if is_light else "#34d399"
        apply_button_icon(self.btn_close, "x", theme=theme, size=12)
        apply_button_icon(self.btn_reroll, die_icon_name(sides), theme=theme, size=14)
        has_insp = callable(on_insp_reroll)
        apply_button_icon(self.btn_insp_reroll, "sparkles", theme=theme, size=14)
        self.btn_insp_reroll.setVisible(has_insp)
        fit_button(self.btn_insp_reroll)
        self.dice_anim.start_roll(
            sides, die_value, nat_state=nat_state, accent_color=accent, is_light=is_light
        )
        self.show()
        self.raise_()
        self.reposition()
        self._timer.start()

    def show_notice(self, title: str, message: str) -> None:
        self._reroll_cb = None
        self._insp_reroll_cb = None
        win = self.window()
        cfg = getattr(win, "config", None)
        theme = "light" if (cfg and str(getattr(cfg, "theme", "dark")).lower() == "light") else "dark"
        apply_button_icon(self.btn_close, "x", theme=theme, size=12)
        self.btn_insp_reroll.hide()
        self.btn_reroll.hide()
        self.dice_anim.stop_animation()
        self.dice_anim.hide()
        self.lbl_total.hide()
        self._set_nat_style("")
        self.lbl_title.setText(title)
        self.lbl_expr.setText(message)
        self.lbl_detail.setText("")
        self.show()
        self.raise_()
        self.reposition()
        self._timer.start()


class DiceRollerDialog(QDialog):
    """Popup custom dice roller that triggers the floating roll popup."""

    def __init__(
        self,
        get_mode: Callable[[], str],
        set_mode: Callable[[str], None],
        on_roll: Callable[[str, str], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dice Roller")
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setMinimumWidth(360)
        self._on_roll = on_roll
        self._set_mode = set_mode

        vl = QVBoxLayout(self)
        vl.setSpacing(10)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("d20 Mode:"))
        self._mode_btns: dict[str, QPushButton] = {}
        cur_mode = get_mode()
        for mk, ml in (("adv", "Advantage"), ("normal", "Normal"), ("dis", "Disadvantage")):
            b = QPushButton(ml)
            b.setObjectName("PrimaryBtn" if mk == cur_mode else "")
            b.clicked.connect(lambda _=False, m=mk: self._pick_mode(m))
            mode_row.addWidget(b)
            self._mode_btns[mk] = b
        vl.addLayout(mode_row)

        theme = _active_ui_theme(parent)
        quick_grid = QGridLayout()
        quick_grid.setSpacing(6)
        for idx, ds in enumerate((4, 6, 8, 10, 12, 20, 100)):
            db = QPushButton(f"d{ds}")
            apply_button_icon(db, f"d{ds}", theme=theme, size=18)
            db.clicked.connect(lambda _=False, s=ds: self._do_roll(f"d{s}", f"1d{s}"))
            quick_grid.addWidget(db, idx // 4, idx % 4)
        vl.addLayout(quick_grid)

        cust_row = QHBoxLayout()
        self.txt_expr = QLineEdit()
        self.txt_expr.setPlaceholderText("e.g. 2d6+4, 1d20+7, 8d6")
        self.txt_expr.returnPressed.connect(self._roll_custom)
        btn_go = QPushButton("Roll")
        btn_go.setObjectName("PrimaryBtn")
        apply_button_icon(btn_go, "d20", theme=theme, size=15)
        btn_go.clicked.connect(self._roll_custom)
        cust_row.addWidget(self.txt_expr, 1)
        cust_row.addWidget(btn_go)
        vl.addLayout(cust_row)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        vl.addWidget(btns)
        self.ensurePolished()
        ensure_widgets_fit(self)
        self.adjustSize()
        self.setMinimumWidth(max(360, self.sizeHint().width() + 8))

    def sync_mode(self, mode: str) -> None:
        normalized = mode if mode in ("adv", "normal", "dis") else "normal"
        for mk, btn in self._mode_btns.items():
            btn.setObjectName("PrimaryBtn" if mk == normalized else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _pick_mode(self, mode: str) -> None:
        self._set_mode(mode)
        self.sync_mode(mode)

    def _do_roll(self, label: str, expr: str) -> None:
        self._on_roll(label, expr)

    def _roll_custom(self) -> None:
        expr = self.txt_expr.text().strip()
        if expr:
            self._on_roll("Custom Roll", expr)


class RollHistoryDialog(QDialog):
    """Popup roll & action history log."""

    def __init__(
        self,
        history: list[str],
        on_clear: Callable[[], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Roll & Action Log")
        self.resize(460, 380)
        self._on_clear = on_clear

        vl = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setHtml("<br/>".join(history) if history else "<p style='color:#9aa0a6;'>No rolls or actions logged yet.</p>")
        vl.addWidget(self.browser, 1)

        row = QHBoxLayout()
        btn_clr = QPushButton("Clear Log")
        btn_clr.clicked.connect(self._clear)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        row.addWidget(btn_clr)
        row.addStretch()
        row.addWidget(btns)
        vl.addLayout(row)
        ensure_widgets_fit(self)

    def _clear(self) -> None:
        self._on_clear()
        self.browser.setHtml("<p style='color:#9aa0a6;'>Log cleared.</p>")


class ShortRestDialog(QDialog):
    """Dialog for spending Hit Dice during a Short Rest when Hit Dice mode is enabled."""

    def __init__(
        self,
        hd_pools: list[tuple[str, str, int, int]],
        con_mod: int,
        pact_avail_info: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Short Rest (Hit Dice)")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            f"Choose Hit Dice to roll and spend (each die heals roll + CON {_fmt_mod(con_mod)}, min 1)."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._spins: dict[str, QSpinBox] = {}
        if hd_pools:
            grid = QGridLayout()
            for row, (hd_key, label, remaining, total) in enumerate(hd_pools):
                grid.addWidget(QLabel(f"{label} ({remaining}/{total} left):"), row, 0)
                spn = QSpinBox()
                spn.setRange(0, max(0, remaining))
                spn.setValue(0)
                spn.setEnabled(remaining > 0)
                grid.addWidget(spn, row, 1)
                self._spins[hd_key] = spn
            layout.addLayout(grid)
        else:
            no_hd = QLabel("No Hit Dice available.")
            no_hd.setObjectName("MutedText")
            layout.addWidget(no_hd)

        if pact_avail_info:
            pact_lbl = QLabel(pact_avail_info)
            pact_lbl.setObjectName("AccentText")
            pact_lbl.setWordWrap(True)
            layout.addWidget(pact_lbl)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Take Short Rest")
            ok_btn.setObjectName("PrimaryBtn")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)
        ensure_widgets_fit(self)

    def selected_hit_dice(self) -> dict[str, int]:
        return {k: spn.value() for k, spn in self._spins.items() if spn.value() > 0}

