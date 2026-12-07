"""Load and index Aurora Builder XML element files."""

from __future__ import annotations

import concurrent.futures
import functools
import gc
import hashlib
import html
import os
import pickle
import re
import tempfile
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from lxml import etree

from .models import (
    DuplicateEntry,
    Element,
    GrantRule,
    MulticlassInfo,
    SelectRule,
    SpellcastingInfo,
    StatRule,
)
from .paths import get_cache_dir

_CACHE_SCHEMA_VERSION = 7
_MIN_FILES_FOR_DEFAULT_CACHE = 20
_PARALLEL_PARSE_THRESHOLD = 16

_RE_2024_TOKEN = re.compile(r"(?:^|[^0-9])2024(?:$|[^0-9])")
_RE_X_SOURCE_TOKEN = re.compile(
    r"(?:^|[^a-z0-9])(xphb|xdmg|xmm|efa|phb24|phb'24|phb\s*'?\s*24|dmg24|mm24|onednd)(?:$|[^a-z0-9])"
)
_EDITION_SUFFIX_RE = re.compile(
    r"\s*[\(\[]\s*(?:2024|5\.5e|5\.5|2014|5e|xphb|xdmg|xmm|revised)\s*[\)\]]\s*$",
    re.IGNORECASE,
)


def canonical_edition_name(name: str) -> str:
    """Return a normalized lowercase element name stripped of trailing edition tags."""
    cleaned = _EDITION_SUFFIX_RE.sub("", (name or "").strip())
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def is_55e_element(el: Element) -> bool:
    """Return True if *el* belongs to D&D 5.5e (2024 Revised / XPHB / XDMG / XMM / EFA)."""
    src = (el.source or "").lower()
    eid = (el.id or "").upper()
    sups = " ".join(el.supports).lower()
    name_low = (el.name or "").lower()
    combined = f"{src} {sups}"

    if (
        "5.5e" in combined
        or "srd 5.2" in combined
        or "one d&d" in combined
        or "forge of the artificer" in combined
        or "(2024)" in name_low
        or "(5.5e)" in name_low
    ):
        return True
    if _RE_2024_TOKEN.search(combined) or _RE_X_SOURCE_TOKEN.search(combined):
        return True

    return (
        "_XPHB_" in eid
        or eid.endswith("_XPHB")
        or "_XDMG_" in eid
        or eid.endswith("_XDMG")
        or "_XMM_" in eid
        or eid.endswith("_XMM")
        or "_EFA_" in eid
        or eid.endswith("_EFA")
        or "_2024_" in eid
        or eid.endswith("_2024")
        or "_55E_" in eid
        or eid.endswith("_55E")
        or "_5_5E_" in eid
        or eid.endswith("_5_5E")
        or "_PHB24_" in eid
        or eid.endswith("_PHB24")
        or "_PHB2024_" in eid
        or eid.endswith("_PHB2024")
    )


def element_edition(el: Element) -> str:
    """Return '5.5e' for 2024/5.5e elements and '5e' otherwise."""
    return "5.5e" if is_55e_element(el) else "5e"


SPELL_SCROLL_ID_PREFIX = "ID_AURORA_SPELL_SCROLL_"

_SPELL_SCROLL_TABLE: dict[int, tuple[str, int, int, int]] = {
    0: ("Common", 13, 5, 30),
    1: ("Common", 13, 5, 50),
    2: ("Uncommon", 13, 5, 200),
    3: ("Uncommon", 15, 7, 300),
    4: ("Rare", 15, 7, 2000),
    5: ("Rare", 17, 9, 3000),
    6: ("Very Rare", 17, 9, 20000),
    7: ("Very Rare", 18, 10, 25000),
    8: ("Very Rare", 18, 10, 30000),
    9: ("Legendary", 19, 11, 100000),
}

_EXISTING_SCROLL_NAME_RE = re.compile(
    r"^spell scroll\s*(?:of\s+|:|\()\s*(.+?)\)?$",
    re.IGNORECASE,
)

_STANDARD_SPELL_CLASSES_LOWER = {
    "artificer",
    "bard",
    "cleric",
    "druid",
    "paladin",
    "ranger",
    "sorcerer",
    "warlock",
    "wizard",
}


