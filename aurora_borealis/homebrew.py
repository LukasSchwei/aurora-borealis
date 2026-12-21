"""Visual Homebrew XML builder, validator, and custom directory persistence."""

from __future__ import annotations

import copy
import html
import re
from pathlib import Path
from typing import Optional

from lxml import etree

from .loader import ContentRepository
from .models import Element

HOMEBREW_ELEMENT_TYPES: tuple[str, ...] = (
    "Class",
    "Race",
    "Subrace",
    "Archetype",
    "Feat",
    "Spell",
    "Magic Item",
    "Weapon",
    "Armor",
    "Background",
    "Language",
    "Deity",
    "Class Feature",
    "Archetype Feature",
    "Racial Trait",
    "Item",
)

HOMEBREW_STARTER_TEMPLATES: dict[str, tuple[str, dict]] = {
    "feat": (
        "Feat — Combat / Utility",
        {
            "type": "Feat",
            "name": "Battlefield Tactician",
            "source": "Homebrew",
            "id": "",
            "supports": "",
            "description": "You have mastered coordinating allies under pressure. You gain +1 to Initiative and can bolster an ally within 30 feet as a Bonus Action.",
            "sheet_action": "Bonus Action",
            "sheet_usage": "1/Short Rest",
            "sheet_description": "Grant an ally within 30 ft. Advantage on their next attack roll.",
            "setters": {},
            "stats": [{"name": "initiative", "value": "1"}],
            "grants": [],
            "selects": [],
        },
    ),
    "spell": (
        "Spell — Leveled Spell",
        {
            "type": "Spell",
            "name": "Aurora Bolt",
            "source": "Homebrew",
            "id": "",
            "supports": "Wizard, Sorcerer",
            "description": "A shimmering ribbon of northern light streaks toward a creature within range. Make a ranged spell attack; on a hit, the target takes 2d8 radiant damage and sheds dim light until the end of your next turn.",
            "sheet_action": "Action",
            "sheet_usage": "",
            "sheet_description": "Ranged spell attack; 2d8 radiant damage.",
            "setters": {
                "level": "1",
                "school": "Evocation",
                "time": "1 action",
                "range": "90 feet",
                "duration": "Instantaneous",
                "hasVerbalComponent": "true",
                "hasSomaticComponent": "true",
                "hasMaterialComponent": "false",
                "isRitual": "false",
                "isConcentration": "false",
            },
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
    "weapon": (
        "Weapon — Magic Weapon (+1)",
        {
            "type": "Weapon",
            "name": "Frostglass Blade",
            "source": "Homebrew",
            "id": "",
            "supports": "Martial, Melee, Finesse",
            "description": "Forged from glacial crystal, this +1 finesse blade hums with biting chill.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "category": "Martial Melee Weapons",
                "damage": "1d8",
                "damage_type": "slashing",
                "enhancement": "1",
                "rarity": "Uncommon",
                "attunement": "true",
                "weight": "3 lb.",
                "cost": "500 gp",
            },
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
    "armor": (
        "Armor — Magic Armor",
        {
            "type": "Armor",
            "name": "Starweave Breastplate",
            "source": "Homebrew",
            "id": "",
            "supports": "Medium Armor",
            "description": "Lightweight mithral-threaded breastplate that grants AC 15 + Dex (max 2) without imposing Stealth disadvantage.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "category": "Medium Armor",
                "armorClass": "15",
                "enhancement": "1",
                "rarity": "Rare",
                "stealth": "false",
                "weight": "15 lb.",
                "cost": "1200 gp",
            },
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
    "magic_item": (
        "Magic Item — Wondrous Item",
        {
            "type": "Magic Item",
            "name": "Cloak of Northern Lights",
            "source": "Homebrew",
            "id": "",
            "supports": "Wondrous Item",
            "description": "While wearing this shimmering cloak, you gain a +1 bonus to Armor Class and saving throws.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "category": "Wondrous Items",
                "rarity": "Rare",
                "attunement": "true",
                "weight": "1 lb.",
            },
            "stats": [{"name": "ac:misc", "value": "1"}],
            "grants": [],
            "selects": [],
        },
    ),
    "race": (
        "Race — Playable Lineage",
        {
            "type": "Race",
            "name": "Boreal Elf",
            "source": "Homebrew",
            "id": "",
            "supports": "Humanoid",
            "description": "Adapted to polar twilight, Boreal Elves carry the quiet resilience of winter skies.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "size": "Medium",
                "speed": "30",
            },
            "stats": [
                {"name": "innate speed", "value": "30"},
                {"name": "dexterity", "value": "2"},
                {"name": "wisdom", "value": "1"},
            ],
            "grants": [{"type": "Vision", "id": "ID_VISION_DARKVISION", "level": 1}],
            "selects": [{"type": "Language", "name": "Boreal Language", "supports": "Standard", "number": 1, "level": 1}],
        },
    ),
    "archetype": (
        "Archetype — Class Subclass",
        {
            "type": "Archetype",
            "name": "Oath of the Dawn",
            "source": "Homebrew",
            "id": "",
            "supports": "Paladin",
            "description": "Paladins who swear the Oath of the Dawn stand vigil against encroaching darkness.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {},
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
    "background": (
        "Background — Character Origin",
        {
            "type": "Background",
            "name": "Polar Cartographer",
            "source": "Homebrew",
            "id": "",
            "supports": "",
            "description": "You charted frozen coastlines and starlit passes for expeditions and merchant guilds.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {},
            "stats": [],
            "grants": [
                {"type": "Proficiency", "id": "ID_PROFICIENCY_SKILL_SURVIVAL", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_SKILL_NATURE", "level": 1},
            ],
            "selects": [{"type": "Language", "name": "Cartographer Language", "supports": "Standard", "number": 1, "level": 1}],
        },
    ),
    "class": (
        "Class — Custom Playable Class",
        {
            "type": "Class",
            "name": "Frostblade",
            "source": "Homebrew",
            "id": "",
            "supports": "Martial",
            "description": "A disciplined warrior who channels winter magic through steel and resolve.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "hd": "d10",
                "short": "A frost-forged martial warrior combining steel and winter resilience.",
                "primary": "Strength or Dexterity",
            },
            "stats": [],
            "grants": [
                {"type": "Proficiency", "id": "ID_PROFICIENCY_SAVINGTHROW_STRENGTH", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_ARMOR_PROFICIENCY_LIGHT_ARMOR", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_ARMOR_PROFICIENCY_MEDIUM_ARMOR", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_WEAPON_PROFICIENCY_SIMPLE_WEAPONS", "level": 1},
                {"type": "Proficiency", "id": "ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS", "level": 1},
            ],
            "selects": [
                {"type": "Proficiency", "name": "Class Skills (Frostblade)", "supports": "Skill", "number": 2, "level": 1},
            ],
        },
    ),
    "subrace": (
        "Subrace — Ancestry Variant",
        {
            "type": "Subrace",
            "name": "Glacier Dwarf",
            "source": "Homebrew",
            "id": "",
            "supports": "Dwarf",
            "description": "Dwarves raised beneath ancient ice shelves develop an enduring chill-warded constitution.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {},
            "stats": [
                {"name": "wisdom", "value": "1"},
            ],
            "grants": [],
            "selects": [],
        },
    ),
    "language": (
        "Language — Standard / Exotic",
        {
            "type": "Language",
            "name": "Boreal Cant",
            "source": "Homebrew",
            "id": "",
            "supports": "Standard",
            "description": "A brisk, rhythmic trade tongue spoken across frozen northern harbors.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "script": "Common",
                "speakers": "Northern navigators, ice-merchants",
                "exotic": "false",
            },
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
    "deity": (
        "Deity — Pantheon Entry",
        {
            "type": "Deity",
            "name": "Solaria, Keeper of Dawn",
            "source": "Homebrew",
            "id": "",
            "supports": "",
            "description": "Goddess of aurora light, safe passage, and steadfast hope during the longest night.",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {
                "alignment": "NG",
                "domains": "Light, Twilight",
                "symbol": "A golden lantern crowned with northern ribbons",
                "pantheon": "Boreal",
            },
            "stats": [],
            "grants": [],
            "selects": [],
        },
    ),
}


def make_template_spec(template_key: str) -> dict:
    """Return a deep-copied starter spec dictionary for the given template key."""
    pair = HOMEBREW_STARTER_TEMPLATES.get(template_key)
    if pair is None:
        return {
            "type": "Feat",
            "name": "Custom Element",
            "source": "Homebrew",
            "id": "",
            "supports": "",
            "description": "",
            "sheet_action": "",
            "sheet_usage": "",
            "sheet_description": "",
            "setters": {},
            "stats": [],
            "grants": [],
            "selects": [],
        }
    return copy.deepcopy(pair[1])


def _slug_upper(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", (text or "").upper()).strip("_") or "CUSTOM"


def _slug_lower(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_") or "homebrew_pack"


def make_homebrew_id(etype: str, name: str, source: str = "Homebrew") -> str:
    """Generate a clean Aurora-compatible element ID."""
    return f"ID_{_slug_upper(source)}_{_slug_upper(etype)}_{_slug_upper(name)}"


def _append_description_node(parent: etree._Element, desc_text: str) -> None:
    desc = etree.SubElement(parent, "description")
    clean = (desc_text or "").strip()
    if not clean:
        etree.SubElement(desc, "p")
        return
    if "<" in clean and ">" in clean:
        try:
            wrapped = etree.fromstring(f"<description>{clean}</description>")
            for child in wrapped:
                desc.append(child)
            if wrapped.text:
                desc.text = wrapped.text
            return
        except etree.XMLSyntaxError:
            pass
    for para in [p.strip() for p in clean.splitlines() if p.strip()]:
        pnode = etree.SubElement(desc, "p")
        pnode.text = para


def build_homebrew_element(spec: dict) -> etree._Element:
    """Build a valid Aurora <element> node from a structured GUI dictionary."""
    etype = str(spec.get("type") or "Feat").strip()
    name = str(spec.get("name") or "Custom Element").strip() or "Custom Element"
    source = str(spec.get("source") or "Homebrew").strip() or "Homebrew"
    eid = str(spec.get("id") or "").strip() or make_homebrew_id(etype, name, source)

    el = etree.Element("element", name=name, type=etype, source=source, id=eid)

    supports = [s.strip() for s in str(spec.get("supports") or "").split(",") if s.strip()]
    if supports:
        etree.SubElement(el, "supports").text = ", ".join(supports)

    _append_description_node(el, str(spec.get("description") or ""))

    sheet_desc = str(spec.get("sheet_description") or "").strip()
    sheet_action = str(spec.get("sheet_action") or "").strip()
    sheet_usage = str(spec.get("sheet_usage") or "").strip()
    if sheet_desc or sheet_action or sheet_usage:
        s_attrs = {}
        if sheet_action:
            s_attrs["action"] = sheet_action
        if sheet_usage:
            s_attrs["usage"] = sheet_usage
        s_node = etree.SubElement(el, "sheet", **s_attrs)
        if sheet_desc:
            d_node = etree.SubElement(s_node, "description")
            d_node.text = sheet_desc

    raw_setters = dict(spec.get("setters") or {})
    dmg_type_meta = str(raw_setters.pop("damage_type", "") or "").strip()
    weight_lb_meta = str(raw_setters.pop("weight_lb", "") or "").strip()
    currency_meta = str(raw_setters.pop("currency", "") or "").strip()

    setters_dict: dict[str, tuple[str, dict[str, str]]] = {}
    for k, v in raw_setters.items():
        if isinstance(v, tuple):
            val, attrs = str(v[0]), dict(v[1])
        else:
            val, attrs = str(v), {}
        if k == "damage" and dmg_type_meta and "type" not in attrs:
            attrs["type"] = dmg_type_meta
        if k == "weight" and weight_lb_meta and "lb" not in attrs:
            attrs["lb"] = weight_lb_meta
        if k == "cost" and currency_meta and "currency" not in attrs:
            attrs["currency"] = currency_meta
        if k and val != "":
            setters_dict[str(k)] = (val, attrs)

    if setters_dict:
        st_node = etree.SubElement(el, "setters")
        for k, (val, attrs) in setters_dict.items():
            sn = etree.SubElement(st_node, "set", name=k, **attrs)
            sn.text = val

    rules_data = spec.get("rules") or []
    grants = spec.get("grants") or []
    stats = spec.get("stats") or []
    selects = spec.get("selects") or []
    valid_grants = [g for g in grants if isinstance(g, dict) and str(g.get("id") or "").strip()]
    valid_stats = [
        st
        for st in stats
        if isinstance(st, dict) and str(st.get("name") or "").strip() and str(st.get("value") or "").strip()
    ]
    valid_selects = [sl for sl in selects if isinstance(sl, dict) and str(sl.get("type") or "").strip()]

    if rules_data or valid_grants or valid_stats or valid_selects:
        r_node = etree.SubElement(el, "rules")
        for g in valid_grants:
            attrs = {"type": str(g.get("type") or "Feat").strip(), "id": str(g["id"]).strip()}
            lvl_raw = str(g.get("level") or "1").strip()
            if lvl_raw.isdigit() and int(lvl_raw) > 1:
                attrs["level"] = str(int(lvl_raw))
            if str(g.get("requirements") or "").strip():
                attrs["requirements"] = str(g["requirements"]).strip()
            etree.SubElement(r_node, "grant", **attrs)
        for st in valid_stats:
            attrs = {"name": str(st["name"]).strip(), "value": str(st["value"]).strip()}
            if str(st.get("bonus") or "").strip():
                attrs["bonus"] = str(st["bonus"]).strip()
            lvl_raw = str(st.get("level") or "1").strip()
            if lvl_raw.isdigit() and int(lvl_raw) > 1:
                attrs["level"] = str(int(lvl_raw))
            if str(st.get("maximum") or "").strip():
                attrs["maximum"] = str(st["maximum"]).strip()
            etree.SubElement(r_node, "stat", **attrs)
        for sl in valid_selects:
            stype = str(sl["type"]).strip()
            attrs = {
                "type": stype,
                "name": str(sl.get("name") or stype).strip(),
            }
            if str(sl.get("supports") or "").strip():
                attrs["supports"] = str(sl["supports"]).strip()
            num_raw = str(sl.get("number") or "1").strip()
            if num_raw.isdigit() and int(num_raw) > 1:
                attrs["number"] = str(int(num_raw))
            lvl_raw = str(sl.get("level") or "1").strip()
            if lvl_raw.isdigit() and int(lvl_raw) > 1:
                attrs["level"] = str(int(lvl_raw))
            etree.SubElement(r_node, "select", **attrs)
        for raw_r in rules_data:
            if isinstance(raw_r, etree._Element):
                r_node.append(raw_r)

    return el


def serialize_homebrew_elements(elements: list[etree._Element]) -> str:
    """Serialize a list of <element> nodes into a formatted Aurora <elements> XML string."""
    root = etree.Element("elements")
    for el in elements:
        root.append(el)
    return etree.tostring(root, encoding="unicode", pretty_print=True)


def serialize_homebrew_document(elements: list[etree._Element]) -> bytes:
    """Serialize a list of <element> nodes into UTF-8 XML bytes with XML declaration."""
    root = etree.Element("elements")
    for el in elements:
        root.append(el)
    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)


def validate_homebrew_xml(xml_text: str) -> tuple[bool, list[str]]:
    """Validate Aurora homebrew XML syntax, structure, duplicate IDs, and repo parsing."""
    errors: list[str] = []
    txt = (xml_text or "").strip()
    if not txt:
        return False, ["XML content is empty."]

    try:
        root = etree.fromstring(txt.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        return False, [f"XML Syntax Error: {exc}"]

    if root.tag != "elements":
        return False, [f"Root element must be <elements>, found <{root.tag}>."]

    elements = root.findall("element")
    if not elements:
        return False, ["No <element> entries found inside <elements>."]

    seen_ids: set[str] = set()
    for idx, node in enumerate(elements, start=1):
        eid = (node.get("id") or "").strip()
        name = (node.get("name") or "").strip()
        etype = (node.get("type") or "").strip()
        if not eid:
            errors.append(f"Element #{idx}: missing 'id' attribute.")
        elif eid in seen_ids:
            errors.append(f"Element #{idx}: duplicate ID '{eid}'.")
        else:
            seen_ids.add(eid)
        if not name:
            errors.append(f"Element #{idx}: missing 'name' attribute.")
        if not etype:
            errors.append(f"Element #{idx}: missing 'type' attribute.")

    if errors:
        return False, errors

    repo = ContentRepository()
    parser = etree.XMLParser(recover=False)
    try:
        parsed_root = etree.fromstring(txt.encode("utf-8"), parser=parser)
        for node in parsed_root.findall("element"):
            if repo._parse_element(node) is None:
                errors.append(f"Failed to parse element '{node.get('id', '?')}'.")
    except Exception as exc:
        errors.append(f"Parser error: {exc}")

    return (len(errors) == 0), errors


def save_homebrew_pack(xml_text: str, custom_dir: Path, filename: str) -> Path:
    """Validate and save a homebrew XML file into custom_dir/homebrew/<filename>.xml."""
    ok, errs = validate_homebrew_xml(xml_text)
    if not ok:
        raise ValueError("\n".join(errs))
    hb_dir = Path(custom_dir) / "homebrew"
    hb_dir.mkdir(parents=True, exist_ok=True)
    stem = _slug_lower(Path(filename).stem)
    out_path = hb_dir / f"{stem}.xml"
    body = xml_text.strip()
    if not body.startswith("<?xml"):
        body = '<?xml version="1.0" encoding="utf-8" ?>\n' + body
    out_path.write_text(body + "\n", encoding="utf-8")
    return out_path


def list_homebrew_files(custom_dir: Path) -> list[Path]:
    hb_dir = Path(custom_dir) / "homebrew"
    if not hb_dir.is_dir():
        return []
    return sorted(hb_dir.glob("*.xml"), key=lambda p: p.name.lower())


def delete_homebrew_pack(xml_path: Path, custom_dir: Path) -> bool:
    """Delete an existing homebrew pack inside custom_dir/homebrew."""
    hb_dir = (Path(custom_dir) / "homebrew").resolve()
    target = Path(xml_path).resolve()
    if target.parent != hb_dir or target.suffix.lower() != ".xml" or not target.is_file():
        return False
    target.unlink()
    return True


def _extract_description_text(node: etree._Element) -> str:
    desc_node = node.find("description")
    if desc_node is None:
        return ""
    parts: list[str] = []
    if desc_node.text and desc_node.text.strip():
        parts.append(desc_node.text.strip())
    for child in desc_node:
        if child.tag == "p" and len(child) == 0:
            if child.text and child.text.strip():
                parts.append(child.text.strip())
        else:
            parts.append(etree.tostring(child, encoding="unicode").strip())
        if child.tail and child.tail.strip():
            parts.append(child.tail.strip())
    return "\n".join(p for p in parts if p)


def parse_homebrew_xml_to_specs(xml_text: str) -> list[dict]:
    """Parse an Aurora <elements> XML string into editable spec dictionaries."""
    txt = (xml_text or "").strip()
    if not txt:
        return []
    repo = ContentRepository()
    parser = etree.XMLParser(recover=True, remove_comments=True)
    try:
        root = etree.fromstring(txt.encode("utf-8"), parser=parser)
    except Exception:
        return []
    if root is None:
        return []

    specs: list[dict] = []
    for node in root.findall("element"):
        el = repo._parse_element(node)
        if el is None:
            continue
        sheet_node = node.find("sheet")
        sheet_action = (sheet_node.get("action") or "").strip() if sheet_node is not None else el.sheet_action
        sheet_usage = (sheet_node.get("usage") or "").strip() if sheet_node is not None else el.sheet_usage
        desc_text = _extract_description_text(node)
        if not desc_text and el.description_html:
            desc_text = re.sub(r"</?(?:p|description)>", "\n", el.description_html).strip()

        specs.append(
            {
                "id": el.id,
                "name": el.name,
                "type": el.type,
                "source": el.source or "Homebrew",
                "supports": ", ".join(el.supports),
                "description": desc_text,
                "sheet_description": re.sub(r"</?(?:p|description)>", "\n", el.sheet_description or "").strip(),
                "sheet_action": sheet_action,
                "sheet_usage": sheet_usage,
                "setters": dict(el.setters),
                "grants": [
                    {
                        "type": g.type,
                        "id": g.id,
                        "level": g.level,
                        "requirements": g.requirements,
                    }
                    for g in el.grant_rules
                ],
                "stats": [
                    {
                        "name": s.name,
                        "value": s.value,
                        "bonus": s.bonus,
                        "level": s.level,
                        "maximum": s.maximum,
                    }
                    for s in el.stat_rules
                ],
                "selects": [
                    {
                        "type": s.type,
                        "name": s.name,
                        "supports": s.supports,
                        "number": s.number,
                        "level": s.level,
                    }
                    for s in el.select_rules
                ],
            }
        )
    return specs


def parse_homebrew_file_to_specs(xml_path: Path) -> list[dict]:
    """Load an existing homebrew XML file back into editable spec dicts."""
    xml_path = Path(xml_path)
    if not xml_path.is_file():
        return []
    return parse_homebrew_xml_to_specs(xml_path.read_text(encoding="utf-8"))


def render_homebrew_preview_html(spec: dict, theme: str = "dark") -> str:
    """Render a clean Aurora-styled HTML preview card for a single homebrew element spec."""
    is_light = str(theme).lower() == "light"
    fg = "#1f1f1f" if is_light else "#eef0f3"
    muted = "#5f6368" if is_light else "#9aa0a6"
    card_bg = "#ffffff" if is_light else "#1d1f24"
    elev_bg = "#f1f3f4" if is_light else "#24262c"
    border = "#dadce0" if is_light else "#2c2f36"
    accent = "#0f766e" if is_light else "#34d399"
    badge_bg = "#e6f4f1" if is_light else "#162a24"

    etype = str(spec.get("type") or "Feat").strip()
    name = str(spec.get("name") or "Custom Element").strip() or "Custom Element"
    source = str(spec.get("source") or "Homebrew").strip() or "Homebrew"
    eid = str(spec.get("id") or "").strip() or make_homebrew_id(etype, name, source)
    supports = str(spec.get("supports") or "").strip()

    setters = spec.get("setters") or {}
    setter_pills = "".join(
        f"<span style='display:inline-block; background:{elev_bg}; border:1px solid {border}; "
        f"border-radius:4px; padding:2px 7px; margin:2px 4px 2px 0; font-size:8.8pt;'>"
        f"<b style='color:{muted};'>{html.escape(str(k))}:</b> {html.escape(str(v[0] if isinstance(v, tuple) else v))}</span>"
        for k, v in setters.items()
        if str(v[0] if isinstance(v, tuple) else v).strip() != ""
    )

    desc_raw = str(spec.get("description") or "").strip()
    if "<" in desc_raw and ">" in desc_raw:
        desc_html = desc_raw
    elif desc_raw:
        desc_html = "".join(
            f"<p>{html.escape(line.strip())}</p>" for line in desc_raw.splitlines() if line.strip()
        )
    else:
        desc_html = f"<p style='color:{muted};'>No description yet.</p>"

    sheet_action = str(spec.get("sheet_action") or "").strip()
    sheet_usage = str(spec.get("sheet_usage") or "").strip()
    sheet_desc = str(spec.get("sheet_description") or "").strip()
    sheet_block = ""
    if sheet_action or sheet_usage or sheet_desc:
        meta = " • ".join(p for p in (sheet_action, sheet_usage) if p)
        sheet_block = (
            f"<div style='background:{elev_bg}; border:1px solid {border}; border-radius:6px; padding:8px 10px; margin-top:10px;'>"
            f"<b style='color:{accent};'>Character Sheet Card</b>"
            + (f" <span style='color:{muted};'>({html.escape(meta)})</span>" if meta else "")
            + (f"<div style='margin-top:4px;'>{html.escape(sheet_desc)}</div>" if sheet_desc else "")
            + "</div>"
        )

    rule_lines: list[str] = []
    for st in spec.get("stats") or []:
        if isinstance(st, dict) and st.get("name") and st.get("value"):
            lvl = f" (Lv {st['level']})" if str(st.get("level", "")).isdigit() and int(st["level"]) > 1 else ""
            rule_lines.append(f"<li><b>Stat:</b> <code>{html.escape(str(st['name']))}</code> = <b>{html.escape(str(st['value']))}</b>{lvl}</li>")
    for gr in spec.get("grants") or []:
        if isinstance(gr, dict) and gr.get("id"):
            lvl = f" (Lv {gr['level']})" if str(gr.get("level", "")).isdigit() and int(gr["level"]) > 1 else ""
            rule_lines.append(f"<li><b>Grant [{html.escape(str(gr.get('type', 'Feat')))}]:</b> <code>{html.escape(str(gr['id']))}</code>{lvl}</li>")
    for sl in spec.get("selects") or []:
        if isinstance(sl, dict) and sl.get("type"):
            cnt = f" ×{sl['number']}" if str(sl.get("number", "")).isdigit() and int(sl["number"]) > 1 else ""
            sup = f" ({html.escape(str(sl['supports']))})" if sl.get("supports") else ""
            rule_lines.append(f"<li><b>Select [{html.escape(str(sl['type']))}]{cnt}:</b> {html.escape(str(sl.get('name') or sl['type']))}{sup}</li>")

    rules_block = (
        f"<h4 style='color:{accent}; margin:12px 0 4px 0;'>Rules</h4><ul style='margin:0; padding-left:18px;'>{''.join(rule_lines)}</ul>"
        if rule_lines
        else ""
    )

    return f"""
    <html>
    <body style='font-family:sans-serif; font-size:9.8pt; color:{fg};'>
      <div style='background:{card_bg}; border:1px solid {border}; border-radius:8px; padding:12px 14px;'>
        <div style='margin-bottom:6px;'>
          <span style='background:{badge_bg}; color:{accent}; border:1px solid {border}; border-radius:4px; padding:2px 8px; font-size:8.5pt; font-weight:bold;'>{html.escape(etype)}</span>
          <span style='color:{muted}; font-size:8.8pt; margin-left:8px;'>{html.escape(source)}</span>
        </div>
        <h2 style='margin:4px 0 2px 0;'>{html.escape(name)}</h2>
        <div style='color:{muted}; font-family:monospace; font-size:8.4pt;'>{html.escape(eid)}</div>
        {f"<div style='margin-top:4px; color:{accent}; font-size:9pt;'><b>Supports:</b> {html.escape(supports)}</div>" if supports else ""}
        {f"<div style='margin-top:8px;'>{setter_pills}</div>" if setter_pills else ""}
        <hr style='border:none; border-top:1px solid {border}; margin:10px 0;'/>
        {desc_html}
        {sheet_block}
        {rules_block}
      </div>
    </body>
    </html>
    """


def element_to_homebrew_spec(el: Element, source: str = "Homebrew") -> dict:
    """Convert any loaded ContentRepository Element into a fresh Homebrew spec dict."""
    clone_name = f"{el.name} (Copy)"
    clean_source = (source or "Homebrew").strip() or "Homebrew"
    new_id = make_homebrew_id(el.type, clone_name, clean_source)
    setters = {str(k): str(v) for k, v in (el.setters or {}).items()}
    stats = [
        {
            "name": st.name,
            "value": st.value,
            "bonus": st.bonus,
            "level": st.level,
            "maximum": st.maximum,
        }
        for st in (el.stat_rules or [])
    ]
    grants = [
        {
            "type": gr.type,
            "id": gr.id,
            "level": gr.level,
            "requirements": gr.requirements,
        }
        for gr in (el.grant_rules or [])
    ]
    selects = [
        {
            "type": sl.type,
            "name": sl.name,
            "supports": sl.supports,
            "number": sl.number,
            "level": sl.level,
        }
        for sl in (el.select_rules or [])
    ]
    return {
        "type": el.type if el.type in HOMEBREW_ELEMENT_TYPES else "Feat",
        "name": clone_name,
        "source": clean_source,
        "id": new_id,
        "supports": ", ".join(el.supports or []),
        "description": el.description_html or "",
        "sheet_action": el.sheet_action or "",
        "sheet_usage": el.sheet_usage or "",
        "sheet_description": el.sheet_description or "",
        "setters": setters,
        "stats": stats,
        "grants": grants,
        "selects": selects,
    }
