"""D&D Beyond-style interactive Playing Sheet, Dice Popups & Spacious Spellbook/Spell Tracking."""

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
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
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
    QProgressBar,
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

from ...animal_forms import (
    all_animal_forms,
    compute_active_wildshape_overlay,
    compute_animal_form_access,
    compute_transformed_stats,
    find_animal_form,
    has_wildshape_feature,
    is_form_eligible,
    render_animal_form_html,
    wildshape_max_uses,
)
from ...engine import (
    CONDITION_EFFECT_SUMMARIES,
    INCAPACITATING_CONDITIONS,
    evaluate_roll_modifiers,
    exhaustion_summary,
    is_spell_always_prepared,
    is_spell_concentration,
    is_spell_eligible_for_caster,
    is_spell_ritual,
    manual_prepared_spell_ids,
    spell_school,
)
from ...equipment import (
    get_equipment_pack_contents,
    is_equipment_pack,
    unpack_equipment_pack,
)
from ...models import ABILITIES, ABILITY_ABBR, SKILLS, ClassSpellcasting, ComputedCharacter, Element
from ...paths import get_assets_dir
from ...pdf_export import (
    _compute_weapon_attack_and_damage,
    _ordered_weapons,
    abbreviate_damage_type,
    categorize_proficiencies,
    full_damage_type,
    is_pdf_clutter_feature,
    weapon_range_text,
)
from ...rules_55e import WEAPON_MASTERY_DESCRIPTIONS, get_weapon_mastery
from ..icons import apply_button_icon, refresh_themed_icons, svg_pixmap
from ..ui_helpers import clear_layout_widgets, clear_table_cell_widgets, configure_dropdown_combo, ensure_widgets_fit, fit_button
from ..widgets.item_icons import _fmt_mod, _item_rarity_info, _spell_level_icon, spell_level_colors

STANDARD_CONDITIONS: tuple[str, ...] = (
    "Blinded",
    "Charmed",
    "Deafened",
    "Frightened",
    "Grappled",
    "Incapacitated",
    "Invisible",
    "Paralyzed",
    "Petrified",
    "Poisoned",
    "Prone",
    "Restrained",
    "Stunned",
    "Unconscious",
)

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
        and sum(cnt for _s, cnt, sd in terms if sd > 0) == 1
        and any(sd == 20 for _s, _cnt, sd in terms)
    )

    detail_parts: list[str] = []
    raw_d20_detail = ""
    raw_d20: Optional[int] = None
    raw_primary_die: Optional[int] = None
    dice_term_count = sum(1 for _s, _cnt, sd in terms if sd > 0)
    total = 0
    nat_tag = ""

    if is_single_d20:
        for sign, cnt, sd in terms:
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


_NON_IMPORTANT_ACTION_NAMES: frozenset[str] = frozenset({
    "guardian",
    "infiltrator",
    "armor model",
    "armor model: guardian",
    "armor model: infiltrator",
    "guardian armor",
    "infiltrator armor",
    "arcane armor",
    "spellcasting",
    "pact magic",
    "cantrips",
    "ritual casting",
    "the right tool for the job",
    "tool expertise",
    "tools of the trade",
    "magic item adept",
    "magic item savant",
    "magic item master",
    "infuse item",
    "infuse items",
    "replicate magic item",
    "extra attack",
    "expertise",
    "jack of all trades",
    "ability score improvement",
    "weapon mastery",
    "darkvision",
    "superior darkvision",
    "fey ancestry",
    "trance",
    "keen senses",
    "dwarven resilience",
    "stonecunning",
    "artificer specialist",
    "armorer",
    "alchemist",
    "artillerist",
    "battle smith",
    "fighting style",
})

_ACTIVE_DESC_PATTERNS = re.compile(
    r"(?:as an action|as a bonus action|as a reaction|use your reaction|"
    r"once per turn|short rest|long rest|per day|dawn|charges?|"
    r"proficiency bonus times|you can use this feature|"
    r"bonus action(?:,| you| to)|reaction(?:,| when| to))",
    re.IGNORECASE,
)


def is_important_action_entry(ent: dict, src_el: Optional[Element]) -> bool:
    """Return True if an action/feature entry represents an active combat action or usable resource."""
    name_l = re.sub(r"\s+", " ", (ent.get("name") or "").strip().lower())
    if not name_l or name_l in _NON_IMPORTANT_ACTION_NAMES:
        return False
    if src_el is not None and is_pdf_clutter_feature(src_el):
        return False
    cat = ent.get("category", "")
    kind = ent.get("kind", "")
    if cat in ("Archetype", "Background Feature") and kind != "action":
        return False

    act_l = (ent.get("action") or "").strip().lower()
    usg_l = (ent.get("usage") or "").strip().lower()
    has_limited_usage = bool(
        usg_l
        and usg_l not in ("at will", "passive", "passive / trait", "—", "-")
        and any(k in usg_l for k in ("/", "rest", "day", "turn", "charge", "point", "use", "short", "long"))
    )
    has_combat_timing = any(k in act_l for k in ("action", "bonus", "reaction", "attack", "free"))

    plain_desc = html.unescape(_HTML_TAG_RE.sub(" ", ent.get("description") or "")).strip()
    has_active_desc = bool(_ACTIVE_DESC_PATTERNS.search(plain_desc))

    if kind == "action":
        if has_combat_timing or has_limited_usage:
            return True
        return has_active_desc

    return has_limited_usage or has_active_desc


_CONSUMABLE_ITEM_RE = re.compile(
    r"\b(?:ammunition|ammo|arrows?|bolts?|sling bullets?|bullets?|needles?|blowgun needles?|"
    r"darts?|cartridges?|potions?|elixirs?|philters?|scrolls?|spell scrolls?|poisons?|"
    r"antitoxins?|acids?|alchemist'?s fire|holy water|oil|vials?|flasks?|rations?|"
    r"torches?|candles?|chalk|caltrops?|ball bearings?|pitons?|healer'?s kits?|"
    r"incense|parchment|paper|bombs?|grenades?|dynamite|gunpowder|smoke|"
    r"dust of|feather token|bead of|elemental gem|salves?|unguents?|consumables?|food|water)\b",
    re.IGNORECASE,
)
_FINITE_ACTION_DESC_RE = re.compile(
    r"(?:once per short rest|once per long rest|short or long rest|finish a short|"
    r"finish a long|regain all expended uses|expend a use|expend one use|"
    r"number of times equal to|times per long rest|times per short rest|charges?\b)",
    re.IGNORECASE,
)


def is_consumable_inventory_item(inv, el: Optional[Element] = None) -> bool:
    """Return True only for ammunition, potions, scrolls, rations, or consumable gear."""
    name_txt = str(getattr(inv, "name", "") or "")
    cat_txt = str(getattr(inv, "category", "") or "")
    el_parts = [name_txt, cat_txt]
    if el is not None:
        el_parts.extend(
            [
                str(el.type or ""),
                str(el.setters.get("category") or ""),
                str(el.setters.get("type") or ""),
                " ".join(el.supports or ()),
            ]
        )
    blob = " ".join(p for p in el_parts if p).strip()
    if _CONSUMABLE_ITEM_RE.search(blob):
        # Do not treat melee/ranged non-ammunition weapons or armors as consumables unless explicitly ammo/darts
        return True
    return False


def is_consumable_action_entry(
    ent: dict, src_el: Optional[Element] = None, current_uses: int = 0
) -> bool:
    """Return True only if an action/feature has finite expended uses or charges."""
    if current_uses > 0:
        return True
    usg_l = (ent.get("usage") or "").strip().lower()
    if usg_l in (
        "",
        "at will",
        "passive",
        "passive / trait",
        "constant",
        "unlimited",
        "—",
        "-",
        "special",
        "1/turn",
        "per turn",
        "once per turn",
    ):
        pass
    elif any(
        k in usg_l
        for k in ("/", "rest", "day", "dawn", "charge", "point", "use", "slot", "die", "dice", "short", "long")
    ):
        return True

    plain_desc = html.unescape(_HTML_TAG_RE.sub(" ", ent.get("description") or "")).strip()
    return bool(_FINITE_ACTION_DESC_RE.search(plain_desc))


def _make_death_save_icon(icon_name: str, size: int = 14) -> QIcon:
    """Build a 2-state SVG icon (light grey off, crisp black on) for Death Save boxes."""
    icon = QIcon()
    for state, color in (
        (QIcon.State.Off, "#8e959e"),
        (QIcon.State.On, "#000000"),
    ):
        p1 = svg_pixmap(icon_name, color, size)
        icon.addPixmap(p1, QIcon.Mode.Normal, state)
        p2 = svg_pixmap(icon_name, color, size * 2)
        p2.setDevicePixelRatio(2.0)
        icon.addPixmap(p2, QIcon.Mode.Normal, state)
    return icon


def _wrap_table_btn(btn: QPushButton) -> QWidget:
    """Wrap a table cell button inside a transparent centered container with breathing margins."""
    wrap = QWidget()
    wrap.setStyleSheet("background:transparent;")
    lay = QHBoxLayout(wrap)
    lay.setContentsMargins(3, 2, 3, 2)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(btn)
    wrap.ensurePolished()
    wrap.updateGeometry()
    return wrap