def build_spell_scroll_element(spell: Element) -> Element:
    """Synthesize a D&D 5e/5.5e Spell Scroll Magic Item element for *spell*."""
    lvl = max(0, min(9, _parse_int(spell.setters.get("level"), 0)))
    rarity, save_dc, atk_bonus, cost_gp = _SPELL_SCROLL_TABLE[lvl]
    suffix = "st" if lvl == 1 else ("nd" if lvl == 2 else ("rd" if lvl == 3 else "th"))
    lvl_label = "Cantrip" if lvl == 0 else f"{lvl}{suffix}-level"

    supports: list[str] = ["Scroll", "Spell Scroll", "Consumable"]
    seen_low = {s.lower() for s in supports}
    for sup in spell.supports:
        s_clean = sup.strip()
        if s_clean and s_clean.lower() not in seen_low:
            supports.append(s_clean)
            seen_low.add(s_clean.lower())
    if is_55e_element(spell) and "5.5e" not in seen_low:
        supports.append("5.5e")

    school = (spell.setters.get("school") or "").strip()
    cast_time = (spell.setters.get("time") or "").strip()
    sp_range = (spell.setters.get("range") or "").strip()
    duration = (spell.setters.get("duration") or "").strip()
    components = (spell.setters.get("components") or "").strip()
    class_lists = [s.strip() for s in spell.supports if s.strip().lower() in _STANDARD_SPELL_CLASSES_LOWER]

    meta_parts: list[str] = [
        f"<b>Spell Level:</b> {html.escape(lvl_label)}"
        + (f" ({html.escape(school)})" if school else ""),
        f"<b>Save DC:</b> DC {save_dc}",
        f"<b>Spell Attack Bonus:</b> +{atk_bonus}",
    ]
    if cast_time:
        meta_parts.append(f"<b>Casting Time:</b> {html.escape(cast_time)}")
    if sp_range:
        meta_parts.append(f"<b>Range:</b> {html.escape(sp_range)}")
    if components:
        meta_parts.append(f"<b>Components:</b> {html.escape(components)}")
    if duration:
        meta_parts.append(f"<b>Duration:</b> {html.escape(duration)}")
    if class_lists:
        meta_parts.append(f"<b>Spell Lists:</b> {html.escape(', '.join(class_lists))}")

    check_note = (
        f" If the spell is on your class's spell list but of a higher level than you can normally cast, "
        f"you must make an ability check using your spellcasting ability (DC {10 + lvl}) to determine "
        f"whether you cast it successfully."
        if lvl > 0
        else ""
    )
    rules_p = (
        f"<p>A <i>spell scroll</i> bears the words of <b>{html.escape(spell.name)}</b>, written in a "
        f"mystical cipher. If the spell is on your class's spell list, you can read the scroll and cast its "
        f"spell without providing any material components; once cast, the scroll crumbles into dust.{check_note}</p>"
    )
    spell_body = spell.description_html or spell.sheet_description or ""
    body_block = f"<hr/>{spell_body}" if spell_body else ""
    desc_html = (
        f"<p><i>Scroll, {html.escape(rarity)}</i></p>"
        f"<p>{' &nbsp;•&nbsp; '.join(meta_parts)}</p>"
        f"{rules_p}"
        f"{body_block}"
    )

    setters = {
        "category": "Scroll",
        "type": "Scroll",
        "rarity": rarity,
        "consumable": "true",
        "cost": str(cost_gp),
        "currency": "gp",
        "weight": "0",
        "spell_id": spell.id,
        "spell_level": str(lvl),
        "save_dc": str(save_dc),
        "attack_bonus": f"+{atk_bonus}",
    }
    return Element(
        id=f"{SPELL_SCROLL_ID_PREFIX}{spell.id}",
        name=f"Spell Scroll: {spell.name}",
        type="Magic Item",
        source=spell.source,
        supports=supports,
        description_html=desc_html,
        sheet_description=rules_p,
        setters=setters,
    )


def filter_elements_for_ruleset(
    elements: Iterable[Element],
    ruleset: Optional[str],
    superseded_55e_keys: Optional[set[tuple[str, str]]] = None,
) -> list[Element]:
    """Filter *elements* for the active ruleset ('5e' excludes 2024/5.5e; '5.5e' prefers 2024 over same-named 5e)."""
    items = list(elements)
    if not ruleset:
        return items
    rs = str(ruleset).strip()
    if rs == "5e":
        return [el for el in items if not is_55e_element(el)]
    if rs == "5.5e":
        keys_55e = {
            (el.type.lower(), canonical_edition_name(el.name))
            for el in items
            if is_55e_element(el)
        }
        if superseded_55e_keys:
            keys_55e |= superseded_55e_keys
        return [
            el
            for el in items
            if is_55e_element(el) or (el.type.lower(), canonical_edition_name(el.name)) not in keys_55e
        ]
    return items

_EXPR_TOKEN_RE = re.compile(r"\s*(\|\||\||&&|&|\(|\)|,|!|[^|&(),!]+)")

_CHARACTER_FACING_TYPES = {
    "Race",
    "Sub Race",
    "Race Variant",
    "Class",
    "Archetype",
    "Background",
    "Feat",
    "Spell",
    "Weapon",
    "Armor",
    "Magic Item",
    "Item",
    "Deity",
    "Language",
}

_OFFICIAL_SOURCE_KEYWORDS = (
    "player",
    "tasha",
    "xanathar",
    "mordenkainen",
    "volo",
    "sword coast",
    "eberron",
    "fizban",
    "van richten",
    "dungeon master",
    "monster manual",
)


def _source_priority(source: str) -> int:
    sl = (source or "").lower()
    if "system reference document" in sl or "srd" in sl:
        return 1
    if sl.startswith("5e.tools"):
        return 2
    if any(k in sl for k in _OFFICIAL_SOURCE_KEYWORDS):
        return 4
    return 3


def _parse_int(value: Optional[str], default: int = 1) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _inner_html(node: Optional[etree._Element]) -> str:
    if node is None:
        return ""
    if len(node) == 0:
        return (node.text or "").strip()
    parts: list[str] = []
    if node.text:
        parts.append(node.text)
    for child in node:
        parts.append(etree.tostring(child, encoding="unicode"))
    return "".join(parts).strip()


