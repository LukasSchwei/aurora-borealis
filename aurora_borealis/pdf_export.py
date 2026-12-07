"""Official 5e (AcroForm) and 5.5e (Overlay) PDF character sheet exporter."""

from __future__ import annotations

import base64
import html
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument

from .animal_forms import find_animal_form
from .engine import (
    class_display_summary,
    effective_selection_slot_count,
    is_equipment_proficient,
    is_selection_optional,
    selection_filled_count,
)
from .loader import ContentRepository
from .models import (
    ABILITIES,
    ABILITY_ABBR,
    SKILLS,
    CharacterState,
    ComputedCharacter,
    Element,
    InventoryItem,
    deity_display_name,
)
from .paths import get_assets_dir, get_templates_dir
from .platform_utils import find_executable, is_windows, subprocess_no_window_kwargs
from .rules_55e import get_weapon_mastery

_SAVE_CHECKBOXES = {
    "strength": "Check Box 11",
    "dexterity": "Check Box 18",
    "constitution": "Check Box 19",
    "intelligence": "Check Box 20",
    "wisdom": "Check Box 21",
    "charisma": "Check Box 22",
}

_SKILL_CHECKBOXES = {
    skill_name: f"Check Box {23 + idx}"
    for idx, (skill_name, _ab) in enumerate(SKILLS)
}

_SKILL_PDF_FIELDS = {
    "Acrobatics": "Acrobatics",
    "Animal Handling": "Animal",
    "Arcana": "Arcana",
    "Athletics": "Athletics",
    "Deception": "Deception ",
    "History": "History ",
    "Insight": "Insight",
    "Intimidation": "Intimidation",
    "Investigation": "Investigation ",
    "Medicine": "Medicine",
    "Nature": "Nature",
    "Perception": "Perception ",
    "Performance": "Performance",
    "Persuasion": "Persuasion",
    "Religion": "Religion",
    "Sleight of Hand": "SleightofHand",
    "Stealth": "Stealth ",
    "Survival": "Survival",
}

# Spell slots by level on page 3 of official 5e sheet
_SPELL_FIELDS_BY_LEVEL: dict[int, list[str]] = {
    0: [f"Spells {n}" for n in range(1014, 1023)],
    1: [f"Spells {n}" for n in range(1023, 1034)],
    2: [f"Spells {n}" for n in range(1034, 1047)],
    3: [f"Spells {n}" for n in range(1047, 1060)],
    4: [f"Spells {n}" for n in range(1060, 1073)],
    5: [f"Spells {n}" for n in range(1073, 1082)],
    6: [f"Spells {n}" for n in range(1082, 1091)],
    7: [f"Spells {n}" for n in range(1091, 1100)],
    8: [f"Spells {n}" for n in range(1100, 1107)],
    9: [f"Spells {n}" for n in range(1107, 1114)],
}


def validate_character_for_pdf(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
) -> list[str]:
    """Return a list of missing or incomplete fields before exporting a character PDF."""
    missing: list[str] = []
    name = (state.name or "").strip()
    if not name or name == "New Adventurer":
        missing.append("Character Name")
    if not state.race_id or repo.get(state.race_id) is None:
        missing.append("Species" if state.ruleset == "5.5e" else "Race")
    norm_classes = state.normalized_classes()
    if not norm_classes or any(repo.get(cl.class_id) is None for cl in norm_classes):
        missing.append("Class")
    if not state.background_id or repo.get(state.background_id) is None:
        missing.append("Background")
    if not state.alignment_id or repo.get(state.alignment_id) is None:
        missing.append("Alignment")

    if state.ruleset == "5.5e":
        asi_sum = sum(v for v in state.background_asi.values() if v > 0)
        if asi_sum != 3:
            missing.append(f"5.5e Background Attribute Points (currently +{asi_sum}, expected +3)")

    for active_sel in computed.active_selections:
        if is_selection_optional(active_sel.rule):
            continue
        eff_num = effective_selection_slot_count(active_sel, state, computed)
        if eff_num == 0:
            continue
        filled = selection_filled_count(active_sel, state, eff_num)
        if filled < eff_num:
            rem = eff_num - filled
            missing.append(f"Choice: {active_sel.rule.name} ({rem} remaining)")

    if computed.spellcasting:
        sc = computed.spellcasting
        combined = repo.filter_spell_ids_for_ruleset(
            [*sc.granted_spell_ids, *state.known_spells], state.ruleset
        )
        cantrip_cnt = 0
        leveled_cnt = 0
        for sid in combined:
            sel = repo.get(sid)
            lvl = sel.setters.get("level", "0") if sel else "0"
            if lvl == "0":
                cantrip_cnt += 1
            else:
                leveled_cnt += 1
        if sc.max_cantrips > 0 and cantrip_cnt == 0:
            missing.append(f"Cantrips (0 / {sc.max_cantrips} selected)")
        if sc.max_known_spells and sc.max_known_spells > 0 and leveled_cnt == 0:
            missing.append(f"Spells Known (0 / {sc.max_known_spells} selected)")

    return missing


def _all_character_spells(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: Optional[ContentRepository] = None,
) -> list[str]:
    granted = computed.spellcasting.granted_spell_ids if computed.spellcasting else []
    if repo is not None:
        return repo.filter_spell_ids_for_ruleset([*granted, *state.known_spells], state.ruleset)
    return list(dict.fromkeys([*granted, *state.known_spells]))


def _fmt_mod(val: int) -> str:
    return f"+{val}" if val >= 0 else str(val)


def format_proficiency_label(name: str) -> str:
    """Strip redundant '<Type> Proficiency (...)' wrappers from proficiency labels."""
    s = (name or "").strip()
    if not s:
        return ""
    m = re.match(r"^(?:[A-Za-z' -]*?\b)?proficiency\s*\((.+)\)$", s, flags=re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    else:
        m = re.match(r"^(?:[A-Za-z' -]*?\b)?proficiency\s*:\s*(.+)$", s, flags=re.IGNORECASE)
        if m:
            s = m.group(1).strip()
    s = re.sub(r"\s+proficiency$", "", s, flags=re.IGNORECASE).strip()
    return s


_SIMPLE_MELEE_WEAPONS: frozenset[str] = frozenset({
    "club", "greatclub", "dagger", "handaxe", "javelin", "light hammer",
    "mace", "quarterstaff", "sickle", "spear",
})

_SIMPLE_RANGED_WEAPONS: frozenset[str] = frozenset({
    "light crossbow", "dart", "shortbow", "sling",
})

_MARTIAL_MELEE_WEAPONS: frozenset[str] = frozenset({
    "battleaxe", "flail", "glaive", "greataxe", "greatsword", "halberd",
    "lance", "longsword", "maul", "morningstar", "pike", "rapier",
    "scimitar", "shortsword", "trident", "war pick", "warhammer", "whip",
})

_MARTIAL_RANGED_WEAPONS: frozenset[str] = frozenset({
    "blowgun", "hand crossbow", "heavy crossbow", "longbow", "net",
})

_FIREARM_WEAPONS: frozenset[str] = frozenset({
    "pistol", "musket", "blunderbuss", "pepperbox", "bad news", "palm pistol",
    "hunting rifle", "automatic rifle", "revolver", "shotgun",
    "laser pistol", "antimatter rifle", "laser rifle",
})

_LIGHT_ARMORS: frozenset[str] = frozenset({
    "padded", "padded armor", "leather", "leather armor",
    "studded", "studded leather", "studded leather armor",
})

_MEDIUM_ARMORS: frozenset[str] = frozenset({
    "hide", "hide armor", "chain shirt", "scale mail",
    "breastplate", "half plate", "half plate armor", "spiked armor",
})

_HEAVY_ARMORS: frozenset[str] = frozenset({
    "ring mail", "chain mail", "splint", "splint armor", "plate", "plate armor",
})

_SHIELD_NAMES: frozenset[str] = frozenset({"shield", "shields", "buckler"})

_WEAPON_COMMA_ALIASES: dict[str, str] = {
    "crossbow, light": "light crossbow",
    "crossbows, light": "light crossbow",
    "crossbow, hand": "hand crossbow",
    "crossbows, hand": "hand crossbow",
    "crossbow, heavy": "heavy crossbow",
    "crossbows, heavy": "heavy crossbow",
}


def _normalize_prof_token(label: str) -> str:
    s = re.sub(r"\s+", " ", (label or "").strip().lower())
    if s in _WEAPON_COMMA_ALIASES:
        return _WEAPON_COMMA_ALIASES[s]
    if s.endswith("staves"):
        return s[:-6] + "staff"
    if s.endswith("es") and s[:-2] in (_SIMPLE_MELEE_WEAPONS | _SIMPLE_RANGED_WEAPONS | _MARTIAL_MELEE_WEAPONS | _MARTIAL_RANGED_WEAPONS | _FIREARM_WEAPONS):
        return s[:-2]
    if s.endswith("s") and not s.endswith("ss"):
        singular = s[:-1]
        if singular in (
            _SIMPLE_MELEE_WEAPONS
            | _SIMPLE_RANGED_WEAPONS
            | _MARTIAL_MELEE_WEAPONS
            | _MARTIAL_RANGED_WEAPONS
            | _FIREARM_WEAPONS
        ):
            return singular
    return s


def format_proficiencies(
    proficiencies: list[str],
    *,
    collapse_categories: bool = True,
    exclude_unarmed: bool = True,
) -> list[str]:
    """Clean proficiency labels, collapse covered weapon/armor items, and deduplicate."""
    cleaned_list: list[str] = []
    seen: set[str] = set()
    for raw in proficiencies:
        cleaned = format_proficiency_label(raw)
        if not cleaned:
            continue
        low = cleaned.lower()
        if exclude_unarmed and low in ("unarmed strike", "unarmed strikes"):
            continue
        if low in seen:
            continue
        seen.add(low)
        cleaned_list.append(cleaned)

    if not collapse_categories or not cleaned_list:
        return cleaned_list

    lower_set = {item.lower() for item in cleaned_list}
    norm_set = {_normalize_prof_token(item) for item in cleaned_list}

    has_all_weapons = "all weapons" in lower_set or "weapons" in lower_set
    has_simple_weapons = has_all_weapons or "simple weapons" in lower_set
    has_simple_melee = has_simple_weapons or "simple melee weapons" in lower_set
    has_simple_ranged = has_simple_weapons or "simple ranged weapons" in lower_set
    has_martial_weapons = has_all_weapons or "martial weapons" in lower_set
    has_martial_melee = has_martial_weapons or "martial melee weapons" in lower_set
    has_martial_ranged = has_martial_weapons or "martial ranged weapons" in lower_set
    has_firearms = has_all_weapons or "firearms" in lower_set or "firearm" in lower_set

    has_all_armor = "all armor" in lower_set or "armor" in lower_set
    has_light_armor = has_all_armor or "light armor" in lower_set
    has_medium_armor = has_all_armor or "medium armor" in lower_set
    has_heavy_armor = has_all_armor or "heavy armor" in lower_set
    has_shields_plural = "shields" in lower_set
    has_shields = has_shields_plural or "shield" in lower_set

    covered_weapons: set[str] = set()
    if has_simple_melee:
        covered_weapons |= _SIMPLE_MELEE_WEAPONS
    if has_simple_ranged:
        covered_weapons |= _SIMPLE_RANGED_WEAPONS
    if has_martial_melee:
        covered_weapons |= _MARTIAL_MELEE_WEAPONS
    if has_martial_ranged:
        covered_weapons |= _MARTIAL_RANGED_WEAPONS
    if has_firearms:
        covered_weapons |= _FIREARM_WEAPONS

    covered_armors: set[str] = set()
    if has_light_armor:
        covered_armors |= _LIGHT_ARMORS
    if has_medium_armor:
        covered_armors |= _MEDIUM_ARMORS
    if has_heavy_armor:
        covered_armors |= _HEAVY_ARMORS

    out: list[str] = []
    for item in cleaned_list:
        low = item.lower()
        norm = _normalize_prof_token(item)
        if has_simple_weapons and low in ("simple melee weapons", "simple ranged weapons"):
            continue
        if has_martial_weapons and low in ("martial melee weapons", "martial ranged weapons"):
            continue
        if has_all_weapons and low in ("simple weapons", "martial weapons", "firearms"):
            continue
        if norm in covered_weapons:
            continue
        if has_all_armor and low in ("light armor", "medium armor", "heavy armor"):
            continue
        if low in covered_armors or norm in covered_armors:
            continue
        if has_shields_plural and low == "shield":
            continue
        if has_shields and low == "buckler":
            continue
        out.append(item)
    return out


def categorize_proficiencies(proficiencies: list[str]) -> dict[str, list[str]]:
    """Group cleaned & collapsed proficiencies into armor, weapons, and tools."""
    cleaned = format_proficiencies(proficiencies)
    armor: list[str] = []
    weapons: list[str] = []
    tools: list[str] = []
    all_weapons = (
        _SIMPLE_MELEE_WEAPONS
        | _SIMPLE_RANGED_WEAPONS
        | _MARTIAL_MELEE_WEAPONS
        | _MARTIAL_RANGED_WEAPONS
        | _FIREARM_WEAPONS
    )
    all_armors = _LIGHT_ARMORS | _MEDIUM_ARMORS | _HEAVY_ARMORS | _SHIELD_NAMES
    for item in cleaned:
        low = item.lower()
        norm = _normalize_prof_token(item)
        if (
            "armor" in low
            or low in all_armors
            or norm in all_armors
        ):
            armor.append(item)
        elif (
            "weapon" in low
            or low in ("firearms", "firearm")
            or norm in all_weapons
            or low in all_weapons
        ):
            weapons.append(item)
        else:
            tools.append(item)
    return {"armor": armor, "weapons": weapons, "tools": tools}


def _html_to_plain_text(raw_html: str) -> str:
    """Convert Aurora HTML snippets to clean single-line/multi-sentence plain text."""
    if not raw_html:
        return ""
    txt = re.sub(r"<\s*br\s*/?\s*>", " ", raw_html, flags=re.IGNORECASE)
    txt = re.sub(r"<\s*li\b[^>]*>", " • ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"</\s*(?:p|div|li|tr|h[1-6]|ul|ol)\s*>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    txt = re.sub(r"\s+([,.;:!?])", r"\1", txt)
    return txt


def _trim_clean(text: str, max_chars: int) -> str:
    """Trim text cleanly at a sentence or word boundary if it exceeds max_chars."""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    sub = text[:max_chars]
    min_sentence_idx = int(max_chars * 0.55)
    for punct in (". ", "! ", "? "):
        idx = sub.rfind(punct)
        if idx >= min_sentence_idx:
            return sub[: idx + 1].strip()
    sp = sub.rfind(" ")
    if sp > int(max_chars * 0.45):
        return sub[:sp].rstrip(" ,;:-") + "…"
    return sub.rstrip() + "…"


_PDF_CLUTTER_TYPES: frozenset[str] = frozenset({
    "Ability Score Improvement",
    "Proficiency",
    "Language",
    "Size",
    "Level",
    "Class",
    "Multiclass",
    "Race",
    "Background",
    "Alignment",
    "Deity",
})

_PDF_CLUTTER_ASI_ID_RE = re.compile(r"_ABILITY_SCORE_(?:IMPROVEMENT|INCREASE|BONUS)", re.IGNORECASE)
_PDF_CLUTTER_ASI_NAME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:bonus\s+|starting\s+|racial\s+|class\s+|background\s+|custom\s+|optional\s+)?"
        r"ability\s+(?:score\s+)?(?:improvement|increase|increases|bonus|bonuses|adjustment|adjustments|choice|choices)"
        r"(?:\s*\(.*\)|\s*[:\-–—].*|\s+\d+)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:ability\s+(?:score\s+)?improvement|asi)(?:\b.*)?$", re.IGNORECASE),
    re.compile(
        r"^(?:strength|dexterity|constitution|intelligence|wisdom|charisma)\s+"
        r"(?:score\s+)?(?:increase|improvement|bonus)(?:\b.*)?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:strength|dexterity|constitution|intelligence|wisdom|charisma)\s*\+\s*\d+.*$",
        re.IGNORECASE,
    ),
)