class _HpTempProgressBar(QProgressBar):
    """Dual-segment HP bar displaying normal HP and distinct cyan/blue Temporary HP."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._current_hp: int = 10
        self._max_hp: int = 10
        self._temp_hp: int = 0
        self._theme: str = "dark"
        self._hp_state: str = "high"
        self.setTextVisible(False)
        self.setFixedHeight(12)

    def temp_hp(self) -> int:
        return self._temp_hp

    def normal_hp_color_hex(self) -> str:
        is_light = str(self._theme).lower() == "light"
        if self._hp_state == "low":
            return "#ef4444"
        if self._hp_state == "mid":
            return "#f59e0b"
        return "#0f766e" if is_light else "#34d399"

    def temp_hp_color_hex(self) -> str:
        is_light = str(self._theme).lower() == "light"
        return "#0284c7" if is_light else "#38bdf8"

    def set_hp_values(self, current_hp: int, max_hp: int, temp_hp: int, theme: str = "dark") -> None:
        self._max_hp = max(1, int(max_hp or 1))
        self._current_hp = max(0, min(self._max_hp, int(current_hp or 0)))
        self._temp_hp = max(0, int(temp_hp or 0))
        self._theme = "light" if str(theme).lower() == "light" else "dark"

        self.setMaximum(self._max_hp)
        self.setValue(self._current_hp)
        ratio = self._current_hp / float(self._max_hp)
        self._hp_state = "high" if ratio > 0.5 else ("mid" if ratio > 0.25 else "low")
        if self.property("hp_state") != self._hp_state:
            self.setProperty("hp_state", self._hp_state)
            self.style().unpolish(self)
            self.style().polish(self)

        tip = f"HP: {self._current_hp} / {self._max_hp}"
        if self._temp_hp > 0:
            tip += f" (+{self._temp_hp} Temp HP)"
        self.setToolTip(tip)
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_light = self._theme == "light"
        track_bg = QColor("#f8f9fa" if is_light else "#121316")
        border_col = QColor("#dadce0" if is_light else "#2c2f36")

        outer_rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(6.0, outer_rect.height() * 0.5)
        painter.setPen(QPen(border_col, 1.0))
        painter.setBrush(track_bg)
        painter.drawRoundedRect(outer_rect, radius, radius)

        inner = outer_rect.adjusted(1.0, 1.0, -1.0, -1.0)
        if inner.width() <= 0 or inner.height() <= 0:
            painter.end()
            return

        clip_path = QPainterPath()
        clip_path.addRoundedRect(inner, max(2.0, radius - 1.0), max(2.0, radius - 1.0))
        painter.setClipPath(clip_path)

        scale_max = float(max(1, self._max_hp, self._current_hp + self._temp_hp))
        norm_w = inner.width() * (self._current_hp / scale_max) if self._current_hp > 0 else 0.0
        temp_w = inner.width() * (self._temp_hp / scale_max) if self._temp_hp > 0 else 0.0

        if self._current_hp > 0:
            norm_w = max(3.0, norm_w)
        if self._temp_hp > 0:
            temp_w = max(3.0, temp_w)
            if norm_w + temp_w > inner.width():
                if norm_w > 0:
                    norm_w = max(0.0, inner.width() - temp_w)
                else:
                    temp_w = inner.width()

        if norm_w > 0:
            painter.fillRect(
                QRectF(inner.left(), inner.top(), norm_w, inner.height()),
                QColor(self.normal_hp_color_hex()),
            )
        if temp_w > 0:
            temp_left = inner.left() + norm_w
            painter.fillRect(
                QRectF(temp_left, inner.top(), temp_w, inner.height()),
                QColor(self.temp_hp_color_hex()),
            )
            if norm_w > 0:
                painter.fillRect(
                    QRectF(temp_left, inner.top(), 1.0, inner.height()),
                    track_bg,
                )
        painter.end()


class PlayingTabMixin:
    """Live D&D Beyond-style character sheet, dice popups, rest tracker, and spacious spellbook."""

    def _build_tab_playing(self) -> QWidget:
        self._play_roll_mode = "normal"
        self._play_roll_history: list[str] = []
        self._play_selected_spell_id: str = ""
        self._play_selected_ws_id: str = ""
        self._play_spell_view_mode: str = "spellbook"  # "spellbook" or "catalog"
        self._play_slots_sig: Optional[tuple] = None
        self._play_cond_sig: Optional[tuple] = None
        self._play_trackers_sig: Optional[tuple] = None
        self._play_limited_sig: Optional[tuple] = None
        self._play_ws_sig: Optional[tuple] = None

        root = QWidget()
        self.playing_tab_root = root
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)

        # --------------------------------------------------------------
        # 1. Compact Top Vitals, HP, Dice Controls & Rest Bar
        # --------------------------------------------------------------
        top_card = QFrame()
        top_card.setObjectName("PlayVitalsCard")
        top_v = QVBoxLayout(top_card)
        top_v.setContentsMargins(12, 8, 12, 8)
        top_v.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(8)

        # HP Section
        hp_box = QWidget()
        hp_l = QVBoxLayout(hp_box)
        hp_l.setContentsMargins(0, 0, 0, 0)
        hp_l.setSpacing(4)

        hp_hdr = QHBoxLayout()
        hp_hdr.setSpacing(6)
        self.lbl_play_hp = QLabel("HP: 10 / 10")
        self.lbl_play_hp.setObjectName("TitleText")
        self.lbl_play_temp_hp = QLabel("")
        self.lbl_play_temp_hp.setObjectName("TempHpText")
        hp_hdr.addWidget(self.lbl_play_hp)
        hp_hdr.addWidget(self.lbl_play_temp_hp)
        hp_hdr.addStretch()
        hp_hdr.addWidget(QLabel("Temp:"))
        self.spn_play_temp_hp = QSpinBox()
        self.spn_play_temp_hp.setRange(0, 999)
        self.spn_play_temp_hp.setFixedWidth(70)
        self.spn_play_temp_hp.valueChanged.connect(self._on_play_temp_hp_changed)
        hp_hdr.addWidget(self.spn_play_temp_hp)
        hp_l.addLayout(hp_hdr)

        self.play_hp_bar = _HpTempProgressBar()
        self.play_hp_bar.setObjectName("HpBar")
        hp_l.addWidget(self.play_hp_bar)

        hp_ctrl = QHBoxLayout()
        hp_ctrl.setSpacing(3)
        self.spn_play_hp_amount = QSpinBox()
        self.spn_play_hp_amount.setObjectName("HpAmountSpin")
        self.spn_play_hp_amount.setRange(1, 999)
        self.spn_play_hp_amount.setValue(1)
        self.spn_play_hp_amount.setMinimumWidth(68)
        self.spn_play_hp_amount.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_play_hp_amount.setToolTip("Damage amount")
        if self.spn_play_hp_amount.lineEdit() is not None:
            self.spn_play_hp_amount.lineEdit().returnPressed.connect(
                lambda: self._apply_play_damage(self.spn_play_hp_amount.value())
            )
        self.btn_play_damage = QPushButton("Damage")
        self.btn_play_damage.setObjectName("DangerBtn")
        self.btn_play_damage.setProperty("hp_btn", True)
        self.btn_play_damage.clicked.connect(
            lambda: self._apply_play_damage(self.spn_play_hp_amount.value())
        )
        self.spn_play_heal_amount = QSpinBox()
        self.spn_play_heal_amount.setObjectName("HpAmountSpin")
        self.spn_play_heal_amount.setRange(1, 999)
        self.spn_play_heal_amount.setValue(1)
        self.spn_play_heal_amount.setMinimumWidth(68)
        self.spn_play_heal_amount.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.spn_play_heal_amount.setToolTip("Heal amount")
        if self.spn_play_heal_amount.lineEdit() is not None:
            self.spn_play_heal_amount.lineEdit().returnPressed.connect(
                lambda: self._apply_play_heal(self.spn_play_heal_amount.value())
            )
        self.btn_play_heal = QPushButton("Heal")
        self.btn_play_heal.setObjectName("PrimaryBtn")
        self.btn_play_heal.setProperty("hp_btn", True)
        self.btn_play_heal.clicked.connect(
            lambda: self._apply_play_heal(self.spn_play_heal_amount.value())
        )
        fit_button(self.btn_play_damage)
        fit_button(self.btn_play_heal)
        hp_ctrl.addWidget(self.spn_play_hp_amount, 3)
        hp_ctrl.addWidget(self.btn_play_damage, 2)
        hp_ctrl.addWidget(self.spn_play_heal_amount, 3)
        hp_ctrl.addWidget(self.btn_play_heal, 2)
        self.btn_play_hp_full = QPushButton("Full")
        self.btn_play_hp_full.setObjectName("HpQuickBtn")
        self.btn_play_hp_full.clicked.connect(self._restore_play_full_hp)
        fit_button(self.btn_play_hp_full)
        hp_ctrl.addWidget(self.btn_play_hp_full, 1)
        hp_l.addLayout(hp_ctrl)
        row1.addWidget(hp_box, 1)

        # Vitals Strip (square uniform cards)
        vitals_box = QHBoxLayout()
        vitals_box.setSpacing(5)
        vitals_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.play_vital_vals: dict[str, QLabel] = {}
        self.play_vital_pills: list[QFrame] = []
        for key, title in (("ac", "AC"), ("speed", "Speed"), ("prof", "Prof."), ("pp", "Perc.")):
            pill = QFrame()
            pill.setObjectName("PlayVitalPill")
            pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            if key == "pp":
                pill.setToolTip("Passive Perception")
            pl = QVBoxLayout(pill)
            pl.setContentsMargins(6, 4, 6, 4)
            pl.setSpacing(1)
            pl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tl = QLabel(title)
            tl.setObjectName("PlayVitalLabel")
            tl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vl = QLabel("—")
            vl.setObjectName("PlayVitalValue")
            vl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(tl)
            pl.addWidget(vl)
            vitals_box.addWidget(pill)
            self.play_vital_vals[key] = vl
            self.play_vital_pills.append(pill)

        init_pill = QFrame()
        init_pill.setObjectName("PlayVitalPill")
        init_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        il = QVBoxLayout(init_pill)
        il.setContentsMargins(6, 4, 6, 4)
        il.setSpacing(2)
        il.setAlignment(Qt.AlignmentFlag.AlignCenter)
        it = QLabel("Initiative")
        it.setObjectName("PlayVitalLabel")
        it.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_play_init = QPushButton("+0")
        self.btn_play_init.setObjectName("PlayVitalRollBtn")
        self.btn_play_init.setToolTip("Roll Initiative (1d20 + Initiative)")
        self.btn_play_init.clicked.connect(self._roll_play_initiative)
        fit_button(self.btn_play_init)
        il.addWidget(it)
        il.addWidget(self.btn_play_init)
        vitals_box.addWidget(init_pill)
        self.play_vital_pills.append(init_pill)
        self._sync_play_vital_pill_widths()
        row1.addLayout(vitals_box, 0)

        # Rest & Inspiration Controls
        rest_col = QVBoxLayout()
        rest_col.setSpacing(4)
        rest_row = QHBoxLayout()
        rest_row.setSpacing(6)
        self.btn_play_insp_minus = QPushButton("")
        self.btn_play_insp_minus.setObjectName("TableStepperBtn")
        self.btn_play_insp_minus.setToolTip("Spend 1 Inspiration")
        apply_button_icon(self.btn_play_insp_minus, "minus", size=11)
        self.btn_play_insp_minus.clicked.connect(lambda: self._adjust_play_inspiration(-1))
        self.btn_play_inspiration = QPushButton("Inspiration: 0")
        self.btn_play_inspiration.setProperty("compact", True)
        apply_button_icon(self.btn_play_inspiration, "sparkles", size=14)
        self.btn_play_inspiration.clicked.connect(self._on_play_inspiration_clicked)
        self.btn_play_insp_plus = QPushButton("")
        self.btn_play_insp_plus.setObjectName("TableStepperBtn")
        self.btn_play_insp_plus.setToolTip("Add 1 Inspiration")
        apply_button_icon(self.btn_play_insp_plus, "plus", size=11)
        self.btn_play_insp_plus.clicked.connect(lambda: self._adjust_play_inspiration(1))
        self.btn_play_short_rest = QPushButton("Short Rest")
        self.btn_play_short_rest.setProperty("compact", True)
        apply_button_icon(self.btn_play_short_rest, "sun", size=14)
        self.btn_play_short_rest.clicked.connect(self._on_short_rest_clicked)
        self.btn_play_long_rest = QPushButton("Long Rest")
        self.btn_play_long_rest.setProperty("compact", True)
        apply_button_icon(self.btn_play_long_rest, "moon", size=14)
        self.btn_play_long_rest.setObjectName("PrimaryBtn")
        self.btn_play_long_rest.setToolTip(
            "Long Rest: restores Full HP, clears Temp HP, all Spell & Pact slots, and half Hit Dice"
        )
        self.btn_play_long_rest.clicked.connect(self._perform_long_rest)
        rest_row.addWidget(self.btn_play_insp_minus)
        rest_row.addWidget(self.btn_play_inspiration)
        rest_row.addWidget(self.btn_play_insp_plus)
        rest_row.addWidget(self.btn_play_short_rest)
        rest_row.addWidget(self.btn_play_long_rest)
        rest_col.addLayout(rest_row)

        ds_row = QHBoxLayout()
        ds_row.setSpacing(4)
        ds_row.addWidget(QLabel("Death Saves:"))
        self.chk_play_ds_succ: list[QPushButton] = []
        ds_check_icon = _make_death_save_icon("check", 14)
        for idx in range(3):
            cb = QPushButton("")
            cb.setObjectName("DeathSaveBox")
            cb.setProperty("ds_kind", "succ")
            cb.setCheckable(True)
            cb.setProperty("_aurora_ds_icon", "check")
            cb.setIcon(ds_check_icon)
            cb.setIconSize(QSize(14, 14))
            cb.setToolTip(f"Death Save Success {idx + 1}")
            cb.toggled.connect(lambda _chk: self._on_play_death_saves_changed())
            ds_row.addWidget(cb)
            self.chk_play_ds_succ.append(cb)
        ds_row.addSpacing(8)
        self.chk_play_ds_fail: list[QPushButton] = []
        ds_x_icon = _make_death_save_icon("x", 14)
        for idx in range(3):
            cb = QPushButton("")
            cb.setObjectName("DeathSaveBox")
            cb.setProperty("ds_kind", "fail")
            cb.setCheckable(True)
            cb.setProperty("_aurora_ds_icon", "x")
            cb.setIcon(ds_x_icon)
            cb.setIconSize(QSize(14, 14))
            cb.setToolTip(f"Death Save Failure {idx + 1}")
            cb.toggled.connect(lambda _chk: self._on_play_death_saves_changed())
            ds_row.addWidget(cb)
            self.chk_play_ds_fail.append(cb)
        self.btn_play_ds_reset = QPushButton("Reset")
        self.btn_play_ds_reset.setObjectName("CompactCardBtn")
        self.btn_play_ds_reset.clicked.connect(self._reset_play_death_saves)
        ds_row.addWidget(self.btn_play_ds_reset)
        ds_row.addStretch()
        rest_col.addLayout(ds_row)
        row1.addLayout(rest_col, 0)
        top_v.addLayout(row1)

        # Row 2: Compact Dice Mode + Popup Roller / Log + Conditions + Exhaustion + Concentration
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.play_mode_btns: dict[str, QPushButton] = {}
        for m_key, m_lbl in (("adv", "Adv"), ("normal", "Normal"), ("dis", "Dis")):
            mb = QPushButton(m_lbl)
            mb.setObjectName("PrimaryBtn" if m_key == "normal" else "CompactCardBtn")
            mb.clicked.connect(lambda _=False, mk=m_key: self._set_play_roll_mode(mk))
            row2.addWidget(mb)
            self.play_mode_btns[m_key] = mb

        self.btn_play_dice_dialog = QPushButton("Dice Roller")
        self.btn_play_dice_dialog.setObjectName("CompactCardBtn")
        apply_button_icon(self.btn_play_dice_dialog, "dice", size=14)
        self.btn_play_dice_dialog.clicked.connect(self._open_dice_roller_dialog)
        row2.addWidget(self.btn_play_dice_dialog)

        self.btn_play_log_dialog = QPushButton("Log (0)")
        self.btn_play_log_dialog.setObjectName("CompactCardBtn")
        self.btn_play_log_dialog.clicked.connect(self._open_roll_history_dialog)
        row2.addWidget(self.btn_play_log_dialog)

        row2.addSpacing(8)
        row2.addWidget(QLabel("Conditions:"))
        self.cmb_play_condition = QComboBox()
        self.cmb_play_condition.addItem("+ Add…", "")
        for cond in STANDARD_CONDITIONS:
            self.cmb_play_condition.addItem(cond, cond)
        configure_dropdown_combo(self.cmb_play_condition, max_visible=14)
        self.cmb_play_condition.currentIndexChanged.connect(self._on_play_add_condition)
        row2.addWidget(self.cmb_play_condition)

        self.play_conditions_host = QWidget()
        self.play_conditions_layout = QHBoxLayout(self.play_conditions_host)
        self.play_conditions_layout.setContentsMargins(0, 0, 0, 0)
        self.play_conditions_layout.setSpacing(4)
        row2.addWidget(self.play_conditions_host, 1)

        row2.addWidget(QLabel("Exh:"))
        self.spn_play_exhaustion = QSpinBox()
        self.spn_play_exhaustion.setRange(0, 6)
        self.spn_play_exhaustion.setFixedWidth(58)
        self.spn_play_exhaustion.valueChanged.connect(self._on_play_exhaustion_changed)
        row2.addWidget(self.spn_play_exhaustion)

        self.play_conc_banner = QFrame()
        self.play_conc_banner.setObjectName("ConcentrationBanner")
        conc_l = QHBoxLayout(self.play_conc_banner)
        conc_l.setContentsMargins(10, 2, 8, 2)
        conc_l.setSpacing(6)
        self.lbl_play_concentration = QLabel("Concentrating: —")
        self.lbl_play_concentration.setObjectName("AccentText")
        self.btn_play_conc_save = QPushButton("CON Save")
        self.btn_play_conc_save.setObjectName("CompactCardBtn")
        self.btn_play_conc_save.clicked.connect(self._roll_concentration_save)
        self.btn_play_conc_drop = QPushButton("Drop")
        self.btn_play_conc_drop.setObjectName("CompactCardBtn")
        self.btn_play_conc_drop.clicked.connect(self._drop_concentration)
        conc_l.addWidget(self.lbl_play_concentration)
        conc_l.addWidget(self.btn_play_conc_save)
        conc_l.addWidget(self.btn_play_conc_drop)
        self.play_conc_banner.hide()
        row2.addWidget(self.play_conc_banner)

        top_v.addLayout(row2)

        # Row 3: Active Wild Shape Banner (hidden unless transformed)
        self.play_ws_banner = QFrame()
        self.play_ws_banner.setObjectName("WildShapeBanner")
        ws_bl = QHBoxLayout(self.play_ws_banner)
        ws_bl.setContentsMargins(10, 4, 8, 4)
        ws_bl.setSpacing(8)
        self.lbl_play_ws_banner = QLabel("Wild Shape Active")
        self.lbl_play_ws_banner.setObjectName("AccentText")
        self.lbl_play_ws_banner.setWordWrap(True)
        self.btn_play_ws_banner_switch = QPushButton("Wild Shapes")
        self.btn_play_ws_banner_switch.setObjectName("CompactCardBtn")
        apply_button_icon(self.btn_play_ws_banner_switch, "paw", size=14)
        self.btn_play_ws_banner_switch.clicked.connect(self._focus_play_wildshape_tab)
        fit_button(self.btn_play_ws_banner_switch)
        self.btn_play_ws_banner_revert = QPushButton("Revert")
        self.btn_play_ws_banner_revert.setObjectName("DangerBtn")
        self.btn_play_ws_banner_revert.setProperty("compact", True)
        self.btn_play_ws_banner_revert.clicked.connect(lambda: self._revert_play_wildshape())
        fit_button(self.btn_play_ws_banner_revert)
        ws_bl.addWidget(self.lbl_play_ws_banner, 1)
        ws_bl.addWidget(self.btn_play_ws_banner_switch)
        ws_bl.addWidget(self.btn_play_ws_banner_revert)
        self.play_ws_banner.hide()
        top_v.addWidget(self.play_ws_banner)

        outer.addWidget(top_card)

        # --------------------------------------------------------------
        # 2. Main Body Splitter (Slim Stats Rail + Spacious Right Tabs)
        # --------------------------------------------------------------
        body_split = QSplitter(Qt.Orientation.Horizontal)

        left_scroll = QScrollArea()
        self.play_left_scroll = left_scroll
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(315)
        left_scroll.setMaximumWidth(410)
        left_host = QWidget()
        left_l = QVBoxLayout(left_host)
        left_l.setContentsMargins(0, 0, 6, 0)
        left_l.setSpacing(8)

        # Abilities 3x2 Grid
        ab_box = QGroupBox("Abilities")
        self.play_ab_box = ab_box
        ab_grid = QGridLayout(ab_box)
        ab_grid.setSpacing(5)
        self.play_ab_btns: dict[str, QPushButton] = {}
        self.play_ab_scores: dict[str, QLabel] = {}
        for idx, ab in enumerate(ABILITIES):
            r, c = divmod(idx, 3)
            card = QFrame()
            card.setObjectName("StatPillBox")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(5, 4, 5, 4)
            cl.setSpacing(2)
            lbl_n = QLabel(ABILITY_ABBR[ab])
            lbl_n.setObjectName("StatLabel")
            lbl_n.setAlignment(Qt.AlignmentFlag.AlignCenter)
            btn_m = QPushButton("+0")
            btn_m.setObjectName("PlayRollBtn")
            btn_m.setToolTip(f"Roll {ab.title()} check")
            btn_m.clicked.connect(lambda _=False, a=ab: self._roll_play_ability(a))
            lbl_s = QLabel("10")
            lbl_s.setObjectName("OverviewSubStat")
            lbl_s.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cl.addWidget(lbl_n)
            cl.addWidget(btn_m)
            cl.addWidget(lbl_s)
            ab_grid.addWidget(card, r, c)
            self.play_ab_btns[ab] = btn_m
            self.play_ab_scores[ab] = lbl_s
        left_l.addWidget(ab_box)

        # Saving Throws (2x3)
        save_box = QGroupBox("Saving Throws")
        save_grid = QGridLayout(save_box)
        save_grid.setSpacing(4)
        self.play_save_btns: dict[str, QPushButton] = {}
        self.play_save_labels: dict[str, QLabel] = {}
        for idx, ab in enumerate(ABILITIES):
            r, c = divmod(idx, 2)
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(2, 1, 2, 1)
            rl.setSpacing(4)
            lbl_s = QLabel(f"○ {ABILITY_ABBR[ab]} (10)")
            btn_s = QPushButton("+0")
            btn_s.setObjectName("PlayRollBtn")
            btn_s.clicked.connect(lambda _=False, a=ab: self._roll_play_save(a))
            rl.addWidget(lbl_s, 1)
            rl.addWidget(btn_s)
            save_grid.addWidget(row_w, r, c)
            self.play_save_labels[ab] = lbl_s
            self.play_save_btns[ab] = btn_s
        left_l.addWidget(save_box)

        # Skills Table
        skill_box = QGroupBox("Skills")
        sk_l = QVBoxLayout(skill_box)
        sk_l.setSpacing(4)
        self.txt_play_skill_search = QLineEdit()
        self.txt_play_skill_search.setPlaceholderText("Filter skills…")
        self.txt_play_skill_search.textChanged.connect(self._filter_play_skills)
        sk_l.addWidget(self.txt_play_skill_search)

        self.tbl_play_skills = QTableWidget(len(SKILLS), 4)
        self.tbl_play_skills.setObjectName("CompactScoreTable")
        self.tbl_play_skills.setHorizontalHeaderLabels(["Skill", "Attr", "Roll", "Score"])
        sk_hdr = self.tbl_play_skills.horizontalHeader()
        sk_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        sk_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        sk_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        sk_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_skills.setColumnWidth(1, 44)
        self.tbl_play_skills.setColumnWidth(2, 52)
        self.tbl_play_skills.setColumnWidth(3, 48)
        self.tbl_play_skills.verticalHeader().setVisible(False)
        self.tbl_play_skills.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_skills.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_play_skills.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.play_skill_btns: dict[str, QPushButton] = {}
        for r_idx, (sk_name, sk_ab) in enumerate(SKILLS):
            self.tbl_play_skills.setItem(r_idx, 0, QTableWidgetItem(f"○ {sk_name}"))
            ab_it = QTableWidgetItem(ABILITY_ABBR[sk_ab])
            ab_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_skills.setItem(r_idx, 1, ab_it)
            rb = QPushButton("+0")
            rb.setObjectName("PlaySkillRollBtn")
            rb.clicked.connect(lambda _=False, sn=sk_name: self._roll_play_skill(sn))
            fit_button(rb)
            cell_w = QWidget()
            cell_w.setStyleSheet("background:transparent;")
            cl = QHBoxLayout(cell_w)
            cl.setContentsMargins(2, 1, 2, 1)
            cl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cl.addWidget(rb)
            self.tbl_play_skills.setCellWidget(r_idx, 2, cell_w)
            pass_it = QTableWidgetItem("10")
            pass_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_skills.setItem(r_idx, 3, pass_it)
            self.play_skill_btns[sk_name] = rb
        self._layout_play_skills_table()
        sk_l.addWidget(self.tbl_play_skills)
        self.lbl_play_passives = QLabel("Passives — Perc: 10 • Inv: 10 • Ins: 10")
        self.lbl_play_passives.setObjectName("AccentText")
        self.lbl_play_passives.setWordWrap(True)
        sk_l.addWidget(self.lbl_play_passives)
        left_l.addWidget(skill_box)
        left_l.addStretch()

        left_scroll.setWidget(left_host)
        body_split.addWidget(left_scroll)

        # Right Sub-Tabs
        self.play_right_tabs = QTabWidget()
        self.play_right_tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.play_right_tabs.setUsesScrollButtons(True)
        self._play_actions_tab_widget = self._build_play_actions_subtab()
        self._play_spells_tab_widget = self._build_play_spells_subtab()
        self._play_wildshape_tab_widget = self._build_play_wildshape_subtab()
        self._play_inventory_tab_widget = self._build_play_inventory_subtab()
        self._play_trackers_tab_widget = self._build_play_trackers_subtab()
        self._play_features_tab_widget = self._build_play_features_subtab()
        self._play_notes_tab_widget = self._build_play_notes_subtab()

        self.play_right_tabs.addTab(self._play_actions_tab_widget, "Actions")
        self.play_right_tabs.addTab(self._play_spells_tab_widget, "Spells")
        self.play_right_tabs.addTab(self._play_inventory_tab_widget, "Inventory")
        self.play_right_tabs.addTab(self._play_trackers_tab_widget, "Trackers")
        self.play_right_tabs.addTab(self._play_features_tab_widget, "Features")
        self.play_right_tabs.addTab(self._play_notes_tab_widget, "Notes")

        body_split.addWidget(self.play_right_tabs)
        body_split.setSizes([340, 1025])
        outer.addWidget(body_split, 1)

        # Floating bottom-right Roll & Action Popup Toast
        self.play_roll_popup = _RollPopupToast(root)
        self._play_toast_anchor = _PlayingToastAnchorFilter(root, self.play_roll_popup)
        root.installEventFilter(self._play_toast_anchor)
        self._sync_playing_short_rest_tooltip()
        return root

    def _build_play_spells_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        # Compact Spellcasting Summary + Quick Attack
        hdr_card = QFrame()
        hdr_card.setObjectName("SidebarCard")
        hc = QHBoxLayout(hdr_card)
        hc.setContentsMargins(10, 7, 10, 7)
        hc.setSpacing(8)
        self.lbl_play_spell_summary = QLabel("No active spellcasting.")
        self.lbl_play_spell_summary.setObjectName("AccentText")
        self.lbl_play_spell_summary.setWordWrap(True)
        self.btn_play_spell_attack = QPushButton("Spell Attack +0")
        self.btn_play_spell_attack.setObjectName("PlayRollBtn")
        self.btn_play_spell_attack.clicked.connect(self._roll_play_spell_attack)
        self.btn_play_reset_slots = QPushButton("Reset All Slots")
        self.btn_play_reset_slots.setObjectName("CompactCardBtn")
        self.btn_play_reset_slots.clicked.connect(self._reset_all_play_slots)
        btn_manage_sp = QPushButton("Spells Tab")
        btn_manage_sp.setObjectName("CompactCardBtn")
        btn_manage_sp.clicked.connect(lambda: self._switch_builder_tab(8))
        hc.addWidget(self.lbl_play_spell_summary, 1)
        hc.addWidget(self.btn_play_spell_attack)
        hc.addWidget(self.btn_play_reset_slots)
        hc.addWidget(btn_manage_sp)
        v.addWidget(hdr_card)

        # Single-Row Spell Slot & Pact Magic Tracking Bar (horizontally scrollable if many levels)
        self.play_slots_box = QGroupBox("Spell Slots && Pact Magic Tracking")
        self.play_slots_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        sl_outer = QVBoxLayout(self.play_slots_box)
        sl_outer.setContentsMargins(6, 10, 6, 4)
        sl_outer.setSpacing(2)
        self.play_slots_scroll = QScrollArea()
        self.play_slots_scroll.setWidgetResizable(True)
        self.play_slots_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.play_slots_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.play_slots_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.play_slots_scroll.setMaximumHeight(max(48, round(52 * self.config.ui_scale)))
        self.play_slots_container = QWidget()
        self.play_slots_layout = QGridLayout(self.play_slots_container)
        self.play_slots_layout.setContentsMargins(0, 0, 0, 0)
        self.play_slots_layout.setSpacing(4)
        self.play_slots_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.play_slots_scroll.setWidget(self.play_slots_container)
        sl_outer.addWidget(self.play_slots_scroll)
        v.addWidget(self.play_slots_box)

        # Side-by-Side Horizontal Splitter: Selectable Spells (Left) + Rich Description (Right)
        self.play_spell_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.play_spell_splitter.setMinimumHeight(260)

        # Left Pane: Mode Toggle + Filters + Spacious Spells Table
        sp_left = QWidget()
        spl_l = QVBoxLayout(sp_left)
        spl_l.setContentsMargins(0, 0, 4, 0)
        spl_l.setSpacing(6)

        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(6)
        self.btn_play_mode_spellbook = QPushButton("My Spellbook")
        self.btn_play_mode_spellbook.setObjectName("PrimaryBtn")
        self.btn_play_mode_spellbook.clicked.connect(lambda: self._set_play_spell_view_mode("spellbook"))
        self.btn_play_mode_catalog = QPushButton("Browse / Add Spells")
        self.btn_play_mode_catalog.clicked.connect(lambda: self._set_play_spell_view_mode("catalog"))
        self.lbl_play_spell_count = QLabel("")
        self.lbl_play_spell_count.setObjectName("MutedText")
        mode_bar.addWidget(self.btn_play_mode_spellbook)
        mode_bar.addWidget(self.btn_play_mode_catalog)
        mode_bar.addStretch()
        mode_bar.addWidget(self.lbl_play_spell_count)
        spl_l.addLayout(mode_bar)

        flt = QHBoxLayout()
        flt.setSpacing(6)
        self.txt_play_spell_search = QLineEdit()
        self.txt_play_spell_search.setPlaceholderText("Search spells…")
        self.txt_play_spell_search.textChanged.connect(self._sync_playing_spellbook_table)
        self.cmb_play_spell_level = QComboBox()
        self.cmb_play_spell_level.addItem("All Levels", "")
        self.cmb_play_spell_level.addItem("Cantrips (0)", "0")
        for lvl in range(1, 10):
            self.cmb_play_spell_level.addItem(f"Level {lvl}", str(lvl))
        self.cmb_play_spell_level.currentIndexChanged.connect(self._sync_playing_spellbook_table)
        self.cmb_play_spell_tag = QComboBox()
        self.cmb_play_spell_tag.addItem("All Types", "")
        self.cmb_play_spell_tag.addItem("Ritual", "ritual")
        self.cmb_play_spell_tag.addItem("Concentration", "concentration")
        self.cmb_play_spell_tag.addItem("Action", "action")
        self.cmb_play_spell_tag.addItem("Bonus Action", "bonus")
        self.cmb_play_spell_tag.addItem("Reaction", "reaction")
        self.cmb_play_spell_tag.currentIndexChanged.connect(self._sync_playing_spellbook_table)
        flt.addWidget(self.txt_play_spell_search, 2)
        flt.addWidget(self.cmb_play_spell_level, 1)
        flt.addWidget(self.cmb_play_spell_tag, 1)
        spl_l.addLayout(flt)

        flt2 = QHBoxLayout()
        self.chk_play_prepared_only = QCheckBox("Prepared / Cantrips Only")
        self.chk_play_prepared_only.stateChanged.connect(self._sync_playing_spellbook_table)
        self.chk_play_eligible_only = QCheckBox("Class / Eligible Spells Only")
        self.chk_play_eligible_only.setChecked(True)
        self.chk_play_eligible_only.stateChanged.connect(self._sync_playing_spellbook_table)
        self.chk_play_eligible_only.hide()
        flt2.addWidget(self.chk_play_prepared_only)
        flt2.addWidget(self.chk_play_eligible_only)
        flt2.addStretch()
        spl_l.addLayout(flt2)

        self.tbl_play_spells = QTableWidget(0, 6)
        self.tbl_play_spells.setHorizontalHeaderLabels(["Spell", "Lvl", "Time", "Range", "Prep", "Cast"])
        self.tbl_play_spells.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_spells.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_spells.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_spells.setIconSize(QSize(40, 24))
        self.tbl_play_spells.verticalHeader().setVisible(False)
        psh = self.tbl_play_spells.horizontalHeader()
        psh.setSectionsClickable(True)
        psh.setSortIndicatorShown(True)
        psh.setSortIndicator(
            getattr(self, "_play_spell_sort_col", 1),
            getattr(self, "_play_spell_sort_order", Qt.SortOrder.AscendingOrder),
        )
        psh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        psh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        psh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        psh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        psh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        psh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_spells.setColumnWidth(5, 92)
        psh.sectionClicked.connect(self._on_play_spell_header_clicked)
        self.tbl_play_spells.currentCellChanged.connect(self._on_play_spell_selected)
        spl_l.addWidget(self.tbl_play_spells, 1)

        # Right Pane: Spacious High-Readability Spell Description & Casting Controls
        sp_right = QGroupBox("Spell Description && Casting")
        spr_outer = QVBoxLayout(sp_right)
        spr_outer.setContentsMargins(6, 8, 6, 6)
        spr_scroll = QScrollArea()
        spr_scroll.setWidgetResizable(True)
        spr_scroll.setFrameShape(QFrame.Shape.NoFrame)
        spr_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        spr_host = QWidget()
        spr_l = QVBoxLayout(spr_host)
        spr_l.setContentsMargins(2, 2, 4, 2)
        spr_l.setSpacing(8)

        self.lbl_play_spell_title = QLabel("Select a Spell")
        self.lbl_play_spell_title.setObjectName("TitleText")
        self.lbl_play_spell_title.setWordWrap(True)
        self.lbl_play_spell_sub = QLabel("")
        self.lbl_play_spell_sub.setObjectName("AccentText")
        self.lbl_play_spell_sub.setWordWrap(True)
        spr_l.addWidget(self.lbl_play_spell_title)
        spr_l.addWidget(self.lbl_play_spell_sub)

        # Structured 2x2 Spell Metadata Box
        meta_frame = QFrame()
        meta_frame.setObjectName("StatPillBox")
        mg = QGridLayout(meta_frame)
        mg.setContentsMargins(10, 6, 10, 6)
        mg.setSpacing(6)
        self.play_spell_meta: dict[str, QLabel] = {}
        for idx, (mk, ml) in enumerate(
            (("time", "Casting Time"), ("range", "Range"), ("comp", "Components"), ("dur", "Duration"))
        ):
            r, c = divmod(idx, 2)
            lbl = QLabel(f"<b>{ml}:</b> —")
            lbl.setWordWrap(True)
            mg.addWidget(lbl, r, c)
            self.play_spell_meta[mk] = lbl
        spr_l.addWidget(meta_frame)

        self.play_spell_desc = QTextBrowser()
        self.play_spell_desc.setMinimumHeight(80)
        self.play_spell_desc.setOpenExternalLinks(True)
        self.play_spell_desc.document().setDefaultStyleSheet(
            "body { font-size: 11pt; line-height: 1.45; } p { margin-bottom: 8px; }"
        )
        spr_l.addWidget(self.play_spell_desc, 1)

        cast_bar = QHBoxLayout()
        cast_bar.setSpacing(6)
        self.cmb_play_cast_level = QComboBox()
        self.cmb_play_cast_level.currentIndexChanged.connect(self._update_play_spell_roll_button)
        self.btn_play_cast_selected = QPushButton("Cast Spell")
        self.btn_play_cast_selected.setObjectName("PrimaryBtn")
        self.btn_play_cast_selected.clicked.connect(self._cast_selected_drawer_spell)
        fit_button(self.btn_play_cast_selected)
        self.btn_play_cast_ritual = QPushButton("Ritual")
        self.btn_play_cast_ritual.clicked.connect(
            lambda: self._cast_selected_drawer_spell(as_ritual=True)
        )
        fit_button(self.btn_play_cast_ritual)
        self.btn_play_roll_spell_dmg = QPushButton("Roll Dice")
        apply_button_icon(self.btn_play_roll_spell_dmg, "dice", size=14)
        self.btn_play_roll_spell_dmg.clicked.connect(self._roll_selected_spell_dice)
        fit_button(self.btn_play_roll_spell_dmg)
        self.btn_play_add_selected = QPushButton("Add Spell")
        self.btn_play_add_selected.setObjectName("PrimaryBtn")
        apply_button_icon(self.btn_play_add_selected, "plus", size=14)
        self.btn_play_add_selected.clicked.connect(self._add_selected_drawer_spell)
        fit_button(self.btn_play_add_selected)
        self.btn_play_add_selected.hide()
        cast_bar.addWidget(self.cmb_play_cast_level, 1)
        cast_bar.addWidget(self.btn_play_cast_selected)
        cast_bar.addWidget(self.btn_play_cast_ritual)
        cast_bar.addWidget(self.btn_play_roll_spell_dmg)
        cast_bar.addWidget(self.btn_play_add_selected)
        spr_l.addLayout(cast_bar)

        note_row = QHBoxLayout()
        note_row.addWidget(QLabel("Note:"))
        self.txt_play_spell_note = QLineEdit()
        self.txt_play_spell_note.setPlaceholderText("Personal reminder for this spell…")
        self.txt_play_spell_note.textChanged.connect(self._on_play_spell_note_changed)
        note_row.addWidget(self.txt_play_spell_note, 1)
        spr_l.addLayout(note_row)

        spr_scroll.setWidget(spr_host)
        spr_outer.addWidget(spr_scroll)

        self.play_spell_splitter.addWidget(sp_left)
        self.play_spell_splitter.addWidget(sp_right)
        self.play_spell_splitter.setSizes([540, 500])
        v.addWidget(self.play_spell_splitter, 1)
        return w

    def _build_play_actions_subtab(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)

        self.play_actions_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane: Vertical Splitter with Weapons / Wild Shape Attacks (Top) + Actions & Features (Bottom)
        self.play_actions_left_splitter = QSplitter(Qt.Orientation.Vertical)

        wpn_box = QGroupBox("Weapon Attacks")
        self.play_wpn_box = wpn_box
        wl = QVBoxLayout(wpn_box)
        self.tbl_play_weapons = QTableWidget(0, 5)
        self.tbl_play_weapons.setObjectName("CompactScoreTable")
        self.tbl_play_weapons.setHorizontalHeaderLabels(["Weapon", "Range", "Notes", "To Hit", "Damage"])
        wh = self.tbl_play_weapons.horizontalHeader()
        wh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        wh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        wh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        wh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_play_weapons.setColumnWidth(3, 68)
        self.tbl_play_weapons.setMinimumHeight(125)
        self.tbl_play_weapons.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_weapons.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_weapons.verticalHeader().setVisible(False)
        self.tbl_play_weapons.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_weapons.currentCellChanged.connect(self._on_play_weapon_selected)
        wl.addWidget(self.tbl_play_weapons)
        self.play_actions_left_splitter.addWidget(wpn_box)

        act_box = QGroupBox("Actions, Bonus Actions && Features")
        al = QVBoxLayout(act_box)
        act_flt = QHBoxLayout()
        act_flt.setSpacing(6)
        self.txt_play_action_search = QLineEdit()
        self.txt_play_action_search.setPlaceholderText("Filter actions & features…")
        self.txt_play_action_search.textChanged.connect(self._sync_playing_actions)
        self.cmb_play_action_filter = QComboBox()
        self.cmb_play_action_filter.addItem("Important Actions", "important")
        self.cmb_play_action_filter.addItem("Combat Actions Only", "actions")
        self.cmb_play_action_filter.addItem("Class & Subclass", "class")
        self.cmb_play_action_filter.addItem("Race & Feats", "race_feat")
        self.cmb_play_action_filter.addItem("All Features & Traits", "all")
        configure_dropdown_combo(self.cmb_play_action_filter, max_visible=8)
        self.cmb_play_action_filter.currentIndexChanged.connect(self._sync_playing_actions)
        act_flt.addWidget(self.txt_play_action_search, 2)
        act_flt.addWidget(self.cmb_play_action_filter, 1)
        al.addLayout(act_flt)

        self.tbl_play_actions = QTableWidget(0, 4)
        self.tbl_play_actions.setObjectName("CompactScoreTable")
        self.tbl_play_actions.setHorizontalHeaderLabels(["Action / Feature", "Timing", "Usage", "Uses Used"])
        ah = self.tbl_play_actions.horizontalHeader()
        ah.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ah.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_actions.setColumnWidth(3, 128)
        self.tbl_play_actions.setMinimumHeight(165)
        self.tbl_play_actions.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_actions.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_actions.verticalHeader().setVisible(False)
        self.tbl_play_actions.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_actions.currentCellChanged.connect(self._on_play_action_selected)
        al.addWidget(self.tbl_play_actions, 1)
        self.play_actions_left_splitter.addWidget(act_box)
        self.play_actions_left_splitter.setSizes([195, 310])

        # Right Pane: Spacious Action & Feature Description Inspector
        act_right = QGroupBox("Action && Feature Description")
        ar_l = QVBoxLayout(act_right)
        ar_l.setSpacing(8)

        self.lbl_play_action_title = QLabel("Select an Action, Weapon, or Feature")
        self.lbl_play_action_title.setObjectName("TitleText")
        self.lbl_play_action_title.setWordWrap(True)
        self.lbl_play_action_sub = QLabel("")
        self.lbl_play_action_sub.setObjectName("AccentText")
        self.lbl_play_action_sub.setWordWrap(True)
        ar_l.addWidget(self.lbl_play_action_title)
        ar_l.addWidget(self.lbl_play_action_sub)

        self.play_action_desc = QTextBrowser()
        self.play_action_desc.setOpenExternalLinks(True)
        self.play_action_desc.document().setDefaultStyleSheet(
            "body { font-size: 11pt; line-height: 1.45; } p { margin-bottom: 8px; }"
        )
        self.play_action_desc.setHtml(
            "<p style='color:#9aa0a6;'>Select a weapon, action, or class/racial feature on the left to inspect its full description, usage rules, and dice rolls.</p>"
        )
        ar_l.addWidget(self.play_action_desc, 1)

        act_foot = QHBoxLayout()
        act_foot.setSpacing(6)
        self.btn_play_action_roll_dice = QPushButton("Roll Dice")
        self.btn_play_action_roll_dice.setProperty("compact", True)
        apply_button_icon(self.btn_play_action_roll_dice, "dice", size=14)
        self.btn_play_action_roll_dice.setEnabled(False)
        self.btn_play_action_roll_dice.clicked.connect(self._roll_selected_action_dice)
        fit_button(self.btn_play_action_roll_dice)
        self.btn_play_action_use = QPushButton("Mark Used (+1)")
        self.btn_play_action_use.setObjectName("PrimaryBtn")
        self.btn_play_action_use.setProperty("compact", True)
        self.btn_play_action_use.setEnabled(False)
        self.btn_play_action_use.clicked.connect(self._use_selected_action)
        fit_button(self.btn_play_action_use)
        act_foot.addWidget(self.btn_play_action_roll_dice)
        act_foot.addWidget(self.btn_play_action_use)
        act_foot.addStretch()
        ar_l.addLayout(act_foot)

        act_right.setMinimumWidth(300)
        self.play_actions_splitter.addWidget(self.play_actions_left_splitter)
        self.play_actions_splitter.addWidget(act_right)
        self.play_actions_splitter.setStretchFactor(0, 3)
        self.play_actions_splitter.setStretchFactor(1, 1)
        self.play_actions_splitter.setSizes([920, 310])
        outer.addWidget(self.play_actions_splitter, 1)
        return w

    def _build_play_wildshape_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        hdr_card = QFrame()
        hdr_card.setObjectName("SidebarCard")
        hc = QHBoxLayout(hdr_card)
        hc.setContentsMargins(10, 7, 10, 7)
        hc.setSpacing(8)
        self.lbl_play_ws_summary = QLabel("Wild Shape")
        self.lbl_play_ws_summary.setObjectName("AccentText")
        self.lbl_play_ws_summary.setWordWrap(True)
        hc.addWidget(self.lbl_play_ws_summary, 1)

        self.play_ws_uses_host = QWidget()
        ul = QHBoxLayout(self.play_ws_uses_host)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(4)
        self.lbl_play_ws_uses = QLabel("Uses: 2/2")
        self.lbl_play_ws_uses.setObjectName("AccentText")
        self.btn_play_ws_use_minus = QPushButton("")
        self.btn_play_ws_use_minus.setObjectName("TableStepperBtn")
        self.btn_play_ws_use_minus.setToolTip("Spend 1 Wild Shape use")
        apply_button_icon(self.btn_play_ws_use_minus, "minus", size=11)
        self.btn_play_ws_use_minus.clicked.connect(lambda: self._adjust_feature_use("wild_shape", 1))
        self.btn_play_ws_use_plus = QPushButton("")
        self.btn_play_ws_use_plus.setObjectName("TableStepperBtn")
        self.btn_play_ws_use_plus.setToolTip("Restore 1 Wild Shape use")
        apply_button_icon(self.btn_play_ws_use_plus, "plus", size=11)
        self.btn_play_ws_use_plus.clicked.connect(lambda: self._adjust_feature_use("wild_shape", -1))
        ul.addWidget(self.lbl_play_ws_uses)
        ul.addWidget(self.btn_play_ws_use_minus)
        ul.addWidget(self.btn_play_ws_use_plus)
        hc.addWidget(self.play_ws_uses_host)

        self.btn_play_ws_revert = QPushButton("Revert Form")
        self.btn_play_ws_revert.setObjectName("DangerBtn")
        self.btn_play_ws_revert.setProperty("compact", True)
        self.btn_play_ws_revert.clicked.connect(lambda: self._revert_play_wildshape())
        fit_button(self.btn_play_ws_revert)
        hc.addWidget(self.btn_play_ws_revert)

        self.btn_play_ws_manage = QPushButton("Manage Forms")
        self.btn_play_ws_manage.setObjectName("CompactCardBtn")
        self.btn_play_ws_manage.clicked.connect(self._open_manage_animal_forms)
        fit_button(self.btn_play_ws_manage)
        hc.addWidget(self.btn_play_ws_manage)
        v.addWidget(hdr_card)

        self.play_ws_splitter = QSplitter(Qt.Orientation.Horizontal)

        ws_left = QWidget()
        wsl = QVBoxLayout(ws_left)
        wsl.setContentsMargins(0, 0, 4, 0)
        wsl.setSpacing(6)

        flt = QHBoxLayout()
        flt.setSpacing(6)
        self.txt_play_ws_search = QLineEdit()
        self.txt_play_ws_search.setPlaceholderText("Search wild shapes…")
        self.txt_play_ws_search.textChanged.connect(self._refresh_play_wildshape_table)
        self.cmb_play_ws_filter = QComboBox()
        self.cmb_play_ws_filter.addItem("Known & Eligible", "eligible")
        self.cmb_play_ws_filter.addItem("Known Forms Only", "known")
        self.cmb_play_ws_filter.addItem("All Forms", "all")
        configure_dropdown_combo(self.cmb_play_ws_filter, max_visible=6)
        self.cmb_play_ws_filter.currentIndexChanged.connect(self._refresh_play_wildshape_table)
        flt.addWidget(self.txt_play_ws_search, 2)
        flt.addWidget(self.cmb_play_ws_filter, 1)
        wsl.addLayout(flt)

        self.tbl_play_ws_forms = QTableWidget(0, 5)
        self.tbl_play_ws_forms.setObjectName("CompactScoreTable")
        self.tbl_play_ws_forms.setHorizontalHeaderLabels(["Form", "CR", "AC", "HP", "Action"])
        wsh = self.tbl_play_ws_forms.horizontalHeader()
        wsh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        wsh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        wsh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        wsh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        wsh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_ws_forms.setColumnWidth(4, 86)
        self.tbl_play_ws_forms.verticalHeader().setVisible(False)
        self.tbl_play_ws_forms.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_ws_forms.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_ws_forms.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_ws_forms.currentCellChanged.connect(self._on_play_ws_form_selected)
        wsl.addWidget(self.tbl_play_ws_forms, 1)

        ws_right = QGroupBox("Wild Shape Statblock")
        wsr = QVBoxLayout(ws_right)
        wsr.setSpacing(6)
        self.lbl_play_ws_title = QLabel("Select a Form")
        self.lbl_play_ws_title.setObjectName("TitleText")
        self.lbl_play_ws_title.setWordWrap(True)
        self.lbl_play_ws_sub = QLabel("")
        self.lbl_play_ws_sub.setObjectName("AccentText")
        self.lbl_play_ws_sub.setWordWrap(True)
        wsr.addWidget(self.lbl_play_ws_title)
        wsr.addWidget(self.lbl_play_ws_sub)

        self.play_ws_desc = QTextBrowser()
        self.play_ws_desc.document().setDefaultStyleSheet(
            "body { font-size: 10.5pt; line-height: 1.4; } p { margin-bottom: 6px; }"
        )
        wsr.addWidget(self.play_ws_desc, 1)

        ws_foot = QHBoxLayout()
        ws_foot.setSpacing(6)
        self.btn_play_ws_enter = QPushButton("Enter Wild Shape")
        self.btn_play_ws_enter.setObjectName("PrimaryBtn")
        apply_button_icon(self.btn_play_ws_enter, "paw", size=14)
        self.btn_play_ws_enter.clicked.connect(self._toggle_selected_play_wildshape)
        fit_button(self.btn_play_ws_enter)
        self.btn_play_ws_toggle_known = QPushButton("Add Known")
        self.btn_play_ws_toggle_known.setObjectName("CompactCardBtn")
        self.btn_play_ws_toggle_known.clicked.connect(self._toggle_selected_play_ws_known)
        fit_button(self.btn_play_ws_toggle_known)
        ws_foot.addWidget(self.btn_play_ws_enter)
        ws_foot.addWidget(self.btn_play_ws_toggle_known)
        ws_foot.addStretch()
        wsr.addLayout(ws_foot)

        self.play_ws_splitter.addWidget(ws_left)
        self.play_ws_splitter.addWidget(ws_right)
        self.play_ws_splitter.setSizes([540, 440])
        v.addWidget(self.play_ws_splitter, 1)
        return w

    def _build_play_inventory_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        cur_box = QGroupBox("Currency && Quick Adjust")
        cl = QHBoxLayout(cur_box)
        self.play_cur_spins: dict[str, QSpinBox] = {}
        for coin in ("pp", "gp", "ep", "sp", "cp"):
            cl.addWidget(QLabel(coin.upper() + ":"))
            spn = QSpinBox()
            spn.setRange(0, 999999)
            spn.setFixedWidth(84)
            spn.valueChanged.connect(self._on_play_currency_changed)
            cl.addWidget(spn)
            self.play_cur_spins[coin] = spn
        self.lbl_play_weight = QLabel("0 / 150 lb")
        self.lbl_play_weight.setObjectName("AccentText")
        cl.addStretch()
        cl.addWidget(self.lbl_play_weight)
        v.addWidget(cur_box)

        self.play_inventory_splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane: Search, Filter & Inventory Table
        inv_left = QWidget()
        il = QVBoxLayout(inv_left)
        il.setContentsMargins(0, 0, 4, 0)
        il.setSpacing(6)

        flt_row = QHBoxLayout()
        flt_row.setSpacing(6)
        self.txt_play_inv_search = QLineEdit()
        self.txt_play_inv_search.setPlaceholderText("Search items & magic gear…")
        self.txt_play_inv_search.textChanged.connect(self._sync_playing_inventory)
        self.cmb_play_inv_filter = QComboBox()
        self.cmb_play_inv_filter.addItem("All Items", "all")
        self.cmb_play_inv_filter.addItem("Equipped Only", "equipped")
        self.cmb_play_inv_filter.addItem("Attuned Only", "attuned")
        self.cmb_play_inv_filter.addItem("Charged / Consumables", "charged")
        self.cmb_play_inv_filter.currentIndexChanged.connect(self._sync_playing_inventory)
        btn_open_eq = QPushButton("Equipment Tab")
        btn_open_eq.setObjectName("CompactCardBtn")
        btn_open_eq.clicked.connect(lambda: self._switch_builder_tab(7))
        flt_row.addWidget(self.txt_play_inv_search, 2)
        flt_row.addWidget(self.cmb_play_inv_filter, 1)
        flt_row.addWidget(btn_open_eq)
        il.addLayout(flt_row)

        self.tbl_play_inventory = QTableWidget(0, 5)
        self.tbl_play_inventory.setHorizontalHeaderLabels(["Item", "Qty", "Status", "Charges", "Use"])
        ih = self.tbl_play_inventory.horizontalHeader()
        ih.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ih.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        ih.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ih.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        ih.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_inventory.setColumnWidth(1, 52)
        self.tbl_play_inventory.setColumnWidth(3, 122)
        self.tbl_play_inventory.setColumnWidth(4, 68)
        self.tbl_play_inventory.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_inventory.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_inventory.verticalHeader().setVisible(False)
        self.tbl_play_inventory.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_play_inventory.currentCellChanged.connect(self._on_play_inventory_selected)
        il.addWidget(self.tbl_play_inventory, 1)

        # Right Pane: Spacious Item & Magic Item Description Inspector
        inv_right = QGroupBox("Item && Magic Item Description")
        ir_l = QVBoxLayout(inv_right)
        ir_l.setSpacing(8)

        self.lbl_play_item_title = QLabel("Select an Item")
        self.lbl_play_item_title.setObjectName("TitleText")
        self.lbl_play_item_title.setWordWrap(True)
        self.lbl_play_item_sub = QLabel("")
        self.lbl_play_item_sub.setObjectName("AccentText")
        self.lbl_play_item_sub.setWordWrap(True)
        ir_l.addWidget(self.lbl_play_item_title)
        ir_l.addWidget(self.lbl_play_item_sub)

        self.play_item_desc = QTextBrowser()
        self.play_item_desc.setOpenExternalLinks(True)
        self.play_item_desc.document().setDefaultStyleSheet(
            "body { font-size: 11pt; line-height: 1.45; } p { margin-bottom: 8px; }"
        )
        self.play_item_desc.setHtml(
            "<p style='color:#9aa0a6;'>Select any weapon, armor, potion, or magic item on the left to read its full properties, rarity, attunement, charges, and description.</p>"
        )
        ir_l.addWidget(self.play_item_desc, 1)

        inv_foot = QHBoxLayout()
        inv_foot.setSpacing(6)
        self.btn_play_item_roll = QPushButton("Roll Dice")
        apply_button_icon(self.btn_play_item_roll, "dice", size=14)
        self.btn_play_item_roll.setEnabled(False)
        self.btn_play_item_roll.clicked.connect(self._roll_selected_item_dice)
        self.btn_play_item_toggle_eq = QPushButton("Equip")
        self.btn_play_item_toggle_eq.setEnabled(False)
        self.btn_play_item_toggle_eq.clicked.connect(self._toggle_selected_item_equipped)
        self.btn_play_item_use_charge = QPushButton("Use Charge")
        self.btn_play_item_use_charge.setObjectName("PrimaryBtn")
        self.btn_play_item_use_charge.setEnabled(False)
        self.btn_play_item_use_charge.clicked.connect(self._use_selected_item_charge)
        self.btn_play_item_open_pack = QPushButton("Open Pack")
        self.btn_play_item_open_pack.setObjectName("PrimaryBtn")
        self.btn_play_item_open_pack.clicked.connect(self._open_selected_play_item_pack)
        fit_button(self.btn_play_item_open_pack)
        self.btn_play_item_open_pack.setVisible(False)
        inv_foot.addWidget(self.btn_play_item_roll)
        inv_foot.addWidget(self.btn_play_item_toggle_eq)
        inv_foot.addWidget(self.btn_play_item_use_charge)
        inv_foot.addWidget(self.btn_play_item_open_pack)
        inv_foot.addStretch()
        ir_l.addLayout(inv_foot)

        self.play_inventory_splitter.addWidget(inv_left)
        self.play_inventory_splitter.addWidget(inv_right)
        self.play_inventory_splitter.setSizes([580, 460])
        v.addWidget(self.play_inventory_splitter, 1)
        return w

    def _build_play_trackers_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        hd_card = QFrame()
        hd_card.setObjectName("SidebarCard")
        hdl = QHBoxLayout(hd_card)
        hdl.setContentsMargins(10, 7, 10, 7)
        hdl.setSpacing(8)
        self.lbl_play_hit_dice_summary = QLabel("Hit Dice: —")
        self.lbl_play_hit_dice_summary.setObjectName("AccentText")
        self.lbl_play_hit_dice_summary.setWordWrap(True)
        hdl.addWidget(self.lbl_play_hit_dice_summary, 1)
        v.addWidget(hd_card)

        self.play_trackers_splitter = QSplitter(Qt.Orientation.Vertical)

        tr_box = QGroupBox("Custom Resource Trackers (Ki, Sorcery Points, Rage, Bardic Inspiration…)")
        tl = QVBoxLayout(tr_box)
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.txt_play_tracker_name = QLineEdit()
        self.txt_play_tracker_name.setPlaceholderText("Resource name (e.g. Ki Points)…")
        self.spn_play_tracker_max = QSpinBox()
        self.spn_play_tracker_max.setRange(1, 50)
        self.spn_play_tracker_max.setValue(3)
        self.spn_play_tracker_max.setFixedWidth(70)
        self.cmb_play_tracker_reset = QComboBox()
        self.cmb_play_tracker_reset.addItem("Short Rest", "short")
        self.cmb_play_tracker_reset.addItem("Long Rest", "long")
        self.cmb_play_tracker_reset.addItem("Manual", "manual")
        btn_add_tr = QPushButton("Add Tracker")
        btn_add_tr.setObjectName("PrimaryBtn")
        apply_button_icon(btn_add_tr, "plus", size=14)
        btn_add_tr.clicked.connect(self._add_play_custom_tracker)
        fit_button(btn_add_tr)
        add_row.addWidget(self.txt_play_tracker_name, 2)
        add_row.addWidget(QLabel("Max:"))
        add_row.addWidget(self.spn_play_tracker_max)
        add_row.addWidget(self.cmb_play_tracker_reset)
        add_row.addWidget(btn_add_tr)
        tl.addLayout(add_row)

        tr_scroll = QScrollArea()
        tr_scroll.setWidgetResizable(True)
        tr_scroll.setFrameShape(QFrame.Shape.NoFrame)
        tr_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.play_trackers_host = QWidget()
        self.play_trackers_layout = QVBoxLayout(self.play_trackers_host)
        self.play_trackers_layout.setContentsMargins(0, 0, 0, 0)
        self.play_trackers_layout.setSpacing(4)
        self.play_trackers_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        tr_scroll.setWidget(self.play_trackers_host)
        tl.addWidget(tr_scroll, 1)
        self.play_trackers_splitter.addWidget(tr_box)

        lim_box = QGroupBox("Limited-Use Features")
        ll = QVBoxLayout(lim_box)
        self.tbl_play_limited_uses = QTableWidget(0, 3)
        self.tbl_play_limited_uses.setObjectName("CompactScoreTable")
        self.tbl_play_limited_uses.setHorizontalHeaderLabels(["Feature", "Usage", "Uses Used"])
        lh = self.tbl_play_limited_uses.horizontalHeader()
        lh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        lh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        lh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_limited_uses.setColumnWidth(2, 128)
        self.tbl_play_limited_uses.verticalHeader().setVisible(False)
        self.tbl_play_limited_uses.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_play_limited_uses.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_play_limited_uses.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        ll.addWidget(self.tbl_play_limited_uses, 1)
        self.play_trackers_splitter.addWidget(lim_box)
        self.play_trackers_splitter.setSizes([240, 260])
        v.addWidget(self.play_trackers_splitter, 1)
        return w

    def _build_play_features_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        def_card = QFrame()
        def_card.setObjectName("SidebarCard")
        dl = QVBoxLayout(def_card)
        dl.setContentsMargins(10, 7, 10, 7)
        self.lbl_play_defenses = QLabel("")
        self.lbl_play_defenses.setWordWrap(True)
        self.lbl_play_defenses.setObjectName("AccentText")
        dl.addWidget(self.lbl_play_defenses)
        v.addWidget(def_card)

        feat_box = QGroupBox("Features, Traits && Proficiencies")
        fl = QVBoxLayout(feat_box)
        self.txt_play_feat_search = QLineEdit()
        self.txt_play_feat_search.setPlaceholderText("Search active traits & features…")
        self.txt_play_feat_search.textChanged.connect(self._sync_playing_features)
        fl.addWidget(self.txt_play_feat_search)

        feat_split = QSplitter(Qt.Orientation.Horizontal)
        self.lst_play_features = QListWidget()
        self.lst_play_features.currentItemChanged.connect(self._on_play_feature_selected)
        self.play_feat_desc = QTextBrowser()
        feat_split.addWidget(self.lst_play_features)
        feat_split.addWidget(self.play_feat_desc)
        feat_split.setSizes([260, 480])
        fl.addWidget(feat_split, 1)
        v.addWidget(feat_box, 1)
        return w

    def _build_play_notes_subtab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)

        notes_box = QGroupBox("Live Session Notes")
        nl = QVBoxLayout(notes_box)
        self.txt_play_notes = QPlainTextEdit()
        self.txt_play_notes.setPlaceholderText("Quick session notes, NPCs, loot, reminders…")
        self.txt_play_notes.textChanged.connect(self._on_play_notes_changed)
        nl.addWidget(self.txt_play_notes)
        v.addWidget(notes_box, 1)
        return w

    def _reset_playing_transient_state(self) -> None:
        self._play_roll_history = []
        self._play_selected_spell_id = ""
        self._play_selected_ws_id = ""
        self._play_selected_action_key = ""
        self._play_selected_action_track_key = ""
        self._play_selected_inv_idx = -1
        self._play_slots_sig = None
        self._play_cond_sig = None
        self._play_trackers_sig = None
        self._play_limited_sig = None
        self._play_ws_sig = None
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.hide()
        if hasattr(self, "btn_play_log_dialog"):
            self.btn_play_log_dialog.setText("Log (0)")
            fit_button(self.btn_play_log_dialog)

    # ------------------------------------------------------------------
    # State Sync & Lightweight Live Updates
    # --------------------------------------------------------------
    def _active_wildshape_overlay(self) -> Optional[dict]:
        fid = (getattr(self.state, "active_animal_form_id", "") or "").strip()
        if not fid:
            return None
        form = find_animal_form(fid, self.state)
        if form is None:
            return None
        access = compute_animal_form_access(self.state, self.computed, self.repo)
        return compute_active_wildshape_overlay(form, self.state, self.computed, access)

    def _effective_normal_hp(self) -> int:
        max_hp = max(1, int(self.computed.max_hp or 1))
        if self.state.current_hp is None:
            return max_hp
        return max(0, min(max_hp, int(self.state.current_hp)))

    def _effective_current_hp(self) -> int:
        ws = self._active_wildshape_overlay()
        if ws is not None and ws["uses_form_hp"]:
            b_max = max(1, int(ws["max_hp"]))
            if self.state.active_animal_form_hp is None:
                return b_max
            return max(0, min(b_max, int(self.state.active_animal_form_hp)))
        return self._effective_normal_hp()

    def _sync_playing_short_rest_tooltip(self) -> None:
        if not hasattr(self, "btn_play_short_rest"):
            return
        use_hd = bool(getattr(self.config, "short_rest_use_hit_dice", False))
        if use_hd:
            self.btn_play_short_rest.setToolTip(
                "Short Rest: spend & roll Hit Dice (Settings), clears Temp HP, restore Pact Magic & Short-Rest trackers"
            )
        else:
            self.btn_play_short_rest.setToolTip(
                "Short Rest: heals half Max HP, clears Temp HP, restores Pact Magic & Short-Rest trackers (Hit Dice toggleable in Settings)"
            )

    def _sync_playing_scale(self) -> None:
        if hasattr(self, "play_vital_pills"):
            self._sync_play_vital_pill_widths()
        if hasattr(self, "tbl_play_skills"):
            self._layout_play_skills_table()
        if hasattr(self, "tbl_play_weapons"):
            self._sync_playing_actions()
        if hasattr(self, "tbl_play_ws_forms"):
            self._sync_playing_wildshape_tab()
        if hasattr(self, "tbl_play_inventory"):
            self._sync_playing_inventory()
        if hasattr(self, "tbl_play_limited_uses"):
            self._sync_playing_trackers()

    def _sync_playing_tab(self) -> None:
        if not hasattr(self, "play_hp_bar"):
            return
        was_updating = self._updating
        self._updating = True
        try:
            self._sync_playing_short_rest_tooltip()
            self._sync_playing_vitals_bar()
            self._sync_playing_left_column()
            self._sync_playing_spell_slots()
            self._sync_playing_spellbook_table()
            self._sync_playing_actions()
            self._sync_playing_wildshape_tab()
            self._sync_playing_inventory()
            self._sync_playing_trackers()
            self._sync_playing_features()
        finally:
            self._updating = was_updating

    def _sync_playing_live_only(self) -> None:
        """Ultra-fast Playing tab refresh without re-evaluating RulesEngine."""
        if not hasattr(self, "play_hp_bar"):
            return
        was_updating = self._updating
        self._updating = True
        try:
            self._sync_playing_vitals_bar()
            self._sync_playing_left_column()
            self._sync_playing_spell_slots()
            self._sync_playing_spellbook_table()
            self._sync_playing_actions()
            self._sync_playing_wildshape_tab()
            self._sync_playing_inventory()
            self._sync_playing_trackers()
            self._sync_playing_features()
            if hasattr(self, "stat_labels") and "hp" in self.stat_labels:
                cur_hp = self._effective_normal_hp()
                max_hp = max(1, int(self.computed.max_hp or 1))
                self.stat_labels["hp"].setText(
                    f"{cur_hp}/{max_hp}" if cur_hp != max_hp else str(max_hp)
                )
        finally:
            self._updating = was_updating

    def _sync_playing_vitals_bar(self) -> None:
        c = self.computed
        ws = self._active_wildshape_overlay()
        max_hp = int(ws["max_hp"]) if (ws is not None and ws["uses_form_hp"]) else max(1, int(c.max_hp or 1))
        cur_hp = self._effective_current_hp()
        temp_hp = max(0, int(self.state.temp_hp or 0))
        if ws is not None and ws["uses_form_hp"]:
            self.lbl_play_hp.setText(f"{ws['form'].name} HP: {cur_hp} / {max_hp}")
        else:
            self.lbl_play_hp.setText(f"HP: {cur_hp} / {max_hp}")
        self.lbl_play_temp_hp.setText(f"+{temp_hp} Temp" if temp_hp > 0 else "")
        self.spn_play_temp_hp.setValue(temp_hp)

        self.play_hp_bar.set_hp_values(
            cur_hp,
            max_hp,
            temp_hp,
            theme=str(getattr(self.config, "theme", "dark")),
        )

        if ws is not None:
            self.play_vital_vals["ac"].setText(str(ws["ac"]))
            self.play_vital_vals["ac"].setToolTip(
                f"Wild Shape AC ({ws['form'].name}) • Normal AC {c.armor_class}"
            )
            self.play_vital_vals["speed"].setText(ws["primary_speed_label"])
            self.play_vital_vals["speed"].setToolTip(ws["speed_text"])
            self.play_vital_vals["prof"].setText(f"+{c.proficiency_bonus}")
            pp_val = ws["passive_perception"]
            self.play_vital_vals["pp"].setText(str(pp_val))
            self.play_vital_vals["pp"].setToolTip(
                f"Perc {pp_val} | Inv {ws['passive_investigation']} | Ins {ws['passive_insight']}"
            )
            eff_init = int(ws["initiative"])
            if hasattr(self, "play_ws_banner"):
                extra_hp_txt = (
                    f" • Normal HP {self._effective_normal_hp()}/{max(1, int(c.max_hp or 1))}"
                    if ws["uses_form_hp"]
                    else f" • Temp HP +{temp_hp}"
                )
                self.lbl_play_ws_banner.setText(
                    f"Wild Shape: {ws['form'].name} ({ws['form'].size} {ws['form'].creature_type}, CR {ws['form'].cr_label})"
                    f" • AC {ws['ac']} • {ws['speed_text']}{extra_hp_txt}"
                )
                theme = str(getattr(self.config, "theme", "dark")).lower()
                apply_button_icon(self.btn_play_ws_banner_switch, "paw", theme=theme, size=14)
                fit_button(self.btn_play_ws_banner_switch)
                fit_button(self.btn_play_ws_banner_revert)
                self.play_ws_banner.show()
        else:
            self.play_vital_vals["ac"].setText(str(c.armor_class))
            self.play_vital_vals["ac"].setToolTip("")
            self.play_vital_vals["speed"].setText(f"{c.speed} ft")
            if len(c.speeds) > 1:
                self.play_vital_vals["speed"].setToolTip(
                    " | ".join(f"{k.title()}: {v} ft" for k, v in c.speeds.items())
                )
            else:
                self.play_vital_vals["speed"].setToolTip("")
            self.play_vital_vals["prof"].setText(f"+{c.proficiency_bonus}")
            self.play_vital_vals["pp"].setText(str(c.passive_perception))
            self.play_vital_vals["pp"].setToolTip(
                f"Perc {c.passive_perception} | Inv {c.passive_investigation} | Ins {c.passive_insight}"
            )
            eff_init = int(c.initiative)
            if hasattr(self, "play_ws_banner"):
                self.play_ws_banner.hide()

        self.btn_play_init.setText(_fmt_mod(eff_init))
        init_mod = evaluate_roll_modifiers(
            ruleset=self.state.ruleset,
            exhaustion_level=self.state.exhaustion_level,
            conditions=self.state.conditions,
            roll_kind="initiative",
            ability="dexterity",
            manual_mode="normal",
        )
        init_tip = f"Roll Initiative (1d20{_fmt_mod(eff_init)})"
        if init_mod["notes"]:
            init_tip += " • " + " | ".join(init_mod["notes"])
        self.btn_play_init.setToolTip(init_tip)
        fit_button(self.btn_play_init)
        self._sync_play_vital_pill_widths()

        multi_insp = bool(getattr(self.config, "allow_multiple_inspiration", False))
        max_insp = 99 if multi_insp else 1
        insp_cnt = max(0, min(max_insp, int(self.state.heroic_inspiration or 0)))
        theme = str(getattr(self.config, "theme", "dark")).lower()
        self.btn_play_inspiration.setText(f"Inspiration: {insp_cnt}")
        self.btn_play_inspiration.setObjectName("PrimaryBtn" if insp_cnt > 0 else "")
        self.btn_play_inspiration.style().unpolish(self.btn_play_inspiration)
        self.btn_play_inspiration.style().polish(self.btn_play_inspiration)
        apply_button_icon(self.btn_play_inspiration, "sparkles", theme=theme, size=14)
        fit_button(self.btn_play_inspiration)
        if hasattr(self, "btn_play_insp_minus"):
            self.btn_play_insp_minus.setVisible(multi_insp)
            self.btn_play_insp_minus.setEnabled(insp_cnt > 0)
        if hasattr(self, "btn_play_insp_plus"):
            self.btn_play_insp_plus.setVisible(multi_insp)
            self.btn_play_insp_plus.setEnabled(insp_cnt < max_insp)

        ds_s = max(0, min(3, int(self.state.death_save_successes or 0)))
        ds_f = max(0, min(3, int(self.state.death_save_failures or 0)))
        for idx, cb in enumerate(self.chk_play_ds_succ):
            cb.blockSignals(True)
            cb.setChecked(idx < ds_s)
            cb.blockSignals(False)
        for idx, cb in enumerate(self.chk_play_ds_fail):
            cb.blockSignals(True)
            cb.setChecked(idx < ds_f)
            cb.blockSignals(False)

        exh_val = max(0, min(6, int(self.state.exhaustion_level or 0)))
        self.spn_play_exhaustion.setValue(exh_val)
        self.spn_play_exhaustion.setToolTip(exhaustion_summary(exh_val, self.state.ruleset))

        cond_sig = tuple(self.state.conditions)
        if cond_sig != self._play_cond_sig:
            self._play_cond_sig = cond_sig
            clear_layout_widgets(self.play_conditions_layout)
            for cond in self.state.conditions:
                chip = QPushButton(cond)
                chip.setObjectName("ConditionChip")
                apply_button_icon(chip, "x", theme=self.config.theme, size=11)
                desc = CONDITION_EFFECT_SUMMARIES.get(cond, "")
                chip.setToolTip(f"{cond}: {desc}\nClick to remove" if desc else f"Click to remove {cond}")
                chip.clicked.connect(lambda _=False, cname=cond: self._remove_play_condition(cname))
                fit_button(chip)
                self.play_conditions_layout.addWidget(chip)
            self.play_conditions_layout.addStretch()

        conc_sid = (self.state.concentration_spell_id or "").strip()
        if conc_sid:
            cel = self.repo.get(conc_sid)
            cname = cel.name if cel else conc_sid
            self.lbl_play_concentration.setText(f"Concentrating: {cname}")
            self.play_conc_banner.show()
        else:
            self.play_conc_banner.hide()

    def _sync_playing_left_column(self) -> None:
        c = self.computed
        ws = self._active_wildshape_overlay()
        ab_totals = ws["abilities"] if ws is not None else c.ability_totals
        ab_mods = ws["ability_modifiers"] if ws is not None else c.ability_modifiers
        saves_map = ws["saving_throws"] if ws is not None else c.saving_throws
        skills_map = ws["skills"] if ws is not None else c.skills
        p_perc = ws["passive_perception"] if ws is not None else c.passive_perception
        p_inv = ws["passive_investigation"] if ws is not None else c.passive_investigation
        p_ins = ws["passive_insight"] if ws is not None else c.passive_insight
        if hasattr(self, "play_ab_box"):
            self.play_ab_box.setTitle(f"Abilities — {ws['form'].name}" if ws is not None else "Abilities")

        exh_val = max(0, min(6, int(self.state.exhaustion_level or 0)))
        rs = self.state.ruleset
        conds = self.state.conditions
        for ab in ABILITIES:
            ab_tot = ab_totals[ab]
            ab_mod = ab_mods[ab]
            eff_ab_mod = ab_mod + c.exhaustion_d20_penalty
            self.play_ab_btns[ab].setText(_fmt_mod(eff_ab_mod))
            chk_mod = evaluate_roll_modifiers(
                ruleset=rs,
                exhaustion_level=exh_val,
                conditions=conds,
                roll_kind="ability_check",
                ability=ab,
                manual_mode="normal",
            )
            chk_notes = [n for n in chk_mod["notes"] if not n.startswith("Exhaustion Lv")]
            exh_note = f" (Exhaustion {c.exhaustion_d20_penalty})" if c.exhaustion_d20_penalty else ""
            cond_note = (" • " + " | ".join(chk_notes)) if chk_notes else ""
            self.play_ab_btns[ab].setToolTip(
                f"Roll {ab.title()} check ({ab_tot}, {_fmt_mod(eff_ab_mod)}){exh_note}{cond_note}"
            )
            fit_button(self.play_ab_btns[ab])
            self.play_ab_scores[ab].setText(f"Score {ab_tot}")
            sv = saves_map[ab]
            mark = "●" if sv.proficient else "○"
            sv_mod = evaluate_roll_modifiers(
                ruleset=rs,
                exhaustion_level=exh_val,
                conditions=conds,
                roll_kind="save",
                ability=ab,
                manual_mode="normal",
            )
            sv_notes = [n for n in sv_mod["notes"] if not n.startswith("Exhaustion Lv")]
            save_tip = (
                f"Roll {ab.title()} save ({_fmt_mod(sv.bonus)}) • "
                f"Score {ab_tot} ({_fmt_mod(ab_mod)})"
                + (" • Proficient" if sv.proficient else "")
                + ((" • " + " | ".join(sv_notes)) if sv_notes else "")
            )
            self.play_save_labels[ab].setText(f"{mark} {ABILITY_ABBR[ab]} ({ab_tot})")
            self.play_save_labels[ab].setToolTip(save_tip)
            self.play_save_btns[ab].setText(_fmt_mod(sv.bonus))
            self.play_save_btns[ab].setToolTip(save_tip)
            fit_button(self.play_save_btns[ab])

        for r_idx, (sk_name, _sk_ab) in enumerate(SKILLS):
            sk = skills_map[sk_name]
            mark = "◆" if sk.expertise else ("●" if sk.proficient else "○")
            passive = 10 + sk.bonus
            ab_tot = ab_totals[sk.ability]
            ab_mod = ab_mods[sk.ability]
            sk_mod = evaluate_roll_modifiers(
                ruleset=rs,
                exhaustion_level=exh_val,
                conditions=conds,
                roll_kind="skill",
                ability=sk.ability,
                manual_mode="normal",
            )
            sk_notes = [n for n in sk_mod["notes"] if not n.startswith("Exhaustion Lv")]
            skill_tip = (
                f"Roll {sk_name} ({_fmt_mod(sk.bonus)}) • "
                f"{ABILITY_ABBR[sk.ability]} {ab_tot} ({_fmt_mod(ab_mod)}) • "
                f"Passive {passive}"
                + ((" • " + " | ".join(sk_notes)) if sk_notes else "")
            )
            it0 = self.tbl_play_skills.item(r_idx, 0)
            if it0 is not None:
                it0.setText(f"{mark} {sk_name}")
                it0.setToolTip(skill_tip)
            it1 = self.tbl_play_skills.item(r_idx, 1)
            if it1 is not None:
                it1.setText(f"{ABILITY_ABBR[sk.ability]}")
                it1.setToolTip(skill_tip)
            it3 = self.tbl_play_skills.item(r_idx, 3)
            if it3 is not None:
                it3.setText(str(ab_tot))
                it3.setToolTip(skill_tip)
            self.play_skill_btns[sk_name].setText(_fmt_mod(sk.bonus))
            self.play_skill_btns[sk_name].setToolTip(skill_tip)
            fit_button(self.play_skill_btns[sk_name])
        if hasattr(self, "lbl_play_passives"):
            self.lbl_play_passives.setText(
                f"Passives — Perc: {p_perc} • "
                f"Inv: {p_inv} • "
                f"Ins: {p_ins}"
            )
        self._layout_play_skills_table()

    def _sync_play_vital_pill_widths(self) -> None:
        pills = getattr(self, "play_vital_pills", None)
        if not pills:
            return
        s = max(0.8, min(1.2, float(getattr(self.config, "ui_scale", 1.0))))
        widths: list[int] = []
        heights: list[int] = []
        for pill in pills:
            pill.setMinimumSize(0, 0)
            pill.setMaximumSize(16777215, 16777215)
            pill.ensurePolished()
            pill.updateGeometry()
            hint = pill.sizeHint()
            widths.append(hint.width())
            heights.append(hint.height())
        side = max(max(widths, default=68), max(heights, default=68), round(68 * s))
        for pill in pills:
            pill.setFixedSize(side, side)
        if hasattr(self, "play_slots_scroll"):
            self._sync_play_slots_height()

    def _sync_play_slots_height(self) -> None:
        if not hasattr(self, "play_slots_scroll") or not hasattr(self, "play_slots_layout"):
            return
        s = max(0.8, min(1.2, float(getattr(self.config, "ui_scale", 1.0))))
        row_h = max(28, round(30 * s))
        for i in range(self.play_slots_layout.count()):
            it = self.play_slots_layout.itemAt(i)
            w = it.widget() if it is not None else None
            if w is not None:
                w.ensurePolished()
                row_h = max(row_h, w.sizeHint().height())
        extra = 14 if self.play_slots_layout.count() > 5 else 4
        target_h = row_h + extra
        self.play_slots_scroll.setMaximumHeight(target_h)
        self.play_slots_scroll.setFixedHeight(target_h)

    def _layout_play_skills_table(self) -> None:
        s = max(0.8, min(1.2, float(getattr(self.config, "ui_scale", 1.0))))
        if hasattr(self, "play_left_scroll"):
            self.play_left_scroll.setMinimumWidth(round(335 * s))
            self.play_left_scroll.setMaximumWidth(round(420 * s))
        max_w = max((b.minimumWidth() for b in self.play_skill_btns.values()), default=38)
        max_h = max((b.sizeHint().height() for b in self.play_skill_btns.values()), default=20)
        self.tbl_play_skills.setColumnWidth(1, max(42, round(44 * s)))
        self.tbl_play_skills.setColumnWidth(2, max(52, max_w + 14))
        self.tbl_play_skills.setColumnWidth(3, max(46, round(48 * s)))
        row_h = max(24, round(24 * s), max_h + 4)
        self.tbl_play_skills.verticalHeader().setDefaultSectionSize(row_h)
        for r_idx in range(len(SKILLS)):
            self.tbl_play_skills.setRowHeight(r_idx, row_h)
        hdr_h = max(26, self.tbl_play_skills.horizontalHeader().sizeHint().height())
        self.tbl_play_skills.setFixedHeight(hdr_h + len(SKILLS) * row_h + 4)

    def _slot_availability(self) -> tuple[dict[int, tuple[int, int]], int, int, int]:
        """Return (regular_slots {lvl: (avail, total)}, pact_lvl, pact_avail, pact_total)."""
        sc = self.computed.spellcasting
        if not sc:
            return {}, 0, 0, 0
        pact_lvl = max(sc.pact_slots.keys(), default=0) if sc.pact_slots else 0
        pact_total = sc.pact_slots.get(pact_lvl, 0) if pact_lvl else 0
        pact_used = max(0, min(pact_total, int(self.state.expended_pact_slots or 0)))
        pact_avail = max(0, pact_total - pact_used)

        regular: dict[int, tuple[int, int]] = {}
        if sc.slots and sc.slots != sc.pact_slots:
            for lvl, tot in sorted(sc.slots.items()):
                if tot > 0:
                    used = max(0, min(tot, int(self.state.expended_spell_slots.get(lvl, 0) or 0)))
                    regular[lvl] = (max(0, tot - used), tot)
        return regular, pact_lvl, pact_avail, pact_total

    def _sync_playing_spell_slots(self) -> None:
        sc = self.computed.spellcasting
        if not sc:
            self.lbl_play_spell_summary.setText(
                "No active spellcasting class. Use 'Browse / Add Spells' or enable Rule Overrides."
            )
            self.btn_play_spell_attack.setEnabled(False)
            self.btn_play_spell_attack.setText("Spell Attack +0")
            fit_button(self.btn_play_spell_attack)
            self.play_slots_box.setVisible(bool(self.state.known_spells or self.state.prepared_spells))
            if self._play_slots_sig != ("none",):
                self._play_slots_sig = ("none",)
                clear_layout_widgets(self.play_slots_layout)
                lbl = QLabel("No spell slots granted by current class/level.")
                lbl.setObjectName("MutedText")
                self.play_slots_layout.addWidget(lbl, 0, 0)
            return

        self.play_slots_box.setVisible(True)
        self.btn_play_spell_attack.setEnabled(True)
        exh_pen = int(getattr(self.computed, "exhaustion_d20_penalty", 0) or 0)
        spell_atk_mod = evaluate_roll_modifiers(
            ruleset=self.state.ruleset,
            exhaustion_level=self.state.exhaustion_level,
            conditions=self.state.conditions,
            roll_kind="attack",
            ability=sc.ability.lower(),
            manual_mode="normal",
        )
        if len(sc.casters) > 1:
            hdr = " / ".join(
                f"{ca.source_class_name}: DC {ca.save_dc}, {_fmt_mod(ca.attack_bonus)}"
                for ca in sc.casters
            )
            self.btn_play_spell_attack.setText(f"Attack {_fmt_mod(sc.attack_bonus + exh_pen)}")
        else:
            hdr = f"{sc.caster_name} ({sc.ability})  •  Save DC {sc.save_dc}  •  Attack {_fmt_mod(sc.attack_bonus)}"
            self.btn_play_spell_attack.setText(f"Spell Attack {_fmt_mod(sc.attack_bonus + exh_pen)}")
        spell_tip = f"Roll Spell Attack ({_fmt_mod(sc.attack_bonus + exh_pen)})"
        if spell_atk_mod["notes"]:
            spell_tip += " • " + " | ".join(spell_atk_mod["notes"])
        self.btn_play_spell_attack.setToolTip(spell_tip)
        fit_button(self.btn_play_spell_attack)
        self.lbl_play_spell_summary.setText(hdr)

        regular, pact_lvl, pact_avail, pact_total = self._slot_availability()
        scale_pct = round(float(getattr(self.config, "ui_scale", 1.0)) * 100)
        sig = (
            tuple((lvl, av, tot) for lvl, (av, tot) in sorted(regular.items())),
            pact_lvl,
            pact_avail,
            pact_total,
            scale_pct,
        )
        if sig == self._play_slots_sig:
            return
        self._play_slots_sig = sig

        clear_layout_widgets(self.play_slots_layout)

        if not regular and pact_total == 0:
            lbl = QLabel("Cantrips only (no leveled spell slots at this level).")
            lbl.setObjectName("MutedText")
            self.play_slots_layout.addWidget(lbl, 0, 0)
            self._sync_play_slots_height()
            return

        grid_idx = 0
        for lvl, (avail, total) in sorted(regular.items()):
            box = QFrame()
            box.setObjectName("SpellSlotGroup")
            box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            bl = QHBoxLayout(box)
            bl.setContentsMargins(5, 2, 5, 2)
            bl.setSpacing(2)
            lbl_lvl = QLabel(f"<b>L{lvl}</b>")
            bl.addWidget(lbl_lvl)
            fg, _bg = spell_level_colors(lvl)
            for idx in range(total):
                is_avail = idx < avail
                pip = QPushButton("")
                pip.setObjectName("SpellSlotPip")
                pip.setProperty("available", is_avail)
                pip.setProperty("spell_level", str(lvl))
                apply_button_icon(
                    pip,
                    "circle-filled" if is_avail else "circle-outline",
                    theme=self.config.theme,
                    size=10,
                    fixed_color="#111214" if is_avail else fg,
                )
                pip.setToolTip(
                    f"Click to {'expend' if is_avail else 'restore'} Level {lvl} slot"
                )
                pip.clicked.connect(
                    lambda _=False, sl=lvl, av_flag=is_avail: self._toggle_spell_slot(sl, av_flag)
                )
                fit_button(pip)
                bl.addWidget(pip)
            cnt_lbl = QLabel(f"{avail}/{total}")
            cnt_lbl.setObjectName("MutedText")
            bl.addWidget(cnt_lbl)
            self.play_slots_layout.addWidget(box, 0, grid_idx)
            grid_idx += 1

        if pact_total > 0:
            box = QFrame()
            box.setObjectName("SpellSlotGroup")
            box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            bl = QHBoxLayout(box)
            bl.setContentsMargins(5, 2, 5, 2)
            bl.setSpacing(2)
            lbl_p = QLabel(f"Pact L{pact_lvl}")
            lbl_p.setObjectName("AccentText")
            bl.addWidget(lbl_p)
            fg_p, _bg_p = spell_level_colors(pact_lvl)
            for idx in range(pact_total):
                is_avail = idx < pact_avail
                pip = QPushButton("")
                pip.setObjectName("SpellSlotPip")
                pip.setProperty("available", is_avail)
                pip.setProperty("spell_level", str(pact_lvl))
                apply_button_icon(
                    pip,
                    "diamond-filled" if is_avail else "diamond-outline",
                    theme=self.config.theme,
                    size=10,
                    fixed_color="#111214" if is_avail else fg_p,
                )
                pip.setToolTip(
                    f"Click to {'expend' if is_avail else 'restore'} Pact Magic slot (Short Rest)"
                )
                pip.clicked.connect(
                    lambda _=False, av_flag=is_avail: self._toggle_pact_slot(av_flag)
                )
                fit_button(pip)
                bl.addWidget(pip)
            cnt_lbl = QLabel(f"{pact_avail}/{pact_total}")
            cnt_lbl.setObjectName("MutedText")
            bl.addWidget(cnt_lbl)
            self.play_slots_layout.addWidget(box, 0, grid_idx)
            grid_idx += 1

        self._sync_play_slots_height()

    def _set_play_spell_view_mode(self, mode: str) -> None:
        self._play_spell_view_mode = "catalog" if mode == "catalog" else "spellbook"
        is_cat = self._play_spell_view_mode == "catalog"
        self.btn_play_mode_spellbook.setObjectName("" if is_cat else "PrimaryBtn")
        self.btn_play_mode_catalog.setObjectName("PrimaryBtn" if is_cat else "")
        for b in (self.btn_play_mode_spellbook, self.btn_play_mode_catalog):
            b.style().unpolish(b)
            b.style().polish(b)
            fit_button(b)
        self.chk_play_prepared_only.setVisible(not is_cat)
        self.chk_play_eligible_only.setVisible(is_cat)
        self.btn_play_add_selected.setVisible(is_cat)
        self._sync_playing_spellbook_table()

    def _on_play_spell_header_clicked(self, col: int) -> None:
        if col == 5:
            return
        cur_col = getattr(self, "_play_spell_sort_col", 1)
        cur_order = getattr(self, "_play_spell_sort_order", Qt.SortOrder.AscendingOrder)
        if col == cur_col:
            self._play_spell_sort_order = (
                Qt.SortOrder.DescendingOrder
                if cur_order == Qt.SortOrder.AscendingOrder
                else Qt.SortOrder.AscendingOrder
            )
        else:
            self._play_spell_sort_col = col
            self._play_spell_sort_order = Qt.SortOrder.AscendingOrder
        self.tbl_play_spells.horizontalHeader().setSortIndicator(
            self._play_spell_sort_col, self._play_spell_sort_order
        )
        self._sync_playing_spellbook_table()

    def _spellbook_rows(self) -> list[tuple[str, Optional[Element], int, bool, bool]]:
        sc = self.computed.spellcasting
        granted = sc.granted_spell_ids if sc else []
        always_prep_ids = sc.always_prepared_spell_ids if sc else []
        always_prep = set(always_prep_ids)
        prepared_set = set(self.state.prepared_spells)
        combined = self.repo.filter_spell_ids_for_ruleset(
            [*granted, *always_prep_ids, *self.state.known_spells, *self.state.prepared_spells],
            self.state.ruleset,
        )

        search_q = self.txt_play_spell_search.text().strip().lower()
        lvl_flt = self.cmb_play_spell_level.currentData() or ""
        tag_flt = self.cmb_play_spell_tag.currentData() or ""
        prep_only = self.chk_play_prepared_only.isChecked()

        rows: list[tuple[str, Optional[Element], int, bool, bool]] = []
        for sid in combined:
            el = self.repo.get(sid)
            raw_lvl = str(el.setters.get("level", "0")).strip() if el else "0"
            lvl_i = int(raw_lvl) if raw_lvl.isdigit() else 0
            is_ap = is_spell_always_prepared(sid, always_prep, self.repo)
            is_prep = is_ap or (lvl_i == 0) or (sid in prepared_set)

            if prep_only and not is_prep:
                continue
            if not self._matches_play_spell_filters(sid, el, lvl_i, search_q, lvl_flt, tag_flt):
                continue
            rows.append((sid, el, lvl_i, is_prep, is_ap))

        sort_col = getattr(self, "_play_spell_sort_col", 1)
        sort_order = getattr(self, "_play_spell_sort_order", Qt.SortOrder.AscendingOrder)
        reverse = sort_order == Qt.SortOrder.DescendingOrder
        if sort_col == 0:
            rows.sort(key=lambda item: ((item[1].name if item[1] else item[0]).lower(), item[2]), reverse=reverse)
        elif sort_col == 2:
            rows.sort(
                key=lambda item: ((item[1].setters.get("time", "") if item[1] else "").lower(), item[2], (item[1].name if item[1] else item[0]).lower()),
                reverse=reverse,
            )
        elif sort_col == 3:
            rows.sort(
                key=lambda item: ((item[1].setters.get("range", "") if item[1] else "").lower(), item[2], (item[1].name if item[1] else item[0]).lower()),
                reverse=reverse,
            )
        elif sort_col == 4:
            rows.sort(
                key=lambda item: (0 if item[4] else (1 if item[3] else 2), item[2], (item[1].name if item[1] else item[0]).lower()),
                reverse=reverse,
            )
        else:
            rows.sort(key=lambda item: (item[2], (item[1].name if item[1] else item[0]).lower()), reverse=reverse)
        return rows

    def _catalog_spell_rows(self) -> list[tuple[str, Element, int]]:
        sc = self.computed.spellcasting
        search_q = self.txt_play_spell_search.text().strip()
        lvl_flt = self.cmb_play_spell_level.currentData() or ""
        tag_flt = self.cmb_play_spell_tag.currentData() or ""
        eligible_only = self.chk_play_eligible_only.isChecked()

        pool = self.repo.search(search_q, ["Spell"], ruleset=self.state.ruleset)
        rows: list[tuple[str, Element, int]] = []
        for el in pool:
            if eligible_only and sc and sc.casters and not self.state.has_override("allow_extra_spells"):
                if not any(is_spell_eligible_for_caster(el, c) for c in sc.casters):
                    continue
            raw_lvl = str(el.setters.get("level", "0")).strip()
            lvl_i = int(raw_lvl) if raw_lvl.isdigit() else 0
            if not self._matches_play_spell_filters(el.id, el, lvl_i, search_q.lower(), lvl_flt, tag_flt):
                continue
            rows.append((el.id, el, lvl_i))

        sort_col = getattr(self, "_play_spell_sort_col", 1)
        sort_order = getattr(self, "_play_spell_sort_order", Qt.SortOrder.AscendingOrder)
        reverse = sort_order == Qt.SortOrder.DescendingOrder
        known_set = set(self.state.known_spells) | set(sc.granted_spell_ids if sc else [])
        if sort_col == 0:
            rows.sort(key=lambda item: (item[1].name.lower(), item[2]), reverse=reverse)
        elif sort_col == 2:
            rows.sort(key=lambda item: (spell_school(item[1]).lower(), item[2], item[1].name.lower()), reverse=reverse)
        elif sort_col == 3:
            rows.sort(key=lambda item: (item[1].setters.get("time", "").lower(), item[2], item[1].name.lower()), reverse=reverse)
        elif sort_col == 4:
            rows.sort(key=lambda item: (0 if item[0] in known_set else 1, item[2], item[1].name.lower()), reverse=reverse)
        else:
            rows.sort(key=lambda item: (item[2], item[1].name.lower()), reverse=reverse)
        return rows[:350]

    def _matches_play_spell_filters(
        self,
        sid: str,
        el: Optional[Element],
        lvl_i: int,
        search_q: str,
        lvl_flt: str,
        tag_flt: str,
    ) -> bool:
        if lvl_flt and str(lvl_i) != lvl_flt:
            return False
        if search_q:
            name_low = (el.name if el else sid).lower()
            school_low = spell_school(el).lower() if el else ""
            note_low = self.state.spellbook_notes.get(sid, "").lower()
            if search_q not in name_low and search_q not in school_low and search_q not in note_low:
                return False
        if tag_flt:
            cast_t = (el.setters.get("time", "") if el else "").lower()
            if tag_flt == "ritual" and not (el and is_spell_ritual(el)):
                return False
            if tag_flt == "concentration" and not (el and is_spell_concentration(el)):
                return False
            if tag_flt == "action" and ("action" not in cast_t or "bonus" in cast_t or "reaction" in cast_t):
                return False
            if tag_flt == "bonus" and "bonus" not in cast_t:
                return False
            if tag_flt == "reaction" and "reaction" not in cast_t:
                return False
        return True

    def _sync_playing_spellbook_table(self) -> None:
        if not hasattr(self, "tbl_play_spells"):
            return
        is_catalog = self._play_spell_view_mode == "catalog"
        sb = self.tbl_play_spells.verticalScrollBar()
        prev_scroll = sb.value() if sb is not None else 0
        row_h = max(30, round(30 * self.config.ui_scale))
        col5_w = max(78, round(82 * self.config.ui_scale))
        selected_row = -1

        self.tbl_play_spells.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_play_spells, (4, 5))
        self.tbl_play_spells.setRowCount(0)
        if is_catalog:
            self.tbl_play_spells.setHorizontalHeaderLabels(["Spell", "Lvl", "School", "Time", "Status", "Add"])
            cat_rows = self._catalog_spell_rows()
            sc = self.computed.spellcasting
            known_set = set(self.state.known_spells) | set(sc.granted_spell_ids if sc else [])
            self.lbl_play_spell_count.setText(f"{len(cat_rows)} spells")
            self.tbl_play_spells.setRowCount(len(cat_rows))
            for r_idx, (sid, el, lvl_i) in enumerate(cat_rows):
                if sid == self._play_selected_spell_id:
                    selected_row = r_idx
                tags = []
                if is_spell_concentration(el):
                    tags.append("C")
                if is_spell_ritual(el):
                    tags.append("R")
                tag_str = f" [{', '.join(tags)}]" if tags else ""
                name_it = QTableWidgetItem(f"{el.name}{tag_str}")
                name_it.setData(Qt.ItemDataRole.UserRole, sid)
                self.tbl_play_spells.setItem(r_idx, 0, name_it)
                self.tbl_play_spells.setItem(
                    r_idx, 1, QTableWidgetItem(_spell_level_icon(str(lvl_i)), "Cantrip" if lvl_i == 0 else f"Lv {lvl_i}")
                )
                self.tbl_play_spells.setItem(r_idx, 2, QTableWidgetItem(spell_school(el).title() or "—"))
                self.tbl_play_spells.setItem(r_idx, 3, QTableWidgetItem(el.setters.get("time", "") or "—"))
                is_known = sid in known_set
                self.tbl_play_spells.setItem(r_idx, 4, QTableWidgetItem("In Book" if is_known else "Available"))
                btn_add = QPushButton("Added" if is_known else "+ Add")
                btn_add.setObjectName("CompactCardBtn" if is_known else "CastSpellBtn")
                btn_add.setEnabled(not is_known)
                btn_add.clicked.connect(lambda _=False, s_id=sid: self._quick_add_play_spell(s_id))
                fit_button(btn_add)
                wrap_add = _wrap_table_btn(btn_add)
                ah = wrap_add.sizeHint()
                row_h = max(row_h, ah.height() + 4)
                col5_w = max(col5_w, ah.width() + 8)
                self.tbl_play_spells.setCellWidget(r_idx, 5, wrap_add)
            for r_idx in range(len(cat_rows)):
                self.tbl_play_spells.setRowHeight(r_idx, row_h)
            has_rows = bool(cat_rows)
        else:
            self.tbl_play_spells.setHorizontalHeaderLabels(["Spell", "Lvl", "Time", "Range", "Prep", "Cast"])
            rows = self._spellbook_rows()
            regular, pact_lvl, pact_avail, _pact_tot = self._slot_availability()
            self.lbl_play_spell_count.setText(f"{len(rows)} spells")
            self.tbl_play_spells.setRowCount(len(rows))
            for r_idx, (sid, el, lvl_i, is_prep, is_ap) in enumerate(rows):
                if sid == self._play_selected_spell_id:
                    selected_row = r_idx
                tags = []
                if el and is_spell_concentration(el):
                    tags.append("C")
                if el and is_spell_ritual(el):
                    tags.append("R")
                if self.state.concentration_spell_id == sid:
                    tags.append("Active")
                tag_str = f" [{', '.join(tags)}]" if tags else ""
                name_it = QTableWidgetItem(f"{el.name if el else sid}{tag_str}")
                name_it.setData(Qt.ItemDataRole.UserRole, sid)
                self.tbl_play_spells.setItem(r_idx, 0, name_it)
                self.tbl_play_spells.setItem(
                    r_idx, 1, QTableWidgetItem(_spell_level_icon(str(lvl_i)), "Cantrip" if lvl_i == 0 else f"Lv {lvl_i}")
                )
                self.tbl_play_spells.setItem(r_idx, 2, QTableWidgetItem((el.setters.get("time", "") if el else "") or "—"))
                self.tbl_play_spells.setItem(r_idx, 3, QTableWidgetItem((el.setters.get("range", "") if el else "") or "—"))

                prep_chk = QCheckBox()
                if lvl_i == 0 or is_ap:
                    prep_chk.setChecked(True)
                    prep_chk.setEnabled(False)
                    prep_chk.setToolTip("Cantrip / Always Prepared")
                else:
                    prep_chk.setChecked(is_prep)
                    prep_chk.stateChanged.connect(
                        lambda state_v, s_id=sid: self._toggle_play_spell_prepared(s_id, bool(state_v))
                    )
                self.tbl_play_spells.setCellWidget(r_idx, 4, prep_chk)

                has_slot = (
                    lvl_i == 0
                    or any(av > 0 for sl, (av, _tot) in regular.items() if sl >= lvl_i)
                    or (pact_lvl >= lvl_i and pact_avail > 0)
                )
                cast_btn = QPushButton("Cast")
                cast_btn.setObjectName("CastSpellBtn")
                cast_btn.setEnabled(has_slot or (el is not None and is_spell_ritual(el)))
                cast_btn.clicked.connect(lambda _=False, s_id=sid: self._cast_spell_by_id(s_id))
                fit_button(cast_btn)
                wrap_cast = _wrap_table_btn(cast_btn)
                ch = wrap_cast.sizeHint()
                row_h = max(row_h, ch.height() + 4)
                col5_w = max(col5_w, ch.width() + 8)
                self.tbl_play_spells.setCellWidget(r_idx, 5, wrap_cast)
            for r_idx in range(len(rows)):
                self.tbl_play_spells.setRowHeight(r_idx, row_h)
            has_rows = bool(rows)
        self.tbl_play_spells.verticalHeader().setMinimumSectionSize(row_h)
        self.tbl_play_spells.verticalHeader().setDefaultSectionSize(row_h)
        self.tbl_play_spells.setColumnWidth(5, col5_w)

        self.tbl_play_spells.setUpdatesEnabled(True)
        if selected_row >= 0:
            self.tbl_play_spells.setCurrentCell(selected_row, 0)
        elif has_rows and not self._play_selected_spell_id:
            self.tbl_play_spells.setCurrentCell(0, 0)
        if sb is not None:
            sb.setValue(min(prev_scroll, sb.maximum()))
        self._refresh_play_spell_drawer()

    def _refresh_play_spell_drawer(self) -> None:
        if not hasattr(self, "play_spell_desc"):
            return
        sid = self._play_selected_spell_id
        el = self.repo.get(sid) if sid else None
        if el is None:
            self.lbl_play_spell_title.setText("Select a Spell")
            self.lbl_play_spell_sub.setText("")
            for mk, ml in (("time", "Casting Time"), ("range", "Range"), ("comp", "Components"), ("dur", "Duration")):
                self.play_spell_meta[mk].setText(f"<b>{ml}:</b> —")
            self.play_spell_desc.setHtml(
                "<p style='color:#9aa0a6;'>Click any spell on the left (in <i>My Spellbook</i> or <i>Browse / Add Spells</i>) to read its full description, upcast, roll spell dice, or add notes.</p>"
            )
            self.cmb_play_cast_level.clear()
            self.btn_play_cast_selected.setEnabled(False)
            self.btn_play_cast_ritual.setEnabled(False)
            self.btn_play_roll_spell_dmg.setEnabled(False)
            _apply_roll_button_die(self.btn_play_roll_spell_dmg, "", _active_ui_theme(self.btn_play_roll_spell_dmg))
            self.btn_play_add_selected.setEnabled(False)
            self.txt_play_spell_note.blockSignals(True)
            self.txt_play_spell_note.clear()
            self.txt_play_spell_note.blockSignals(False)
            return

        lvl_raw = str(el.setters.get("level", "0")).strip()
        lvl_i = int(lvl_raw) if lvl_raw.isdigit() else 0
        school = spell_school(el).title() or "Magic"
        ctime = el.setters.get("time", "—") or "—"
        rng = el.setters.get("range", "—") or "—"
        dur = el.setters.get("duration", "—") or "—"
        comps = [
            c
            for flag, c in (
                ("hasVerbalComponent", "V"),
                ("hasSomaticComponent", "S"),
                ("hasMaterialComponent", "M"),
            )
            if str(el.setters.get(flag, "")).lower() == "true"
        ]
        mat = el.setters.get("materialCost", "")
        comp_txt = ", ".join(comps) + (f" ({mat})" if mat else "") if comps else "—"
        flags = []
        if is_spell_concentration(el):
            flags.append("Concentration")
        if is_spell_ritual(el):
            flags.append("Ritual")
        lvl_hdr = "Cantrip" if lvl_i == 0 else f"Level {lvl_i}"

        self.lbl_play_spell_title.setText(el.name)
        self.lbl_play_spell_sub.setText(
            f"{lvl_hdr} {school}" + (f"  •  {', '.join(flags)}" if flags else "") + (f"  •  {el.source}" if el.source else "")
        )
        self.play_spell_meta["time"].setText(f"<b>Casting Time:</b> {html.escape(ctime)}")
        self.play_spell_meta["range"].setText(f"<b>Range:</b> {html.escape(rng)}")
        self.play_spell_meta["comp"].setText(f"<b>Components:</b> {html.escape(comp_txt)}")
        self.play_spell_meta["dur"].setText(f"<b>Duration:</b> {html.escape(dur)}")

        body = getattr(self.computed, "resolved_descriptions", {}).get(el.id, "") or el.description_html or el.sheet_description or "<p>No description available.</p>"
        self.play_spell_desc.setHtml(body)

        self.cmb_play_cast_level.blockSignals(True)
        self.cmb_play_cast_level.clear()
        regular, pact_lvl, pact_avail, pact_tot = self._slot_availability()
        if lvl_i == 0:
            self.cmb_play_cast_level.addItem("Cantrip (Free)", ("cantrip", 0))
            self.btn_play_cast_selected.setEnabled(True)
        else:
            for sl, (av, tot) in sorted(regular.items()):
                if sl >= lvl_i:
                    tag = "Base" if sl == lvl_i else "Upcast"
                    self.cmb_play_cast_level.addItem(
                        f"Level {sl} ({av}/{tot}) [{tag}]",
                        ("slot", sl),
                    )
            if pact_lvl >= lvl_i and pact_tot > 0:
                self.cmb_play_cast_level.addItem(
                    f"Pact Lv {pact_lvl} ({pact_avail}/{pact_tot})",
                    ("pact", pact_lvl),
                )
            self.btn_play_cast_selected.setEnabled(self.cmb_play_cast_level.count() > 0)
        self.cmb_play_cast_level.blockSignals(False)
        fit_button(self.btn_play_cast_selected)

        self.btn_play_cast_ritual.setEnabled(is_spell_ritual(el))
        fit_button(self.btn_play_cast_ritual)

        self._update_play_spell_roll_button()

        sc = self.computed.spellcasting
        known_set = set(self.state.known_spells) | set(sc.granted_spell_ids if sc else [])
        already_in = sid in known_set
        self.btn_play_add_selected.setEnabled(not already_in)
        self.btn_play_add_selected.setText("In Spellbook" if already_in else "Add Spell")
        apply_button_icon(
            self.btn_play_add_selected,
            "check" if already_in else "plus",
            theme=self.config.theme,
            size=14,
        )
        fit_button(self.btn_play_add_selected)

        self.txt_play_spell_note.blockSignals(True)
        self.txt_play_spell_note.setText(self.state.spellbook_notes.get(sid, ""))
        self.txt_play_spell_note.blockSignals(False)

    def _quick_add_play_spell(self, sid: str) -> None:
        if not sid:
            return
        sc = self.computed.spellcasting
        known_set = set(self.state.known_spells) | set(sc.granted_spell_ids if sc else [])
        if sid in known_set:
            return
        el = self.repo.get(sid)
        if not self.state.allow_extra_spells and sc is not None and el is not None:
            lvl_str = el.setters.get("level", "0")
            lvl = int(lvl_str) if lvl_str.isdigit() else 0
            eligible = [c for c in sc.casters if is_spell_eligible_for_caster(el, c)]
            if sc.casters and not eligible:
                QMessageBox.information(
                    self,
                    "Spell Not on Class List",
                    f"{el.name} is not on your active class spell list(s).",
                )
                return
            target_c = max(eligible, key=lambda c: c.max_spell_level) if eligible else (sc.casters[0] if sc.casters else None)
            if target_c and lvl > target_c.max_spell_level:
                QMessageBox.information(
                    self,
                    "Spell Level Too High",
                    f"{el.name} is level {lvl}, max spell level is {target_c.max_spell_level}.",
                )
                return
            if target_c and target_c.source_class_id:
                self.state.spell_sources[sid] = target_c.source_class_id

        self.state.known_spells.append(sid)
        self._play_selected_spell_id = sid
        self._append_play_log(f"Added <b>{html.escape(el.name if el else sid)}</b> to Spellbook.")
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Spell Added", el.name if el else sid)
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _add_selected_drawer_spell(self) -> None:
        if self._play_selected_spell_id:
            self._quick_add_play_spell(self._play_selected_spell_id)

    def _sync_playing_actions(self) -> None:
        if not hasattr(self, "tbl_play_weapons"):
            return
        c = self.computed
        ws = self._active_wildshape_overlay()
        exh_pen = int(getattr(c, "exhaustion_d20_penalty", 0) or 0)
        row_h = max(30, round(30 * self.config.ui_scale))
        max_atk_btn_w = max(58, round(60 * self.config.ui_scale))
        max_dmg_btn_w = max(76, round(78 * self.config.ui_scale))
        wpn_row_h = row_h

        self.tbl_play_weapons.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_play_weapons, (3, 4))
        self.tbl_play_weapons.setRowCount(0)

        if ws is not None:
            form = ws["form"]
            if hasattr(self, "play_wpn_box"):
                self.play_wpn_box.setTitle(f"Wild Shape Attacks — {form.name}")
            self.tbl_play_weapons.setHorizontalHeaderLabels(["Attack", "Range", "Notes", "To Hit", "Damage"])
            beast_atks = ws["attacks"]
            self.tbl_play_weapons.setRowCount(len(beast_atks))
            for r_idx, atk in enumerate(beast_atks):
                eff_atk = int(atk["to_hit"]) + exh_pen
                rng_txt = str(atk.get("range") or "5 ft")
                dmg_expr = str(atk.get("damage") or "").strip()
                dmg_full = str(atk.get("damage_type") or "").strip()
                dmg_short = abbreviate_damage_type(dmg_full) if dmg_full else ""
                name_it = QTableWidgetItem(atk["name"])
                name_it.setData(
                    Qt.ItemDataRole.UserRole,
                    {
                        "kind": "wildshape_attack",
                        "form_name": form.name,
                        "name": atk["name"],
                        "atk": eff_atk,
                        "dmg": dmg_expr,
                        "dmg_type": dmg_short,
                        "dmg_type_short": dmg_short,
                        "dmg_type_full": dmg_full,
                        "range": rng_txt,
                        "notes": atk.get("notes", ""),
                        "raw": atk.get("raw", ""),
                    },
                )
                self.tbl_play_weapons.setItem(r_idx, 0, name_it)
                rng_it = QTableWidgetItem(rng_txt)
                rng_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_weapons.setItem(r_idx, 1, rng_it)
                self.tbl_play_weapons.setItem(r_idx, 2, QTableWidgetItem(atk.get("notes") or "—"))

                btn_atk = QPushButton(_fmt_mod(eff_atk))
                btn_atk.setObjectName("PlayTableRollBtn")
                btn_atk.setToolTip(
                    f"Roll {form.name} {atk['name']} Attack ({_fmt_mod(eff_atk)})"
                    + (f" • Range {rng_txt}" if rng_txt else "")
                    + (f" • Exhaustion {exh_pen}" if exh_pen else "")
                )
                btn_atk.clicked.connect(
                    lambda _=False, wn=f"{form.name} {atk['name']}", ab=eff_atk: self._roll_and_log(
                        f"{wn} Attack", f"1d20{_fmt_mod(ab)}", roll_kind="attack"
                    )
                )
                fit_button(btn_atk)
                max_atk_btn_w = max(max_atk_btn_w, btn_atk.minimumWidth() + 10)
                wpn_row_h = max(wpn_row_h, btn_atk.sizeHint().height() + 6)
                self.tbl_play_weapons.setCellWidget(r_idx, 3, btn_atk)

                if dmg_expr:
                    dmg_btn_lbl = f"{dmg_expr} {dmg_short}".strip()
                    btn_dmg = QPushButton(dmg_btn_lbl)
                    btn_dmg.setObjectName("PlayTableDmgBtn")
                    btn_dmg.setToolTip(
                        f"Roll {form.name} {atk['name']} Damage ({dmg_expr}"
                        + (f" {dmg_full}" if dmg_full else "")
                        + ")"
                    )
                    btn_dmg.clicked.connect(
                        lambda _=False, wn=f"{form.name} {atk['name']}", de=dmg_expr, dt=dmg_full: self._roll_and_log(
                            f"{wn} Damage{' (' + dt + ')' if dt else ''}",
                            de,
                            ignore_adv=True,
                            roll_kind="damage",
                        )
                    )
                    fit_button(btn_dmg)
                    max_dmg_btn_w = max(max_dmg_btn_w, btn_dmg.minimumWidth() + 10)
                    wpn_row_h = max(wpn_row_h, btn_dmg.sizeHint().height() + 6)
                    self.tbl_play_weapons.setCellWidget(r_idx, 4, btn_dmg)
                else:
                    dash_dmg = QTableWidgetItem(atk.get("notes") or "—")
                    dash_dmg.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.tbl_play_weapons.setItem(r_idx, 4, dash_dmg)
            row_count_wpn = len(beast_atks)
        else:
            if hasattr(self, "play_wpn_box"):
                self.play_wpn_box.setTitle("Weapon Attacks")
            self.tbl_play_weapons.setHorizontalHeaderLabels(["Weapon", "Range", "Notes", "To Hit", "Damage"])
            weapons = [w for w in _ordered_weapons(self.state) if w.equipped] or _ordered_weapons(self.state)
            self.tbl_play_weapons.setRowCount(len(weapons))
            for r_idx, wpn in enumerate(weapons):
                el = self.repo.get(wpn.element_id)
                atk_b, dmg_s, dmg_t = _compute_weapon_attack_and_damage(wpn, el, c, self.repo)
                eff_atk = atk_b + exh_pen
                rng_txt = weapon_range_text(wpn, el)
                dmg_full = full_damage_type(dmg_t, el)
                dmg_short = abbreviate_damage_type(dmg_full, el)
                eq_tag = " [Eq]" if wpn.equipped else ""
                name_it = QTableWidgetItem(f"{wpn.name}{eq_tag}")
                name_it.setData(
                    Qt.ItemDataRole.UserRole,
                    {
                        "kind": "weapon",
                        "name": wpn.name,
                        "element_id": wpn.element_id,
                        "atk": eff_atk,
                        "dmg": dmg_s,
                        "dmg_type": dmg_short,
                        "dmg_type_short": dmg_short,
                        "dmg_type_full": dmg_full,
                        "range": rng_txt,
                        "enchantment": wpn.enchantment,
                        "notes": wpn.notes,
                        "equipped": wpn.equipped,
                    },
                )
                self.tbl_play_weapons.setItem(r_idx, 0, name_it)
                rng_it = QTableWidgetItem(rng_txt)
                rng_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_weapons.setItem(r_idx, 1, rng_it)

                notes_parts = [p for p in (wpn.enchantment, wpn.notes) if p]
                if self.state.ruleset == "5.5e":
                    m_prop = get_weapon_mastery(wpn.name)
                    if m_prop and m_prop not in " ".join(notes_parts):
                        notes_parts.append(f"Mastery: {m_prop}")
                self.tbl_play_weapons.setItem(r_idx, 2, QTableWidgetItem(" • ".join(notes_parts) or "—"))

                atk_mod_info = evaluate_roll_modifiers(
                    ruleset=self.state.ruleset,
                    exhaustion_level=self.state.exhaustion_level,
                    conditions=self.state.conditions,
                    roll_kind="attack",
                    manual_mode="normal",
                )
                atk_notes = [n for n in atk_mod_info["notes"] if not n.startswith("Exhaustion Lv")]
                btn_atk = QPushButton(_fmt_mod(eff_atk))
                btn_atk.setObjectName("PlayTableRollBtn")
                btn_atk.setToolTip(
                    f"Roll {wpn.name} Attack ({_fmt_mod(eff_atk)})"
                    + (f" • Range {rng_txt}" if rng_txt else "")
                    + (f" • Exhaustion {exh_pen}" if exh_pen else "")
                    + ((" • " + " | ".join(atk_notes)) if atk_notes else "")
                )
                btn_atk.clicked.connect(
                    lambda _=False, wn=wpn.name, ab=eff_atk: self._roll_and_log(
                        f"{wn} Attack", f"1d20{_fmt_mod(ab)}", roll_kind="attack"
                    )
                )
                fit_button(btn_atk)
                max_atk_btn_w = max(max_atk_btn_w, btn_atk.minimumWidth() + 10)
                wpn_row_h = max(wpn_row_h, btn_atk.sizeHint().height() + 6)
                self.tbl_play_weapons.setCellWidget(r_idx, 3, btn_atk)

                dmg_expr = dmg_s or "1"
                dmg_btn_lbl = f"{dmg_expr} {dmg_short}".strip()
                btn_dmg = QPushButton(dmg_btn_lbl)
                btn_dmg.setObjectName("PlayTableDmgBtn")
                btn_dmg.setToolTip(
                    f"Roll {wpn.name} Damage ({dmg_expr}"
                    + (f" {dmg_full}" if dmg_full else "")
                    + ")"
                )
                btn_dmg.clicked.connect(
                    lambda _=False, wn=wpn.name, de=dmg_expr, dt=dmg_full: self._roll_and_log(
                        f"{wn} Damage{' (' + dt + ')' if dt else ''}",
                        de,
                        ignore_adv=True,
                        roll_kind="damage",
                    )
                )
                fit_button(btn_dmg)
                max_dmg_btn_w = max(max_dmg_btn_w, btn_dmg.minimumWidth() + 10)
                wpn_row_h = max(wpn_row_h, btn_dmg.sizeHint().height() + 6)
                self.tbl_play_weapons.setCellWidget(r_idx, 4, btn_dmg)
            row_count_wpn = len(weapons)

        self.tbl_play_weapons.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_weapons.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_play_weapons.setColumnWidth(3, max_atk_btn_w)
        self.tbl_play_weapons.setColumnWidth(4, max_dmg_btn_w)
        wpn_vh = self.tbl_play_weapons.verticalHeader()
        wpn_vh.setMinimumSectionSize(wpn_row_h)
        wpn_vh.setDefaultSectionSize(wpn_row_h)
        for r_idx in range(row_count_wpn):
            self.tbl_play_weapons.setRowHeight(r_idx, wpn_row_h)
        self.tbl_play_weapons.setUpdatesEnabled(True)

        # Build unified Actions & Features list
        entries: list[dict] = []
        if ws is not None:
            form = ws["form"]
            for sa_idx, sa in enumerate(ws["special_actions"]):
                entries.append(
                    {
                        "kind": "action",
                        "ws_active": True,
                        "key": f"ws_act::{form.id}::{sa_idx}",
                        "name": sa["name"],
                        "action": "Beast Action",
                        "usage": "Wild Shape",
                        "source_element_id": "",
                        "category": "Wild Shape",
                        "source": form.name,
                        "description": f"<p><b>{html.escape(form.name)} Special Action:</b> {html.escape(sa['description'])}</p>",
                    }
                )
            for tr_idx, tr_name in enumerate(ws["traits"]):
                entries.append(
                    {
                        "kind": "action",
                        "ws_active": True,
                        "key": f"ws_trait::{form.id}::{tr_idx}",
                        "name": tr_name,
                        "action": "Beast Trait",
                        "usage": "Wild Shape",
                        "source_element_id": "",
                        "category": "Wild Shape",
                        "source": form.name,
                        "description": f"<p><b>{html.escape(form.name)} Trait:</b> {html.escape(tr_name)}</p>",
                    }
                )

        seen_eids: set[str] = set()
        for sa in c.sheet_actions:
            src_el = self.repo.get(sa.source_element_id) if sa.source_element_id else None
            if sa.source_element_id:
                seen_eids.add(sa.source_element_id)
            resolved_desc = (
                getattr(c, "resolved_descriptions", {}).get(sa.source_element_id, "")
                or sa.description
                or (src_el.description_html if src_el else "")
                or (src_el.sheet_description if src_el else "")
            )
            entries.append(
                {
                    "kind": "action",
                    "key": sa.source_element_id or sa.name,
                    "name": sa.name,
                    "action": sa.action or "Special",
                    "usage": sa.usage or "At Will",
                    "source_element_id": sa.source_element_id,
                    "category": (src_el.type if src_el else "Class Feature"),
                    "source": (src_el.source if src_el else ""),
                    "description": resolved_desc,
                }
            )

        feature_types = {
            "Class Feature",
            "Archetype",
            "Archetype Feature",
            "Racial Trait",
            "Background Feature",
            "Feat",
        }
        for el in c.granted_elements:
            if el.type not in feature_types or el.id in seen_eids:
                continue
            seen_eids.add(el.id)
            resolved_desc = (
                getattr(c, "resolved_descriptions", {}).get(el.id, "")
                or el.sheet_description
                or el.description_html
            )
            entries.append(
                {
                    "kind": "feature",
                    "key": el.id,
                    "name": el.name,
                    "action": el.sheet_action or "Feature",
                    "usage": el.sheet_usage or "Passive / Trait",
                    "source_element_id": el.id,
                    "category": el.type,
                    "source": el.source,
                    "description": resolved_desc,
                }
            )

        self._play_cached_action_entries = entries
        q = self.txt_play_action_search.text().strip().lower() if hasattr(self, "txt_play_action_search") else ""
        flt_mode = self.cmb_play_action_filter.currentData() if hasattr(self, "cmb_play_action_filter") else "important"
        filtered_entries: list[dict] = []
        for ent in entries:
            if flt_mode == "important":
                if not ent.get("ws_active"):
                    src_el = self.repo.get(ent["source_element_id"]) if ent.get("source_element_id") else None
                    if not is_important_action_entry(ent, src_el):
                        continue
            elif flt_mode == "actions" and ent["kind"] != "action":
                continue
            elif flt_mode == "class" and ent["category"] not in ("Class Feature", "Archetype", "Archetype Feature"):
                continue
            elif flt_mode == "race_feat" and ent["category"] not in ("Racial Trait", "Background Feature", "Feat"):
                continue
            if q and q not in ent["name"].lower() and q not in ent["action"].lower() and q not in ent["category"].lower():
                continue
            filtered_entries.append(ent)

        prev_key = getattr(self, "_play_selected_action_key", "")
        sel_row = -1
        self.tbl_play_actions.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_play_actions, (3,))
        self.tbl_play_actions.setRowCount(0)
        self.tbl_play_actions.setRowCount(len(filtered_entries))
        act_row_h = max(30, round(30 * self.config.ui_scale))
        max_use_col_w = max(112, round(114 * self.config.ui_scale))
        for r_idx, ent in enumerate(filtered_entries):
            fkey = ent["key"]
            if fkey == prev_key:
                sel_row = r_idx
            used_cnt = max(0, int(self.state.feature_uses.get(fkey, 0) or 0))
            src_el = self.repo.get(ent["source_element_id"]) if ent.get("source_element_id") else None
            consumable = is_consumable_action_entry(ent, src_el, used_cnt)
            ent["consumable"] = consumable

            name_it = QTableWidgetItem(ent["name"])
            name_it.setData(Qt.ItemDataRole.UserRole, ent)
            self.tbl_play_actions.setItem(r_idx, 0, name_it)
            self.tbl_play_actions.setItem(r_idx, 1, QTableWidgetItem(ent["action"]))
            self.tbl_play_actions.setItem(r_idx, 2, QTableWidgetItem(ent["usage"]))

            if consumable:
                use_w = QWidget()
                use_w.setStyleSheet("background:transparent;")
                ul = QHBoxLayout(use_w)
                ul.setContentsMargins(3, 2, 3, 2)
                ul.setSpacing(4)
                btn_m = QPushButton("")
                btn_m.setObjectName("TableStepperBtn")
                btn_m.setToolTip("Decrease uses")
                apply_button_icon(btn_m, "minus", theme=self.config.theme, size=11)
                btn_m.clicked.connect(lambda _=False, fk=fkey: self._adjust_feature_use(fk, -1))
                lbl_u = QLabel(str(used_cnt))
                lbl_u.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl_u.setMinimumWidth(22)
                btn_p = QPushButton("")
                btn_p.setObjectName("TableStepperBtn")
                btn_p.setToolTip("Increase uses")
                apply_button_icon(btn_p, "plus", theme=self.config.theme, size=11)
                btn_p.clicked.connect(lambda _=False, fk=fkey: self._adjust_feature_use(fk, 1))
                ul.addWidget(btn_m)
                ul.addWidget(lbl_u)
                ul.addWidget(btn_p)
                ul.addStretch()
                use_w.ensurePolished()
                hint_uw = use_w.sizeHint()
                act_row_h = max(act_row_h, hint_uw.height() + 4)
                max_use_col_w = max(max_use_col_w, hint_uw.width() + 8)
                self.tbl_play_actions.setCellWidget(r_idx, 3, use_w)
            else:
                dash_it = QTableWidgetItem("—")
                dash_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_actions.setItem(r_idx, 3, dash_it)
        act_vh = self.tbl_play_actions.verticalHeader()
        act_vh.setMinimumSectionSize(act_row_h)
        act_vh.setDefaultSectionSize(act_row_h)
        self.tbl_play_actions.setColumnWidth(3, max_use_col_w)
        for r_idx in range(len(filtered_entries)):
            self.tbl_play_actions.setRowHeight(r_idx, act_row_h)
        self.tbl_play_actions.setUpdatesEnabled(True)
        if sel_row >= 0:
            self.tbl_play_actions.setCurrentCell(sel_row, 0)
            self._show_play_action_detail(filtered_entries[sel_row])
        elif filtered_entries and not getattr(self, "_play_selected_action_key", ""):
            self.tbl_play_actions.setCurrentCell(0, 0)
            self._show_play_action_detail(filtered_entries[0])

    def _sync_playing_trackers(self) -> None:
        if hasattr(self, "lbl_play_hit_dice_summary"):
            pools = self._hit_dice_pools()
            hd_txt = ", ".join(f"{lbl} {rem}/{tot}" for _k, lbl, rem, tot in pools) or "None"
            self.lbl_play_hit_dice_summary.setText(
                f"Hit Dice: {hd_txt}  •  Reset Short-Rest resources with Short Rest, all rest resources with Long Rest."
            )

        if hasattr(self, "play_trackers_layout"):
            tr_sig = tuple(
                (tr.get("name", ""), int(tr.get("max", 1)), int(tr.get("used", 0)), tr.get("reset", "long"))
                for tr in self.state.custom_trackers
                if isinstance(tr, dict)
            ) + (str(getattr(self.config, "theme", "dark")),)
            if tr_sig != self._play_trackers_sig:
                self._play_trackers_sig = tr_sig
                clear_layout_widgets(self.play_trackers_layout)
                for idx, tr in enumerate(self.state.custom_trackers):
                    if not isinstance(tr, dict):
                        continue
                    tname = str(tr.get("name") or "Resource")
                    tmax = max(1, int(tr.get("max", 1) or 1))
                    tused = max(0, min(tmax, int(tr.get("used", 0) or 0)))
                    tavail = tmax - tused
                    treset = str(tr.get("reset") or "long")
                    row_w = QWidget()
                    rl = QHBoxLayout(row_w)
                    rl.setContentsMargins(0, 2, 0, 2)
                    rl.setSpacing(6)
                    rl.addWidget(QLabel(f"<b>{html.escape(tname)}</b> ({tavail}/{tmax}) [{treset.title()}]"))
                    btn_use = QPushButton("Use")
                    btn_use.setObjectName("CompactCardBtn")
                    btn_use.setEnabled(tavail > 0)
                    btn_use.clicked.connect(lambda _=False, i=idx: self._step_custom_tracker(i, 1))
                    fit_button(btn_use)
                    btn_rec = QPushButton("Recover")
                    btn_rec.setObjectName("CompactCardBtn")
                    btn_rec.setEnabled(tused > 0)
                    btn_rec.clicked.connect(lambda _=False, i=idx: self._step_custom_tracker(i, -1))
                    fit_button(btn_rec)
                    btn_del = QPushButton("")
                    btn_del.setObjectName("CompactCardBtn")
                    btn_del.setToolTip("Remove tracker")
                    apply_button_icon(btn_del, "x", theme=self.config.theme, size=12)
                    btn_del.clicked.connect(lambda _=False, i=idx: self._delete_custom_tracker(i))
                    fit_button(btn_del)
                    rl.addStretch()
                    rl.addWidget(btn_use)
                    rl.addWidget(btn_rec)
                    rl.addWidget(btn_del)
                    self.play_trackers_layout.addWidget(row_w)

        if hasattr(self, "tbl_play_limited_uses"):
            entries = getattr(self, "_play_cached_action_entries", [])
            limited: list[tuple[str, str, str, int]] = []
            for ent in entries:
                fkey = ent["key"]
                used_cnt = max(0, int(self.state.feature_uses.get(fkey, 0) or 0))
                src_el = self.repo.get(ent["source_element_id"]) if ent.get("source_element_id") else None
                if is_consumable_action_entry(ent, src_el, used_cnt):
                    limited.append((fkey, ent["name"], ent["usage"], used_cnt))
            lim_sig = (
                tuple(limited),
                round(float(getattr(self.config, "ui_scale", 1.0)) * 100),
                str(getattr(self.config, "theme", "dark")),
            )
            if lim_sig != self._play_limited_sig:
                self._play_limited_sig = lim_sig
                self.tbl_play_limited_uses.setUpdatesEnabled(False)
                clear_table_cell_widgets(self.tbl_play_limited_uses, (2,))
                self.tbl_play_limited_uses.setRowCount(0)
                self.tbl_play_limited_uses.setRowCount(len(limited))
                lim_row_h = max(30, round(30 * self.config.ui_scale))
                max_lim_w = max(112, round(114 * self.config.ui_scale))
                for r_idx, (fkey, fname, fusage, used_cnt) in enumerate(limited):
                    self.tbl_play_limited_uses.setItem(r_idx, 0, QTableWidgetItem(fname))
                    self.tbl_play_limited_uses.setItem(r_idx, 1, QTableWidgetItem(fusage))
                    use_w = QWidget()
                    use_w.setStyleSheet("background:transparent;")
                    ul = QHBoxLayout(use_w)
                    ul.setContentsMargins(3, 2, 3, 2)
                    ul.setSpacing(4)
                    bm = QPushButton("")
                    bm.setObjectName("TableStepperBtn")
                    bm.setToolTip("Decrease uses")
                    apply_button_icon(bm, "minus", theme=self.config.theme, size=11)
                    bm.clicked.connect(lambda _=False, fk=fkey: self._adjust_feature_use(fk, -1))
                    lu = QLabel(str(used_cnt))
                    lu.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    lu.setMinimumWidth(22)
                    bp = QPushButton("")
                    bp.setObjectName("TableStepperBtn")
                    bp.setToolTip("Increase uses")
                    apply_button_icon(bp, "plus", theme=self.config.theme, size=11)
                    bp.clicked.connect(lambda _=False, fk=fkey: self._adjust_feature_use(fk, 1))
                    ul.addWidget(bm)
                    ul.addWidget(lu)
                    ul.addWidget(bp)
                    ul.addStretch()
                    use_w.ensurePolished()
                    uh = use_w.sizeHint()
                    lim_row_h = max(lim_row_h, uh.height() + 4)
                    max_lim_w = max(max_lim_w, uh.width() + 8)
                    self.tbl_play_limited_uses.setCellWidget(r_idx, 2, use_w)
                vh = self.tbl_play_limited_uses.verticalHeader()
                vh.setMinimumSectionSize(lim_row_h)
                vh.setDefaultSectionSize(lim_row_h)
                self.tbl_play_limited_uses.setColumnWidth(2, max_lim_w)
                for r_idx in range(len(limited)):
                    self.tbl_play_limited_uses.setRowHeight(r_idx, lim_row_h)
                self.tbl_play_limited_uses.setUpdatesEnabled(True)

    def _sync_playing_wildshape_tab(self) -> None:
        if not hasattr(self, "play_right_tabs") or not hasattr(self, "_play_wildshape_tab_widget"):
            return
        access = compute_animal_form_access(self.state, self.computed, self.repo)
        show_ws = has_wildshape_feature(self.state, self.computed, self.repo, access=access)
        cur_idx = self.play_right_tabs.indexOf(self._play_wildshape_tab_widget)
        if show_ws and cur_idx < 0:
            self.play_right_tabs.insertTab(2, self._play_wildshape_tab_widget, "Wild Shape")
        elif not show_ws and cur_idx >= 0:
            was_on_ws = self.play_right_tabs.currentWidget() is self._play_wildshape_tab_widget
            self.play_right_tabs.removeTab(cur_idx)
            if was_on_ws and self.play_right_tabs.count() > 0:
                self.play_right_tabs.setCurrentIndex(0)
        if not show_ws:
            return

        active_id = (self.state.active_animal_form_id or "").strip()
        active_form = find_animal_form(active_id, self.state) if active_id else None
        summary = access.source_summary
        if active_form is not None:
            summary += f"  •  ACTIVE: {active_form.name}"
        self.lbl_play_ws_summary.setText(summary)

        max_uses = wildshape_max_uses(access)
        if access.druid_level >= 2:
            self.play_ws_uses_host.show()
            if max_uses is None:
                self.lbl_play_ws_uses.setText("Uses: Unlimited")
                self.btn_play_ws_use_minus.hide()
                self.btn_play_ws_use_plus.hide()
            else:
                used = max(0, min(max_uses, int(self.state.feature_uses.get("wild_shape", 0) or 0)))
                avail = max(0, max_uses - used)
                self.lbl_play_ws_uses.setText(f"Uses: {avail}/{max_uses}")
                self.btn_play_ws_use_minus.show()
                self.btn_play_ws_use_plus.show()
                self.btn_play_ws_use_minus.setEnabled(avail > 0)
                self.btn_play_ws_use_plus.setEnabled(used > 0)
        else:
            self.play_ws_uses_host.hide()

        self.btn_play_ws_revert.setEnabled(active_form is not None)
        fit_button(self.btn_play_ws_revert)
        fit_button(self.btn_play_ws_manage)
        self._refresh_play_wildshape_table()

    def _refresh_play_wildshape_table(self) -> None:
        if not hasattr(self, "tbl_play_ws_forms"):
            return
        access = compute_animal_form_access(self.state, self.computed, self.repo)
        ov_all = self.state.has_override("allow_all_animal_forms")
        custom_ids = {
            str(d.get("id") or "").strip()
            for d in self.state.custom_animal_forms
            if isinstance(d, dict) and str(d.get("id") or "").strip()
        }
        known_set = set(self.state.animal_forms)
        active_id = (self.state.active_animal_form_id or "").strip()
        query = self.txt_play_ws_search.text().strip().lower() if hasattr(self, "txt_play_ws_search") else ""
        flt_mode = (self.cmb_play_ws_filter.currentData() if hasattr(self, "cmb_play_ws_filter") else "eligible") or "eligible"

        rows: list[tuple[int, float, str, object, bool, bool, bool, str, dict]] = []
        for form in all_animal_forms(self.state):
            is_custom = form.id in custom_ids
            is_known = form.id in known_set
            is_active = form.id == active_id
            if is_custom:
                eligible, reason = True, "Custom Form"
            else:
                eligible, reason = is_form_eligible(form, access, override_all=ov_all)
            if flt_mode == "known" and not is_known and not is_active and not is_custom:
                continue
            if flt_mode == "eligible" and not eligible and not is_known and not is_custom and not is_active:
                continue
            if (
                query
                and query not in form.name.lower()
                and query not in form.category.lower()
                and query not in form.creature_type.lower()
            ):
                continue
            transformed = compute_transformed_stats(form, self.state, self.computed, access)
            rank = 0 if is_active else (1 if (is_known or is_custom) else (2 if eligible else 3))
            rows.append((rank, form.cr, form.name.lower(), form, eligible, is_known, is_custom, reason, transformed))

        rows.sort(key=lambda r: (r[0], r[1], r[2]))

        prev_sel = getattr(self, "_play_selected_ws_id", "") or active_id
        sel_row = -1
        row_h = max(30, round(30 * self.config.ui_scale))
        max_act_w = max(84, round(86 * self.config.ui_scale))

        self.tbl_play_ws_forms.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_play_ws_forms, (4,))
        self.tbl_play_ws_forms.setRowCount(0)
        self.tbl_play_ws_forms.setRowCount(len(rows))
        for r_idx, (_rk, _cr, _nm, form, eligible, is_known, is_custom, reason, transformed) in enumerate(rows):
            if form.id == prev_sel:
                sel_row = r_idx
            is_active = form.id == active_id
            prefix = "★ " if is_known else ""
            suffix_parts = []
            if is_active:
                suffix_parts.append("Active")
            if is_custom:
                suffix_parts.append("Custom")
            suffix = f" [{', '.join(suffix_parts)}]" if suffix_parts else ""
            n_it = QTableWidgetItem(f"{prefix}{form.name}{suffix}")
            n_it.setData(Qt.ItemDataRole.UserRole, form.id)
            n_it.setToolTip(f"{form.size} {form.creature_type} • {form.speed} • {reason}")
            self.tbl_play_ws_forms.setItem(r_idx, 0, n_it)

            cr_it = QTableWidgetItem(form.cr_label)
            cr_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_ws_forms.setItem(r_idx, 1, cr_it)

            ac_it = QTableWidgetItem(str(transformed["ac"]))
            ac_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_ws_forms.setItem(r_idx, 2, ac_it)

            hp_txt = f"+{access.temp_hp_55e} Tmp" if (self.state.ruleset == "5.5e" and access.druid_level >= 2) else str(form.hp)
            hp_it = QTableWidgetItem(hp_txt)
            hp_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_ws_forms.setItem(r_idx, 3, hp_it)

            if is_active:
                act_btn = QPushButton("Revert")
                act_btn.setObjectName("DangerBtn")
                act_btn.setProperty("compact", True)
                act_btn.clicked.connect(lambda _=False: self._revert_play_wildshape())
            else:
                can_enter = eligible or is_known or is_custom or ov_all
                act_btn = QPushButton("Enter" if can_enter else "Locked")
                act_btn.setObjectName("CastSpellBtn" if can_enter else "CompactCardBtn")
                act_btn.setEnabled(can_enter)
                act_btn.setToolTip("Transform into this form" if can_enter else reason)
                act_btn.clicked.connect(lambda _=False, fid=form.id: self._activate_play_wildshape(fid))
            fit_button(act_btn)
            wrap_act = _wrap_table_btn(act_btn)
            ah = wrap_act.sizeHint()
            row_h = max(row_h, ah.height() + 4)
            max_act_w = max(max_act_w, ah.width() + 8)
            self.tbl_play_ws_forms.setCellWidget(r_idx, 4, wrap_act)

        vh = self.tbl_play_ws_forms.verticalHeader()
        vh.setMinimumSectionSize(row_h)
        vh.setDefaultSectionSize(row_h)
        self.tbl_play_ws_forms.setColumnWidth(4, max_act_w)
        for r_idx in range(len(rows)):
            self.tbl_play_ws_forms.setRowHeight(r_idx, row_h)
        self.tbl_play_ws_forms.setUpdatesEnabled(True)

        if sel_row >= 0:
            self.tbl_play_ws_forms.selectRow(sel_row)
            self._refresh_play_wildshape_detail(rows[sel_row][3].id)
        elif rows:
            self.tbl_play_ws_forms.selectRow(0)
            self._refresh_play_wildshape_detail(rows[0][3].id)
        else:
            self._refresh_play_wildshape_detail("")

    def _on_play_ws_form_selected(
        self, row: int, _col: int, _prev_row: int = -1, _prev_col: int = -1
    ) -> None:
        if 0 <= row < self.tbl_play_ws_forms.rowCount():
            it = self.tbl_play_ws_forms.item(row, 0)
            fid = str(it.data(Qt.ItemDataRole.UserRole) or "") if it else ""
            if fid:
                self._refresh_play_wildshape_detail(fid)

    def _refresh_play_wildshape_detail(self, form_id: str) -> None:
        if not hasattr(self, "play_ws_desc"):
            return
        self._play_selected_ws_id = form_id
        form = find_animal_form(form_id, self.state) if form_id else None
        if form is None:
            self.lbl_play_ws_title.setText("Select a Wild Shape Form")
            self.lbl_play_ws_sub.setText("")
            self.play_ws_desc.setHtml(
                "<p style='color:#9aa0a6;'>Select a Beast or Elemental form on the left to inspect its transformed stats, attacks, and traits.</p>"
            )
            self.btn_play_ws_enter.setEnabled(False)
            self.btn_play_ws_toggle_known.setEnabled(False)
            return

        access = compute_animal_form_access(self.state, self.computed, self.repo)
        ov_all = self.state.has_override("allow_all_animal_forms")
        custom_ids = {
            str(d.get("id") or "").strip()
            for d in self.state.custom_animal_forms
            if isinstance(d, dict) and str(d.get("id") or "").strip()
        }
        is_custom = form.id in custom_ids
        is_known = form.id in self.state.animal_forms
        is_active = form.id == (self.state.active_animal_form_id or "").strip()
        eligible, reason = (True, "Custom Form") if is_custom else is_form_eligible(form, access, override_all=ov_all)
        can_enter = is_active or eligible or is_known or is_custom or ov_all

        transformed = compute_transformed_stats(form, self.state, self.computed, access)
        self.lbl_play_ws_title.setText(form.name)
        status_tag = "ACTIVE FORM" if is_active else ("Known Form" if is_known else reason)
        self.lbl_play_ws_sub.setText(
            f"{form.size} {form.creature_type}  •  CR {form.cr_label}  •  {status_tag}"
        )
        self.play_ws_desc.setHtml(render_animal_form_html(form, transformed))

        theme = _active_ui_theme(self.btn_play_ws_enter)
        if is_active:
            self.btn_play_ws_enter.setText("Revert to Normal")
            self.btn_play_ws_enter.setObjectName("DangerBtn")
        else:
            self.btn_play_ws_enter.setText("Enter Wild Shape")
            self.btn_play_ws_enter.setObjectName("PrimaryBtn")
        self.btn_play_ws_enter.style().unpolish(self.btn_play_ws_enter)
        self.btn_play_ws_enter.style().polish(self.btn_play_ws_enter)
        apply_button_icon(self.btn_play_ws_enter, "paw", theme=theme, size=14)
        self.btn_play_ws_enter.setEnabled(can_enter)
        fit_button(self.btn_play_ws_enter)

        self.btn_play_ws_toggle_known.setText("Remove Known" if is_known else "Add Known")
        self.btn_play_ws_toggle_known.setEnabled(True)
        fit_button(self.btn_play_ws_toggle_known)

    def _activate_play_wildshape(self, form_id: str) -> bool:
        fid = (form_id or "").strip()
        form = find_animal_form(fid, self.state)
        if form is None:
            return False
        access = compute_animal_form_access(self.state, self.computed, self.repo)
        ov_all = self.state.has_override("allow_all_animal_forms")
        custom_ids = {
            str(d.get("id") or "").strip()
            for d in self.state.custom_animal_forms
            if isinstance(d, dict) and str(d.get("id") or "").strip()
        }
        is_custom = fid in custom_ids
        is_known = fid in self.state.animal_forms
        if not is_custom and not is_known:
            eligible, reason = is_form_eligible(form, access, override_all=ov_all)
            if not eligible:
                QMessageBox.information(self, "Form Restricted", reason)
                return False

        self.state.active_animal_form_id = fid
        if self.state.ruleset == "5.5e" and access.druid_level >= 2:
            self.state.active_animal_form_hp = None
            self.state.temp_hp = max(int(self.state.temp_hp or 0), int(access.temp_hp_55e or 0))
            hp_note = f"+{self.state.temp_hp} Temp HP"
        else:
            self.state.active_animal_form_hp = max(1, int(form.hp))
            hp_note = f"{self.state.active_animal_form_hp} Beast HP"

        if access.druid_level >= 2:
            max_u = wildshape_max_uses(access)
            if max_u is not None:
                cur_u = max(0, int(self.state.feature_uses.get("wild_shape", 0) or 0))
                if cur_u < max_u:
                    self.state.feature_uses["wild_shape"] = cur_u + 1

        self._play_selected_ws_id = fid
        self._append_play_log(f"Entered Wild Shape: <b>{html.escape(form.name)}</b> ({hp_note})")
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Wild Shape Active", f"{form.name} ({hp_note})")
        self._mark_dirty()
        self._sync_playing_tab()
        if hasattr(self, "_sync_animal_forms_tab"):
            self._sync_animal_forms_tab()
        return True

    def _revert_play_wildshape(self, reason: str = "") -> None:
        old_id = (self.state.active_animal_form_id or "").strip()
        if not old_id:
            return
        old_form = find_animal_form(old_id, self.state)
        old_name = old_form.name if old_form is not None else old_id
        self.state.active_animal_form_id = ""
        self.state.active_animal_form_hp = None
        msg = f"Reverted from <b>{html.escape(old_name)}</b>" + (f" ({html.escape(reason)})" if reason else "")
        self._append_play_log(msg)
        if not reason and hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Wild Shape Reverted", f"Returned to normal form from {old_name}.")
        self._mark_dirty()
        self._sync_playing_tab()
        if hasattr(self, "_sync_animal_forms_tab"):
            self._sync_animal_forms_tab()

    def _toggle_selected_play_wildshape(self) -> None:
        fid = getattr(self, "_play_selected_ws_id", "") or (self.state.active_animal_form_id or "")
        if not fid:
            return
        if fid == (self.state.active_animal_form_id or "").strip():
            self._revert_play_wildshape()
        else:
            self._activate_play_wildshape(fid)

    def _toggle_selected_play_ws_known(self) -> None:
        fid = getattr(self, "_play_selected_ws_id", "")
        if not fid:
            return
        if fid in self.state.animal_forms:
            self.state.animal_forms.remove(fid)
        else:
            form = find_animal_form(fid, self.state)
            if form is None:
                return
            access = compute_animal_form_access(self.state, self.computed, self.repo)
            ov_all = self.state.has_override("allow_all_animal_forms")
            custom_ids = {
                str(d.get("id") or "").strip()
                for d in self.state.custom_animal_forms
                if isinstance(d, dict) and str(d.get("id") or "").strip()
            }
            if fid not in custom_ids:
                eligible, reason = is_form_eligible(form, access, override_all=ov_all)
                if not eligible:
                    QMessageBox.information(self, "Form Not Eligible", reason)
                    return
                if (
                    not ov_all
                    and access.known_forms_limit is not None
                    and len(self.state.animal_forms) >= access.known_forms_limit
                ):
                    QMessageBox.information(
                        self,
                        "Known Forms Limit Reached",
                        f"5.5e Druid Known Forms limit ({access.known_forms_limit}) reached.",
                    )
                    return
            self.state.animal_forms.append(fid)
        self._mark_dirty()
        self._sync_playing_wildshape_tab()
        if hasattr(self, "_sync_animal_forms_tab"):
            self._sync_animal_forms_tab()

    def _focus_play_wildshape_tab(self) -> None:
        if hasattr(self, "play_right_tabs") and hasattr(self, "_play_wildshape_tab_widget"):
            idx = self.play_right_tabs.indexOf(self._play_wildshape_tab_widget)
            if idx >= 0:
                self.play_right_tabs.setCurrentIndex(idx)

    def _open_manage_animal_forms(self) -> None:
        self._switch_builder_tab(6)
        if hasattr(self, "tab6_right_tabs"):
            self.tab6_right_tabs.setCurrentIndex(2)

    def _on_play_weapon_selected(self, row: int, _col: int) -> None:
        if not (0 <= row < self.tbl_play_weapons.rowCount()):
            return
        it = self.tbl_play_weapons.item(row, 0)
        data = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not isinstance(data, dict):
            return
        if data.get("kind") == "wildshape_attack":
            form_name = str(data.get("form_name") or "Wild Shape")
            self._play_selected_action_key = f"ws_wpn::{form_name}::{data['name']}"
            self._play_selected_action_track_key = ""
            dmg_expr = str(data.get("dmg") or "").strip()
            dmg_full = str(data.get("dmg_type_full") or "").strip()
            dmg_str = f"{dmg_expr} {dmg_full}".strip() or str(data.get("notes") or "Special")
            rng_txt = str(data.get("range") or "5 ft")
            self.lbl_play_action_title.setText(f"{data['name']} ({form_name})")
            self.lbl_play_action_sub.setText(
                f"Wild Shape Attack  •  Range {rng_txt}  •  To Hit {_fmt_mod(data['atk'])}  •  Effect {dmg_str}"
            )
            summary_bits = [
                f"<b>Form:</b> {html.escape(form_name)}",
                f"<b>Range:</b> {html.escape(rng_txt)}",
                f"<b>To Hit:</b> {html.escape(_fmt_mod(data['atk']))}",
                f"<b>Damage / Effect:</b> {html.escape(dmg_str)}",
            ]
            parts = [f"<p>{' &nbsp;•&nbsp; '.join(summary_bits)}</p>"]
            if data.get("notes"):
                parts.append(f"<p><b>Notes:</b> {html.escape(str(data['notes']))}</p>")
            if data.get("raw"):
                parts.append(f"<p><b>Statblock Entry:</b> {html.escape(str(data['raw']))}</p>")
            self.play_action_desc.setHtml("".join(parts))
            self.btn_play_action_roll_dice.setEnabled(bool(dmg_expr))
            self.btn_play_action_roll_dice.setText(f"Roll {dmg_expr}" if dmg_expr else "Roll Dice")
            self.btn_play_action_roll_dice.setProperty("_formula", dmg_expr)
            self.btn_play_action_roll_dice.setProperty(
                "_label", f"{form_name} {data['name']} Damage{' (' + dmg_full + ')' if dmg_full else ''}"
            )
            _apply_roll_button_die(self.btn_play_action_roll_dice, dmg_expr, _active_ui_theme(self.btn_play_action_roll_dice))
            fit_button(self.btn_play_action_roll_dice)
            self.btn_play_action_use.setEnabled(False)
            self.btn_play_action_use.setVisible(False)
            fit_button(self.btn_play_action_use)
            return

        self._play_selected_action_key = f"wpn::{data['name']}"
        self._play_selected_action_track_key = ""
        el = self.repo.get(data.get("element_id", "")) if data.get("element_id") else None
        dmg_expr = str(data.get("dmg") or "1").strip()
        dmg_full = str(data.get("dmg_type_full") or full_damage_type(str(data.get("dmg_type") or ""), el)).strip()
        dmg_str = f"{dmg_expr} {dmg_full}".strip()
        rng_txt = str(data.get("range") or "").strip() or "5 ft"
        self.lbl_play_action_title.setText(data["name"])
        self.lbl_play_action_sub.setText(
            f"Weapon Attack  •  Range {rng_txt}  •  To Hit {_fmt_mod(data['atk'])}  •  Damage {dmg_str}"
        )
        summary_bits = [
            f"<b>Range:</b> {html.escape(rng_txt)}",
            f"<b>To Hit:</b> {html.escape(_fmt_mod(data['atk']))}",
            f"<b>Damage:</b> {html.escape(dmg_str)}",
        ]
        if el is not None and el.setters.get("properties"):
            summary_bits.append(f"<b>Properties:</b> {html.escape(el.setters['properties'])}")
        parts: list[str] = [f"<p>{' &nbsp;•&nbsp; '.join(summary_bits)}</p>"]
        if data.get("enchantment"):
            parts.append(f"<p><b>Enchantment:</b> {html.escape(data['enchantment'])}</p>")
        if data.get("notes"):
            parts.append(f"<p><b>Notes:</b> {html.escape(data['notes'])}</p>")
        if self.state.ruleset == "5.5e":
            m_prop = get_weapon_mastery(data["name"])
            if m_prop:
                m_desc = WEAPON_MASTERY_DESCRIPTIONS.get(m_prop, "")
                parts.append(
                    f"<p><b>5.5e Weapon Mastery ({html.escape(m_prop)}):</b> {html.escape(m_desc)}</p>"
                )
        if el is not None:
            body = getattr(self.computed, "resolved_descriptions", {}).get(el.id, "") or el.description_html or el.sheet_description
            if body:
                parts.append(body)
        full_html = "".join(parts) or "<p>Standard weapon attack.</p>"
        self.play_action_desc.setHtml(full_html)
        formula = str(data.get("dmg") or "").strip() or extract_first_dice_formula(full_html, computed=self.computed)
        self.btn_play_action_roll_dice.setEnabled(bool(formula))
        self.btn_play_action_roll_dice.setText(f"Roll {formula}" if formula else "Roll Dice")
        self.btn_play_action_roll_dice.setProperty("_formula", formula)
        self.btn_play_action_roll_dice.setProperty("_label", f"{data['name']} Damage{' (' + dmg_full + ')' if dmg_full else ''}")
        _apply_roll_button_die(self.btn_play_action_roll_dice, formula, _active_ui_theme(self.btn_play_action_roll_dice))
        fit_button(self.btn_play_action_roll_dice)
        self.btn_play_action_use.setEnabled(False)
        self.btn_play_action_use.setVisible(False)
        fit_button(self.btn_play_action_use)

    def _on_play_action_selected(self, row: int, _col: int) -> None:
        if not (0 <= row < self.tbl_play_actions.rowCount()):
            return
        it = self.tbl_play_actions.item(row, 0)
        data = it.data(Qt.ItemDataRole.UserRole) if it else None
        if isinstance(data, dict):
            self._show_play_action_detail(data)

    def _show_play_action_detail(self, data: dict) -> None:
        if not hasattr(self, "play_action_desc"):
            return
        self._play_selected_action_key = data.get("key", "")
        self._play_selected_action_track_key = data.get("key", "")
        self.lbl_play_action_title.setText(data.get("name", "Action / Feature"))
        sub_parts = [
            p
            for p in (
                data.get("category", ""),
                data.get("action", ""),
                data.get("usage", ""),
                data.get("source", ""),
            )
            if p
        ]
        self.lbl_play_action_sub.setText("  •  ".join(sub_parts))
        body = data.get("description") or "<p>No description available.</p>"
        self.play_action_desc.setHtml(body)

        formula = extract_first_dice_formula(body, computed=self.computed)
        self.btn_play_action_roll_dice.setEnabled(bool(formula))
        self.btn_play_action_roll_dice.setText(f"Roll {formula}" if formula else "Roll Dice")
        self.btn_play_action_roll_dice.setProperty("_formula", formula)
        self.btn_play_action_roll_dice.setProperty("_label", data.get("name", "Action"))
        _apply_roll_button_die(self.btn_play_action_roll_dice, formula, _active_ui_theme(self.btn_play_action_roll_dice))
        fit_button(self.btn_play_action_roll_dice)
        can_use = bool(data.get("consumable")) and bool(self._play_selected_action_track_key)
        self.btn_play_action_use.setVisible(can_use)
        self.btn_play_action_use.setEnabled(can_use)
        fit_button(self.btn_play_action_use)

    def _roll_selected_action_dice(self) -> None:
        formula = str(self.btn_play_action_roll_dice.property("_formula") or "")
        lbl = str(self.btn_play_action_roll_dice.property("_label") or "Action")
        if formula:
            self._roll_and_log(lbl, formula, ignore_adv=True, roll_kind="damage")

    def _use_selected_action(self) -> None:
        fkey = getattr(self, "_play_selected_action_track_key", "")
        if fkey:
            self._adjust_feature_use(fkey, 1)

    def _sync_playing_inventory(self) -> None:
        if not hasattr(self, "tbl_play_inventory"):
            return
        for coin, spn in self.play_cur_spins.items():
            spn.blockSignals(True)
            spn.setValue(int(self.state.currency.get(coin, 0) or 0))
            spn.blockSignals(False)
        cap = getattr(self.computed, "carrying_capacity", 150.0)
        enc = getattr(self.computed, "encumbrance_status", "Normal")
        self.lbl_play_weight.setText(f"{self.computed.total_weight:.1f} / {cap:.0f} lb ({enc})")

        q = self.txt_play_inv_search.text().strip().lower() if hasattr(self, "txt_play_inv_search") else ""
        flt = self.cmb_play_inv_filter.currentData() or "all"
        visible: list[tuple[int, object]] = []
        for idx, inv in enumerate(self.state.inventory):
            if flt == "equipped" and not inv.equipped:
                continue
            if flt == "attuned" and not inv.attuned:
                continue
            if flt == "charged" and inv.max_charges <= 0 and "potion" not in inv.name.lower() and "scroll" not in inv.name.lower():
                continue
            if q:
                blob = f"{inv.name} {inv.category} {inv.enchantment} {inv.notes}".lower()
                if q not in blob:
                    continue
            visible.append((idx, inv))

        prev_sel = getattr(self, "_play_selected_inv_idx", -1)
        sel_row = -1
        row_h = max(30, round(30 * self.config.ui_scale))
        max_chg_w = max(106, round(108 * self.config.ui_scale))
        max_use_w = max(68, round(68 * self.config.ui_scale))
        self.tbl_play_inventory.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_play_inventory, (3, 4))
        self.tbl_play_inventory.setRowCount(0)
        self.tbl_play_inventory.setRowCount(len(visible))
        for r_idx, (orig_idx, inv) in enumerate(visible):
            if orig_idx == prev_sel:
                sel_row = r_idx
            name_it = QTableWidgetItem(inv.name)
            name_it.setData(Qt.ItemDataRole.UserRole, orig_idx)
            self.tbl_play_inventory.setItem(r_idx, 0, name_it)
            qty_it = QTableWidgetItem(str(inv.quantity))
            qty_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_play_inventory.setItem(r_idx, 1, qty_it)
            tags = [t for t in ("Equipped" if inv.equipped else "", "Attuned" if inv.attuned else "") if t]
            self.tbl_play_inventory.setItem(r_idx, 2, QTableWidgetItem(", ".join(tags) or "Carried"))

            if inv.max_charges > 0:
                chg_w = QWidget()
                chg_w.setStyleSheet("background:transparent;")
                cl = QHBoxLayout(chg_w)
                cl.setContentsMargins(3, 2, 3, 2)
                cl.setSpacing(4)
                bm = QPushButton("")
                bm.setObjectName("TableStepperBtn")
                bm.setToolTip("Spend charge")
                apply_button_icon(bm, "minus", theme=self.config.theme, size=11)
                bm.clicked.connect(lambda _=False, i=orig_idx: self._step_item_charge(i, -1))
                lu = QLabel(f"{inv.charges}/{inv.max_charges}")
                lu.setAlignment(Qt.AlignmentFlag.AlignCenter)
                bp = QPushButton("")
                bp.setObjectName("TableStepperBtn")
                bp.setToolTip("Restore charge")
                apply_button_icon(bp, "plus", theme=self.config.theme, size=11)
                bp.clicked.connect(lambda _=False, i=orig_idx: self._step_item_charge(i, 1))
                cl.addWidget(bm)
                cl.addWidget(lu, 1)
                cl.addWidget(bp)
                chg_w.ensurePolished()
                ch_hint = chg_w.sizeHint()
                row_h = max(row_h, ch_hint.height() + 4)
                max_chg_w = max(max_chg_w, ch_hint.width() + 8)
                self.tbl_play_inventory.setCellWidget(r_idx, 3, chg_w)
            else:
                self.tbl_play_inventory.setItem(r_idx, 3, QTableWidgetItem("—"))

            el = self.repo.get(inv.element_id) if inv.element_id else None
            if is_equipment_pack(inv):
                btn_open = QPushButton("Open")
                btn_open.setObjectName("CompactCardBtn")
                btn_open.setToolTip("Open pack and move its contents into your inventory")
                btn_open.clicked.connect(lambda _=False, i=orig_idx: self._open_play_inventory_pack(i))
                fit_button(btn_open)
                wrap_open = _wrap_table_btn(btn_open)
                oh = wrap_open.sizeHint()
                row_h = max(row_h, oh.height() + 4)
                max_use_w = max(max_use_w, oh.width() + 8)
                self.tbl_play_inventory.setCellWidget(r_idx, 4, wrap_open)
            elif is_consumable_inventory_item(inv, el):
                btn_use = QPushButton("-1")
                btn_use.setObjectName("CompactCardBtn")
                btn_use.setToolTip("Consume 1 unit of this item")
                btn_use.clicked.connect(lambda _=False, i=orig_idx: self._consume_inventory_item(i))
                fit_button(btn_use)
                wrap_use = _wrap_table_btn(btn_use)
                uh = wrap_use.sizeHint()
                row_h = max(row_h, uh.height() + 4)
                max_use_w = max(max_use_w, uh.width() + 8)
                self.tbl_play_inventory.setCellWidget(r_idx, 4, wrap_use)
            else:
                dash_use = QTableWidgetItem("—")
                dash_use.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_play_inventory.setItem(r_idx, 4, dash_use)
        inv_vh = self.tbl_play_inventory.verticalHeader()
        inv_vh.setMinimumSectionSize(row_h)
        inv_vh.setDefaultSectionSize(row_h)
        self.tbl_play_inventory.setColumnWidth(3, max_chg_w)
        self.tbl_play_inventory.setColumnWidth(4, max_use_w)
        for r_idx in range(len(visible)):
            self.tbl_play_inventory.setRowHeight(r_idx, row_h)
        self.tbl_play_inventory.setUpdatesEnabled(True)

        if sel_row >= 0:
            self.tbl_play_inventory.setCurrentCell(sel_row, 0)
            self._show_play_item_detail(visible[sel_row][0])
        elif visible:
            self.tbl_play_inventory.setCurrentCell(0, 0)
            self._show_play_item_detail(visible[0][0])
        else:
            self._show_play_item_detail(-1)

    def _on_play_inventory_selected(self, row: int, _col: int) -> None:
        if 0 <= row < self.tbl_play_inventory.rowCount():
            it = self.tbl_play_inventory.item(row, 0)
            orig_idx = it.data(Qt.ItemDataRole.UserRole) if it else None
            if isinstance(orig_idx, int):
                self._show_play_item_detail(orig_idx)

    def _show_play_item_detail(self, orig_idx: int) -> None:
        if not hasattr(self, "play_item_desc"):
            return
        if not (0 <= orig_idx < len(self.state.inventory)):
            self._play_selected_inv_idx = -1
            self.lbl_play_item_title.setText("Select an Item")
            self.lbl_play_item_sub.setText("")
            self.play_item_desc.setHtml(
                "<p style='color:#9aa0a6;'>Select any weapon, armor, potion, or magic item on the left to read its full properties, rarity, attunement, charges, and description.</p>"
            )
            self.btn_play_item_roll.setEnabled(False)
            _apply_roll_button_die(self.btn_play_item_roll, "", _active_ui_theme(self.btn_play_item_roll))
            self.btn_play_item_toggle_eq.setEnabled(False)
            self.btn_play_item_use_charge.setVisible(False)
            self.btn_play_item_use_charge.setEnabled(False)
            if hasattr(self, "btn_play_item_open_pack"):
                self.btn_play_item_open_pack.setVisible(False)
                self.btn_play_item_open_pack.setEnabled(False)
            fit_button(self.btn_play_item_roll)
            fit_button(self.btn_play_item_toggle_eq)
            fit_button(self.btn_play_item_use_charge)
            return

        self._play_selected_inv_idx = orig_idx
        inv = self.state.inventory[orig_idx]
        el = self.repo.get(inv.element_id) if inv.element_id else None

        sub_parts: list[str] = []
        cat_lbl = inv.category or (el.type if el else "Item")
        if cat_lbl:
            sub_parts.append(cat_lbl)
        if el is not None:
            _rank, _rl, rarity_lbl, _fg, _bg = _item_rarity_info(el)
            if (el.setters.get("rarity") or "").strip() or el.type == "Magic Item":
                sub_parts.append(rarity_lbl)
            att_req = str(el.setters.get("attunement", "")).lower() == "true"
            if inv.attuned:
                sub_parts.append("Attuned")
            elif att_req:
                sub_parts.append("Requires Attunement")
        elif inv.attuned:
            sub_parts.append("Attuned")
        if inv.weight > 0:
            sub_parts.append(f"{inv.weight:g} lb" + (" [Weightless Container]" if inv.ignore_weight else ""))
        if el is not None and el.setters.get("cost"):
            cur = el.setters.get("currency", "gp")
            sub_parts.append(f"{el.setters['cost']} {cur}".strip())
        if el is not None and el.source:
            sub_parts.append(el.source)

        self.lbl_play_item_title.setText(
            f"{inv.name}" + (f" (×{inv.quantity})" if inv.quantity > 1 else "")
        )
        self.lbl_play_item_sub.setText("  •  ".join(sub_parts))

        meta_lines: list[str] = []
        if inv.magic_bonus:
            meta_lines.append(f"<b>Magic Bonus:</b> +{inv.magic_bonus}")
        if inv.enchantment:
            meta_lines.append(f"<b>Enchantment:</b> {html.escape(inv.enchantment)}")
        if inv.max_charges > 0:
            meta_lines.append(f"<b>Charges:</b> {inv.charges} / {inv.max_charges}")
        if inv.container and inv.container != "On Person":
            meta_lines.append(f"<b>Container:</b> {html.escape(inv.container)}")
        if inv.category == "Weapon":
            atk_b, wpn_dmg, dmg_t = _compute_weapon_attack_and_damage(inv, el, self.computed, self.repo)
            rng_txt = weapon_range_text(inv, el)
            dmg_full = full_damage_type(dmg_t, el)
            meta_lines.append(f"<b>Range:</b> {html.escape(rng_txt)}")
            meta_lines.append(f"<b>To Hit:</b> {html.escape(_fmt_mod(atk_b))}")
            if wpn_dmg:
                meta_lines.append(f"<b>Damage:</b> {html.escape(wpn_dmg)} {html.escape(dmg_full)}".strip())
        elif el is not None:
            if el.setters.get("armorClass"):
                meta_lines.append(f"<b>Armor Class:</b> {html.escape(el.setters['armorClass'])}")
            if el.setters.get("damage"):
                dmg_full = full_damage_type(el.setters.get("damage_type", ""), el)
                meta_lines.append(
                    f"<b>Damage:</b> {html.escape(el.setters['damage'])} {html.escape(dmg_full)}".strip()
                )
        if el is not None and inv.category == "Weapon" and el.setters.get("armorClass"):
            meta_lines.append(f"<b>Armor Class:</b> {html.escape(el.setters['armorClass'])}")
        if self.state.ruleset == "5.5e":
            m_prop = get_weapon_mastery(inv.name)
            if m_prop:
                m_desc = WEAPON_MASTERY_DESCRIPTIONS.get(m_prop, "")
                meta_lines.append(
                    f"<b>5.5e Weapon Mastery ({html.escape(m_prop)}):</b> {html.escape(m_desc)}"
                )
        if inv.notes:
            meta_lines.append(f"<b>Notes:</b> {html.escape(inv.notes)}")

        body_html = ""
        if el is not None:
            body_html = (
                getattr(self.computed, "resolved_descriptions", {}).get(el.id, "")
                or el.description_html
                or el.sheet_description
            )
        pack_items = get_equipment_pack_contents(inv.name)
        pack_block = ""
        if pack_items:
            lis = "".join(f"<li>{html.escape(n)} (&times;{q})</li>" for n, q in pack_items)
            pack_block = f"<p><b>Pack Contents:</b></p><ul>{lis}</ul>"
        meta_block = ("<p>" + "<br/>".join(meta_lines) + "</p>") if meta_lines else ""
        full_html = (
            f"{meta_block}{pack_block}{body_html}"
            if (meta_block or pack_block or body_html)
            else "<p>No description available for this item.</p>"
        )
        self.play_item_desc.setHtml(full_html)

        formula = ""
        if inv.category == "Weapon":
            _atk_b, wpn_dmg, _dt = _compute_weapon_attack_and_damage(inv, el, self.computed, self.repo)
            formula = wpn_dmg
        if not formula and el is not None and el.setters.get("damage"):
            formula = str(el.setters.get("damage") or "").strip()
            if inv.magic_bonus:
                formula = f"{formula}+{inv.magic_bonus}"
        if not formula:
            formula = extract_first_dice_formula(full_html, computed=self.computed)
        self.btn_play_item_roll.setEnabled(bool(formula))
        self.btn_play_item_roll.setText(f"Roll {formula}" if formula else "Roll Dice")
        self.btn_play_item_roll.setProperty("_formula", formula)
        self.btn_play_item_roll.setProperty("_label", inv.name)
        _apply_roll_button_die(self.btn_play_item_roll, formula, _active_ui_theme(self.btn_play_item_roll))
        fit_button(self.btn_play_item_roll)

        self.btn_play_item_toggle_eq.setEnabled(True)
        self.btn_play_item_toggle_eq.setText("Unequip" if inv.equipped else "Equip")
        fit_button(self.btn_play_item_toggle_eq)

        self.btn_play_item_use_charge.setVisible(inv.max_charges > 0)
        self.btn_play_item_use_charge.setEnabled(inv.max_charges > 0 and inv.charges > 0)
        self.btn_play_item_use_charge.setText(
            f"Use Charge ({inv.charges}/{inv.max_charges})" if inv.max_charges > 0 else "Use Charge"
        )
        fit_button(self.btn_play_item_use_charge)

        is_pack = is_equipment_pack(inv)
        if hasattr(self, "btn_play_item_open_pack"):
            self.btn_play_item_open_pack.setVisible(is_pack)
            self.btn_play_item_open_pack.setEnabled(is_pack)
            fit_button(self.btn_play_item_open_pack)

    def _open_play_inventory_pack(self, orig_idx: int) -> None:
        if 0 <= orig_idx < len(self.state.inventory):
            pname = self.state.inventory[orig_idx].name
            unpacked = unpack_equipment_pack(self.state, orig_idx, self.repo)
            if unpacked:
                self._append_play_log(
                    f"Opened <b>{html.escape(pname)}</b> &rarr; {len(unpacked)} item stacks added to Backpack."
                )
                if hasattr(self, "play_roll_popup"):
                    self.play_roll_popup.show_notice("Pack Opened", f"{pname} ({len(unpacked)} item stacks)")
                self._mark_dirty()
                self._recalculate_and_refresh()

    def _open_selected_play_item_pack(self) -> None:
        idx = getattr(self, "_play_selected_inv_idx", -1)
        self._open_play_inventory_pack(idx)

    def _roll_selected_item_dice(self) -> None:
        formula = str(self.btn_play_item_roll.property("_formula") or "")
        lbl = str(self.btn_play_item_roll.property("_label") or "Item")
        if formula:
            self._roll_and_log(lbl, formula, ignore_adv=True, roll_kind="damage")

    def _toggle_selected_item_equipped(self) -> None:
        idx = getattr(self, "_play_selected_inv_idx", -1)
        if 0 <= idx < len(self.state.inventory):
            self.state.inventory[idx].equipped = not self.state.inventory[idx].equipped
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _use_selected_item_charge(self) -> None:
        idx = getattr(self, "_play_selected_inv_idx", -1)
        if 0 <= idx < len(self.state.inventory):
            inv = self.state.inventory[idx]
            if inv.charges > 0:
                inv.charges -= 1
                self._append_play_log(
                    f"Used 1 charge of <b>{html.escape(inv.name)}</b> ({inv.charges}/{inv.max_charges} left)"
                )
                if hasattr(self, "play_roll_popup"):
                    self.play_roll_popup.show_notice(
                        inv.name, f"Used 1 charge ({inv.charges}/{inv.max_charges} remaining)"
                    )
                self._mark_dirty()
                self._sync_playing_live_only()

    def _sync_playing_features(self) -> None:
        if not hasattr(self, "lst_play_features"):
            return
        c = self.computed
        ws = self._active_wildshape_overlay()
        parts = []
        if ws is not None:
            parts.append(f"Wild Shape: {ws['form'].name} (Senses: {ws['senses']})")
            if ws["traits"]:
                parts.append("Beast Traits: " + ", ".join(ws["traits"]))
        if c.senses:
            parts.append("Senses: " + ", ".join(f"{k.title()} {v} ft" for k, v in c.senses.items()))
        if c.damage_resistances:
            parts.append("Resistances: " + ", ".join(c.damage_resistances))
        if c.damage_immunities:
            parts.append("Immunities: " + ", ".join(c.damage_immunities))
        if c.condition_immunities:
            parts.append("Cond. Immunities: " + ", ".join(c.condition_immunities))
        cats = categorize_proficiencies(c.proficiencies)
        if c.languages:
            parts.append("Languages: " + ", ".join(c.languages))
        if cats["armor"]:
            parts.append("Armor: " + ", ".join(cats["armor"]))
        if cats["weapons"]:
            parts.append("Weapons: " + ", ".join(cats["weapons"]))
        if cats["tools"]:
            parts.append("Tools: " + ", ".join(cats["tools"]))
        self.lbl_play_defenses.setText("  •  ".join(parts) if parts else "No special senses or damage resistances.")

        q = self.txt_play_feat_search.text().strip().lower()
        self.lst_play_features.blockSignals(True)
        self.lst_play_features.clear()
        for el in c.granted_elements:
            if el.type in ("Level", "Grants", "Support", "Proficiency", "Language"):
                continue
            if q and q not in el.name.lower() and q not in el.type.lower():
                continue
            it = QListWidgetItem(f"[{el.type}] {el.name}")
            it.setData(Qt.ItemDataRole.UserRole, el.id)
            self.lst_play_features.addItem(it)
        self.lst_play_features.blockSignals(False)

        if self.txt_play_notes.toPlainText() != self.state.notes:
            self.txt_play_notes.blockSignals(True)
            self.txt_play_notes.setPlainText(self.state.notes)
            self.txt_play_notes.blockSignals(False)

    # ------------------------------------------------------------------
    # Live Actions: HP, Death Saves, Conditions, Slots, Casting, Rests
    # ------------------------------------------------------------------
    def _apply_play_damage(self, amount: int) -> None:
        dmg = max(0, int(amount))
        if dmg <= 0:
            return
        ws = self._active_wildshape_overlay()
        temp_hp = max(0, int(self.state.temp_hp or 0))
        absorbed = min(temp_hp, dmg)
        temp_hp -= absorbed
        rem = dmg - absorbed
        self.state.temp_hp = temp_hp

        if ws is not None and ws["uses_form_hp"]:
            form = ws["form"]
            beast_hp = self._effective_current_hp()
            if rem >= beast_hp:
                overflow = rem - beast_hp
                norm_hp = self._effective_normal_hp()
                new_norm = max(0, norm_hp - overflow)
                self.state.active_animal_form_id = ""
                self.state.active_animal_form_hp = None
                self.state.current_hp = new_norm
                over_msg = (
                    f" and {overflow} overflow damage → Normal HP {new_norm}/{self.computed.max_hp}"
                    if overflow > 0
                    else f" → Normal HP {new_norm}/{self.computed.max_hp}"
                )
                self._append_play_log(
                    f"Took <b>{dmg}</b> damage in <b>{html.escape(form.name)}</b> → Reverted at 0 HP{over_msg}"
                )
                if hasattr(self, "play_roll_popup"):
                    self.play_roll_popup.show_notice(
                        f"{form.name} Reverted",
                        f"Dropped to 0 Beast HP" + (f" ({overflow} overflow damage)" if overflow > 0 else ""),
                    )
                self._mark_dirty()
                self._sync_playing_tab()
                if hasattr(self, "_sync_animal_forms_tab"):
                    self._sync_animal_forms_tab()
                return
            new_beast = beast_hp - rem
            self.state.active_animal_form_hp = new_beast
            self._append_play_log(
                f"Took <b>{dmg}</b> damage → {html.escape(form.name)} HP {new_beast}/{ws['max_hp']}"
                + (f" (+{temp_hp} Temp)" if temp_hp else "")
            )
            self._mark_dirty()
            self._sync_playing_live_only()
            return

        cur_hp = self._effective_normal_hp()
        new_hp = max(0, cur_hp - rem)
        self.state.current_hp = new_hp
        self._append_play_log(f"Took <b>{dmg}</b> damage → HP {new_hp}/{self.computed.max_hp}" + (f" (+{temp_hp} Temp)" if temp_hp else ""))
        self._mark_dirty()
        self._sync_playing_live_only()

    def _apply_play_heal(self, amount: int) -> None:
        heal = max(0, int(amount))
        if heal <= 0:
            return
        ws = self._active_wildshape_overlay()
        if ws is not None and ws["uses_form_hp"]:
            b_max = max(1, int(ws["max_hp"]))
            b_cur = self._effective_current_hp()
            new_b = min(b_max, b_cur + heal)
            self.state.active_animal_form_hp = new_b
            self._append_play_log(f"Healed <b>{heal}</b> → {html.escape(ws['form'].name)} HP {new_b}/{b_max}")
            self._mark_dirty()
            self._sync_playing_live_only()
            return
        max_hp = max(1, int(self.computed.max_hp or 1))
        cur_hp = self._effective_normal_hp()
        new_hp = min(max_hp, cur_hp + heal)
        self.state.current_hp = new_hp
        if new_hp > 0:
            self.state.death_save_successes = 0
            self.state.death_save_failures = 0
        self._append_play_log(f"Healed <b>{heal}</b> → HP {new_hp}/{max_hp}")
        self._mark_dirty()
        self._sync_playing_live_only()

    def _restore_play_full_hp(self) -> None:
        ws = self._active_wildshape_overlay()
        if ws is not None and ws["uses_form_hp"]:
            b_max = max(1, int(ws["max_hp"]))
            self.state.active_animal_form_hp = b_max
            self._append_play_log(f"Restored Full {html.escape(ws['form'].name)} HP ({b_max}/{b_max})")
            self._mark_dirty()
            self._sync_playing_live_only()
            return
        max_hp = max(1, int(self.computed.max_hp or 1))
        self.state.current_hp = max_hp
        self.state.death_save_successes = 0
        self.state.death_save_failures = 0
        self._append_play_log(f"Restored Full HP ({max_hp}/{max_hp})")
        self._mark_dirty()
        self._sync_playing_live_only()

    def _on_play_temp_hp_changed(self, value: int) -> None:
        if self._updating:
            return
        self.state.temp_hp = max(0, int(value))
        self._mark_dirty()
        self._sync_playing_live_only()

    def _on_settings_multiple_inspiration_changed(self, enabled: bool) -> None:
        self.config.allow_multiple_inspiration = bool(enabled)
        self._save_config()
        if not self.config.allow_multiple_inspiration and int(self.state.heroic_inspiration or 0) > 1:
            self.state.heroic_inspiration = 1
        self._sync_playing_live_only()

    def _adjust_play_inspiration(self, delta: int) -> None:
        max_insp = 99 if bool(getattr(self.config, "allow_multiple_inspiration", False)) else 1
        cur_val = max(0, int(self.state.heroic_inspiration or 0))
        new_val = max(0, min(max_insp, cur_val + int(delta)))
        self.state.heroic_inspiration = new_val
        self._mark_dirty()
        self._sync_playing_live_only()
        if hasattr(self, "chk_heroic_inspiration"):
            self._updating = True
            self.chk_heroic_inspiration.setChecked(new_val > 0)
            self._updating = False

    def _on_play_inspiration_clicked(self) -> None:
        if self._updating:
            return
        if bool(getattr(self.config, "allow_multiple_inspiration", False)):
            self._adjust_play_inspiration(1)
        else:
            cur_val = max(0, int(self.state.heroic_inspiration or 0))
            self._adjust_play_inspiration(-cur_val if cur_val > 0 else 1)

    def _on_play_inspiration_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        cur_val = max(0, int(self.state.heroic_inspiration or 0))
        target = max(1, cur_val) if checked else 0
        self._adjust_play_inspiration(target - cur_val)

    def _on_play_death_saves_changed(self) -> None:
        if self._updating:
            return
        self.state.death_save_successes = sum(1 for cb in self.chk_play_ds_succ if cb.isChecked())
        self.state.death_save_failures = sum(1 for cb in self.chk_play_ds_fail if cb.isChecked())
        self._mark_dirty()

    def _reset_play_death_saves(self) -> None:
        self.state.death_save_successes = 0
        self.state.death_save_failures = 0
        self._mark_dirty()
        self._sync_playing_live_only()

    def _on_play_add_condition(self, idx: int) -> None:
        if self._updating or idx <= 0:
            return
        cond = str(self.cmb_play_condition.itemData(idx) or "").strip()
        self.cmb_play_condition.blockSignals(True)
        self.cmb_play_condition.setCurrentIndex(0)
        self.cmb_play_condition.blockSignals(False)
        if cond and cond not in self.state.conditions:
            self.state.conditions.append(cond)
            self._append_play_log(f"Condition added: <b>{html.escape(cond)}</b>")
            if cond in INCAPACITATING_CONDITIONS and (self.state.concentration_spell_id or "").strip():
                cel = self.repo.get(self.state.concentration_spell_id)
                cname = cel.name if cel else self.state.concentration_spell_id
                self.state.concentration_spell_id = ""
                self._append_play_log(
                    f"Lost concentration on <b>{html.escape(cname)}</b> due to {html.escape(cond)}."
                )
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _remove_play_condition(self, cond: str) -> None:
        if cond in self.state.conditions:
            self.state.conditions.remove(cond)
            self._append_play_log(f"Condition removed: {html.escape(cond)}")
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _on_play_exhaustion_changed(self, value: int) -> None:
        if self._updating:
            return
        self.state.exhaustion_level = max(0, min(6, int(value)))
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _toggle_spell_slot(self, level: int, currently_available: bool) -> None:
        regular, _pl, _pa, _pt = self._slot_availability()
        if level not in regular:
            return
        avail, total = regular[level]
        used = total - avail
        used = min(total, used + 1) if currently_available else max(0, used - 1)
        if used > 0:
            self.state.expended_spell_slots[level] = used
        else:
            self.state.expended_spell_slots.pop(level, None)
        self._mark_dirty()
        self._sync_playing_live_only()

    def _toggle_pact_slot(self, currently_available: bool) -> None:
        _reg, _pl, avail, total = self._slot_availability()
        if total <= 0:
            return
        used = total - avail
        used = min(total, used + 1) if currently_available else max(0, used - 1)
        self.state.expended_pact_slots = used
        self._mark_dirty()
        self._sync_playing_live_only()

    def _reset_all_play_slots(self) -> None:
        self.state.expended_spell_slots.clear()
        self.state.expended_pact_slots = 0
        self._append_play_log("Reset all spell slots & Pact Magic slots.")
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Spell Slots Reset", "All Spell & Pact slots restored.")
        self._mark_dirty()
        self._sync_playing_live_only()

    def _toggle_play_spell_prepared(self, spell_id: str, prepared: bool) -> None:
        if self._updating:
            return
        sc_now = self.computed.spellcasting
        ap_set = set(sc_now.always_prepared_spell_ids if sc_now else [])
        el = self.repo.get(spell_id)
        is_cantrip = el is not None and str(el.setters.get("level", "0")).strip() == "0"
        if is_cantrip or is_spell_always_prepared(spell_id, ap_set, self.repo):
            return
        if prepared:
            if not self.state.has_override("allow_extra_spells") and sc_now:
                src_cid_now = self.state.spell_sources.get(spell_id, "")
                target_c = next(
                    (c for c in sc_now.casters if c.source_class_id == src_cid_now),
                    None,
                )
                manual_prep_ids = manual_prepared_spell_ids(
                    self.state.prepared_spells, ap_set, self.repo, self.state.ruleset
                )
                if len(sc_now.casters) > 1 and target_c is not None and target_c.max_prepared_spells is not None:
                    c_cnt = sum(
                        1
                        for s in manual_prep_ids
                        if self.state.spell_sources.get(s, "") == target_c.source_class_id
                        or (
                            not self.state.spell_sources.get(s, "")
                            and (sel := self.repo.get(s)) is not None
                            and is_spell_eligible_for_caster(sel, target_c)
                        )
                    )
                    if c_cnt >= target_c.max_prepared_spells and spell_id not in manual_prep_ids:
                        if hasattr(self, "play_roll_popup"):
                            self.play_roll_popup.show_notice(
                                "Prepared Limit Reached",
                                f"{target_c.source_class_name} can prepare up to {target_c.max_prepared_spells} spells.",
                            )
                        self._sync_playing_spellbook_table()
                        return
                elif (
                    sc_now.max_prepared_spells is not None
                    and len(manual_prep_ids) >= sc_now.max_prepared_spells
                    and spell_id not in manual_prep_ids
                ):
                    if hasattr(self, "play_roll_popup"):
                        self.play_roll_popup.show_notice(
                            "Prepared Limit Reached",
                            f"You can prepare up to {sc_now.max_prepared_spells} spells.",
                        )
                    self._sync_playing_spellbook_table()
                    return
            if spell_id not in self.state.prepared_spells:
                self.state.prepared_spells.append(spell_id)
        else:
            if spell_id in self.state.prepared_spells:
                self.state.prepared_spells.remove(spell_id)
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _cast_spell_by_id(
        self,
        spell_id: str,
        slot_level: Optional[int] = None,
        as_ritual: bool = False,
        use_pact: bool = False,
    ) -> bool:
        el = self.repo.get(spell_id)
        if el is None:
            return False
        raw_lvl = str(el.setters.get("level", "0")).strip()
        base_lvl = int(raw_lvl) if raw_lvl.isdigit() else 0

        effective_cast_lvl = base_lvl
        if base_lvl == 0:
            cast_desc = "Cantrip"
            effective_cast_lvl = 0
        elif as_ritual and is_spell_ritual(el):
            cast_desc = "Ritual (no slot)"
        else:
            regular, pact_lvl, pact_avail, _pact_tot = self._slot_availability()
            if use_pact:
                if pact_lvl < base_lvl or pact_avail <= 0:
                    msg = f"No Pact Magic slot available for {el.name}."
                    self._append_play_log(f"<span style='color:#f87171;'>{html.escape(msg)}</span>")
                    if hasattr(self, "play_roll_popup"):
                        self.play_roll_popup.show_notice("Cannot Cast", msg)
                    return False
                self.state.expended_pact_slots = int(self.state.expended_pact_slots or 0) + 1
                cast_desc = f"Pact Lv {pact_lvl}"
                effective_cast_lvl = pact_lvl
            elif slot_level is not None:
                avail, _tot = regular.get(slot_level, (0, 0))
                if slot_level < base_lvl or avail <= 0:
                    msg = f"No Level {slot_level} slot available for {el.name}."
                    self._append_play_log(f"<span style='color:#f87171;'>{html.escape(msg)}</span>")
                    if hasattr(self, "play_roll_popup"):
                        self.play_roll_popup.show_notice("Cannot Cast", msg)
                    return False
                self.state.expended_spell_slots[slot_level] = int(self.state.expended_spell_slots.get(slot_level, 0) or 0) + 1
                cast_desc = f"Lv {slot_level} slot" + (" (Upcast)" if slot_level > base_lvl else "")
                effective_cast_lvl = slot_level
            else:
                chosen_sl = next(
                    (sl for sl, (av, _tot) in sorted(regular.items()) if sl >= base_lvl and av > 0),
                    None,
                )
                if chosen_sl is not None:
                    self.state.expended_spell_slots[chosen_sl] = int(self.state.expended_spell_slots.get(chosen_sl, 0) or 0) + 1
                    cast_desc = f"Lv {chosen_sl} slot" + (" (Upcast)" if chosen_sl > base_lvl else "")
                    effective_cast_lvl = chosen_sl
                elif pact_lvl >= base_lvl and pact_avail > 0:
                    self.state.expended_pact_slots = int(self.state.expended_pact_slots or 0) + 1
                    cast_desc = f"Pact Lv {pact_lvl}"
                    effective_cast_lvl = pact_lvl
                else:
                    msg = f"No available spell slots for {el.name} (Lv {base_lvl})."
                    self._append_play_log(f"<span style='color:#f87171;'>{html.escape(msg)}</span>")
                    if hasattr(self, "play_roll_popup"):
                        self.play_roll_popup.show_notice("Cannot Cast", msg)
                    return False

        conc_note = ""
        if is_spell_concentration(el):
            prev_cid = (self.state.concentration_spell_id or "").strip()
            if prev_cid and prev_cid != spell_id:
                prev_el = self.repo.get(prev_cid)
                conc_note = f" (replaced conc. on {prev_el.name if prev_el else prev_cid})"
            self.state.concentration_spell_id = spell_id
            conc_note += " [Concentration]"

        self._append_play_log(f"Cast <b>{html.escape(el.name)}</b> — {cast_desc}{conc_note}")
        body = (
            getattr(self.computed, "resolved_descriptions", {}).get(el.id, "")
            or el.description_html
            or el.sheet_description
            or ""
        )
        formula = compute_upcast_spell_formula(body, base_lvl, effective_cast_lvl, computed=self.computed)
        if formula and not as_ritual:
            roll_label = f"{el.name} (Lv {effective_cast_lvl})" if effective_cast_lvl > base_lvl > 0 else el.name
            self._roll_and_log(roll_label, formula, ignore_adv=True, roll_kind="damage")
        elif hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice(f"Cast {el.name}", f"{cast_desc}{conc_note}")
        self._mark_dirty()
        self._sync_playing_live_only()
        return True

    def _cast_selected_drawer_spell(self, as_ritual: bool = False) -> None:
        sid = self._play_selected_spell_id
        if not sid:
            return
        if as_ritual:
            self._cast_spell_by_id(sid, as_ritual=True)
            return
        choice = self.cmb_play_cast_level.currentData()
        if not choice:
            self._cast_spell_by_id(sid)
            return
        kind, lvl = choice
        if kind == "pact":
            self._cast_spell_by_id(sid, use_pact=True)
        elif kind == "slot":
            self._cast_spell_by_id(sid, slot_level=int(lvl))
        else:
            self._cast_spell_by_id(sid)

    def _drop_concentration(self) -> None:
        if self.state.concentration_spell_id:
            el = self.repo.get(self.state.concentration_spell_id)
            self.state.concentration_spell_id = ""
            self._append_play_log(f"Dropped concentration on {html.escape(el.name if el else 'spell')}.")
            self._mark_dirty()
            self._sync_playing_live_only()

    def _roll_concentration_save(self) -> None:
        self._roll_play_save("constitution", label="Concentration Save (DC 10+)")

    def _on_play_spell_selected(self, row: int, _col: int) -> None:
        if 0 <= row < self.tbl_play_spells.rowCount():
            it = self.tbl_play_spells.item(row, 0)
            sid = it.data(Qt.ItemDataRole.UserRole) if it else ""
            if sid:
                self._play_selected_spell_id = str(sid)
                self._refresh_play_spell_drawer()

    def _on_play_spell_note_changed(self, text: str) -> None:
        if self._updating or not self._play_selected_spell_id:
            return
        cleaned = text.strip()
        if cleaned:
            self.state.spellbook_notes[self._play_selected_spell_id] = cleaned
        else:
            self.state.spellbook_notes.pop(self._play_selected_spell_id, None)
        self._mark_dirty()

    def _update_play_spell_roll_button(self) -> None:
        if not hasattr(self, "btn_play_roll_spell_dmg"):
            return
        sid = getattr(self, "_play_selected_spell_id", "")
        el = self.repo.get(sid) if sid else None
        if el is None:
            self.btn_play_roll_spell_dmg.setEnabled(False)
            self.btn_play_roll_spell_dmg.setText("Roll Dice")
            self.btn_play_roll_spell_dmg.setProperty("_formula", "")
            _apply_roll_button_die(
                self.btn_play_roll_spell_dmg,
                "",
                _active_ui_theme(self.btn_play_roll_spell_dmg),
            )
            fit_button(self.btn_play_roll_spell_dmg)
            return

        lvl_raw = str(el.setters.get("level", "0")).strip()
        base_lvl = int(lvl_raw) if lvl_raw.isdigit() else 0
        choice = self.cmb_play_cast_level.currentData()
        cast_lvl = int(choice[1]) if isinstance(choice, (tuple, list)) and len(choice) >= 2 else base_lvl
        body = (
            getattr(self.computed, "resolved_descriptions", {}).get(el.id, "")
            or el.description_html
            or el.sheet_description
            or ""
        )
        formula = compute_upcast_spell_formula(body, base_lvl, cast_lvl, computed=self.computed)
        self.btn_play_roll_spell_dmg.setEnabled(bool(formula))
        self.btn_play_roll_spell_dmg.setText(f"Roll {formula}" if formula else "Roll Dice")
        self.btn_play_roll_spell_dmg.setProperty("_formula", formula)
        _apply_roll_button_die(
            self.btn_play_roll_spell_dmg,
            formula,
            _active_ui_theme(self.btn_play_roll_spell_dmg),
        )
        fit_button(self.btn_play_roll_spell_dmg)

    def _roll_selected_spell_dice(self) -> None:
        formula = str(self.btn_play_roll_spell_dmg.property("_formula") or "")
        el = self.repo.get(self._play_selected_spell_id) if self._play_selected_spell_id else None
        if formula:
            label = el.name if el else "Spell"
            if el is not None:
                lvl_raw = str(el.setters.get("level", "0")).strip()
                base_lvl = int(lvl_raw) if lvl_raw.isdigit() else 0
                choice = self.cmb_play_cast_level.currentData()
                if isinstance(choice, (tuple, list)) and len(choice) >= 2 and int(choice[1]) > base_lvl > 0:
                    label = f"{el.name} (Lv {int(choice[1])})"
            self._roll_and_log(label, formula, ignore_adv=True, roll_kind="damage")

    # ------------------------------------------------------------------
    # Hit Dice & Short (Half Max HP Default) / Long Rest (Full HP)
    # ------------------------------------------------------------------
    def _hit_dice_pools(self) -> list[tuple[str, str, int, int]]:
        totals: dict[str, int] = {}
        for cl in self.state.normalized_classes():
            cel = self.repo.get(cl.class_id)
            hd = (cel.setters.get("hd", "d8") if cel else "d8").strip().lower()
            if not hd.startswith("d") or not hd[1:].isdigit():
                hd = "d8"
            totals[hd] = totals.get(hd, 0) + cl.level
        if not totals:
            totals["d8"] = max(1, int(self.state.level or 1))
        pools: list[tuple[str, str, int, int]] = []
        for hd_key in sorted(totals.keys(), key=lambda s: int(s[1:]), reverse=True):
            tot = totals[hd_key]
            used = max(0, min(tot, int(self.state.hit_dice_used.get(hd_key, 0) or 0)))
            pools.append((hd_key, hd_key.upper(), tot - used, tot))
        return pools

    def _on_short_rest_clicked(self) -> None:
        if bool(getattr(self.config, "short_rest_use_hit_dice", False)):
            pools = self._hit_dice_pools()
            con_mod = self.computed.ability_modifiers.get("constitution", 0)
            sc = self.computed.spellcasting
            pact_info = (
                "Pact Magic slots and Short-Rest resource trackers will be restored."
                if (sc and sc.pact_slots)
                else ""
            )
            dlg = ShortRestDialog(pools, con_mod, pact_avail_info=pact_info, parent=self)
            if dlg.exec() == dlg.DialogCode.Accepted:
                self._perform_short_rest(spend_hit_dice=dlg.selected_hit_dice())
        else:
            self._perform_short_rest()

    def _perform_short_rest(
        self,
        spend_hit_dice: Optional[dict[str, int]] = None,
        rng: Optional[random.Random] = None,
    ) -> int:
        gen = rng if rng is not None else random
        healed_total = 0
        max_hp = max(1, int(self.computed.max_hp or 1))
        cur_hp = self._effective_normal_hp()
        use_hd = bool(getattr(self.config, "short_rest_use_hit_dice", False))

        if spend_hit_dice is not None:
            con_mod = self.computed.ability_modifiers.get("constitution", 0)
            pools = {hd: (rem, tot) for hd, _lbl, rem, tot in self._hit_dice_pools()}
            for hd_key, count in spend_hit_dice.items():
                rem, tot = pools.get(hd_key, (0, 0))
                take = max(0, min(int(count), rem))
                if take <= 0:
                    continue
                sides = int(hd_key[1:])
                for _ in range(take):
                    roll = gen.randint(1, sides)
                    healed_total += max(1, roll + con_mod)
                self.state.hit_dice_used[hd_key] = (tot - rem) + take
            if healed_total > 0:
                self.state.current_hp = min(max_hp, cur_hp + healed_total)
        elif not use_hd:
            half_heal = max(1, max_hp // 2)
            new_hp = min(max_hp, cur_hp + half_heal)
            healed_total = max(0, new_hp - cur_hp)
            self.state.current_hp = new_hp
            if new_hp > 0:
                self.state.death_save_successes = 0
                self.state.death_save_failures = 0

        had_temp = max(0, int(self.state.temp_hp or 0))
        self.state.temp_hp = 0
        if hasattr(self, "spn_play_temp_hp"):
            self.spn_play_temp_hp.clearFocus()
        self.state.expended_pact_slots = 0
        access = compute_animal_form_access(self.state, self.computed, self.repo)
        if access.druid_level >= 2:
            cur_ws_used = int(self.state.feature_uses.get("wild_shape", 0) or 0)
            if access.is_55e:
                if cur_ws_used > 1:
                    self.state.feature_uses["wild_shape"] = cur_ws_used - 1
                else:
                    self.state.feature_uses.pop("wild_shape", None)
            else:
                self.state.feature_uses.pop("wild_shape", None)
        for tr in self.state.custom_trackers:
            if isinstance(tr, dict) and str(tr.get("reset") or "").lower() == "short":
                tr["used"] = 0

        summary = (
            f"Healed +{healed_total} HP ({self._effective_normal_hp()}/{max_hp}), "
            "restored Pact Magic & Short-Rest trackers."
            + (" Temp HP cleared." if had_temp > 0 else "")
        )
        self._append_play_log(f"<b>Short Rest</b> — {summary}")
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Short Rest", summary)
        self._mark_dirty()
        self._sync_playing_live_only()
        return healed_total

    def _perform_long_rest(self) -> None:
        max_hp = max(1, int(self.computed.max_hp or 1))
        self.state.current_hp = max_hp
        had_temp = max(0, int(self.state.temp_hp or 0))
        self.state.temp_hp = 0
        if hasattr(self, "spn_play_temp_hp"):
            self.spn_play_temp_hp.clearFocus()
        was_ws = bool((self.state.active_animal_form_id or "").strip())
        self.state.active_animal_form_id = ""
        self.state.active_animal_form_hp = None
        self.state.death_save_successes = 0
        self.state.death_save_failures = 0
        self.state.expended_spell_slots.clear()
        self.state.expended_pact_slots = 0
        self.state.concentration_spell_id = ""
        self.state.feature_uses.clear()
        for tr in self.state.custom_trackers:
            if isinstance(tr, dict) and str(tr.get("reset") or "").lower() in ("short", "long"):
                tr["used"] = 0

        pools = self._hit_dice_pools()
        total_hd = sum(tot for _hd, _lbl, _rem, tot in pools)
        recover_budget = max(1, total_hd // 2)
        for hd_key, _lbl, rem, tot in pools:
            used = tot - rem
            if used > 0 and recover_budget > 0:
                give = min(used, recover_budget)
                new_used = used - give
                if new_used > 0:
                    self.state.hit_dice_used[hd_key] = new_used
                else:
                    self.state.hit_dice_used.pop(hd_key, None)
                recover_budget -= give

        if int(self.state.exhaustion_level or 0) > 0:
            self.state.exhaustion_level = max(0, int(self.state.exhaustion_level) - 1)

        summary = (
            f"Full HP ({max_hp}/{max_hp}), all Spell & Pact slots, half Hit Dice & trackers restored."
            + (" Temp HP cleared." if had_temp > 0 else "")
            + (" Wild Shape reverted." if was_ws else "")
        )
        self._append_play_log(f"<b>Long Rest</b> — {summary}")
        if hasattr(self, "play_roll_popup"):
            self.play_roll_popup.show_notice("Long Rest", summary)
        self._mark_dirty()
        self._recalculate_and_refresh()

    # ------------------------------------------------------------------
    # Dice Popups, Trackers, Inventory & Notes Handlers
    # ------------------------------------------------------------------
    def _set_play_roll_mode(self, mode: str) -> None:
        self._play_roll_mode = mode if mode in ("adv", "normal", "dis") else "normal"
        for mk, btn in self.play_mode_btns.items():
            btn.setObjectName("PrimaryBtn" if mk == self._play_roll_mode else "CompactCardBtn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            fit_button(btn)
        dlg = getattr(self, "_dice_roller_dialog", None)
        if dlg is not None:
            try:
                if dlg.isVisible():
                    dlg.sync_mode(self._play_roll_mode)
            except RuntimeError:
                self._dice_roller_dialog = None

    def _append_play_log(self, html_line: str) -> None:
        self._play_roll_history.insert(0, html_line)
        del self._play_roll_history[60:]
        if hasattr(self, "btn_play_log_dialog"):
            self.btn_play_log_dialog.setText(f"Log ({len(self._play_roll_history)})")
            fit_button(self.btn_play_log_dialog)

    def _clear_play_log(self) -> None:
        self._play_roll_history.clear()
        if hasattr(self, "btn_play_log_dialog"):
            self.btn_play_log_dialog.setText("Log (0)")
            fit_button(self.btn_play_log_dialog)

    def _sync_dice_roller_theme(self, theme: str) -> None:
        dlg = getattr(self, "_dice_roller_dialog", None)
        if dlg is not None:
            try:
                refresh_themed_icons(dlg, theme)
            except RuntimeError:
                self._dice_roller_dialog = None

    def _close_dice_roller_dialog(self) -> None:
        dlg = getattr(self, "_dice_roller_dialog", None)
        if dlg is not None:
            try:
                dlg.close()
            except RuntimeError:
                pass
            self._dice_roller_dialog = None

    def _open_dice_roller_dialog(self) -> None:
        existing = getattr(self, "_dice_roller_dialog", None)
        if existing is not None:
            try:
                existing.sync_mode(self._play_roll_mode)
                existing.show()
                existing.raise_()
                existing.activateWindow()
                return
            except RuntimeError:
                self._dice_roller_dialog = None
        dlg = DiceRollerDialog(
            get_mode=lambda: self._play_roll_mode,
            set_mode=self._set_play_roll_mode,
            on_roll=lambda lbl, ex: self._roll_and_log(lbl, ex),
            parent=self,
        )
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.destroyed.connect(lambda _=None: setattr(self, "_dice_roller_dialog", None))
        self._dice_roller_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_roll_history_dialog(self) -> None:
        dlg = RollHistoryDialog(
            self._play_roll_history,
            on_clear=self._clear_play_log,
            parent=self,
        )
        dlg.exec()

    def _roll_and_log(
        self,
        label: str,
        expr: str,
        *,
        ignore_adv: bool = False,
        roll_kind: str = "custom",
        ability: str = "",
        rng: Optional[random.Random] = None,
    ) -> Optional[dict]:
        notes: list[str] = []
        if ignore_adv or roll_kind == "damage":
            effective_mode = "normal"
        else:
            mod_info = evaluate_roll_modifiers(
                ruleset=self.state.ruleset,
                exhaustion_level=self.state.exhaustion_level,
                conditions=self.state.conditions,
                roll_kind=roll_kind,
                ability=ability,
                manual_mode=self._play_roll_mode,
            )
            notes = list(mod_info["notes"])
            if mod_info["auto_fail"]:
                res = {
                    "expression": _normalize_dice_expr(expr),
                    "mode": mod_info["effective_mode"],
                    "total": 0,
                    "display_total": "FAIL",
                    "raw_d20": None,
                    "raw_primary_die": None,
                    "detail": "Auto-Fail",
                    "display_detail": "Auto-Fail",
                    "nat": "",
                    "auto_fail": True,
                    "condition_notes": notes,
                }
                note_txt = " | ".join(notes)
                self._append_play_log(
                    f"<b>{html.escape(label)}</b> → <b style='color:#f87171;'>AUTO-FAIL</b> "
                    f"<span style='color:#9aa0a6;'>{html.escape(note_txt)}</span>"
                )
                if hasattr(self, "play_roll_popup"):
                    self.play_roll_popup.show_roll(
                        label,
                        res,
                        on_reroll=lambda: self._roll_and_log(
                            label, expr, ignore_adv=ignore_adv, roll_kind=roll_kind, ability=ability
                        ),
                    )
                return res
            effective_mode = mod_info["effective_mode"]

        try:
            res = roll_dice_expression(expr, mode=effective_mode, rng=rng)
        except ValueError as exc:
            if hasattr(self, "play_roll_popup"):
                self.play_roll_popup.show_notice("Invalid Dice", str(exc))
            return None
        if notes:
            res["condition_notes"] = notes
        is_light = str(getattr(self.config, "theme", "dark")).lower() == "light"
        crit_hex = "#b45309" if is_light else "#facc15"
        fumble_hex = "#dc2626" if is_light else "#f87171"
        nat = f" <b style='color:{crit_hex};'>({res['nat']})</b>" if res["nat"] == "Nat 20!" else (
            f" <b style='color:{fumble_hex};'>({res['nat']})</b>" if res["nat"] else ""
        )
        shown_total = res.get("display_total", res["total"])
        shown_detail = res.get("display_detail", res["detail"])
        note_html = (
            f" <span style='color:#f59e0b;'>[{html.escape(' | '.join(notes))}]</span>"
            if notes
            else ""
        )
        self._append_play_log(
            f"<b>{html.escape(label)}</b> ({html.escape(res['expression'])}) → "
            f"<b>{shown_total}</b> <span style='color:#9aa0a6;'>{html.escape(str(shown_detail))}</span>{nat}{note_html}"
        )
        if hasattr(self, "play_roll_popup"):
            def _do_insp_reroll() -> None:
                if int(self.state.heroic_inspiration or 0) <= 0:
                    return
                self._adjust_play_inspiration(-1)
                self._append_play_log(
                    f"Spent 1 Inspiration to re-roll <b>{html.escape(label)}</b>."
                )
                self._roll_and_log(
                    label, expr, ignore_adv=ignore_adv, roll_kind=roll_kind, ability=ability
                )

            has_insp = int(self.state.heroic_inspiration or 0) > 0
            self.play_roll_popup.show_roll(
                label,
                res,
                on_reroll=lambda: self._roll_and_log(
                    label, expr, ignore_adv=ignore_adv, roll_kind=roll_kind, ability=ability
                ),
                on_insp_reroll=_do_insp_reroll if has_insp else None,
            )
        return res

    def _roll_play_initiative(self) -> None:
        ws = self._active_wildshape_overlay()
        init_bonus = ws["initiative"] if ws is not None else self.computed.initiative
        self._roll_and_log(
            "Initiative",
            f"1d20{_fmt_mod(init_bonus)}",
            roll_kind="initiative",
            ability="dexterity",
        )

    def _roll_play_ability(self, ability: str) -> None:
        ws = self._active_wildshape_overlay()
        ab_mods = ws["ability_modifiers"] if ws is not None else self.computed.ability_modifiers
        mod = ab_mods.get(ability, 0) + self.computed.exhaustion_d20_penalty
        self._roll_and_log(
            f"{ability.title()} Check",
            f"1d20{_fmt_mod(mod)}",
            roll_kind="ability_check",
            ability=ability,
        )

    def _roll_play_save(self, ability: str, label: Optional[str] = None) -> None:
        ws = self._active_wildshape_overlay()
        saves_map = ws["saving_throws"] if ws is not None else self.computed.saving_throws
        sv = saves_map.get(ability)
        bonus = sv.bonus if sv is not None else 0
        self._roll_and_log(
            label or f"{ability.title()} Save",
            f"1d20{_fmt_mod(bonus)}",
            roll_kind="save",
            ability=ability,
        )

    def _roll_play_skill(self, skill_name: str) -> None:
        ws = self._active_wildshape_overlay()
        skills_map = ws["skills"] if ws is not None else self.computed.skills
        sk = skills_map.get(skill_name)
        bonus = sk.bonus if sk is not None else 0
        ab = sk.ability if sk is not None else ""
        self._roll_and_log(
            skill_name,
            f"1d20{_fmt_mod(bonus)}",
            roll_kind="skill",
            ability=ab,
        )

    def _roll_play_spell_attack(self) -> None:
        sc = self.computed.spellcasting
        if not sc:
            return
        atk = sc.attack_bonus + self.computed.exhaustion_d20_penalty
        self._roll_and_log(
            "Spell Attack",
            f"1d20{_fmt_mod(atk)}",
            roll_kind="attack",
            ability=sc.ability.lower(),
        )

    def _filter_play_skills(self, text: str) -> None:
        q = text.strip().lower()
        for r_idx, (sk_name, sk_ab) in enumerate(SKILLS):
            vis = not q or q in sk_name.lower() or q in sk_ab.lower()
            self.tbl_play_skills.setRowHidden(r_idx, not vis)

    def _adjust_feature_use(self, fkey: str, delta: int) -> None:
        cur = max(0, int(self.state.feature_uses.get(fkey, 0) or 0))
        nxt = max(0, cur + delta)
        if nxt > 0:
            self.state.feature_uses[fkey] = nxt
        else:
            self.state.feature_uses.pop(fkey, None)
        self._mark_dirty()
        self._sync_playing_live_only()

    def _add_play_custom_tracker(self) -> None:
        name = self.txt_play_tracker_name.text().strip()
        if not name:
            return
        self.state.custom_trackers.append(
            {
                "name": name,
                "max": max(1, self.spn_play_tracker_max.value()),
                "used": 0,
                "reset": self.cmb_play_tracker_reset.currentData() or "long",
            }
        )
        self.txt_play_tracker_name.clear()
        self._play_trackers_sig = None
        self._mark_dirty()
        self._sync_playing_live_only()

    def _step_custom_tracker(self, idx: int, delta: int) -> None:
        if not (0 <= idx < len(self.state.custom_trackers)):
            return
        tr = self.state.custom_trackers[idx]
        tmax = max(1, int(tr.get("max", 1) or 1))
        tr["used"] = max(0, min(tmax, int(tr.get("used", 0) or 0) + delta))
        self._play_trackers_sig = None
        self._mark_dirty()
        self._sync_playing_live_only()

    def _delete_custom_tracker(self, idx: int) -> None:
        if 0 <= idx < len(self.state.custom_trackers):
            self.state.custom_trackers.pop(idx)
            self._play_trackers_sig = None
            self._mark_dirty()
            self._sync_playing_live_only()

    def _on_play_currency_changed(self) -> None:
        if self._updating:
            return
        for coin, spn in self.play_cur_spins.items():
            self.state.currency[coin] = spn.value()
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _step_item_charge(self, idx: int, delta: int) -> None:
        if 0 <= idx < len(self.state.inventory):
            inv = self.state.inventory[idx]
            inv.charges = max(0, min(max(1, inv.max_charges), inv.charges + delta))
            self._mark_dirty()
            self._sync_playing_live_only()

    def _consume_inventory_item(self, idx: int) -> None:
        if not (0 <= idx < len(self.state.inventory)):
            return
        inv = self.state.inventory[idx]
        name = inv.name
        if inv.quantity > 1:
            inv.quantity -= 1
        else:
            self.state.inventory.pop(idx)
        self._append_play_log(f"Used 1× <b>{html.escape(name)}</b>")
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _on_play_feature_selected(self, item: Optional[QListWidgetItem], _prev) -> None:
        if item is None:
            return
        eid = item.data(Qt.ItemDataRole.UserRole)
        el = self.repo.get(eid) if eid else None
        if el:
            self._show_element_description(el, self.play_feat_desc)

    def _on_play_notes_changed(self) -> None:
        if self._updating:
            return
        self.state.notes = self.txt_play_notes.toPlainText()
        if hasattr(self, "txt_notes"):
            self._updating = True
            self.txt_notes.setPlainText(self.state.notes)
            self._updating = False
        self._mark_dirty()