def _scan_xml_files(directory: Path) -> list[tuple[str, int, int]]:
    """Return sorted (path, mtime_ns, size) tuples for all *.xml files under directory."""
    entries: list[tuple[str, int, int]] = []
    stack = [str(directory)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.name.endswith(".xml") and entry.is_file(follow_symlinks=False):
                        try:
                            st = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        entries.append((entry.path, st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    entries.sort(key=lambda item: item[0])
    return entries


def _directory_cache_path(directory: Path, cache_dir: Optional[Path] = None) -> Path:
    base = Path(cache_dir) if cache_dir is not None else (get_cache_dir() / "xml_index")
    digest = hashlib.sha256(str(directory.resolve()).encode("utf-8", errors="replace")).hexdigest()[:24]
    return base / f"{digest}.pkl"


def _snapshot_cache_path(directories: list[Path], cache_dir: Optional[Path] = None) -> Path:
    base = Path(cache_dir) if cache_dir is not None else (get_cache_dir() / "xml_index")
    joined = "\n".join(str(Path(d).resolve()) for d in directories)
    digest = hashlib.sha256(joined.encode("utf-8", errors="replace")).hexdigest()[:24]
    return base / f"snap_{digest}.pkl"


def _pickle_load_fast(path: Path) -> Any:
    gc_was_enabled = gc.isenabled()
    if gc_was_enabled:
        gc.disable()
    try:
        with path.open("rb") as fh:
            return pickle.load(fh)
    finally:
        if gc_was_enabled:
            gc.enable()


def _atomic_pickle_dump(path: Path, payload: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"{path.stem}.",
            suffix=".tmp",
            dir=str(path.parent),
        )
        try:
            with os.fdopen(fd, "wb") as fh:
                pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    except OSError:
        pass


@functools.lru_cache(maxsize=1024)
def _compile_boolean_expr(expr: str) -> Any:
    """Compile an Aurora boolean expression into a cached AST tuple."""
    tokens = [t.strip() for t in _EXPR_TOKEN_RE.findall(expr) if t.strip()]
    if not tokens:
        return ("CONST", True)

    pos = 0

    def peek() -> Optional[str]:
        return tokens[pos] if pos < len(tokens) else None

    def consume() -> str:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def parse_or() -> Any:
        node = parse_and()
        while peek() in ("||", "|"):
            consume()
            rhs = parse_and()
            node = ("OR", node, rhs)
        return node

    def parse_and() -> Any:
        node = parse_not()
        while peek() in (",", "&&", "&"):
            consume()
            rhs = parse_not()
            node = ("AND", node, rhs)
        return node

    def parse_not() -> Any:
        if peek() == "!":
            consume()
            return ("NOT", parse_not())
        return parse_primary()

    def parse_primary() -> Any:
        tok = peek()
        if tok is None:
            return ("CONST", True)
        if tok == "(":
            consume()
            node = parse_or()
            if peek() == ")":
                consume()
            return node
        if tok in (")", ",", "&&", "&", "||", "|"):
            return ("CONST", True)
        consume()
        return ("TERM", tok)

    return parse_or()


def _eval_ast(node: Any, predicate: Callable[[str], bool]) -> bool:
    kind = node[0]
    if kind == "CONST":
        return node[1]
    if kind == "TERM":
        return predicate(node[1])
    if kind == "NOT":
        return not _eval_ast(node[1], predicate)
    if kind == "AND":
        return _eval_ast(node[1], predicate) and _eval_ast(node[2], predicate)
    if kind == "OR":
        return _eval_ast(node[1], predicate) or _eval_ast(node[2], predicate)
    return True


def evaluate_boolean_expr(expr: str, predicate: Callable[[str], bool]) -> bool:
    """Evaluate Aurora boolean expressions supporting ',', '&&', '||', '!', and '()'."""
    expr = (expr or "").strip()
    if not expr:
        return True
    ast = _compile_boolean_expr(expr)
    return _eval_ast(ast, predicate)


class ContentRepository:
    """Repository of parsed Aurora <element> definitions."""

    def __init__(self) -> None:
        self.by_id: dict[str, Element] = {}
        self.by_type: dict[str, list[Element]] = defaultdict(list)
        self.loaded_dirs: list[Path] = []
        self.file_count: int = 0
        self.duplicates: list[DuplicateEntry] = []
        self.source_files: dict[str, Path] = {}
        self._by_type_name: dict[tuple, Element] = {}
        self._type_by_id: dict[str, dict[str, Element]] = defaultdict(dict)
        self._keys_55e: set[tuple[str, str]] = set()
        self._search_blobs: dict[str, str] = {}
        self._support_tokens: dict[str, frozenset[str]] = {}
        self._match_cache: dict[tuple[str, str, str], tuple[Element, ...]] = {}
        self._pending_appends: list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]] = []

    def clear(self) -> None:
        self.by_id.clear()
        self.by_type.clear()
        self.loaded_dirs.clear()
        self.file_count = 0
        self.duplicates.clear()
        self.source_files.clear()
        self._by_type_name.clear()
        self._type_by_id.clear()
        self._keys_55e.clear()
        self._search_blobs.clear()
        self._support_tokens.clear()
        self._match_cache.clear()
        self._pending_appends.clear()

    def duplicate_summary(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for d in self.duplicates:
            counts[d.element_type] += 1
        return dict(sorted(counts.items()))

    def _sync_type_lists_and_caches(self, affected_types: Optional[Iterable[str]] = None) -> None:
        types_to_sync = affected_types if affected_types is not None else list(self._type_by_id.keys())
        for etype in types_to_sync:
            elems = list(self._type_by_id.get(etype, {}).values())
            elems.sort(key=lambda e: (e.name.lower(), e.id))
            self.by_type[etype] = elems
        if affected_types is None or "Spell" in types_to_sync:
            self._inherit_55e_spell_class_tags()
            self._generate_spell_scrolls()
        self._keys_55e = {
            (el.type.lower(), canonical_edition_name(el.name))
            for elems in self.by_type.values()
            for el in elems
            if is_55e_element(el)
        }
        self._match_cache.clear()

    def _inherit_55e_spell_class_tags(self) -> None:
        """Copy missing class support tags from 5e spells onto same-named 5.5e spells."""
        spell_classes_canon = {
            "artificer": "Artificer",
            "bard": "Bard",
            "cleric": "Cleric",
            "druid": "Druid",
            "paladin": "Paladin",
            "ranger": "Ranger",
            "sorcerer": "Sorcerer",
            "warlock": "Warlock",
            "wizard": "Wizard",
        }
        spells = self.by_type.get("Spell", [])
        if not spells:
            return
        tags_by_name: dict[str, list[str]] = {}
        for sp in spells:
            if is_55e_element(sp):
                continue
            cname = canonical_edition_name(sp.name)
            if not cname:
                continue
            bucket = tags_by_name.setdefault(cname, [])
            seen_low = {t.lower() for t in bucket}
            for sup in sp.supports:
                sl = sup.strip().lower()
                if sl in spell_classes_canon and sl not in seen_low:
                    bucket.append(spell_classes_canon[sl])
                    seen_low.add(sl)

        for sp in spells:
            if not is_55e_element(sp):
                continue
            existing_low = {s.strip().lower() for s in sp.supports if s.strip()}
            if existing_low & set(spell_classes_canon.keys()):
                continue
            inherited = tags_by_name.get(canonical_edition_name(sp.name))
            if not inherited:
                continue
            for tag in inherited:
                if tag.lower() not in existing_low:
                    sp.supports.append(tag)
                    existing_low.add(tag.lower())
            self._index_element_metadata(sp)

    def _generate_spell_scrolls(self) -> None:
        """Synthesize a Spell Scroll Magic Item for every loaded Spell without duplicating existing ones."""
        spells_by_id = self._type_by_id.get("Spell", {})
        magic_items = self._type_by_id["Magic Item"]

        stale_ids = [
            eid
            for eid in list(magic_items.keys())
            if eid.startswith(SPELL_SCROLL_ID_PREFIX)
            and eid[len(SPELL_SCROLL_ID_PREFIX) :] not in spells_by_id
        ]
        for stale_id in stale_ids:
            magic_items.pop(stale_id, None)
            self.by_id.pop(stale_id, None)
            self._search_blobs.pop(stale_id, None)
            self._support_tokens.pop(stale_id, None)

        existing_scroll_keys: set[tuple[bool, str]] = set()
        for el in magic_items.values():
            if el.id.startswith(SPELL_SCROLL_ID_PREFIX):
                continue
            m = _EXISTING_SCROLL_NAME_RE.match((el.name or "").strip())
            if m:
                existing_scroll_keys.add((is_55e_element(el), canonical_edition_name(m.group(1))))

        for sp in self.by_type.get("Spell", []):
            key = (is_55e_element(sp), canonical_edition_name(sp.name))
            synth_id = f"{SPELL_SCROLL_ID_PREFIX}{sp.id}"
            if key in existing_scroll_keys:
                if synth_id in magic_items:
                    magic_items.pop(synth_id, None)
                    self.by_id.pop(synth_id, None)
                    self._search_blobs.pop(synth_id, None)
                    self._support_tokens.pop(synth_id, None)
                continue
            scroll_el = build_spell_scroll_element(sp)
            self.by_id[scroll_el.id] = scroll_el
            magic_items[scroll_el.id] = scroll_el
            self._index_element_metadata(scroll_el)

        elems = list(magic_items.values())
        elems.sort(key=lambda e: (e.name.lower(), e.id))
        self.by_type["Magic Item"] = elems

    @staticmethod
    def _compute_element_metadata(el: Element) -> tuple[str, frozenset[str]]:
        blob = f"{el.name}\n{el.id}\n{el.source}\n{' '.join(el.supports)}".lower()
        tokens = {
            el.id.lower(),
            el.name.lower(),
            el.type.lower(),
            el.source.lower(),
            *(s.lower() for s in el.supports),
        }
        if el.type == "Spell":
            lvl = el.setters.get("level", "").strip().lower()
            if lvl:
                tokens.add(lvl)
            school = el.setters.get("school", "").strip().lower()
            if school:
                tokens.add(school)
            if el.setters.get("isRitual", "").strip().lower() == "true":
                tokens.add("ritual")
        return blob, frozenset(tokens)

    def _index_element_metadata(
        self,
        el: Element,
        precomputed: Optional[tuple[str, frozenset[str]]] = None,
    ) -> None:
        if precomputed is not None:
            self._search_blobs[el.id], self._support_tokens[el.id] = precomputed
            return
        blob, tokens = self._compute_element_metadata(el)
        self._search_blobs[el.id] = blob
        self._support_tokens[el.id] = tokens

    def load_directory(
        self,
        directory: Path,
        *,
        use_cache: bool = True,
        cache_dir: Optional[Path] = None,
        _defer_finalize: bool = False,
    ) -> int:
        directory = Path(directory)
        if not directory.is_dir():
            return 0
        if directory not in self.loaded_dirs:
            self.loaded_dirs.append(directory)

        fingerprint = _scan_xml_files(directory)
        if not fingerprint:
            return 0

        records: Optional[
            list[
                tuple[
                    str,
                    list[Element],
                    list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
                    dict[str, tuple[str, frozenset[str]]],
                ]
            ]
        ] = None
        cache_path = _directory_cache_path(directory, cache_dir) if use_cache else None
        if cache_path is not None and cache_path.is_file():
            try:
                payload = _pickle_load_fast(cache_path)
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == _CACHE_SCHEMA_VERSION
                    and payload.get("fingerprint") == fingerprint
                    and isinstance(payload.get("records"), list)
                ):
                    records = payload["records"]
            except Exception:
                records = None

        count = 0
        if records is not None:
            for file_str, elements, appends, meta_map in records:
                loaded = self._register_parsed_file(
                    Path(file_str),
                    elements,
                    appends,
                    precomputed_meta=meta_map,
                )
                if loaded > 0:
                    self.file_count += 1
                    count += loaded
        else:
            should_write = (
                cache_path is not None
                and (cache_dir is not None or len(fingerprint) >= _MIN_FILES_FOR_DEFAULT_CACHE)
            )
            parsed_pairs: list[
                tuple[
                    str,
                    list[Element],
                    list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
                ]
            ]
            if len(fingerprint) >= _PARALLEL_PARSE_THRESHOLD:
                tls = threading.local()

                def _parse_worker(file_str_arg: str) -> tuple[
                    str,
                    list[Element],
                    list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
                ]:
                    p = getattr(tls, "parser", None)
                    if p is None:
                        p = etree.XMLParser(recover=True, remove_comments=True)
                        tls.parser = p
                    elems, apps = self._parse_file_records(Path(file_str_arg), p)
                    return file_str_arg, elems, apps

                max_workers = min(8, max(2, os.cpu_count() or 4))
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                    parsed_pairs = list(
                        pool.map(_parse_worker, (fs for fs, _mt, _sz in fingerprint))
                    )
            else:
                parser = etree.XMLParser(recover=True, remove_comments=True)
                parsed_pairs = []
                for file_str, _mtime_ns, _size in fingerprint:
                    elems, apps = self._parse_file_records(Path(file_str), parser)
                    parsed_pairs.append((file_str, elems, apps))

            parsed_records: list[
                tuple[
                    str,
                    list[Element],
                    list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
                    dict[str, tuple[str, frozenset[str]]],
                ]
            ] = []
            for file_str, elements, appends in parsed_pairs:
                xml_path = Path(file_str)
                meta_map = (
                    {el.id: self._compute_element_metadata(el) for el in elements}
                    if should_write
                    else {}
                )
                if should_write:
                    parsed_records.append((file_str, elements, appends, meta_map))
                loaded = self._register_parsed_file(
                    xml_path,
                    elements,
                    appends,
                    precomputed_meta=meta_map if should_write else None,
                )
                if loaded > 0:
                    self.file_count += 1
                    count += loaded

            if should_write and cache_path is not None:
                _atomic_pickle_dump(
                    cache_path,
                    {
                        "version": _CACHE_SCHEMA_VERSION,
                        "fingerprint": fingerprint,
                        "records": parsed_records,
                    },
                )

        if not _defer_finalize:
            self._apply_pending_appends()
            self._sync_type_lists_and_caches()
        return count

    def load_directories(
        self,
        directories: Iterable[Path],
        *,
        use_cache: bool = True,
        cache_dir: Optional[Path] = None,
    ) -> int:
        valid_dirs: list[Path] = []
        seen_resolved: set[Path] = set()
        for raw_d in directories:
            d = Path(raw_d)
            if not d.is_dir():
                continue
            try:
                res = d.resolve()
            except OSError:
                res = d
            if res in seen_resolved:
                continue
            seen_resolved.add(res)
            valid_dirs.append(d)

        if not valid_dirs:
            return 0

        is_clean = not self.by_id and not self.loaded_dirs and not self._pending_appends
        if use_cache and is_clean:
            combined_fp = [
                (str(d.resolve()), _scan_xml_files(d))
                for d in valid_dirs
            ]
            total_files = sum(len(fp) for _, fp in combined_fp)
            if total_files == 0:
                return 0
            snap_path = _snapshot_cache_path(valid_dirs, cache_dir)
            if snap_path.is_file():
                try:
                    payload = _pickle_load_fast(snap_path)
                    if (
                        isinstance(payload, dict)
                        and payload.get("version") == _CACHE_SCHEMA_VERSION
                        and payload.get("fingerprint") == combined_fp
                    ):
                        self.by_id = payload["by_id"]
                        self.by_type = defaultdict(list, payload["by_type"])
                        self.loaded_dirs = [Path(p) for p in payload["loaded_dirs"]]
                        self.file_count = int(payload["file_count"])
                        self.duplicates = payload["duplicates"]
                        self.source_files = {k: Path(v) for k, v in payload["source_files"].items()}
                        self._by_type_name = payload["by_type_name"]
                        self._type_by_id = defaultdict(dict, payload["type_by_id"])
                        self._keys_55e = set(payload.get("keys_55e", ()))
                        self._search_blobs = payload["search_blobs"]
                        self._support_tokens = payload["support_tokens"]
                        self._pending_appends = payload["pending_appends"]
                        self._match_cache.clear()
                        return int(payload.get("loaded_count", len(self.by_id)))
                except Exception:
                    self.clear()

            total = 0
            for d in valid_dirs:
                total += self.load_directory(
                    d,
                    use_cache=True,
                    cache_dir=cache_dir,
                    _defer_finalize=True,
                )
            self._apply_pending_appends()
            self._sync_type_lists_and_caches()

            if cache_dir is not None or total_files >= _MIN_FILES_FOR_DEFAULT_CACHE:
                _atomic_pickle_dump(
                    snap_path,
                    {
                        "version": _CACHE_SCHEMA_VERSION,
                        "fingerprint": combined_fp,
                        "loaded_count": total,
                        "by_id": self.by_id,
                        "by_type": dict(self.by_type),
                        "loaded_dirs": [str(p) for p in self.loaded_dirs],
                        "file_count": self.file_count,
                        "duplicates": self.duplicates,
                        "source_files": {k: str(v) for k, v in self.source_files.items()},
                        "by_type_name": self._by_type_name,
                        "type_by_id": {k: dict(v) for k, v in self._type_by_id.items()},
                        "keys_55e": self._keys_55e,
                        "search_blobs": self._search_blobs,
                        "support_tokens": self._support_tokens,
                        "pending_appends": self._pending_appends,
                    },
                )
            return total

        total = 0
        for d in valid_dirs:
            total += self.load_directory(
                d,
                use_cache=use_cache,
                cache_dir=cache_dir,
                _defer_finalize=True,
            )
        self._apply_pending_appends()
        self._sync_type_lists_and_caches()
        return total

    def _parse_file_records(
        self,
        path: Path,
        parser: etree.XMLParser,
    ) -> tuple[
        list[Element],
        list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
    ]:
        try:
            tree = etree.parse(str(path), parser)
        except Exception:
            return [], []
        root = tree.getroot()
        if root is None or root.tag != "elements":
            return [], []

        appends: list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]] = []
        for app_node in root.findall("append"):
            target_id = (app_node.get("id") or "").strip()
            if not target_id:
                continue
            sup_txt = (app_node.findtext("supports") or "").strip()
            extra_sups = [s.strip() for s in sup_txt.split(",") if s.strip()]
            g_rules, s_rules, st_rules = self._parse_rules(app_node.find("rules"))
            if extra_sups or g_rules or s_rules or st_rules:
                appends.append((target_id, extra_sups, g_rules, s_rules, st_rules))

        elements: list[Element] = []
        for node in root.findall("element"):
            el = self._parse_element(node)
            if el is not None:
                elements.append(el)
        return elements, appends

    def _register_parsed_file(
        self,
        path: Path,
        elements: list[Element],
        appends: list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]],
        precomputed_meta: Optional[dict[str, tuple[str, frozenset[str]]]] = None,
    ) -> int:
        added = 0
        if appends:
            self._pending_appends.extend(appends)
            added += len(appends)

        for el in elements:
            meta = precomputed_meta.get(el.id) if precomputed_meta else None
            if el.id in self.by_id:
                old = self.by_id[el.id]
                new_prio = _source_priority(el.source)
                old_prio = _source_priority(old.source)
                if new_prio >= old_prio:
                    self.duplicates.append(
                        DuplicateEntry(
                            kind="id",
                            element_id=el.id,
                            name=el.name,
                            element_type=el.type,
                            kept_source=el.source,
                            duplicate_source=old.source,
                            file_path=str(path),
                        )
                    )
                    self._type_by_id[old.type].pop(old.id, None)
                    self.by_id[el.id] = el
                    self.source_files[el.id] = path
                    self._index_element_metadata(el, meta)
                    self._register_in_type_list(el, path)
                else:
                    self.duplicates.append(
                        DuplicateEntry(
                            kind="id",
                            element_id=el.id,
                            name=el.name,
                            element_type=el.type,
                            kept_source=old.source,
                            duplicate_source=el.source,
                            file_path=str(path),
                        )
                    )
                added += 1
                continue

            self.by_id[el.id] = el
            self.source_files[el.id] = path
            self._index_element_metadata(el, meta)
            self._register_in_type_list(el, path)
            added += 1
        return added

    def _load_file(self, path: Path, parser: etree.XMLParser) -> int:
        elements, appends = self._parse_file_records(path, parser)
        return self._register_parsed_file(path, elements, appends)

    def _apply_pending_appends(self) -> None:
        """Apply Aurora <append id='...'> extensions to loaded elements."""
        if not self._pending_appends:
            return
        remaining: list[tuple[str, list[str], list[GrantRule], list[SelectRule], list[StatRule]]] = []
        for target_id, extra_sups, g_rules, s_rules, st_rules in self._pending_appends:
            el = self.by_id.get(target_id)
            if el is None:
                remaining.append((target_id, extra_sups, g_rules, s_rules, st_rules))
                continue
            existing_sups = {s.lower() for s in el.supports}
            for sup in extra_sups:
                if sup.lower() not in existing_sups:
                    el.supports.append(sup)
                    existing_sups.add(sup.lower())
            el.grant_rules.extend(g_rules)
            el.select_rules.extend(s_rules)
            el.stat_rules.extend(st_rules)
            self._index_element_metadata(el)
        self._pending_appends = remaining

    def _register_in_type_list(self, el: Element, path: Path) -> None:
        if el.type not in _CHARACTER_FACING_TYPES:
            self._type_by_id[el.type][el.id] = el
            return

        tn_key = (el.type.lower(), el.name.lower(), element_edition(el))
        existing = self._by_type_name.get(tn_key)
        if existing is None or existing.id == el.id:
            if existing is not None:
                self._type_by_id[existing.type].pop(existing.id, None)
            self._type_by_id[el.type][el.id] = el
            self._by_type_name[tn_key] = el
            return

        new_prio = _source_priority(el.source)
        old_prio = _source_priority(existing.source)
        if new_prio > old_prio:
            self.duplicates.append(
                DuplicateEntry(
                    kind="name",
                    element_id=el.id,
                    name=el.name,
                    element_type=el.type,
                    kept_source=el.source,
                    duplicate_source=existing.source,
                    file_path=str(path),
                )
            )
            self._type_by_id[existing.type].pop(existing.id, None)
            self._type_by_id[el.type][el.id] = el
            self._by_type_name[tn_key] = el
        else:
            self.duplicates.append(
                DuplicateEntry(
                    kind="name",
                    element_id=el.id,
                    name=el.name,
                    element_type=el.type,
                    kept_source=existing.source,
                    duplicate_source=el.source,
                    file_path=str(path),
                )
            )

    @staticmethod
    def _parse_rules(
        rules_node: Optional[etree._Element],
    ) -> tuple[list[GrantRule], list[SelectRule], list[StatRule]]:
        grant_rules: list[GrantRule] = []
        select_rules: list[SelectRule] = []
        stat_rules: list[StatRule] = []

        if rules_node is None:
            return grant_rules, select_rules, stat_rules

        for r in rules_node:
            if r.tag == "grant":
                gid = (r.get("id") or "").strip()
                gtype = (r.get("type") or "").strip()
                if gid:
                    is_prep = (
                        (r.get("prepared") or "").strip().lower() == "true"
                        or (r.get("always-prepared") or "").strip().lower() == "true"
                    )
                    grant_rules.append(
                        GrantRule(
                            type=gtype,
                            id=gid,
                            level=_parse_int(r.get("level"), 1),
                            requirements=(r.get("requirements") or "").strip(),
                            prepared=is_prep,
                            spellcasting=(r.get("spellcasting") or "").strip(),
                        )
                    )
            elif r.tag == "select":
                stype = (r.get("type") or "").strip()
                sname = (r.get("name") or stype).strip()
                items: list[tuple[str, str]] = []
                for item_node in r.findall("item"):
                    iid = (item_node.get("id") or "").strip()
                    itext = (item_node.text or "").strip()
                    if iid or itext:
                        items.append((iid or itext, itext or iid))
                is_sel_prep = (
                    (r.get("prepared") or "").strip().lower() == "true"
                    or (r.get("always-prepared") or "").strip().lower() == "true"
                )
                select_rules.append(
                    SelectRule(
                        type=stype,
                        name=sname,
                        number=max(1, _parse_int(r.get("number"), 1)),
                        supports=(r.get("supports") or "").strip(),
                        level=_parse_int(r.get("level"), 1),
                        requirements=(r.get("requirements") or "").strip(),
                        optional=(r.get("optional") or "").lower() == "true",
                        items=items,
                        default=(r.get("default") or "").strip(),
                        prepared=is_sel_prep,
                    )
                )
            elif r.tag == "stat":
                st_name = (r.get("name") or "").strip()
                st_val = (r.get("value") or "").strip()
                if st_name and st_val:
                    stat_rules.append(
                        StatRule(
                            name=st_name,
                            value=st_val,
                            bonus=(r.get("bonus") or "").strip(),
                            level=_parse_int(r.get("level"), 1),
                            requirements=(r.get("requirements") or "").strip(),
                            equipped=(r.get("equipped") or "").strip(),
                            inline=(r.get("inline") or "").strip().lower() == "true",
                            maximum=(r.get("maximum") or "").strip(),
                            minimum=(r.get("minimum") or "").strip(),
                            alt=(r.get("alt") or "").strip(),
                        )
                    )
        return grant_rules, select_rules, stat_rules

    def _parse_element(self, node: etree._Element) -> Optional[Element]:
        el_id = (node.get("id") or "").strip()
        name = (node.get("name") or "").strip()
        el_type = (node.get("type") or "").strip()
        if not el_id or not name or not el_type:
            return None

        source = (node.get("source") or "").strip()
        supports_text = (node.findtext("supports") or "").strip()
        supports = [s.strip() for s in supports_text.split(",") if s.strip()]

        description_html = _inner_html(node.find("description"))

        sheet_node = node.find("sheet")
        sheet_desc = ""
        sheet_action = ""
        sheet_usage = ""
        sheet_alt = ""
        sheet_descriptions: list[tuple[int, str]] = []
        if sheet_node is not None:
            sheet_action = (sheet_node.get("action") or "").strip()
            sheet_usage = (sheet_node.get("usage") or "").strip()
            sheet_alt = (sheet_node.get("alt") or "").strip()
            desc_children = sheet_node.findall("description")
            if desc_children:
                for dnode in desc_children:
                    dlvl = _parse_int(dnode.get("level"), 1)
                    dhtml = _inner_html(dnode)
                    if dhtml:
                        sheet_descriptions.append((dlvl, dhtml))
                sheet_descriptions.sort(key=lambda pair: pair[0])
                sheet_desc = sheet_descriptions[0][1] if sheet_descriptions else ""
            else:
                sheet_desc = _inner_html(sheet_node)
                if sheet_desc:
                    sheet_descriptions.append((1, sheet_desc))

        setters: dict[str, str] = {}
        setters_node = node.find("setters")
        if setters_node is not None:
            for s in setters_node.findall("set"):
                sname = (s.get("name") or "").strip()
                if sname:
                    setters[sname] = (s.text or "").strip()
                    if sname == "cost" and s.get("currency"):
                        setters["currency"] = s.get("currency", "")
                    if sname == "weight" and s.get("lb"):
                        setters["weight_lb"] = s.get("lb", "")
                    if sname == "damage" and s.get("type"):
                        setters["damage_type"] = s.get("type", "")

        grant_rules, select_rules, stat_rules = self._parse_rules(node.find("rules"))

        spellcasting: Optional[SpellcastingInfo] = None
        sc_node = node.find("spellcasting")
        if sc_node is not None:
            list_node = sc_node.find("list")
            spell_list = (list_node.text or "").strip() if list_node is not None else ""
            extended = [
                (ex.text or "").strip()
                for ex in sc_node.findall("extend")
                if (ex.text or "").strip()
            ]
            spellcasting = SpellcastingInfo(
                name=(sc_node.get("name") or name).strip(),
                ability=(sc_node.get("ability") or "Intelligence").strip(),
                prepare=(sc_node.get("prepare") or "").lower() == "true",
                allow_rituals=(sc_node.get("allowRituals") or "").lower() == "true",
                extend=(sc_node.get("extend") or "").lower() == "true",
                spell_list=spell_list or (sc_node.get("name") or "").strip(),
                extended=extended,
            )

        multiclass: Optional[MulticlassInfo] = None
        mc_node = node.find("multiclass")
        if mc_node is not None:
            mc_grants, mc_selects, mc_stats = self._parse_rules(mc_node.find("rules"))
            multiclass = MulticlassInfo(
                id=(mc_node.get("id") or "").strip(),
                prerequisite=(mc_node.findtext("prerequisite") or "").strip(),
                requirements=(mc_node.findtext("requirements") or "").strip(),
                grant_rules=mc_grants,
                select_rules=mc_selects,
                stat_rules=mc_stats,
            )

        requirements = (node.findtext("requirements") or "").strip()
        prerequisite = (node.findtext("prerequisite") or "").strip()

        return Element(
            id=el_id,
            name=name,
            type=el_type,
            source=source,
            supports=supports,
            description_html=description_html,
            sheet_description=sheet_desc,
            setters=setters,
            grant_rules=grant_rules,
            select_rules=select_rules,
            stat_rules=stat_rules,
            spellcasting=spellcasting,
            multiclass=multiclass,
            sheet_action=sheet_action,
            sheet_usage=sheet_usage,
            sheet_alt=sheet_alt,
            sheet_descriptions=sheet_descriptions,
            requirements=requirements,
            prerequisite=prerequisite,
        )

    def get(self, element_id: str) -> Optional[Element]:
        return self.by_id.get(element_id)

    def _superseded_55e_keys(
        self, element_types: Optional[Iterable[str]] = None
    ) -> set[tuple[str, str]]:
        if self._keys_55e:
            return self._keys_55e
        pools = (
            self.by_type.values()
            if element_types is None
            else (self.by_type.get(t, []) for t in element_types)
        )
        return {
            (el.type.lower(), canonical_edition_name(el.name))
            for elems in pools
            for el in elems
            if is_55e_element(el)
        }

    def find_spell_for_ruleset(self, spell_id: str, ruleset: Optional[str]) -> Optional[Element]:
        """If *spell_id* belongs to the wrong edition for *ruleset*, return the matching Spell element."""
        el = self.get(spell_id)
        if el is None or el.type != "Spell":
            return None
        rs = (ruleset or "").strip()
        if rs not in ("5e", "5.5e"):
            return None
        canon = canonical_edition_name(el.name)
        if rs == "5e" and is_55e_element(el):
            for cand in self.of_type("Spell", ruleset="5e"):
                if canonical_edition_name(cand.name) == canon:
                    return cand
        elif rs == "5.5e" and not is_55e_element(el):
            sup = self._superseded_55e_keys(["Spell"])
            if ("spell", canon) in sup:
                for cand in self.of_type("Spell", ruleset="5.5e"):
                    if is_55e_element(cand) and canonical_edition_name(cand.name) == canon:
                        return cand
        return None

    def filter_spell_ids_for_ruleset(
        self, spell_ids: Iterable[str], ruleset: Optional[str]
    ) -> list[str]:
        """Deduplicate *spell_ids* while excluding spells belonging to a different active ruleset."""
        rs = (ruleset or "").strip()
        seen: set[str] = set()
        raw_ids: list[str] = []
        for sid in spell_ids:
            if sid and sid not in seen:
                seen.add(sid)
                raw_ids.append(sid)
        if rs not in ("5e", "5.5e"):
            return raw_ids
        resolved = [self.get(sid) for sid in raw_ids]
        spell_els = [el for el in resolved if el is not None and el.type == "Spell"]
        sup = self._superseded_55e_keys(["Spell"]) if rs == "5.5e" else None
        allowed_ids = {el.id for el in filter_elements_for_ruleset(spell_els, rs, sup)}
        out: list[str] = []
        for sid, el in zip(raw_ids, resolved):
            if el is None or el.type != "Spell" or el.id in allowed_ids:
                out.append(sid)
        return out

    def of_type(self, element_type: str, ruleset: Optional[str] = None) -> list[Element]:
        items = list(self.by_type.get(element_type, []))
        if ruleset:
            sup = self._superseded_55e_keys([element_type]) if str(ruleset).strip() == "5.5e" else None
            return filter_elements_for_ruleset(items, ruleset, sup)
        return items

    def types(self) -> list[str]:
        return sorted(self.by_type.keys())

    def sources(self) -> list[str]:
        """Return sorted unique non-empty source names across loaded elements."""
        return sorted({el.source.strip() for el in self.by_id.values() if el.source and el.source.strip()})

    def source_element_counts(self) -> dict[str, int]:
        """Return element count per source name."""
        counts: dict[str, int] = defaultdict(int)
        for el in self.by_id.values():
            src = (el.source or "").strip()
            if src:
                counts[src] += 1
        return dict(sorted(counts.items()))

    def match_supports(self, element: Element, supports_expr: str) -> bool:
        expr = (supports_expr or "").strip()
        if not expr:
            return True

        tokens_lower = self._support_tokens.get(element.id)
        if tokens_lower is None:
            self._index_element_metadata(element)
            tokens_lower = self._support_tokens[element.id]
        return evaluate_boolean_expr(
            expr,
            lambda term: term.lower() in tokens_lower,
        )

    def find_matching(
        self,
        element_type: str,
        supports_expr: str = "",
        ruleset: Optional[str] = None,
    ) -> list[Element]:
        rs = (ruleset or "").strip()
        key = (element_type, (supports_expr or "").strip(), rs)
        cached = self._match_cache.get(key)
        if cached is None:
            candidates = self.by_type.get(element_type, [])
            if key[1]:
                candidates = [el for el in candidates if self.match_supports(el, key[1])]
            if rs:
                sup = self._superseded_55e_keys([element_type]) if rs == "5.5e" else None
                candidates = filter_elements_for_ruleset(candidates, rs, sup)
            res = tuple(candidates)
            if len(self._match_cache) > 2048:
                self._match_cache.clear()
            self._match_cache[key] = res
            cached = res
        return list(cached)

    def available_spell_classes(self) -> list[str]:
        """Return sorted D&D spellcasting class names present across standard + loaded spells."""
        base = {
            "Artificer",
            "Bard",
            "Cleric",
            "Druid",
            "Paladin",
            "Ranger",
            "Sorcerer",
            "Warlock",
            "Wizard",
        }
        known_lower = {b.lower(): b for b in base}
        for sp in self.by_type.get("Spell", []):
            for tok in sp.supports:
                tl = tok.strip().lower()
                if tl in known_lower:
                    base.add(known_lower[tl])
        return sorted(base)

    def search(
        self,
        query: str = "",
        element_types: Optional[Iterable[str]] = None,
        ruleset: Optional[str] = None,
    ) -> list[Element]:
        q = query.strip().lower()
        rs = (ruleset or "").strip()
        type_list = list(element_types) if element_types is not None else None
        if type_list is not None:
            pool: list[Element] = []
            for t in type_list:
                pool.extend(self.by_type.get(t, []))
            if not q and len(type_list) == 1:
                if rs:
                    sup = self._superseded_55e_keys(type_list) if rs == "5.5e" else None
                    return filter_elements_for_ruleset(pool, rs, sup)
                return list(pool)
        else:
            pool = list(self.by_id.values())

        if not q:
            out_all = sorted(pool, key=lambda e: (e.name.lower(), e.id))
            if rs:
                sup = self._superseded_55e_keys(type_list) if rs == "5.5e" else None
                return filter_elements_for_ruleset(out_all, rs, sup)
            return out_all

        blobs = self._search_blobs
        out: list[Element] = []
        for el in pool:
            blob = blobs.get(el.id)
            if blob is None:
                self._index_element_metadata(el)
                blob = self._search_blobs[el.id]
            if q in blob:
                out.append(el)
        out.sort(key=lambda e: (e.name.lower(), e.id))
        if rs:
            sup = self._superseded_55e_keys(type_list) if rs == "5.5e" else None
            return filter_elements_for_ruleset(out, rs, sup)
        return out