_PDF_CLUTTER_BOILERPLATE_RE = re.compile(
    r"^(?:"
    r"age|alignment|size|speed|walking\s+speed|languages?|extra\s+languages?|bonus\s+languages?|"
    r"proficiencies|bonus\s+proficienc(?:y|ies)|skill\s+proficienc(?:y|ies)|"
    r"tool\s+proficienc(?:y|ies)|weapon\s+proficienc(?:y|ies)|armor\s+proficienc(?:y|ies)|"
    r"armor\s+training|weapon\s+training|saving\s+throw\s+proficienc(?:y|ies)|"
    r"hit\s+points|hit\s+dice|starting\s+equipment|equipment"
    r")(?:\s*\(.*\)|\s+\d+)?$",
    re.IGNORECASE,
)

_PDF_CLUTTER_FEAT_PLACEHOLDER_RE = re.compile(
    r"^(?:bonus\s+feat|starting\s+feat|origin\s+feat|epic\s+boon|feat)(?:\s*\(.*\)|\s+\d+)?$",
    re.IGNORECASE,
)

_PDF_CLUTTER_SUBCLASS_HEADER_RE = re.compile(
    r"^(?:martial\s+archetype|arcane\s+tradition|sacred\s+oath|monastic\s+tradition|"
    r"roguish\s+archetype|otherworldly\s+patron|sorcerous\s+origin|divine\s+domain|"
    r"druid\s+circle|bard\s+college|ranger\s+archetype|primal\s+path|"
    r"artificer\s+specialist|subclass)(?:\s*\(.*\))?$",
    re.IGNORECASE,
)


def is_pdf_clutter_feature(el: Element) -> bool:
    """Return True if an element is purely already-applied build bookkeeping that clutters PDF sheets."""
    if el is None:
        return True
    etype = (el.type or "").strip()
    if etype in _PDF_CLUTTER_TYPES:
        return True
    eid = (el.id or "").strip()
    if eid.startswith("ID_AURORA_ASI_") or _PDF_CLUTTER_ASI_ID_RE.search(eid):
        return True

    name = re.sub(r"\s+", " ", (el.name or "").strip()).lower()
    if not name:
        return True
    for pat in _PDF_CLUTTER_ASI_NAME_PATTERNS:
        if pat.match(name):
            return True

    has_action_or_usage = bool((el.sheet_action or "").strip() or (el.sheet_usage or "").strip())
    if not has_action_or_usage:
        if _PDF_CLUTTER_BOILERPLATE_RE.match(name):
            return True
        if etype != "Feat" and _PDF_CLUTTER_FEAT_PLACEHOLDER_RE.match(name):
            return True
        if etype == "Class Feature" and _PDF_CLUTTER_SUBCLASS_HEADER_RE.match(name):
            return True
    return False


def _extract_feature_description(
    el: Element,
    computed: ComputedCharacter,
    max_html_chars: int = 280,
) -> str:
    """Return concise plain-text description for a feature, trait, or feat."""
    sdesc = getattr(computed, "resolved_descriptions", {}).get(el.id, "") or el.sheet_description
    if sdesc:
        plain = _html_to_plain_text(sdesc)
        if plain:
            plain = _trim_clean(plain, 460)
    else:
        plain = _trim_clean(_html_to_plain_text(el.description_html), max_html_chars)

    if not plain:
        return ""
    name_low = el.name.strip().lower()
    plain_low = plain.lower()
    for sep in (":", ".", "—", "-"):
        pfx = f"{name_low}{sep}"
        if plain_low.startswith(pfx):
            plain = plain[len(pfx) :].strip()
            break
    return plain


def _format_feature_entry(
    el: Element,
    computed: ComputedCharacter,
    *,
    include_type: bool = False,
    max_html_chars: int = 260,
) -> str:
    """Format a feature/trait/feat line with optional action/usage tag and description."""
    action = (el.sheet_action or "").strip()
    usage = ""
    for sa in getattr(computed, "sheet_actions", []):
        if sa.source_element_id == el.id:
            if not action and sa.action:
                action = sa.action.strip()
            if sa.usage:
                usage = sa.usage.strip()
            break
    if not usage and el.sheet_usage and "$(" not in el.sheet_usage:
        usage = el.sheet_usage.strip()

    tags = [t for t in (action, usage) if t]
    type_part = f" ({el.type})" if include_type else ""
    tag_part = f" [{', '.join(tags)}]" if tags else ""
    desc = _extract_feature_description(el, computed, max_html_chars=max_html_chars)
    if desc:
        return f"• {el.name}{type_part}{tag_part}: {desc}"
    return f"• {el.name}{type_part}{tag_part}"


def _is_magic_or_notable_item(item: InventoryItem, el: Optional[Element]) -> bool:
    """Return True if an inventory item is a magic item or carries custom bonus/notes/charges."""
    if el is not None and el.type == "Magic Item":
        return True
    if item.magic_bonus or (item.enchantment or "").strip() or item.attuned or item.max_charges > 0:
        return True
    if (item.notes or "").strip():
        return True
    if el is not None:
        rar = (el.setters.get("rarity") or "").strip().lower()
        if rar and rar not in ("none", "mundane", "standard", "common"):
            return True
        if rar == "common" and el.type == "Magic Item":
            return True
    return False


def _format_item_with_description(
    item: InventoryItem,
    el: Optional[Element],
    *,
    max_html_chars: int = 240,
) -> str:
    """Format an inventory / magic item with rarity, bonus, attunement, charges, and description."""
    meta: list[str] = []
    if item.quantity > 1:
        meta.append(f"x{item.quantity}")
    if item.magic_bonus and f"+{item.magic_bonus}" not in item.name:
        meta.append(f"+{item.magic_bonus}")
    if (item.enchantment or "").strip():
        meta.append(item.enchantment.strip())
    if el is not None:
        rar = (el.setters.get("rarity") or "").strip()
        if rar and rar.lower() not in ("none", "mundane", "standard"):
            meta.append(rar)
    if item.attuned:
        meta.append("Attuned")
    if item.max_charges > 0:
        meta.append(f"{item.charges}/{item.max_charges} chg")
    meta_part = f" ({', '.join(meta)})" if meta else ""

    desc_parts: list[str] = []
    if (item.notes or "").strip():
        desc_parts.append(item.notes.strip())
    if el is not None:
        raw_desc = el.sheet_description or el.description_html
        plain = _trim_clean(_html_to_plain_text(raw_desc), max_html_chars)
        if plain and plain.lower() not in (item.notes or "").strip().lower():
            desc_parts.append(plain)
    desc = " ".join(desc_parts).strip()
    if desc:
        return f"• {item.name}{meta_part}: {desc}"
    return f"• {item.name}{meta_part}"


def _extract_selected_roleplay_lists(
    state: CharacterState,
    computed: ComputedCharacter,
) -> dict[str, list[str]]:
    """Collect any chosen Personality Traits, Ideals, Bonds, and Flaws for PDF output."""
    buckets: dict[str, list[str]] = {
        "PersonalityTraits ": [],
        "Ideals": [],
        "Bonds": [],
        "Flaws": [],
    }
    for sel in computed.active_selections:
        chosen = [v for v in state.selections.get(sel.key, []) if v]
        if not chosen:
            continue
        opt_map = dict(sel.options)
        texts = [opt_map.get(cid, cid) for cid in chosen if opt_map.get(cid, cid)]
        if not texts:
            continue
        sname = (sel.rule.name or "").strip().lower()
        stype = (sel.rule.type or "").strip().lower()
        key = f"{stype} {sname}"
        if "personality" in key or "trait" in sname:
            buckets["PersonalityTraits "].extend(texts)
        elif "ideal" in key:
            buckets["Ideals"].extend(texts)
        elif "bond" in key:
            buckets["Bonds"].extend(texts)
        elif "flaw" in key:
            buckets["Flaws"].extend(texts)
    return buckets


# Standard PDF Type1 Helvetica character widths (1/1000 em) for rect-aware AcroForm /DA sizing.
_HELVETICA_CHAR_WIDTHS: dict[str, int] = {
    " ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667, "'": 191,
    "(": 333, ")": 333, "*": 389, "+": 584, ",": 278, "-": 333, ".": 278, "/": 278,
    "0": 556, "1": 556, "2": 556, "3": 556, "4": 556, "5": 556, "6": 556, "7": 556,
    "8": 556, "9": 556, ":": 278, ";": 278, "<": 584, "=": 584, ">": 584, "?": 556,
    "@": 1015, "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778,
    "H": 722, "I": 278, "J": 500, "K": 667, "L": 556, "M": 833, "N": 722, "O": 778,
    "P": 667, "Q": 778, "R": 722, "S": 667, "T": 611, "U": 722, "V": 667, "W": 944,
    "X": 667, "Y": 667, "Z": 611, "[": 278, "\\": 278, "]": 278, "^": 469, "_": 556,
    "`": 333, "a": 556, "b": 556, "c": 500, "d": 556, "e": 556, "f": 278, "g": 556,
    "h": 556, "i": 222, "j": 222, "k": 500, "l": 222, "m": 833, "n": 556, "o": 556,
    "p": 556, "q": 556, "r": 333, "s": 500, "t": 278, "u": 556, "v": 500, "w": 722,
    "x": 500, "y": 500, "z": 500, "{": 334, "|": 260, "}": 334, "~": 584,
    "•": 350, "–": 556, "—": 1000, "…": 1000,
}


def _helvetica_text_width(text: str, pt: float, bold: bool = False) -> float:
    if not text:
        return 0.0
    total = sum(_HELVETICA_CHAR_WIDTHS.get(ch, 556 if ord(ch) < 128 else 650) for ch in text)
    mult = 1.12 * (1.09 if bold else 1.0)
    return (total / 1000.0) * pt * mult


def _wrap_helvetica_lines(text: str, pt: float, max_w: float, bold: bool = False) -> tuple[list[str], bool]:
    lines: list[str] = []
    word_overflow = False
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = para.strip()
        if not stripped:
            lines.append("")
            continue
        cur = ""
        for word in stripped.split():
            if _helvetica_text_width(word, pt, bold=bold) > max_w:
                word_overflow = True
            if not cur:
                cur = word
            else:
                cand = f"{cur} {word}"
                if _helvetica_text_width(cand, pt, bold=bold) <= max_w:
                    cur = cand
                else:
                    lines.append(cur)
                    cur = word
        if cur:
            lines.append(cur)
    return (lines or [""]), word_overflow


def _candidate_font_sizes(max_pt: float, min_pt: float) -> list[float]:
    """Build descending candidate point sizes from `max_pt` down to `min_pt` with fine steps at small sizes."""
    hi = max(min_pt, round(float(max_pt) * 4) / 4)
    lo = max(0.25, float(min_pt))
    sizes: list[float] = []
    pt = hi
    while pt >= lo - 1e-6:
        sizes.append(round(pt, 2))
        step = 0.25 if pt > 2.5 else 0.1
        nxt = round(pt - step, 2)
        if nxt >= pt:
            break
        pt = nxt
    if not sizes or sizes[-1] > round(lo, 2) + 1e-6:
        sizes.append(round(lo, 2))
    return sizes


def _parse_da(da: str) -> tuple[str, Optional[float], str]:
    cleaned = (da or "").strip()
    if cleaned.startswith(("u:", "b:")):
        cleaned = cleaned[2:].strip()
    font_tok = "/Helv"
    font_sz: Optional[float] = None
    color_ops = "0 g"
    m = re.search(r"(/\S+)\s+([0-9]+(?:\.[0-9]+)?)\s+Tf(.*)$", cleaned)
    if m:
        font_tok = m.group(1)
        sz = float(m.group(2))
        font_sz = sz if sz > 0 else None
        tail = m.group(3).strip()
        if tail:
            color_ops = tail
    return font_tok, font_sz, color_ops


def _fmt_pt(pt: float) -> str:
    s = f"{pt:.2f}".rstrip("0").rstrip(".")
    return s or "8"


def _compute_acroform_da(
    text: str,
    rect: Optional[list],
    is_multiline: bool,
    base_da: str = "",
    override_da: Optional[str] = None,
    default_multiline_pt: float = 8.0,
    min_pt: float = 0.5,
    border_w: float = 0.0,
) -> str:
    """Compute a Helvetica /DA string whose font size scales down cleanly to fit inside `rect`."""
    font_tok, ov_sz, color_ops = _parse_da(override_da or "")
    if not override_da:
        font_tok, base_sz, color_ops = _parse_da(base_da or "")
    else:
        base_sz = ov_sz

    if not rect or len(rect) != 4:
        sz = base_sz if base_sz is not None else default_multiline_pt
        return f"{font_tok} {_fmt_pt(sz)} Tf {color_ops}"

    rw = abs(float(rect[2]) - float(rect[0]))
    rh = abs(float(rect[3]) - float(rect[1]))
    if rw <= 2.0 or rh <= 2.0:
        sz = base_sz if base_sz is not None else default_multiline_pt
        return f"{font_tok} {_fmt_pt(sz)} Tf {color_ops}"

    if override_da and ov_sz is not None:
        max_pt = ov_sz if is_multiline else min(ov_sz, max(min_pt, rh * 0.80))
    elif base_sz is not None:
        max_pt = min(base_sz, default_multiline_pt) if is_multiline else min(base_sz, max(min_pt, rh * 0.72))
    else:
        if is_multiline:
            max_pt = default_multiline_pt
        else:
            max_pt = min(14.0, max(6.0, round(rh * 0.65 * 4) / 4))

    max_pt = max(min_pt, round(max_pt * 4) / 4)
    if not text.strip():
        return f"{font_tok} {_fmt_pt(max_pt)} Tf {color_ops}"

    tok_low = font_tok.lower()
    is_bold = any(marker in tok_low for marker in ("hebo", "bold", "helvb", "-bd"))
    bw = max(0.0, float(border_w))

    if not is_multiline:
        single_txt = " ".join(text.replace("\r\n", "\n").replace("\r", "\n").split())
        usable_w = max(4.0, rw - max(5.0, bw * 2.0 + 3.5))
        usable_h = max(4.0, rh - max(2.0, bw * 2.0 + 1.0))
        candidates = _candidate_font_sizes(max_pt, min_pt)
        best_pt = candidates[-1]
        for pt in candidates:
            best_pt = pt
            if _helvetica_text_width(single_txt, pt, bold=is_bold) <= usable_w and pt * 1.18 <= usable_h:
                return f"{font_tok} {_fmt_pt(pt)} Tf {color_ops}"
        return f"{font_tok} {_fmt_pt(best_pt)} Tf {color_ops}"

    usable_w = max(4.0, rw - max(8.0, bw * 2.0 + 6.0))
    usable_h = max(4.0, rh - max(6.0, bw * 2.0 + 4.0))
    candidates = _candidate_font_sizes(max_pt, min_pt)
    best_pt = candidates[-1]
    for pt in candidates:
        best_pt = pt
        lines, word_overflow = _wrap_helvetica_lines(text, pt, usable_w, bold=is_bold)
        if not word_overflow and (len(lines) * pt * 1.35) <= usable_h:
            return f"{font_tok} {_fmt_pt(pt)} Tf {color_ops}"
    return f"{font_tok} {_fmt_pt(best_pt)} Tf {color_ops}"


def _resolve_qpdf_border_width(val_dict: dict, objects: dict) -> float:
    bs = val_dict.get("/BS")
    if isinstance(bs, str):
        bs = objects.get(f"obj:{bs}", {}).get("value")
    if isinstance(bs, dict) and isinstance(bs.get("/W"), (int, float)):
        return max(0.0, float(bs["/W"]))
    border = val_dict.get("/Border")
    if isinstance(border, list) and len(border) >= 3 and isinstance(border[2], (int, float)):
        return max(0.0, float(border[2]))
    return 0.0


def _resolve_pypdf_border_width(annot) -> float:
    bs = annot.get("/BS")
    if bs is not None:
        bs_obj = bs.get_object() if hasattr(bs, "get_object") else bs
        if hasattr(bs_obj, "get") and bs_obj.get("/W") is not None:
            try:
                return max(0.0, float(bs_obj["/W"]))
            except Exception:
                pass
    border = annot.get("/Border")
    if border is not None:
        border_obj = border.get_object() if hasattr(border, "get_object") else border
        if isinstance(border_obj, (list, tuple)) and len(border_obj) >= 3:
            try:
                return max(0.0, float(border_obj[2]))
            except Exception:
                pass
    return 0.0


def _resolve_qpdf_rect(val_dict: dict, objects: dict) -> Optional[list]:
    rect = val_dict.get("/Rect")
    if isinstance(rect, list) and len(rect) == 4:
        return rect
    for kid_ref in val_dict.get("/Kids") or []:
        if isinstance(kid_ref, str):
            kid_dict = objects.get(f"obj:{kid_ref}", {}).get("value")
            if isinstance(kid_dict, dict):
                kr = kid_dict.get("/Rect")
                if isinstance(kr, list) and len(kr) == 4:
                    return kr
    return None


def _resolve_qpdf_inherited(val_dict: dict, objects: dict, key: str):
    cur = val_dict
    seen: set[int] = set()
    while isinstance(cur, dict) and id(cur) not in seen:
        seen.add(id(cur))
        if key in cur and cur[key] not in (None, "", "u:"):
            return cur[key]
        pref = cur.get("/Parent")
        if not isinstance(pref, str):
            break
        cur = objects.get(f"obj:{pref}", {}).get("value")
    return None


def _resolve_pypdf_inherited(annot, key: str):
    cur = annot
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if key in cur:
            return cur[key]
        parent = cur.get("/Parent")
        if parent is None:
            break
        cur = parent.get_object() if hasattr(parent, "get_object") else parent
    return None


def _pypdf_annot_fullname(annot) -> str:
    """Resolve the hierarchical AcroForm fullname of a pypdf annotation widget."""
    parts: list[str] = []
    cur = annot
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        t = cur.get("/T")
        if t is not None and str(t):
            parts.append(str(t))
        parent = cur.get("/Parent")
        if parent is None:
            break
        cur = parent.get_object() if hasattr(parent, "get_object") else parent
    return ".".join(reversed(parts))


def _fill_pdf_form_pypdf(
    template_pdf: Path,
    text_fields: dict[str, str],
    checkbox_fields: set[str],
    output_path: Path,
    field_da_overrides: Optional[dict[str, str]] = None,
    field_ff_overrides: Optional[dict[str, int]] = None,
) -> None:
    """Pure-Python AcroForm fallback using pypdf when qpdf is not installed (e.g. Windows)."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import BooleanObject, NameObject, NumberObject, TextStringObject

    reader = PdfReader(str(template_pdf))
    writer = PdfWriter(clone_from=reader)
    text_lookup = {k: v for k, v in text_fields.items()}
    text_stripped = {k.strip(): v for k, v in text_fields.items()}
    da_map = field_da_overrides or {}
    ff_map = field_ff_overrides or {}

    if "/AcroForm" in writer._root_object:
        acro = writer._root_object["/AcroForm"].get_object()
        acro[NameObject("/NeedAppearances")] = BooleanObject(True)

    for page in writer.pages:
        annots = page.get("/Annots")
        if not annots:
            continue
        for annot_ref in annots:
            annot = annot_ref.get_object()
            fname = _pypdf_annot_fullname(annot)
            if not fname:
                continue
            if fname in text_lookup or fname.strip() in text_stripped:
                txt = text_lookup.get(fname, text_stripped.get(fname.strip(), ""))
                annot[NameObject("/V")] = TextStringObject(txt)
                ff_val = ff_map.get(fname)
                if ff_val is None:
                    ff_val = ff_map.get(fname.strip())
                if ff_val is not None:
                    eff_ff = int(ff_val) & ~(1 << 23)
                    annot[NameObject("/Ff")] = NumberObject(eff_ff)
                else:
                    raw_ff = _resolve_pypdf_inherited(annot, "/Ff")
                    eff_ff = int(raw_ff) if raw_ff is not None else 0
                    if eff_ff & (1 << 23):
                        eff_ff &= ~(1 << 23)
                        annot[NameObject("/Ff")] = NumberObject(eff_ff)
                is_multiline = bool(eff_ff & 4096)

                da_val = da_map.get(fname) or da_map.get(fname.strip())
                raw_da = _resolve_pypdf_inherited(annot, "/DA")
                base_da = str(raw_da) if raw_da is not None else ""
                raw_rect = annot.get("/Rect")
                rect = [float(x) for x in raw_rect] if raw_rect and len(raw_rect) == 4 else None
                border_w = _resolve_pypdf_border_width(annot)
                fitted_da = _compute_acroform_da(
                    txt,
                    rect,
                    is_multiline=is_multiline,
                    base_da=base_da,
                    override_da=da_val,
                    default_multiline_pt=8.0,
                    border_w=border_w,
                )
                annot[NameObject("/DA")] = TextStringObject(fitted_da)
                if "/AP" in annot:
                    del annot["/AP"]
            elif fname in checkbox_fields:
                on_state = "/Yes"
                ap = annot.get("/AP")
                if ap and "/N" in ap:
                    keys = [str(k) for k in ap["/N"].keys() if str(k) != "/Off"]
                    if keys:
                        on_state = keys[0]
                annot[NameObject("/V")] = NameObject(on_state)
                annot[NameObject("/AS")] = NameObject(on_state)

    with output_path.open("wb") as fh:
        writer.write(fh)


def _overlay_pdf_pypdf(base_pdf: Path, overlay_pdf: Path, output_path: Path) -> None:
    """Pure-Python PDF overlay fallback using pypdf when qpdf is not installed."""
    from pypdf import PdfReader, PdfWriter

    base_reader = PdfReader(str(base_pdf))
    over_reader = PdfReader(str(overlay_pdf))
    writer = PdfWriter(clone_from=base_reader)
    for idx, base_page in enumerate(writer.pages):
        if idx < len(over_reader.pages):
            base_page.merge_page(over_reader.pages[idx])
    with output_path.open("wb") as fh:
        writer.write(fh)


def fill_pdf_form_qpdf(
    template_pdf: Path,
    text_fields: dict[str, str],
    checkbox_fields: set[str],
    output_path: Path,
    field_da_overrides: Optional[dict[str, str]] = None,
    field_ff_overrides: Optional[dict[str, int]] = None,
) -> None:
    """Populate AcroForm fields in a fillable PDF using qpdf JSON round-trip (or pypdf fallback)."""
    template_pdf = Path(template_pdf)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    da_map = field_da_overrides or {}
    ff_map = field_ff_overrides or {}

    qpdf_exe = find_executable("qpdf")
    if not qpdf_exe:
        _fill_pdf_form_pypdf(
            template_pdf,
            text_fields,
            checkbox_fields,
            output_path,
            field_da_overrides=da_map,
            field_ff_overrides=ff_map,
        )
        return

    probe = subprocess.run(
        [
            qpdf_exe,
            "--json",
            "--json-stream-data=inline",
            "--json-key=acroform",
            "--json-key=qpdf",
            str(template_pdf),
        ],
        capture_output=True,
        text=True,
        check=False,
        **subprocess_no_window_kwargs(),
    )
    if probe.returncode not in (0, 3):
        err_l = (probe.stderr or "").lower()
        if "unrecognized" in err_l or "unknown" in err_l or "invalid" in err_l:
            _fill_pdf_form_pypdf(
                template_pdf,
                text_fields,
                checkbox_fields,
                output_path,
                field_da_overrides=da_map,
                field_ff_overrides=ff_map,
            )
            return
        raise RuntimeError(f"qpdf --json failed: {probe.stderr.strip()}")

    data = json.loads(probe.stdout)
    objects: dict = data["qpdf"][1]
    fields: list[dict] = data.get("acroform", {}).get("fields", [])

    # Locate /AcroForm dict to set /NeedAppearances = true
    trailer_obj = objects.get("trailer", {}).get("value", {})
    root_ref = trailer_obj.get("/Root", "")
    if isinstance(root_ref, str) and f"obj:{root_ref}" in objects:
        root_obj = objects[f"obj:{root_ref}"].get("value", {})
        acro_ref = root_obj.get("/AcroForm")
        if isinstance(acro_ref, str) and f"obj:{acro_ref}" in objects:
            objects[f"obj:{acro_ref}"]["value"]["/NeedAppearances"] = True

    text_lookup = {k: v for k, v in text_fields.items()}
    text_stripped = {k.strip(): v for k, v in text_fields.items()}
    chk_lookup = set(checkbox_fields)

    for f in fields:
        fullname = f.get("fullname", "")
        obj_ref = f.get("object")
        if not obj_ref:
            continue
        obj_key = f"obj:{obj_ref}"
        if obj_key not in objects:
            continue
        val_dict = objects[obj_key].get("value")
        if not isinstance(val_dict, dict):
            continue

        if fullname in text_lookup or fullname.strip() in text_stripped:
            txt = text_lookup.get(fullname, text_stripped.get(fullname.strip(), ""))
            val_dict["/V"] = f"u:{txt}"
            ff_val = ff_map.get(fullname)
            if ff_val is None:
                ff_val = ff_map.get(fullname.strip())
            if ff_val is not None:
                eff_ff = int(ff_val) & ~(1 << 23)
                val_dict["/Ff"] = eff_ff
            else:
                raw_ff = _resolve_qpdf_inherited(val_dict, objects, "/Ff")
                eff_ff = int(raw_ff) if isinstance(raw_ff, (int, float)) else 0
                if eff_ff & (1 << 23):
                    eff_ff &= ~(1 << 23)
                    val_dict["/Ff"] = eff_ff
            is_multiline = bool(eff_ff & 4096)

            da_val = da_map.get(fullname) or da_map.get(fullname.strip())
            raw_da = _resolve_qpdf_inherited(val_dict, objects, "/DA")
            base_da = str(raw_da) if raw_da is not None else ""
            rect = _resolve_qpdf_rect(val_dict, objects)
            border_w = _resolve_qpdf_border_width(val_dict, objects)
            fitted_da = _compute_acroform_da(
                txt,
                rect,
                is_multiline=is_multiline,
                base_da=base_da,
                override_da=da_val,
                default_multiline_pt=8.0,
                border_w=border_w,
            )
            val_dict["/DA"] = fitted_da if fitted_da.startswith(("u:", "b:")) else f"u:{fitted_da}"
            val_dict.pop("/AP", None)
        elif fullname in chk_lookup:
            on_state = "/Yes"
            ap = val_dict.get("/AP", {})
            if isinstance(ap, dict) and isinstance(ap.get("/N"), dict):
                keys = [k for k in ap["/N"].keys() if k != "/Off"]
                if keys:
                    on_state = keys[0]
            val_dict["/V"] = on_state
            val_dict["/AS"] = on_state

    with tempfile.TemporaryDirectory(prefix="aurora_qpdf_") as tmpdir:
        json_path = Path(tmpdir) / "filled.json"
        json_path.write_text(json.dumps({"qpdf": data["qpdf"]}), encoding="utf-8")
        res = subprocess.run(
            [qpdf_exe, "--json-input", str(json_path), str(output_path)],
            capture_output=True,
            text=True,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if res.returncode not in (0, 3) or not output_path.is_file():
            err_l = (res.stderr or "").lower()
            if "unrecognized" in err_l or "unknown" in err_l or "invalid" in err_l:
                _fill_pdf_form_pypdf(
                    template_pdf,
                    text_fields,
                    checkbox_fields,
                    output_path,
                    field_da_overrides=da_map,
                    field_ff_overrides=ff_map,
                )
                return
            raise RuntimeError(f"qpdf --json-input failed: {res.stderr.strip()}")


def _extract_5e_spell_slots(template_pdf: Path) -> dict[int, list[tuple[str, Optional[str]]]]:
    """Read Page 3 of the 5e AcroForm PDF in exact visual top-to-bottom order per spell level (0..9),
    pairing each spell text field with its prepared-dot checkbox."""
    qpdf_exe = find_executable("qpdf")
    if qpdf_exe:
        try:
            proc = subprocess.run(
                [qpdf_exe, "--json", "--json-key=acroform", "--json-key=pages", "--json-key=qpdf", str(template_pdf)],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
                **subprocess_no_window_kwargs(),
            )
            if proc.returncode not in (0, 3):
                raise RuntimeError(proc.stderr)
            data = json.loads(proc.stdout)
            objs = data["qpdf"][1]
            page_map = {pg["object"]: idx + 1 for idx, pg in enumerate(data.get("pages", []))}
            p3_spells: list[tuple[float, float, str]] = []
            p3_checks: list[tuple[float, float, str]] = []
            for f in data.get("acroform", {}).get("fields", []):
                fn = f.get("fullname", "")
                v = objs.get(f"obj:{f.get('object', '')}", {}).get("value", {})
                rect = v.get("/Rect")
                if not rect or page_map.get(v.get("/P", ""), 0) != 3:
                    continue
                qx, qy = float(rect[0]), 792.0 - float(rect[3])
                if fn.startswith("Spells "):
                    p3_spells.append((qx, qy, fn))
                elif fn.startswith("Check Box"):
                    p3_checks.append((qx, qy, fn))

            lvl = 0
            mapping: dict[int, list[tuple[str, Optional[str]]]] = {}
            for lo, hi in ((0.0, 200.0), (200.0, 400.0), (400.0, 620.0)):
                col_sp = sorted([s for s in p3_spells if lo <= s[0] < hi], key=lambda s: s[1])
                col_ck = sorted([c for c in p3_checks if lo <= c[0] < hi], key=lambda c: c[1])
                blocks: list[list[tuple[float, float, str]]] = []
                for s in col_sp:
                    if not blocks or (s[1] - blocks[-1][-1][1]) > 25.0:
                        blocks.append([s])
                    else:
                        blocks[-1].append(s)
                for b in blocks:
                    pairs: list[tuple[str, Optional[str]]] = []
                    for s in b:
                        near = [c[2] for c in col_ck if abs(c[1] - s[1]) < 6.0]
                        pairs.append((s[2], near[0] if near else None))
                    mapping[lvl] = pairs
                    lvl += 1
            if len(mapping) >= 10:
                return mapping
        except Exception:
            pass
    else:
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(template_pdf))
            if len(reader.pages) >= 3:
                p3_spells = []
                p3_checks = []
                for annot_ref in reader.pages[2].get("/Annots") or []:
                    annot = annot_ref.get_object()
                    fn = _pypdf_annot_fullname(annot)
                    rect = annot.get("/Rect")
                    if not rect:
                        continue
                    qx, qy = float(rect[0]), 792.0 - float(rect[3])
                    if fn.startswith("Spells "):
                        p3_spells.append((qx, qy, fn))
                    elif fn.startswith("Check Box"):
                        p3_checks.append((qx, qy, fn))
                lvl = 0
                mapping = {}
                for lo, hi in ((0.0, 200.0), (200.0, 400.0), (400.0, 620.0)):
                    col_sp = sorted([s for s in p3_spells if lo <= s[0] < hi], key=lambda s: s[1])
                    col_ck = sorted([c for c in p3_checks if lo <= c[0] < hi], key=lambda c: c[1])
                    blocks = []
                    for s in col_sp:
                        if not blocks or (s[1] - blocks[-1][-1][1]) > 25.0:
                            blocks.append([s])
                        else:
                            blocks[-1].append(s)
                    for b in blocks:
                        pairs = []
                        for s in b:
                            near = [c[2] for c in col_ck if abs(c[1] - s[1]) < 6.0]
                            pairs.append((s[2], near[0] if near else None))
                        mapping[lvl] = pairs
                        lvl += 1
                if len(mapping) >= 10:
                    return mapping
        except Exception:
            pass
    return {lvl: [(fn, None) for fn in fields] for lvl, fields in _SPELL_FIELDS_BY_LEVEL.items()}


def _overlay_5e_appearance(
    filled_pdf: Path,
    state: CharacterState,
    output_path: Path,
    prepared_dot_rects: Optional[list[tuple[float, float, float, float]]] = None,
    repo: Optional[ContentRepository] = None,
) -> None:
    """Overlay Character Appearance portrait + descriptive text onto Page 2 and crisp prepared spell dots onto Page 3."""
    img: Optional[QImage] = None
    if state.portrait_base64:
        try:
            cand = QImage.fromData(base64.b64decode(state.portrait_base64))
            if not cand.isNull():
                img = cand
        except Exception:
            pass
    if img is None and state.portrait_path and Path(state.portrait_path).is_file():
        cand = QImage(state.portrait_path)
        if not cand.isNull():
            img = cand

    app_parts = []
    if state.gender:
        app_parts.append(f"Gender: {state.gender}")
    deity_name = deity_display_name(state, repo)
    if deity_name:
        app_parts.append(f"Deity: {deity_name}")
    if state.faith and state.faith.strip().lower() != deity_name.lower():
        app_parts.append(f"Faith: {state.faith}")
    phys = [
        f"{lbl}: {val}"
        for lbl, val in (
            ("Age", state.age),
            ("Height", state.height),
            ("Weight", state.weight),
            ("Eyes", state.eyes),
            ("Skin", state.skin),
            ("Hair", state.hair),
        )
        if val
    ]
    if phys:
        app_parts.append(" | ".join(phys))
    app_text = "\n".join(app_parts)

    if img is None and not app_text and not prepared_dot_rects:
        if filled_pdf.resolve() != output_path.resolve():
            output_path.write_bytes(filled_pdf.read_bytes())
        return

    with tempfile.TemporaryDirectory(prefix="aurora_5e_app_") as tmpdir:
        overlay_pdf = Path(tmpdir) / "app_overlay.pdf"
        dpi_s = _OVERLAY_PDF_DPI / 72.0
        writer = QPdfWriter(str(overlay_pdf))
        writer.setResolution(_OVERLAY_PDF_DPI)
        writer.setPageSize(QPageSize(QSizeF(612, 792), QPageSize.Unit.Point))
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Point)
        painter = QPainter(writer)
        try:
            # Page 1: blank
            writer.newPage()
            painter.resetTransform()
            painter.scale(dpi_s, dpi_s)
            # Page 2: CHARACTER IMAGE box (x=36.5, y=130.5, w=162.7, h=218.1)
            box_x, box_y, box_w, box_h = 41.0, 136.0, 153.0, 206.0
            if img is not None:
                img_h = 146.0 if app_text else box_h
                scaled = img.scaled(
                    int(box_w * 2),
                    int(img_h * 2),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                draw_w = scaled.width() / 2.0
                draw_h = scaled.height() / 2.0
                dx = box_x + (box_w - draw_w) / 2.0
                dy = box_y + (img_h - draw_h) / 2.0
                painter.drawImage(QRectF(dx, dy, draw_w, draw_h), scaled)
                if app_text:
                    _draw_text(
                        painter, box_x, box_y + img_h + 4.0, box_w, box_h - img_h - 4.0,
                        app_text, size=7.5, wrap=True,
                        align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                    )
            elif app_text:
                _draw_text(
                    painter, box_x, box_y, box_w, box_h,
                    app_text, size=8.5, wrap=True,
                    align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                )
            # Page 3: crisp filled dots for prepared spells (works even where WotC /AP stream is blank)
            writer.newPage()
            painter.resetTransform()
            painter.scale(dpi_s, dpi_s)
            if prepared_dot_rects:
                painter.save()
                painter.setBrush(QColor("#111827"))
                painter.setPen(Qt.PenStyle.NoPen)
                for rx, ry, rw, rh in prepared_dot_rects:
                    cx = rx + rw / 2.0
                    cy = ry + rh / 2.0
                    d = min(rw, rh, 4.4)
                    painter.drawEllipse(QRectF(cx - d / 2.0, cy - d / 2.0, d, d))
                painter.restore()
        finally:
            painter.end()

        qpdf_exe = find_executable("qpdf")
        if qpdf_exe:
            res = subprocess.run(
                [qpdf_exe, str(filled_pdf), "--overlay", str(overlay_pdf), "--", str(output_path)],
                capture_output=True,
                text=True,
                check=False,
                **subprocess_no_window_kwargs(),
            )
            if res.returncode not in (0, 3) or not output_path.is_file():
                raise RuntimeError(f"qpdf --overlay (5e appearance) failed: {res.stderr.strip()}")
        else:
            _overlay_pdf_pypdf(filled_pdf, overlay_pdf, output_path)


_FULL_DAMAGE_TYPES: dict[str, str] = {
    "p": "Piercing",
    "pierc": "Piercing",
    "pierc.": "Piercing",
    "piercing": "Piercing",
    "s": "Slashing",
    "slash": "Slashing",
    "slash.": "Slashing",
    "slashing": "Slashing",
    "b": "Bludgeoning",
    "bludg": "Bludgeoning",
    "bludg.": "Bludgeoning",
    "bludgeoning": "Bludgeoning",
    "a": "Acid",
    "acid": "Acid",
    "c": "Cold",
    "cold": "Cold",
    "f": "Fire",
    "fire": "Fire",
    "fo": "Force",
    "force": "Force",
    "l": "Lightning",
    "lightn": "Lightning",
    "lightning": "Lightning",
    "n": "Necrotic",
    "necrot": "Necrotic",
    "necrotic": "Necrotic",
    "po": "Poison",
    "poison": "Poison",
    "ps": "Psychic",
    "psych": "Psychic",
    "psychic": "Psychic",
    "r": "Radiant",
    "radian": "Radiant",
    "radiant": "Radiant",
    "t": "Thunder",
    "thund": "Thunder",
    "thunder": "Thunder",
}

_SHORT_DAMAGE_CODES: dict[str, str] = {
    "piercing": "P",
    "slashing": "S",
    "bludgeoning": "B",
    "acid": "A",
    "cold": "C",
    "fire": "F",
    "force": "Fo",
    "lightning": "L",
    "necrotic": "N",
    "poison": "Po",
    "psychic": "Ps",
    "radiant": "R",
    "thunder": "T",
}

_STANDARD_RANGED_WEAPON_RANGES: dict[str, str] = {
    "lightning launcher": "90/300 ft",
    "heavy crossbow": "100/400 ft",
    "light crossbow": "80/320 ft",
    "hand crossbow": "30/120 ft",
    "longbow": "150/600 ft",
    "shortbow": "80/320 ft",
    "sling": "30/120 ft",
    "blowgun": "25/100 ft",
    "dart": "20/60 ft",
    "net": "5/15 ft",
    "pistol": "30/90 ft",
    "musket": "40/120 ft",
    "revolver": "40/120 ft",
    "shotgun": "30/90 ft",
    "hunting rifle": "80/240 ft",
    "automatic rifle": "80/240 ft",
    "laser pistol": "40/120 ft",
    "laser rifle": "100/300 ft",
    "antimatter rifle": "120/360 ft",
}

_STANDARD_THROWN_MELEE_RANGES: dict[str, str] = {
    "light hammer": "5 ft (20/60)",
    "handaxe": "5 ft (20/60)",
    "trident": "5 ft (20/60)",
    "javelin": "5 ft (30/120)",
    "dagger": "5 ft (20/60)",
    "spear": "5 ft (20/60)",
}

_STANDARD_REACH_WEAPONS: tuple[str, ...] = ("glaive", "halberd", "lance", "pike", "whip")
_STANDARD_FINESSE_WEAPONS: tuple[str, ...] = ("dagger", "rapier", "scimitar", "shortsword", "whip", "dart")
_STANDARD_RANGED_KEYWORDS: tuple[str, ...] = (
    "crossbow",
    "shortbow",
    "longbow",
    "bow",
    "sling",
    "blowgun",
    "dart",
    "net",
    "pistol",
    "musket",
    "firearm",
    "revolver",
    "shotgun",
    "rifle",
    "lightning launcher",
)


def full_damage_type(raw_type: str, el: Optional[Element] = None) -> str:
    """Resolve the full capitalized damage type name (e.g. 'Piercing', 'Thunder')."""
    cand = (raw_type or "").strip().lower()
    if cand in _FULL_DAMAGE_TYPES:
        return _FULL_DAMAGE_TYPES[cand]
    if el is not None:
        st_dt = (el.setters.get("damage_type") or "").strip().lower()
        if st_dt in _FULL_DAMAGE_TYPES:
            return _FULL_DAMAGE_TYPES[st_dt]
        for sup in getattr(el, "supports", ()) or ():
            sup_l = sup.strip().lower()
            if sup_l.startswith("id_internal_damage_type_"):
                key = sup_l[len("id_internal_damage_type_") :].strip()
                if key in _FULL_DAMAGE_TYPES:
                    return _FULL_DAMAGE_TYPES[key]
        raw_dmg = (el.setters.get("damage") or "").lower()
        for word, full_name in _FULL_DAMAGE_TYPES.items():
            if len(word) >= 4 and not word.endswith(".") and re.search(rf"\b{re.escape(word)}\b", raw_dmg):
                return full_name
        desc_plain = re.sub(r"<[^>]+>", " ", el.description_html or el.sheet_description or "").lower()
        m_desc = re.search(
            r"\b(piercing|slashing|bludgeoning|acid|cold|fire|force|lightning|necrotic|poison|psychic|radiant|thunder)\s+damage\b",
            desc_plain,
        )
        if m_desc:
            return _FULL_DAMAGE_TYPES[m_desc.group(1)]
    cleaned = cand.rstrip(".")
    return cleaned.title() if cleaned else ""


def abbreviate_damage_type(raw_type: str, el: Optional[Element] = None) -> str:
    """Return a compact damage-type badge (e.g. 'P', 'S', 'B', 'T', 'Fo')."""
    full = full_damage_type(raw_type, el)
    if not full:
        return ""
    low = full.lower()
    if low in _SHORT_DAMAGE_CODES:
        return _SHORT_DAMAGE_CODES[low]
    return full[:2].title()


def _normalize_range_ft(raw_range: str) -> str:
    s = re.sub(r"\s+", " ", (raw_range or "").strip())
    if not s:
        return ""
    s = re.sub(r"\bfeet\b|\bfoot\b|\bft\.?", "ft", s, flags=re.IGNORECASE).strip()
    if re.fullmatch(r"\d+(?:\s*/\s*\d+)?", s):
        return f"{s.replace(' ', '')} ft"
    return s


def weapon_range_text(wpn, el: Optional[Element]) -> str:
    """Return concise weapon range / reach (e.g. '5 ft', '10 ft', '5 ft (20/60)', '80/320 ft')."""
    explicit = _normalize_range_ft(el.setters.get("range", "") if el is not None else "")
    name_l = f"{getattr(wpn, 'name', '')} {el.name if el else ''}".lower()
    props_l = " ".join(
        [
            el.setters.get("properties", "") if el else "",
            el.setters.get("category", "") if el else "",
            el.setters.get("type", "") if el else "",
            *(el.supports if el else []),
        ]
    ).lower()

    is_ranged_kw = (
        ("ranged" in props_l and "melee" not in props_l)
        or any(re.search(rf"\b{re.escape(k)}\b", name_l) for k in _STANDARD_RANGED_KEYWORDS)
    )
    has_reach = "reach" in props_l or any(re.search(rf"\b{re.escape(k)}\b", name_l) for k in _STANDARD_REACH_WEAPONS)
    base_reach = "10 ft" if has_reach else "5 ft"

    if explicit:
        if "thrown" in props_l and not is_ranged_kw and "/" in explicit:
            nums = re.search(r"(\d+\s*/\s*\d+)", explicit)
            if nums:
                return f"{base_reach} ({nums.group(1).replace(' ', '')})"
        return explicit

    desc_plain = re.sub(r"<[^>]+>", " ", (el.description_html or el.sheet_description) if el else "")
    thrown_m = re.search(r"thrown\s*\(\s*(?:range\s*)?(\d+\s*/\s*\d+)\s*(?:ft\.?|feet)?\s*\)", f"{props_l} {desc_plain}", re.IGNORECASE)
    if thrown_m:
        rng_pair = thrown_m.group(1).replace(" ", "")
        return f"{rng_pair} ft" if is_ranged_kw else f"{base_reach} ({rng_pair})"
    range_m = re.search(r"\brange\s+(\d+\s*/\s*\d+)\s*(?:ft\.?|feet)?", f"{props_l} {desc_plain}", re.IGNORECASE)
    if range_m:
        return f"{range_m.group(1).replace(' ', '')} ft"

    for key, val in _STANDARD_RANGED_WEAPON_RANGES.items():
        if re.search(rf"\b{re.escape(key)}\b", name_l):
            return val
    for key, val in _STANDARD_THROWN_MELEE_RANGES.items():
        if re.search(rf"\b{re.escape(key)}\b", name_l):
            return val
    return base_reach


def _format_weapon_damage_formula(raw_dmg: str, dmg_mod: int) -> str:
    """Parse base damage formula (e.g. '1d8', '1d8+1', '1') and add dmg_mod cleanly."""
    s = (raw_dmg or "").strip()
    if not s:
        return ""
    m = re.match(r"^\s*(\d*[dD]\d+)(?:\s*([+-]\s*\d+))?", s)
    if m:
        dice_part = m.group(1).lower()
        base_flat = int(m.group(2).replace(" ", "")) if m.group(2) else 0
        net_mod = base_flat + dmg_mod
        if net_mod > 0:
            return f"{dice_part}+{net_mod}"
        if net_mod < 0:
            return f"{dice_part}{net_mod}"
        return dice_part
    m_flat = re.match(r"^\s*([+-]?\d+)\b", s)
    if m_flat:
        return str(max(1, int(m_flat.group(1)) + dmg_mod))
    if dmg_mod > 0:
        return f"{s}+{dmg_mod}"
    if dmg_mod < 0:
        return f"{s}{dmg_mod}"
    return s


def _compute_weapon_attack_and_damage(
    wpn,
    el,
    computed: ComputedCharacter,
    repo: ContentRepository,
) -> tuple[int, str, str]:
    """Compute (attack_bonus, formatted_damage, short_damage_type) for an inventory weapon."""
    str_mod = computed.ability_modifiers["strength"]
    dex_mod = computed.ability_modifiers["dexterity"]
    props_blob = " ".join(
        [
            el.name if el else wpn.name,
            wpn.name or "",
            *(el.supports if el else []),
            el.setters.get("properties", "") if el else "",
            el.setters.get("category", "") if el else "",
            el.setters.get("type", "") if el else "",
            el.setters.get("range", "") if el else "",
        ]
    ).lower()
    is_finesse = "finesse" in props_blob or any(
        re.search(rf"\b{re.escape(k)}\b", props_blob) for k in _STANDARD_FINESSE_WEAPONS
    )
    has_ranged_range = bool(el and "/" in (el.setters.get("range") or "") and "thrown" not in props_blob and "melee" not in props_blob)
    is_ranged = (
        ("ranged" in props_blob and "melee" not in props_blob)
        or has_ranged_range
        or (
            "melee" not in props_blob
            and any(re.search(rf"\b{re.escape(k)}\b", props_blob) for k in _STANDARD_RANGED_KEYWORDS)
        )
    )
    if is_finesse:
        atk_mod = max(str_mod, dex_mod)
    elif is_ranged:
        atk_mod = dex_mod
    else:
        atk_mod = str_mod

    from .engine import _element_enhancement_bonus

    enh_text_match = re.search(
        r"(?:^|[\s(])([+]\s*[123])(?=$|[\s)])",
        f"{wpn.name} {getattr(wpn, 'enchantment', '')}".strip(),
    )
    text_magic = int(enh_text_match.group(1).replace(" ", "")) if enh_text_match else 0
    eff_magic = max(int(wpn.magic_bonus or 0), _element_enhancement_bonus(el), text_magic)

    granted_els = getattr(computed, "granted_elements", ()) or ()
    has_battle_ready = any(
        "battle ready" in (ge.name or "").lower() or "battle_ready" in (ge.id or "").lower()
        for ge in granted_els
    )
    has_armorer_model = any(
        k in (ge.name or "").lower() or k in (ge.id or "").lower()
        for ge in granted_els
        for k in ("armor model", "arcane armor", "thunder gauntlets", "lightning launcher")
    )
    has_archery = any(
        "archery" in (ge.name or "").lower() or "fighting_style_archery" in (ge.id or "").lower()
        for ge in granted_els
    )
    int_mod = computed.ability_modifiers["intelligence"]
    is_magic_weapon = (
        eff_magic > 0
        or (el is not None and el.type == "Magic Item")
        or any(
            kw in f"{wpn.name} {getattr(wpn, 'enchantment', '')} {getattr(wpn, 'notes', '')}".lower()
            for kw in ("infusion", "infused", "magic")
        )
    )
    wpn_name_low = f"{wpn.name} {el.name if el else ''}".lower()
    if (has_battle_ready and is_magic_weapon) or (
        has_armorer_model and ("thunder gauntlet" in wpn_name_low or "lightning launcher" in wpn_name_low)
    ):
        atk_mod = max(atk_mod, int_mod)

    prof = is_equipment_proficient(el, computed, repo) if el is not None else None
    pb_add = computed.proficiency_bonus if prof is not False else 0
    archery_add = 2 if (is_ranged and has_archery) else 0
    atk_bonus = atk_mod + pb_add + eff_magic + archery_add

    dmg = el.setters.get("damage", "") if el else ""
    dmg_type_full = full_damage_type(el.setters.get("damage_type", "") if el else "", el)
    short_type = {
        "piercing": "pierc.",
        "bludgeoning": "bludg.",
        "slashing": "slash.",
    }.get(dmg_type_full.lower(), dmg_type_full.lower()[:6])

    dmg_mod = atk_mod + eff_magic
    dmg_str = _format_weapon_damage_formula(dmg, dmg_mod)
    return atk_bonus, dmg_str, short_type


def _ordered_weapons(state: CharacterState) -> list:
    """Return inventory weapons with equipped weapons prioritized first."""
    weapons = [it for it in state.inventory if it.category == "Weapon"]
    equipped = [it for it in weapons if it.equipped]
    unequipped = [it for it in weapons if not it.equipped]
    return [*equipped, *unequipped]


def _build_5e_field_map(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
    template_pdf: Optional[Path] = None,
) -> tuple[dict[str, str], set[str]]:
    race_el = repo.get(state.race_id)
    bg_el = repo.get(state.background_id)
    align_el = repo.get(state.alignment_id)

    class_level_str = class_display_summary(state, repo)
    hd_total_str = computed.hit_dice_summary or f"{state.level}{computed.hit_die}"

    text: dict[str, str] = {
        "CharacterName": state.name or "New Adventurer",
        "CharacterName 2": state.name or "New Adventurer",
        "ClassLevel": class_level_str,
        "Background": bg_el.name if bg_el else "",
        "PlayerName": state.player_name,
        "Race ": race_el.name if race_el else "",
        "Alignment": align_el.name if align_el else "",
        "XP": str(state.xp),
        "ProfBonus": _fmt_mod(computed.proficiency_bonus),
        "AC": str(computed.armor_class),
        "Initiative": _fmt_mod(computed.initiative),
        "Speed": f"{computed.speed} ft",
        "HPMax": str(computed.max_hp),
        "HPCurrent": str(computed.max_hp),
        "HDTotal": hd_total_str,
        "HD": computed.hit_die,
        "Passive": str(computed.passive_perception),
        "CP": str(state.currency.get("cp", 0)),
        "SP": str(state.currency.get("sp", 0)),
        "EP": str(state.currency.get("ep", 0)),
        "GP": str(state.currency.get("gp", 0)),
        "PP": str(state.currency.get("pp", 0)),
        "Age": state.age,
        "Height": state.height,
        "Weight": state.weight,
        "Eyes": state.eyes,
        "Skin": state.skin,
        "Hair": state.hair,
        "Backstory": state.backstory,
        "Allies": state.notes,
    }
    checked: set[str] = set()

    # Ability Scores & Modifiers
    mod_field_names = {
        "strength": "STRmod",
        "dexterity": "DEXmod ",
        "constitution": "CONmod",
        "intelligence": "INTmod",
        "wisdom": "WISmod",
        "charisma": "CHamod",
    }
    for ab in ABILITIES:
        text[ABILITY_ABBR[ab]] = str(computed.ability_totals[ab])
        text[mod_field_names[ab]] = _fmt_mod(computed.ability_modifiers[ab])

    # Saving Throws
    save_field_names = {
        "strength": "ST Strength",
        "dexterity": "ST Dexterity",
        "constitution": "ST Constitution",
        "intelligence": "ST Intelligence",
        "wisdom": "ST Wisdom",
        "charisma": "ST Charisma",
    }
    for ab in ABILITIES:
        sv = computed.saving_throws[ab]
        text[save_field_names[ab]] = _fmt_mod(sv.bonus)
        if sv.proficient:
            checked.add(_SAVE_CHECKBOXES[ab])

    # Skills
    for skill_name, sk in computed.skills.items():
        field_name = _SKILL_PDF_FIELDS.get(skill_name)
        if field_name:
            text[field_name] = _fmt_mod(sk.bonus)
        if sk.proficient:
            checked.add(_SKILL_CHECKBOXES[skill_name])

    # Weapons (up to 3 rows, prioritizing equipped weapons)
    weapons = _ordered_weapons(state)[:3]
    wpn_slots = [
        ("Wpn Name", "Wpn1 AtkBonus", "Wpn1 Damage"),
        ("Wpn Name 2", "Wpn2 AtkBonus ", "Wpn2 Damage "),
        ("Wpn Name 3", "Wpn3 AtkBonus  ", "Wpn3 Damage "),
    ]
    for idx, wpn in enumerate(weapons):
        el = repo.get(wpn.element_id)
        atk_bonus, dmg_str, short_type = _compute_weapon_attack_and_damage(wpn, el, computed, repo)
        n_key, a_key, d_key = wpn_slots[idx]
        text[n_key] = wpn.name
        text[a_key] = _fmt_mod(atk_bonus)
        text[d_key] = f"{dmg_str} {short_type}".strip()

    # Roleplay Traits / Ideals / Bonds / Flaws (if optionally chosen)
    rp_lists = _extract_selected_roleplay_lists(state, computed)
    for field_name, entries in rp_lists.items():
        if entries:
            text[field_name] = "\n".join(entries)

    # Equipment, Magic Items, Proficiencies & Features
    notable_items = [
        it for it in state.inventory if _is_magic_or_notable_item(it, repo.get(it.element_id))
    ]
    if notable_items:
        text["Treasure"] = "\n".join(
            _format_item_with_description(it, repo.get(it.element_id)) for it in notable_items
        )

    eq_lines: list[str] = []
    include_inline_eq_desc = len(state.inventory) <= 8
    for it in state.inventory:
        it_el = repo.get(it.element_id)
        if include_inline_eq_desc and _is_magic_or_notable_item(it, it_el):
            eq_lines.append(_format_item_with_description(it, it_el, max_html_chars=180))
        else:
            tags: list[str] = []
            if it.quantity > 1:
                tags.append(f"x{it.quantity}")
            if it.magic_bonus and f"+{it.magic_bonus}" not in it.name:
                tags.append(f"+{it.magic_bonus}")
            if it.attuned:
                tags.append("Attuned")
            if it.max_charges > 0:
                tags.append(f"{it.charges}/{it.max_charges} chg")
            eq_lines.append(f"{it.name} ({', '.join(tags)})" if tags else it.name)
    text["Equipment"] = "\n".join(eq_lines)

    prof_parts: list[str] = []
    if computed.languages:
        prof_parts.append("Languages: " + ", ".join(computed.languages))
    clean_profs = format_proficiencies(computed.proficiencies)
    if clean_profs:
        prof_parts.append("Proficiencies: " + ", ".join(clean_profs))
    text["ProficienciesLang"] = "\n\n".join(prof_parts)

    class_feat_lines = [
        _format_feature_entry(el, computed, include_type=False)
        for el in computed.granted_elements
        if el.type in ("Class Feature", "Archetype Feature") and not is_pdf_clutter_feature(el)
    ]
    other_feat_lines = [
        _format_feature_entry(el, computed, include_type=True)
        for el in computed.granted_elements
        if el.type in ("Racial Trait", "Background Feature", "Feat") and not is_pdf_clutter_feature(el)
    ]
    all_feat_lines = [*class_feat_lines, *other_feat_lines]
    if len(all_feat_lines) <= 8:
        text["Features and Traits"] = "\n".join(all_feat_lines)
        action_lines = [
            f"• {sa.name}"
            + (f" [{sa.action}]" if sa.action else "")
            + (f" ({sa.usage})" if sa.usage else "")
            + (f": {_trim_clean(_html_to_plain_text(sa.description), 220)}" if sa.description else "")
            for sa in getattr(computed, "sheet_actions", [])
        ]
        text["Feat+Traits"] = "\n".join(action_lines) if action_lines else "\n".join(all_feat_lines)
    else:
        text["Features and Traits"] = "\n".join(class_feat_lines or other_feat_lines)
        if other_feat_lines:
            text["Feat+Traits"] = "\n".join(other_feat_lines)
        else:
            half = (len(class_feat_lines) + 1) // 2
            text["Features and Traits"] = "\n".join(class_feat_lines[:half])
            text["Feat+Traits"] = "\n".join(class_feat_lines[half:])

    # Spellcasting (Page 3)
    if computed.spellcasting:
        sc = computed.spellcasting
        if len(sc.casters) > 1:
            text["Spellcasting Class 2"] = sc.caster_name
            text["SpellcastingAbility 2"] = " / ".join(ABILITY_ABBR.get(c.ability.lower(), c.ability[:3].upper()) for c in sc.casters)
            text["SpellSaveDC  2"] = " / ".join(str(c.save_dc) for c in sc.casters)
            text["SpellAtkBonus 2"] = " / ".join(_fmt_mod(c.attack_bonus) for c in sc.casters)
        else:
            text["Spellcasting Class 2"] = sc.caster_name
            text["SpellcastingAbility 2"] = sc.ability
            text["SpellSaveDC  2"] = str(sc.save_dc)
            text["SpellAtkBonus 2"] = _fmt_mod(sc.attack_bonus)
        merged_slots = dict(sc.slots)
        for slvl, cnt in sc.pact_slots.items():
            if slvl not in merged_slots:
                merged_slots[slvl] = cnt
        for lvl in range(1, 10):
            cnt = merged_slots.get(lvl, 0)
            if cnt:
                text[f"SlotsTotal {18 + lvl}"] = str(cnt)

        spell_slots_map = (
            _extract_5e_spell_slots(template_pdf)
            if template_pdf is not None and template_pdf.is_file()
            else {lvl: [(fn, None) for fn in fields] for lvl, fields in _SPELL_FIELDS_BY_LEVEL.items()}
        )
        prepared_set = set(state.prepared_spells) | set(sc.always_prepared_spell_ids)
        grouped: dict[int, list[tuple[str, bool]]] = {lvl: [] for lvl in range(10)}
        for sid in _all_character_spells(state, computed, repo):
            sel = repo.get(sid)
            sname = sel.name if sel else sid
            lvl_str = sel.setters.get("level", "0") if sel else "0"
            lvl = int(lvl_str) if lvl_str.isdigit() else 0
            grouped.setdefault(max(0, min(9, lvl)), []).append((sname, sid in prepared_set))

        for lvl, spell_entries in grouped.items():
            targets = spell_slots_map.get(lvl, [])
            for idx, (sname, is_prep) in enumerate(spell_entries[: len(targets)]):
                field_name, chk_name = targets[idx]
                text[field_name] = sname
                if is_prep and chk_name:
                    checked.add(chk_name)

    return text, checked


def _wrap_text_no_midword(
    text: str,
    fm: QFontMetricsF,
    max_w: float,
) -> tuple[list[str], bool]:
    """Wrap text strictly at word boundaries, never breaking inside a word."""
    lines: list[str] = []
    word_overflow = False
    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for para in paragraphs:
        stripped = para.strip()
        if not stripped:
            lines.append("")
            continue
        words = stripped.split()
        cur_line = ""
        for word in words:
            if fm.horizontalAdvance(word) > max_w:
                word_overflow = True
            if not cur_line:
                cur_line = word
            else:
                cand = f"{cur_line} {word}"
                if fm.horizontalAdvance(cand) <= max_w:
                    cur_line = cand
                else:
                    lines.append(cur_line)
                    cur_line = word
        if cur_line:
            lines.append(cur_line)
    return (lines or [""]), word_overflow


_OVERLAY_PDF_DPI = 300


def _fit_text_layout(
    text: str,
    w: float,
    h: float,
    size: float,
    bold: bool = False,
    wrap: bool = False,
    min_size: float = 4.0,
    device=None,
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
    abs_min_size: float = 0.5,
) -> tuple[float, str]:
    """Scale font size down (and wrap cleanly on word boundaries when `wrap=True`) so ALL text fits inside `(w, h)` without clipping or truncation."""
    if not text:
        return float(size), ""
    font_family = "Arial" if is_windows() else "Sans Serif"
    dpi_s = 1.0
    if device is not None and hasattr(device, "logicalDpiY"):
        try:
            ld = float(device.logicalDpiY())
            if ld > 0:
                dpi_s = ld / 72.0
        except Exception:
            dpi_s = 1.0

    usable_w = max(4.0, float(w) - 1.5)
    usable_h = max(4.0, float(h) - 0.8)
    usable_w_dev = usable_w * dpi_s
    usable_h_dev = usable_h * dpi_s
    start_pt = max(0.5, float(size))
    hard_floor = min(start_pt, max(0.25, float(abs_min_size)))
    align_int = int(align)

    def _metrics(pt: float) -> QFontMetricsF:
        f = QFont(font_family)
        f.setPointSizeF(pt)
        f.setBold(bold)
        return QFontMetricsF(f, device) if device is not None else QFontMetricsF(f)

    def _fits_single(pt: float, single_txt: str) -> bool:
        fm = _metrics(pt)
        tw = max(fm.horizontalAdvance(single_txt), fm.boundingRect(single_txt).width())
        br = fm.boundingRect(QRectF(0.0, 0.0, 1e7, 1e7), align_int, single_txt)
        th = max(fm.height(), br.height())
        return max(tw, br.width()) <= usable_w_dev and th <= usable_h_dev + 0.25 * dpi_s

    def _layout_wrapped(pt: float) -> tuple[bool, list[str]]:
        fm = _metrics(pt)
        lines, word_overflow = _wrap_text_no_midword(text, fm, usable_w_dev)
        if word_overflow:
            return False, lines
        cand = "\n".join(lines)
        max_line_w = max((fm.horizontalAdvance(ln) for ln in lines), default=0.0)
        if max_line_w > usable_w_dev:
            return False, lines
        line_h = max(0, len(lines) - 1) * fm.lineSpacing() + fm.height()
        br = fm.boundingRect(QRectF(0.0, 0.0, usable_w_dev + 2.0 * dpi_s, 1e7), align_int, cand)
        actual_h = max(line_h, br.height())
        actual_w = max(max_line_w, br.width())
        return (actual_w <= usable_w_dev + 0.5 * dpi_s and actual_h <= usable_h_dev), lines

    if not wrap:
        single_txt = " ".join(text.replace("\r\n", "\n").replace("\r", "\n").split())
        if _fits_single(start_pt, single_txt):
            return start_pt, single_txt
        candidates = _candidate_font_sizes(start_pt, hard_floor)
        lo_idx, hi_idx = 0, len(candidates) - 1
        best_pt = candidates[-1]
        while lo_idx <= hi_idx:
            mid = (lo_idx + hi_idx) // 2
            pt = candidates[mid]
            if _fits_single(pt, single_txt):
                best_pt = pt
                hi_idx = mid - 1  # Try larger font (earlier index)
            else:
                lo_idx = mid + 1  # Need smaller font (later index)
        return best_pt, single_txt

    ok_start, start_lines = _layout_wrapped(start_pt)
    if ok_start:
        return start_pt, "\n".join(start_lines)

    candidates = _candidate_font_sizes(start_pt, hard_floor)
    lo_idx, hi_idx = 0, len(candidates) - 1
    best_pt = candidates[-1]
    _, best_lines = _layout_wrapped(best_pt)
    while lo_idx <= hi_idx:
        mid = (lo_idx + hi_idx) // 2
        pt = candidates[mid]
        fits, lines = _layout_wrapped(pt)
        if fits:
            best_pt = pt
            best_lines = lines
            hi_idx = mid - 1  # Try larger font (earlier index)
        else:
            lo_idx = mid + 1  # Need smaller font (later index)

    return best_pt, "\n".join(best_lines)


def _draw_text(
    painter: QPainter,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    size: float = 9.0,
    bold: bool = False,
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
    wrap: bool = False,
    min_size: float = 4.0,
) -> None:
    if not text:
        return
    device = painter.device()
    fitted_size, fitted_text = _fit_text_layout(
        text,
        w,
        h,
        size=size,
        bold=bold,
        wrap=wrap,
        min_size=min_size,
        device=device,
        align=align,
    )
    font = QFont("Arial" if is_windows() else "Sans Serif")
    font.setPointSizeF(fitted_size)
    font.setBold(bold)
    dpi_s = 1.0
    if device is not None and hasattr(device, "logicalDpiY"):
        try:
            ld = float(device.logicalDpiY())
            if ld > 0:
                dpi_s = ld / 72.0
        except Exception:
            dpi_s = 1.0
    painter.save()
    if dpi_s > 1.01:
        # Cancel the outer dpi_s coordinate scale so QFont renders at native high-DPI
        # precision matching QFontMetricsF(font, device) exactly without 72-DPI pixel snapping.
        painter.scale(1.0 / dpi_s, 1.0 / dpi_s)
        rect = QRectF(x * dpi_s, y * dpi_s, w * dpi_s, h * dpi_s)
    else:
        rect = QRectF(x, y, w, h)
    painter.setClipRect(rect)
    painter.setFont(font)
    painter.setPen(QColor("#111827"))
    painter.drawText(rect, int(align), fitted_text)
    painter.restore()


def _get_pdf_page_size(pdf_path: Path) -> tuple[float, float]:
    """Read page 1 MediaBox width/height in points via qpdf or pypdf, defaulting to US Letter (612x792)."""
    qpdf_exe = find_executable("qpdf")
    if qpdf_exe:
        try:
            proc = subprocess.run(
                [qpdf_exe, "--json", "--json-key=pages", "--json-key=qpdf", str(pdf_path)],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                **subprocess_no_window_kwargs(),
            )
            if proc.returncode in (0, 3):
                data = json.loads(proc.stdout)
                pages = data.get("pages", [])
                objs = data.get("qpdf", [None, {}])[1]
                if pages:
                    page_obj = objs.get(f"obj:{pages[0].get('object', '')}", {}).get("value", {})
                    mbox = page_obj.get("/CropBox") or page_obj.get("/MediaBox")
                    if isinstance(mbox, list) and len(mbox) == 4:
                        w = float(mbox[2]) - float(mbox[0])
                        h = float(mbox[3]) - float(mbox[1])
                        if w > 100 and h > 100:
                            return w, h
        except Exception:
            pass
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        if reader.pages:
            box = reader.pages[0].cropbox or reader.pages[0].mediabox
            w = float(box.width)
            h = float(box.height)
            if w > 100 and h > 100:
                return w, h
    except Exception:
        pass
    return 612.0, 792.0


def _draw_center_dot(
    painter: QPainter,
    cx: float,
    cy: float,
    diameter: float = 4.6,
) -> None:
    """Draw a filled circular dot centered precisely at `(cx, cy)` in PDF points."""
    r = diameter / 2.0
    painter.save()
    painter.setBrush(QColor("#111827"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QRectF(cx - r, cy - r, diameter, diameter))
    painter.restore()


def _qpdf_overlay_exact(
    qpdf_exe: str,
    base_pdf: Path,
    overlay_pdf: Path,
    output_path: Path,
) -> None:
    """Overlay `overlay_pdf` onto `base_pdf` at 1:1 MediaBox coordinates without TrimBox drift."""
    clean_base = base_pdf
    tmp_ctx: Optional[tempfile.TemporaryDirectory] = None
    try:
        probe = subprocess.run(
            [
                qpdf_exe,
                "--json",
                "--json-stream-data=inline",
                "--json-key=pages",
                "--json-key=qpdf",
                str(base_pdf),
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if probe.returncode in (0, 3):
            data = json.loads(probe.stdout)
            objs = data.get("qpdf", [None, {}])[1]
            stripped = False
            for pg in data.get("pages", []):
                pobj = objs.get(f"obj:{pg.get('object', '')}", {}).get("value", {})
                mbox = pobj.get("/MediaBox")
                for box_key in ("/TrimBox", "/BleedBox", "/ArtBox"):
                    if box_key in pobj and pobj[box_key] != mbox:
                        pobj.pop(box_key, None)
                        stripped = True
            if stripped:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="aurora_qpdf_clean_")
                tp = Path(tmp_ctx.name)
                jp = tp / "clean_base.json"
                cand = tp / "clean_base.pdf"
                jp.write_text(json.dumps({"qpdf": data["qpdf"]}), encoding="utf-8")
                prep = subprocess.run(
                    [qpdf_exe, "--json-input", str(jp), str(cand)],
                    capture_output=True,
                    text=True,
                    check=False,
                    **subprocess_no_window_kwargs(),
                )
                if prep.returncode in (0, 3) and cand.is_file():
                    clean_base = cand
    except Exception:
        clean_base = base_pdf

    try:
        res = subprocess.run(
            [qpdf_exe, str(clean_base), "--overlay", str(overlay_pdf), "--", str(output_path)],
            capture_output=True,
            text=True,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if res.returncode not in (0, 3) or not output_path.is_file():
            raise RuntimeError(f"qpdf --overlay failed: {res.stderr.strip()}")
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def export_55e_overlay_pdf(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
    template_pdf: Path,
    output_path: Path,
) -> None:
    """Render a 2-page vector overlay matching DnD_2024_Character-Sheet.pdf (612x792 pt) and composite via qpdf."""
    template_pdf = Path(template_pdf)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    race_el = repo.get(state.race_id)
    class_el = repo.get(state.class_id)
    bg_el = repo.get(state.background_id)
    align_el = repo.get(state.alignment_id)

    tpl_w, tpl_h = _get_pdf_page_size(template_pdf)
    # Scale uniformly from the 612x792 coordinate system into tpl_w x tpl_h (e.g. 603x774)
    # so the overlay vector page matches the template MediaBox size cleanly with zero drift.
    scale = min(tpl_w / 612.0, tpl_h / 792.0)
    off_x = (tpl_w - 612.0 * scale) / 2.0
    off_y = (tpl_h - 792.0 * scale) / 2.0

    with tempfile.TemporaryDirectory(prefix="aurora_55e_") as tmpdir:
        overlay_pdf = Path(tmpdir) / "overlay.pdf"
        dpi_s = _OVERLAY_PDF_DPI / 72.0
        writer = QPdfWriter(str(overlay_pdf))
        writer.setResolution(_OVERLAY_PDF_DPI)
        writer.setPageSize(QPageSize(QSizeF(tpl_w, tpl_h), QPageSize.Unit.Point))
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Point)

        painter = QPainter(writer)
        try:
            painter.translate(off_x * dpi_s, off_y * dpi_s)
            painter.scale(scale * dpi_s, scale * dpi_s)

            # --- PAGE 1 (612 x 792 pt official 2024 sheet coordinates) ---
            _draw_text(painter, 26.6, 18.0, 221.5, 15.0, state.name or "", size=10.5, bold=True)
            _draw_text(painter, 25.5, 41.6, 120.0, 13.5, bg_el.name if bg_el else "", size=8.5)
            norm_classes = state.normalized_classes()
            cls_55e_txt = (
                class_display_summary(state, repo)
                if len(norm_classes) > 1
                else (class_el.name if class_el else "")
            )
            _draw_text(painter, 150.6, 41.6, 98.2, 13.5, cls_55e_txt, size=8.5 if len(cls_55e_txt) < 18 else 7.2)
            _draw_text(painter, 25.0, 63.3, 120.2, 13.6, race_el.name if race_el else "", size=8.5)
            archetypes = [e.name for e in computed.granted_elements if e.type == "Archetype"]
            _draw_text(painter, 150.6, 63.3, 98.7, 13.6, ", ".join(archetypes), size=8.5)

            # Level, XP, AC, HP Current, HP Max, Hit Dice Max
            _draw_text(
                painter, 266.2, 28.0, 27.3, 22.3, str(state.level), size=13, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            if state.xp > 0:
                _draw_text(
                    painter, 261.3, 57.6, 37.5, 13.7, str(state.xp), size=7.8, bold=True,
                    align=Qt.AlignmentFlag.AlignCenter,
                )
            _draw_text(
                painter, 325.5, 40.0, 37.3, 22.8, str(computed.armor_class), size=13, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            _draw_text(
                painter, 384.0, 49.0, 48.8, 25.5, str(computed.max_hp), size=13, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            _draw_text(
                painter, 444.9, 61.4, 43.3, 13.6, str(computed.max_hp), size=8.5, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            hd_55e_txt = computed.hit_dice_summary or f"{state.level}{computed.hit_die}"
            _draw_text(
                painter, 499.8, 61.4, 37.8, 13.6, hd_55e_txt, size=8.5 if len(hd_55e_txt) <= 6 else 7.0, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )

            # Proficiency Bonus, Initiative, Speed, Size, Passive Perception
            _draw_text(
                painter, 43.0, 145.3, 31.6, 22.3, _fmt_mod(computed.proficiency_bonus), size=12, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            _draw_text(
                painter, 245.1, 134.0, 42.6, 22.3, _fmt_mod(computed.initiative), size=11.5, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            _draw_text(
                painter, 338.1, 134.0, 48.4, 22.3, f"{computed.speed} ft", size=10.5, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            size_els = [e.name for e in computed.granted_elements if e.type == "Size"]
            _draw_text(
                painter, 436.7, 134.0, 42.8, 22.3, size_els[0] if size_els else "Medium", size=9.0, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )
            _draw_text(
                painter, 528.8, 134.0, 53.0, 22.3, str(computed.passive_perception), size=11.5, bold=True,
                align=Qt.AlignmentFlag.AlignCenter,
            )

            # Exact measured ability boxes, saving throw dots, and skill dots (612x792 pt)
            # (mod_rect, score_rect, val_x, (sv_cx, sv_cy), sv_val_y, [(name, cx, cy, val_y)])
            ab_specs = {
                "strength": (
                    (29.3, 220.0, 29.8, 22.3),
                    (64.4, 222.4, 24.0, 22.3),
                    28.1,
                    (21.84, 272.52),
                    263.8,
                    [("Athletics", 21.84, 292.44, 283.7)],
                ),
                "dexterity": (
                    (29.7, 339.6, 28.7, 22.3),
                    (64.4, 343.2, 23.0, 20.7),
                    27.8,
                    (21.72, 392.04),
                    383.3,
                    [
                        ("Acrobatics", 21.72, 411.96, 403.2),
                        ("Sleight of Hand", 21.72, 426.12, 417.4),
                        ("Stealth", 21.72, 440.40, 431.5),
                    ],
                ),
                "constitution": (
                    (29.7, 487.6, 28.9, 22.3),
                    (63.1, 491.2, 26.7, 20.7),
                    27.9,
                    (21.84, 540.12),
                    531.5,
                    [],
                ),
                "intelligence": (
                    (137.9, 141.8, 28.7, 22.3),
                    (172.1, 145.1, 23.4, 20.7),
                    135.7,
                    (129.60, 194.04),
                    185.4,
                    [
                        ("Arcana", 129.60, 213.84, 205.1),
                        ("History", 129.60, 228.12, 219.4),
                        ("Investigation", 129.60, 242.40, 233.5),
                        ("Nature", 129.60, 256.68, 247.7),
                        ("Religion", 129.60, 270.84, 261.9),
                    ],
                ),
                "wisdom": (
                    (136.6, 317.8, 29.6, 22.3),
                    (171.7, 321.5, 22.7, 20.9),
                    135.7,
                    (129.60, 370.56),
                    361.6,
                    [
                        ("Animal Handling", 129.60, 390.36, 381.6),
                        ("Insight", 129.60, 404.64, 395.6),
                        ("Medicine", 129.60, 418.92, 409.8),
                        ("Perception", 129.60, 433.08, 424.2),
                        ("Survival", 129.60, 447.36, 438.4),
                    ],
                ),
                "charisma": (
                    (137.5, 494.2, 29.1, 22.3),
                    (170.1, 498.0, 25.0, 20.9),
                    135.7,
                    (129.60, 547.08),
                    538.2,
                    [
                        ("Deception", 129.60, 566.88, 558.1),
                        ("Intimidation", 129.48, 581.16, 572.4),
                        ("Performance", 129.60, 595.44, 586.6),
                        ("Persuasion", 129.60, 609.60, 600.7),
                    ],
                ),
            }
            for ab, (mod_r, score_r, val_x, (sv_cx, sv_cy), sv_val_y, sk_rows) in ab_specs.items():
                mod_txt = _fmt_mod(computed.ability_modifiers[ab])
                tot_txt = str(computed.ability_totals[ab])
                _draw_text(painter, *mod_r, mod_txt, size=11.5, bold=True, align=Qt.AlignmentFlag.AlignCenter)
                _draw_text(painter, *score_r, tot_txt, size=9.0, bold=True, align=Qt.AlignmentFlag.AlignCenter)

                sv = computed.saving_throws[ab]
                if sv.proficient:
                    _draw_center_dot(painter, sv_cx, sv_cy, diameter=4.6)
                _draw_text(
                    painter, val_x, sv_cy - 6.2, 17.4, 13.0, _fmt_mod(sv.bonus),
                    size=8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter,
                )

                for sk_name, sk_cx, sk_cy, sk_val_y in sk_rows:
                    sk = computed.skills[sk_name]
                    if sk.proficient:
                        _draw_center_dot(painter, sk_cx, sk_cy, diameter=4.6)
                    _draw_text(
                        painter, val_x, sk_cy - 6.2, 17.4, 13.0, _fmt_mod(sk.bonus),
                        size=8.0, align=Qt.AlignmentFlag.AlignCenter,
                    )

            if state.heroic_inspiration:
                _draw_center_dot(painter, 58.49, 604.08, diameter=6.0)

            # Equipment Training & Proficiencies (Armor Training diamonds + Weapons & Tools)
            profs_lower = " ".join(
                [*computed.proficiencies, *(e.name for e in computed.granted_elements), *(e.id for e in computed.granted_elements)]
            ).lower()
            armor_diamonds = [
                (("light armor", "light_armor"), 63.96, 661.44),
                (("medium armor", "medium_armor"), 98.52, 661.32),
                (("heavy armor", "heavy_armor"), 143.40, 661.44),
                (("shield",), 181.20, 661.44),
            ]
            for kws, cx, cy in armor_diamonds:
                if any(kw in profs_lower for kw in kws):
                    _draw_center_dot(painter, cx, cy, diameter=4.4)

            clean_profs = [
                p
                for p in format_proficiencies(computed.proficiencies)
                if p.lower() not in ("light armor", "medium armor", "heavy armor", "shield", "shields")
            ]
            prof_txt = ", ".join(clean_profs)
            _draw_text(
                painter, 17.8, 682.2, 191.1, 50.2, prof_txt, size=7.2, wrap=True,
                align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )

            # Weapons & Damage Cantrips (6 rows, prioritizing equipped weapons)
            weapons = _ordered_weapons(state)[:6]
            mastered_set = {w.strip().lower() for w in state.weapon_masteries}
            for idx, wpn in enumerate(weapons):
                wy = 204.0 + idx * 19.73
                el = repo.get(wpn.element_id)
                atk_bonus, dmg_str, short_type = _compute_weapon_attack_and_damage(wpn, el, computed, repo)
                m_prop = get_weapon_mastery(wpn.name) if wpn.name.lower() in mastered_set else None
                wpn_label = f"{wpn.name} [{m_prop}]" if m_prop else wpn.name
                _draw_text(painter, 231.5, wy, 105.6, 15.0, wpn_label, size=7.8 if m_prop else 8.0)
                _draw_text(
                    painter, 341.5, wy, 43.8, 15.0,
                    _fmt_mod(atk_bonus),
                    size=8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter,
                )
                dmg_txt = f"{dmg_str} {short_type}".strip()
                _draw_text(painter, 390.0, wy, 74.6, 15.0, dmg_txt, size=7.8)

            # Class Features (2 columns), Species Traits, Feats (with descriptions)
            cls_feat_list = [
                _format_feature_entry(e, computed, max_html_chars=220)
                for e in computed.granted_elements
                if e.type in ("Class Feature", "Archetype Feature") and not is_pdf_clutter_feature(e)
            ]
            if state.heroic_inspiration:
                cls_feat_list.append("• Heroic Inspiration: Active")
            if state.exhaustion_level > 0:
                cls_feat_list.append(f"• Exhaustion Lv {state.exhaustion_level} ({computed.exhaustion_d20_penalty} d20)")
            if state.animal_forms:
                af_names = [
                    (find_animal_form(fid, state).name if find_animal_form(fid, state) else fid)
                    for fid in state.animal_forms[:6]
                ]
                cls_feat_list.append(f"• Wild Shape Forms: {', '.join(af_names)}")
            total_chars = sum(len(s) for s in cls_feat_list)
            if len(cls_feat_list) > 1 and (len(cls_feat_list) > 5 or total_chars > 260):
                # Split by cumulative character weight so both columns balance cleanly
                target_half = total_chars / 2.0
                running = 0
                split_idx = len(cls_feat_list) - 1
                for i, entry in enumerate(cls_feat_list[:-1]):
                    running += len(entry)
                    if running >= target_half:
                        split_idx = i + 1
                        break
            else:
                split_idx = len(cls_feat_list)
            cls_col1 = "\n".join(cls_feat_list[:split_idx])
            cls_col2 = "\n".join(cls_feat_list[split_idx:])
            spc_feats = "\n".join(
                _format_feature_entry(e, computed, max_html_chars=220)
                for e in computed.granted_elements
                if e.type in ("Racial Trait", "Background Feature") and not is_pdf_clutter_feature(e)
            )
            feats_txt = "\n".join(
                _format_feature_entry(e, computed, max_html_chars=220)
                for e in computed.granted_elements
                if e.type == "Feat" and not is_pdf_clutter_feature(e)
            )
            _draw_text(painter, 232.1, 361.2, 175.9, 202.6, cls_col1, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            if cls_col2:
                _draw_text(painter, 418.5, 361.2, 175.2, 202.3, cls_col2, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            _draw_text(painter, 232.4, 606.2, 163.6, 164.1, spc_feats, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            _draw_text(painter, 419.1, 605.5, 176.2, 165.4, feats_txt, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

            # --- PAGE 2 (612 x 792 pt official 2024 sheet coordinates scaled to template) ---
            writer.newPage()
            painter.resetTransform()
            painter.translate(off_x * dpi_s, off_y * dpi_s)
            painter.scale(scale * dpi_s, scale * dpi_s)

            if computed.spellcasting:
                sc = computed.spellcasting
                if len(sc.casters) > 1:
                    ab_hdr = " / ".join(ABILITY_ABBR.get(c.ability.lower(), c.ability[:3].upper()) for c in sc.casters)
                    mod_hdr = "/".join(_fmt_mod(c.ability_mod) for c in sc.casters)
                    dc_hdr = "/".join(str(c.save_dc) for c in sc.casters)
                    atk_hdr = "/".join(_fmt_mod(c.attack_bonus) for c in sc.casters)
                else:
                    ab_hdr, mod_hdr, dc_hdr, atk_hdr = (
                        sc.ability,
                        _fmt_mod(sc.ability_mod),
                        str(sc.save_dc),
                        _fmt_mod(sc.attack_bonus),
                    )
                _draw_text(painter, 24.9, 18.84, 110.2, 18.0, ab_hdr, size=9.5 if len(ab_hdr) <= 14 else 7.8, bold=True, align=Qt.AlignmentFlag.AlignCenter)
                _draw_text(painter, 14.0, 49.0, 33.7, 26.5, mod_hdr, size=11 if len(mod_hdr) <= 4 else 8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter)
                _draw_text(painter, 13.2, 77.7, 34.6, 25.7, dc_hdr, size=11 if len(dc_hdr) <= 4 else 8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter)
                _draw_text(painter, 13.3, 106.2, 34.3, 25.3, atk_hdr, size=11 if len(atk_hdr) <= 4 else 8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter)

                slot_coords = {
                    1: (184.3, 88.8), 2: (184.3, 103.2), 3: (184.3, 117.3),
                    4: (273.8, 89.0), 5: (273.8, 103.3), 6: (273.8, 117.4),
                    7: (353.5, 88.9), 8: (353.5, 103.2), 9: (353.5, 117.3),
                }
                merged_slots = dict(sc.slots)
                for slvl, cnt in sc.pact_slots.items():
                    if slvl not in merged_slots:
                        merged_slots[slvl] = cnt
                for lvl, cnt in merged_slots.items():
                    if lvl in slot_coords:
                        sx, sy = slot_coords[lvl]
                        _draw_text(painter, sx, sy, 15.1, 10.4, str(cnt), size=8.0, bold=True, align=Qt.AlignmentFlag.AlignCenter)

            # Cantrips & Prepared Spells table (30 rows, exact 19.72 pt row pitch + C/R/M diamonds)
            for idx, sid in enumerate(_all_character_spells(state, computed, repo)[:30]):
                sel = repo.get(sid)
                sname = sel.name if sel else sid
                lvl = sel.setters.get("level", "0") if sel else "0"
                ctime = sel.setters.get("time", "") if sel else ""
                srange = sel.setters.get("range", "") if sel else ""
                sy = 183.0 + idx * 19.73
                _draw_text(painter, 17.8, sy, 20.4, 16.5, lvl, size=8.0, align=Qt.AlignmentFlag.AlignCenter)
                _draw_text(painter, 42.9, sy, 109.4, 16.5, sname, size=8.0, wrap=True, min_size=4.8)
                if ctime:
                    _draw_text(painter, 157.1, sy, 29.8, 16.5, ctime, size=6.8, wrap=True, min_size=4.2)
                if srange:
                    _draw_text(painter, 191.7, sy, 41.9, 16.5, srange, size=6.8, wrap=True, min_size=4.0)

                if sel is not None:
                    sup_l = " ".join(sel.supports).lower()
                    is_conc = (
                        sel.setters.get("isConcentration", "").strip().lower() == "true"
                        or "concentration" in sel.setters.get("duration", "").lower()
                        or "concentration" in sup_l
                    )
                    is_rit = (
                        sel.setters.get("isRitual", "").strip().lower() == "true"
                        or "ritual" in sup_l
                    )
                    is_mat = (
                        sel.setters.get("hasMaterialComponent", "").strip().lower() == "true"
                        or bool(sel.setters.get("materialComponent", "").strip())
                        or "m" in re.findall(r"[a-z]+", sel.setters.get("components", "").lower())
                    )
                    dot_cy = 191.04 + idx * 19.73
                    for flag, cx in ((is_conc, 246.60), (is_rit, 268.80), (is_mat, 290.88)):
                        if flag:
                            _draw_center_dot(painter, cx, dot_cy, diameter=4.4)

            # Appearance + Portrait (top right)
            deity_name = deity_display_name(state, repo)
            app_lines = [
                f"Age: {state.age}  Ht: {state.height}  Wt: {state.weight}".strip(),
                f"Eyes: {state.eyes}  Skin: {state.skin}  Hair: {state.hair}".strip(),
            ]
            if deity_name:
                app_lines.append(f"Deity: {deity_name}")
            app_txt = "\n".join(ln for ln in app_lines if ln)
            app_w = 114.0 if state.portrait_base64 else 175.8
            _draw_text(painter, 417.9, 38.4, app_w, 67.5, app_txt, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            if state.portrait_base64:
                try:
                    img = QImage.fromData(base64.b64decode(state.portrait_base64))
                    if not img.isNull():
                        painter.drawImage(QRectF(536.0, 38.4, 56.0, 67.0), img)
                except Exception:
                    pass

            # Backstory, Alignment, Languages, Equipment (with magic item descriptions), Coins
            _draw_text(painter, 418.5, 146.4, 175.8, 137.3, state.backstory or state.notes, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            _draw_text(painter, 419.2, 294.2, 174.8, 16.2, align_el.name if align_el else "", size=8.5)
            _draw_text(painter, 418.5, 351.7, 177.2, 32.0, ", ".join(computed.languages), size=8.0, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            eq_55e_lines: list[str] = []
            for it in state.inventory:
                it_el = repo.get(it.element_id)
                if _is_magic_or_notable_item(it, it_el):
                    eq_55e_lines.append(_format_item_with_description(it, it_el, max_html_chars=180))
                else:
                    eq_55e_lines.append(f"• {it.name} x{it.quantity}" if it.quantity > 1 else f"• {it.name}")
            eq_txt = "\n".join(eq_55e_lines)
            _draw_text(painter, 418.9, 421.4, 175.5, 176.1, eq_txt, size=7.5, wrap=True, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

            # Magic Item Attunement (3 slots below Equipment on Page 2)
            attuned_items = [it.name for it in state.inventory if it.attuned][:3]
            attune_specs = (
                (429.36, 615.36, 606.8),
                (429.24, 635.64, 626.8),
                (429.36, 655.92, 646.6),
            )
            for idx, aname in enumerate(attuned_items):
                cx, cy, ay = attune_specs[idx]
                _draw_center_dot(painter, cx, cy, diameter=4.4)
                _draw_text(painter, 437.8, ay, 156.2, 16.5, aname, size=7.8)

            coin_rects = {
                "cp": (418.5, 717.4, 32.2, 20.1),
                "sp": (455.1, 717.9, 31.6, 20.1),
                "ep": (491.2, 717.7, 31.6, 20.1),
                "gp": (526.7, 717.3, 31.6, 20.1),
                "pp": (562.4, 717.9, 31.6, 20.1),
            }
            for coin, rect in coin_rects.items():
                _draw_text(painter, *rect, str(state.currency.get(coin, 0)), size=8.5, bold=True, align=Qt.AlignmentFlag.AlignCenter)
        finally:
            painter.end()

        qpdf_exe = find_executable("qpdf")
        if qpdf_exe:
            _qpdf_overlay_exact(qpdf_exe, template_pdf, overlay_pdf, output_path)
        else:
            _overlay_pdf_pypdf(template_pdf, overlay_pdf, output_path)


def build_sheet_html(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
) -> str:
    """Fallback HTML character sheet if official PDF templates or qpdf/pypdf are unavailable."""
    race_el = repo.get(state.race_id)
    bg_el = repo.get(state.background_id)
    align_el = repo.get(state.alignment_id)

    cls_summary = class_display_summary(state, repo) or "No Class"
    subtitle_parts = [
        f"Level {state.level}",
        race_el.name if race_el else "No Race",
        cls_summary,
    ]
    if bg_el:
        subtitle_parts.append(bg_el.name)
    if align_el:
        subtitle_parts.append(align_el.name)
    deity_name = deity_display_name(state, repo)
    if deity_name:
        subtitle_parts.append(f"Deity: {deity_name}")

    ruleset_badge = html.escape(state.ruleset or "5e")
    portrait_cell = ""
    if state.portrait_base64:
        portrait_cell = (
            f"<td width='76' align='right' valign='middle'>"
            f"<img src='data:image/png;base64,{state.portrait_base64}' width='68' height='68' />"
            f"</td>"
        )

    ab_cells = "".join(
        f"<td align='center' style='border:1px solid #cbd5e1; padding:4px;'>"
        f"<b>{ABILITY_ABBR[ab]}</b><br/>{computed.ability_totals[ab]} ({_fmt_mod(computed.ability_modifiers[ab])})</td>"
        for ab in ABILITIES
    )
    saves_txt = ", ".join(
        f"{'*' if computed.saving_throws[ab].proficient else ''}{ABILITY_ABBR[ab]} {_fmt_mod(computed.saving_throws[ab].bonus)}"
        for ab in ABILITIES
    )
    skills_txt = ", ".join(
        f"{'*' if sk.proficient else ''}{name} {_fmt_mod(sk.bonus)}"
        for name, sk in computed.skills.items()
    )
    profs_txt = ", ".join(format_proficiencies(computed.proficiencies))
    feats_html = "".join(
        f"<li>{html.escape(_format_feature_entry(el, computed, include_type=True))}</li>"
        for el in computed.granted_elements
        if el.type in ("Class Feature", "Archetype", "Archetype Feature", "Racial Trait", "Background Feature", "Feat")
        and not is_pdf_clutter_feature(el)
    )
    equip_html = "".join(
        f"<li>{html.escape(_format_item_with_description(it, repo.get(it.element_id)))}</li>"
        if _is_magic_or_notable_item(it, repo.get(it.element_id))
        else f"<li>{html.escape(f'{it.name} x{it.quantity}' if it.quantity > 1 else it.name)}</li>"
        for it in state.inventory
    )
    spells_txt = ", ".join(
        (repo.get(sid).name if repo.get(sid) else sid) for sid in _all_character_spells(state, computed, repo)
    )

    return f"""
    <html>
    <body style='font-family:sans-serif; font-size:9.5pt; color:#1c242b;'>
      <div style='background-color:#1f3a56; color:#ffffff; padding:10px 14px;'>
        <table width='100%' cellspacing='0' cellpadding='0'>
          <tr>
            <td valign='middle'>
              <h1 style='margin:0; font-size:18pt; color:#ffffff;'>{html.escape(state.name)} [{ruleset_badge}]</h1>
              <div style='font-size:10pt; color:#dce9f5;'>{html.escape(' • '.join(subtitle_parts))}</div>
            </td>
            {portrait_cell}
          </tr>
        </table>
      </div>
      <p><b>AC:</b> {computed.armor_class} | <b>HP:</b> {computed.max_hp} | <b>Hit Dice:</b> {html.escape(computed.hit_dice_summary or computed.hit_die)} | <b>Speed:</b> {computed.speed} ft | <b>Prof:</b> +{computed.proficiency_bonus} | <b>Init:</b> {_fmt_mod(computed.initiative)}</p>
      <table width='100%' cellspacing='4' cellpadding='2'><tr>{ab_cells}</tr></table>
      <p><b>Saving Throws:</b> {html.escape(saves_txt)}</p>
      <p><b>Skills:</b> {html.escape(skills_txt)}</p>
      <p><b>Proficiencies &amp; Languages:</b> {html.escape(', '.join(computed.languages) or '-')} | {html.escape(profs_txt or '-')}</p>
      <p><b>Features &amp; Traits:</b></p><ul>{feats_html or '<li>-</li>'}</ul>
      <p><b>Equipment &amp; Magic Items:</b></p><ul>{equip_html or '<li>-</li>'}</ul>
      <p><b>Spells:</b> {html.escape(spells_txt or '-')}</p>
      <p><b>Notes:</b> {html.escape(state.notes or '-')}</p>
    </body>
    </html>
    """


_BUNDLED_TEMPLATES_DIR = get_assets_dir() / "templates"


def _resolve_template_pdf(filename: str, templates_dir: Optional[Path] = None) -> Optional[Path]:
    """Find a PDF sheet template in the user templates dir first, then bundled assets/templates."""
    candidates = [
        (Path(templates_dir) if templates_dir else get_templates_dir()) / filename,
        get_assets_dir() / "templates" / filename,
        _BUNDLED_TEMPLATES_DIR / filename,
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _can_use_pdf_tools() -> bool:
    if find_executable("qpdf"):
        return True
    try:
        import pypdf  # noqa: F401
        return True
    except ImportError:
        return False


def export_character_pdf(
    state: CharacterState,
    computed: ComputedCharacter,
    repo: ContentRepository,
    output_path: Path,
    templates_dir: Optional[Path] = None,
) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if _can_use_pdf_tools():
        if state.ruleset == "5.5e":
            tpl = _resolve_template_pdf("dnd55e_sheet.pdf", templates_dir)
            if tpl is not None:
                export_55e_overlay_pdf(state, computed, repo, tpl, output_path)
                return
        else:
            tpl = _resolve_template_pdf("dnd5e_sheet.pdf", templates_dir)
            if tpl is not None:
                text_fields, checked = _build_5e_field_map(state, computed, repo, template_pdf=tpl)
                # Collect exact Page 3 prepared checkbox rects for crisp dot rendering
                prep_rects: list[tuple[float, float, float, float]] = []
                qpdf_exe = find_executable("qpdf")
                if qpdf_exe:
                    try:
                        probe = subprocess.run(
                            [qpdf_exe, "--json", "--json-key=acroform", "--json-key=pages", "--json-key=qpdf", str(tpl)],
                            capture_output=True, text=True, timeout=6, check=False,
                            **subprocess_no_window_kwargs(),
                        )
                        if probe.returncode in (0, 3):
                            pdata = json.loads(probe.stdout)
                            pobjs = pdata["qpdf"][1]
                            pmap = {pg["object"]: idx + 1 for idx, pg in enumerate(pdata.get("pages", []))}
                            for f in pdata.get("acroform", {}).get("fields", []):
                                fn = f.get("fullname", "")
                                if fn in checked:
                                    v = pobjs.get(f"obj:{f.get('object', '')}", {}).get("value", {})
                                    rect = v.get("/Rect")
                                    if rect and pmap.get(v.get("/P", ""), 0) == 3:
                                        prep_rects.append((
                                            float(rect[0]),
                                            792.0 - float(rect[3]),
                                            float(rect[2]) - float(rect[0]),
                                            float(rect[3]) - float(rect[1]),
                                        ))
                    except Exception:
                        pass
                else:
                    try:
                        from pypdf import PdfReader

                        reader = PdfReader(str(tpl))
                        if len(reader.pages) >= 3:
                            for annot_ref in reader.pages[2].get("/Annots") or []:
                                annot = annot_ref.get_object()
                                fn = _pypdf_annot_fullname(annot)
                                if fn in checked:
                                    rect = annot.get("/Rect")
                                    if rect:
                                        prep_rects.append((
                                            float(rect[0]),
                                            792.0 - float(rect[3]),
                                            float(rect[2]) - float(rect[0]),
                                            float(rect[3]) - float(rect[1]),
                                        ))
                    except Exception:
                        pass
                with tempfile.TemporaryDirectory(prefix="aurora_5e_fill_") as tmpdir:
                    filled_tmp = Path(tmpdir) / "filled.pdf"
                    fill_pdf_form_qpdf(tpl, text_fields, checked, filled_tmp)
                    _overlay_5e_appearance(filled_tmp, state, output_path, prepared_dot_rects=prep_rects, repo=repo)
                return

    # Fallback HTML export if template PDF or qpdf/pypdf is not installed
    writer = QPdfWriter(str(output_path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter)
    writer.setTitle(f"{state.name} - D&D {state.ruleset} Character Sheet")
    doc = QTextDocument()
    doc.setHtml(build_sheet_html(state, computed, repo))
    doc.print_(writer)
