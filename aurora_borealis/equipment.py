"""Equipment currency, containers, encumbrance, and starting equipment helpers."""

from __future__ import annotations

import random
import re
from typing import Optional

from .config import normalize_currency_rates
from .loader import ContentRepository
from .models import CharacterState, Element, InventoryItem

COIN_TO_CP: dict[str, int] = {
    "cp": 1,
    "sp": 10,
    "ep": 50,
    "gp": 100,
    "pp": 1000,
}


def coin_values_in_cp(rates: Optional[dict[str, int]] = None) -> dict[str, int]:
    """Return denomination values expressed in copper pieces for the given conversion rates."""
    if rates is None:
        return dict(COIN_TO_CP)
    r = normalize_currency_rates(rates)
    cp = 1
    sp = r["cp_per_sp"] * cp
    gp = r["sp_per_gp"] * sp
    ep = max(1, gp // r["ep_per_gp"])
    pp = r["gp_per_pp"] * gp
    return {"cp": cp, "sp": sp, "ep": ep, "gp": gp, "pp": pp}

STARTING_EQUIPMENT_NOTE_PREFIX = "Starting Equipment ("

DEFAULT_CONTAINERS: list[dict] = [
    {"name": "On Person", "ignore_weight": False, "notes": "Worn or carried directly"},
    {"name": "Backpack", "ignore_weight": False, "notes": "Standard pack"},
    {
        "name": "Bag of Holding",
        "ignore_weight": True,
        "notes": "Extradimensional storage (contents weigh 0 lb)",
    },
]

# Standard 5e / 5.5e class starting equipment packages & starting gold dice (count, sides, mult)
CLASS_STARTING_EQUIPMENT: dict[str, dict] = {
    "artificer": {
        "items": [
            ("Studded Leather Armor", 1),
            ("Light Crossbow", 1),
            ("Crossbow Bolts", 20),
            ("Dagger", 2),
            ("Thieves' Tools", 1),
            ("Dungeoneer's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 16,
    },
    "barbarian": {
        "items": [
            ("Greataxe", 1),
            ("Handaxe", 2),
            ("Javelin", 4),
            ("Explorer's Pack", 1),
        ],
        "gold_dice": (2, 4, 10),
        "package_gp": 15,
    },
    "bard": {
        "items": [
            ("Leather Armor", 1),
            ("Rapier", 1),
            ("Dagger", 1),
            ("Lute", 1),
            ("Diplomat's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 19,
    },
    "cleric": {
        "items": [
            ("Scale Mail", 1),
            ("Shield", 1),
            ("Mace", 1),
            ("Light Crossbow", 1),
            ("Crossbow Bolts", 20),
            ("Holy Symbol", 1),
            ("Priest's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 10,
    },
    "druid": {
        "items": [
            ("Leather Armor", 1),
            ("Shield", 1),
            ("Quarterstaff", 1),
            ("Druidic Focus", 1),
            ("Explorer's Pack", 1),
        ],
        "gold_dice": (2, 4, 10),
        "package_gp": 10,
    },
    "fighter": {
        "items": [
            ("Chain Mail", 1),
            ("Shield", 1),
            ("Longsword", 1),
            ("Light Crossbow", 1),
            ("Crossbow Bolts", 20),
            ("Dungeoneer's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 11,
    },
    "monk": {
        "items": [
            ("Shortsword", 1),
            ("Dart", 10),
            ("Explorer's Pack", 1),
        ],
        "gold_dice": (5, 4, 1),
        "package_gp": 11,
    },
    "paladin": {
        "items": [
            ("Chain Mail", 1),
            ("Shield", 1),
            ("Longsword", 1),
            ("Javelin", 5),
            ("Holy Symbol", 1),
            ("Priest's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 10,
    },
    "ranger": {
        "items": [
            ("Scale Mail", 1),
            ("Shortsword", 2),
            ("Longbow", 1),
            ("Arrows", 20),
            ("Explorer's Pack", 1),
        ],
        "gold_dice": (5, 4, 10),
        "package_gp": 10,
    },
    "rogue": {
        "items": [
            ("Leather Armor", 1),
            ("Rapier", 1),
            ("Shortbow", 1),
            ("Arrows", 20),
            ("Dagger", 2),
            ("Thieves' Tools", 1),
            ("Burglar's Pack", 1),
        ],
        "gold_dice": (4, 4, 10),
        "package_gp": 10,
    },
    "sorcerer": {
        "items": [
            ("Light Crossbow", 1),
            ("Crossbow Bolts", 20),
            ("Dagger", 2),
            ("Arcane Focus", 1),
            ("Dungeoneer's Pack", 1),
        ],
        "gold_dice": (3, 4, 10),
        "package_gp": 28,
    },
    "warlock": {
        "items": [
            ("Leather Armor", 1),
            ("Light Crossbow", 1),
            ("Crossbow Bolts", 20),
            ("Dagger", 2),
            ("Arcane Focus", 1),
            ("Scholar's Pack", 1),
        ],
        "gold_dice": (4, 4, 10),
        "package_gp": 15,
    },
    "wizard": {
        "items": [
            ("Quarterstaff", 1),
            ("Arcane Focus", 1),
            ("Spellbook", 1),
            ("Scholar's Pack", 1),
        ],
        "gold_dice": (4, 4, 10),
        "package_gp": 10,
    },
}

EQUIPMENT_PACK_CONTENTS: dict[str, list[tuple[str, int]]] = {
    "burglar's pack": [
        ("Backpack", 1),
        ("Ball Bearings", 1),
        ("String (10 feet)", 1),
        ("Bell", 1),
        ("Candle", 5),
        ("Crowbar", 1),
        ("Hammer", 1),
        ("Piton", 10),
        ("Hooded Lantern", 1),
        ("Oil (flask)", 2),
        ("Rations (1 day)", 5),
        ("Tinderbox", 1),
        ("Waterskin", 1),
        ("Hempen Rope (50 feet)", 1),
    ],
    "diplomat's pack": [
        ("Chest", 1),
        ("Map or Scroll Case", 2),
        ("Fine Clothes", 1),
        ("Ink (1 ounce bottle)", 1),
        ("Ink Pen", 1),
        ("Lamp", 1),
        ("Oil (flask)", 2),
        ("Paper (one sheet)", 5),
        ("Perfume (vial)", 1),
        ("Sealing Wax", 1),
        ("Soap", 1),
    ],
    "dungeoneer's pack": [
        ("Backpack", 1),
        ("Crowbar", 1),
        ("Hammer", 1),
        ("Piton", 10),
        ("Torch", 10),
        ("Tinderbox", 1),
        ("Rations (1 day)", 10),
        ("Waterskin", 1),
        ("Hempen Rope (50 feet)", 1),
    ],
    "entertainer's pack": [
        ("Backpack", 1),
        ("Bedroll", 1),
        ("Costume Clothes", 2),
        ("Candle", 5),
        ("Rations (1 day)", 5),
        ("Waterskin", 1),
        ("Disguise Kit", 1),
    ],
    "explorer's pack": [
        ("Backpack", 1),
        ("Bedroll", 1),
        ("Mess Kit", 1),
        ("Tinderbox", 1),
        ("Torch", 10),
        ("Rations (1 day)", 10),
        ("Waterskin", 1),
        ("Hempen Rope (50 feet)", 1),
    ],
    "monster hunter's pack": [
        ("Chest", 1),
        ("Crowbar", 1),
        ("Hammer", 1),
        ("Wooden Stake", 3),
        ("Holy Symbol", 1),
        ("Holy Water (flask)", 1),
        ("Manacles", 1),
        ("Steel Mirror", 1),
        ("Oil (flask)", 1),
        ("Tinderbox", 1),
        ("Torch", 3),
    ],
    "priest's pack": [
        ("Backpack", 1),
        ("Blanket", 1),
        ("Candle", 10),
        ("Tinderbox", 1),
        ("Alms Box", 1),
        ("Incense", 2),
        ("Censer", 1),
        ("Vestments", 1),
        ("Rations (1 day)", 2),
        ("Waterskin", 1),
    ],
    "scholar's pack": [
        ("Backpack", 1),
        ("Book", 1),
        ("Ink (1 ounce bottle)", 1),
        ("Ink Pen", 1),
        ("Parchment (one sheet)", 10),
        ("Little Bag of Sand", 1),
        ("Small Knife", 1),
    ],
}

BACKGROUND_STARTING_GOLD: dict[str, int] = {
    "acolyte": 15,
    "charlatan": 15,
    "criminal": 15,
    "entertainer": 15,
    "folk hero": 10,
    "guild artisan": 15,
    "hermit": 5,
    "noble": 25,
    "outlander": 10,
    "sage": 10,
    "sailor": 10,
    "soldier": 10,
    "urchin": 10,
    "artisan": 32,
    "farmer": 30,
    "guard": 12,
    "guide": 3,
    "merchant": 22,
    "scribe": 23,
    "wayfarer": 16,
}


def currency_total_cp(
    currency: dict[str, int], rates: Optional[dict[str, int]] = None
) -> int:
    vals = coin_values_in_cp(rates)
    total = 0
    for coin, mult in vals.items():
        try:
            total += max(0, int(currency.get(coin, 0))) * mult
        except (TypeError, ValueError):
            pass
    return total


def currency_total_gp(
    currency: dict[str, int], rates: Optional[dict[str, int]] = None
) -> float:
    vals = coin_values_in_cp(rates)
    gp_val = float(vals.get("gp", 100) or 100)
    return currency_total_cp(currency, rates=rates) / gp_val


def element_cost_cp(
    el: Optional[Element], rates: Optional[dict[str, int]] = None
) -> int:
    """Parse an Element's cost & currency setters into copper pieces (cp)."""
    if el is None:
        return 0
    raw = (el.setters.get("cost") or "").strip().lower()
    if not raw:
        return 0
    m = re.search(r"([0-9]+(?:[.,][0-9]+)?)", raw.replace(",", ""))
    if not m:
        return 0
    try:
        amount = float(m.group(1))
    except ValueError:
        return 0

    cur = (el.setters.get("currency") or "").strip().lower()
    if not cur:
        for coin in ("pp", "gp", "ep", "sp", "cp"):
            if re.search(rf"\b{coin}\b", raw):
                cur = coin
                break
    if not cur:
        cur = "gp"
    vals = coin_values_in_cp(rates)
    mult = vals.get(cur, vals["gp"])
    return max(0, int(round(amount * mult)))


def format_cp(cost_cp: int, rates: Optional[dict[str, int]] = None) -> str:
    if cost_cp <= 0:
        return "0 gp"
    vals = coin_values_in_cp(rates)
    gp_v = vals["gp"]
    sp_v = vals["sp"]
    if gp_v > 0 and cost_cp % gp_v == 0:
        return f"{cost_cp // gp_v} gp"
    if sp_v > 0 and cost_cp % sp_v == 0:
        return f"{cost_cp // sp_v} sp"
    return f"{cost_cp} cp"


def deduct_currency(
    currency: dict[str, int],
    cost_cp: int,
    rates: Optional[dict[str, int]] = None,
) -> tuple[bool, dict[str, int]]:
    """Deduct cost_cp from currency denominations, converting higher coins when needed."""
    vals = coin_values_in_cp(rates)
    clean = {coin: max(0, int(currency.get(coin, 0))) for coin in ("cp", "sp", "ep", "gp", "pp")}
    if cost_cp <= 0:
        return True, clean
    total_cp = currency_total_cp(clean, rates=rates)
    if total_cp < cost_cp:
        return False, clean

    rem_cp = total_cp - cost_cp
    work = dict(clean)
    need = cost_cp
    for coin in ("cp", "sp", "ep", "gp", "pp"):
        val = vals[coin]
        if need <= 0:
            break
        if work[coin] > 0 and (need % val == 0 or coin == "cp"):
            take = min(work[coin], need // val)
            if take > 0:
                work[coin] -= take
                need -= take * val

    if need == 0:
        return True, work

    out = dict(clean)
    for coin in ("cp", "sp", "ep", "gp", "pp"):
        val = vals[coin]
        avail = out[coin] * val
        if avail >= need:
            coins_used = (need + val - 1) // val
            out[coin] -= coins_used
            change = coins_used * val - need
            for ch_coin in ("pp", "gp", "ep", "sp", "cp"):
                if ch_coin == "ep":
                    continue
                ch_val = vals[ch_coin]
                if change >= ch_val:
                    cnt = change // ch_val
                    out[ch_coin] += cnt
                    change -= cnt * ch_val
            return True, out
        need -= avail
        out[coin] = 0

    gp = rem_cp // vals["gp"]
    rem_cp %= vals["gp"]
    sp = rem_cp // vals["sp"]
    cp = rem_cp % vals["sp"]
    return True, {"cp": cp, "sp": sp, "ep": 0, "gp": gp, "pp": 0}


def convert_currency(
    currency: dict[str, int],
    from_coin: str,
    to_coin: str,
    amount: int,
    rates: Optional[dict[str, int]] = None,
) -> tuple[bool, dict[str, int], str]:
    """Convert *amount* of *from_coin* into *to_coin* using configured rates."""
    vals = coin_values_in_cp(rates)
    clean = {coin: max(0, int(currency.get(coin, 0))) for coin in ("cp", "sp", "ep", "gp", "pp")}
    fc = (from_coin or "").strip().lower()
    tc = (to_coin or "").strip().lower()
    if fc not in vals or tc not in vals:
        return False, clean, "Invalid coin denomination."
    if fc == tc:
        return False, clean, "Choose two different coin types."
    amt = max(0, int(amount or 0))
    if amt <= 0:
        return False, clean, "Amount must be greater than zero."
    if clean[fc] < amt:
        return False, clean, f"Not enough {fc.upper()} (have {clean[fc]}, need {amt})."

    total_cp = amt * vals[fc]
    gained = total_cp // vals[tc]
    rem_cp = total_cp % vals[tc]
    if gained <= 0:
        needed = (vals[tc] + vals[fc] - 1) // vals[fc]
        return False, clean, f"Need at least {needed} {fc.upper()} to convert into 1 {tc.upper()}."

    out = dict(clean)
    out[fc] -= amt
    out[tc] += gained

    rem_parts: list[str] = []
    if rem_cp > 0:
        if rem_cp % vals[fc] == 0:
            back = rem_cp // vals[fc]
            out[fc] += back
            rem_parts.append(f"{back} {fc.upper()}")
            rem_cp = 0
        else:
            for rcoin in ("gp", "sp", "cp"):
                rval = vals[rcoin]
                if rem_cp >= rval:
                    cnt = rem_cp // rval
                    out[rcoin] += cnt
                    rem_cp -= cnt * rval
                    rem_parts.append(f"{cnt} {rcoin.upper()}")
    rem_note = f" (change: {', '.join(rem_parts)})" if rem_parts else ""
    return True, out, f"Converted {amt} {fc.upper()} → {gained} {tc.upper()}{rem_note}."


def consolidate_currency(
    currency: dict[str, int],
    rates: Optional[dict[str, int]] = None,
    keep_ep: bool = False,
) -> dict[str, int]:
    """Exchange lower denominations up into the largest possible coins."""
    vals = coin_values_in_cp(rates)
    clean = {coin: max(0, int(currency.get(coin, 0))) for coin in ("cp", "sp", "ep", "gp", "pp")}
    kept_ep = clean["ep"] if keep_ep else 0
    pool = (
        clean["cp"] * vals["cp"]
        + clean["sp"] * vals["sp"]
        + clean["gp"] * vals["gp"]
        + clean["pp"] * vals["pp"]
        + (0 if keep_ep else clean["ep"] * vals["ep"])
    )
    out = {"cp": 0, "sp": 0, "ep": kept_ep, "gp": 0, "pp": 0}
    for coin in ("pp", "gp", "sp", "cp"):
        val = vals[coin]
        if pool >= val:
            cnt = pool // val
            out[coin] = cnt
            pool -= cnt * val
    return out


def add_currency_cp(
    currency: dict[str, int],
    add_cp: int,
    rates: Optional[dict[str, int]] = None,
) -> dict[str, int]:
    """Credit *add_cp* copper pieces to *currency* using gp/sp/cp denominations."""
    vals = coin_values_in_cp(rates)
    out = {coin: max(0, int(currency.get(coin, 0))) for coin in ("cp", "sp", "ep", "gp", "pp")}
    rem = max(0, int(add_cp or 0))
    if rem <= 0:
        return out
    for coin in ("gp", "sp", "cp"):
        val = vals[coin]
        if rem >= val:
            cnt = rem // val
            out[coin] += cnt
            rem -= cnt * val
    return out


def sell_item_value_cp(
    inv: InventoryItem,
    el: Optional[Element],
    rates: Optional[dict[str, int]] = None,
    ratio: float = 0.5,
) -> int:
    """Return resale value in copper pieces for one unit of an inventory item."""
    _ = inv
    base_cp = element_cost_cp(el, rates=rates)
    if base_cp <= 0:
        return 0
    return max(0, int(round(base_cp * ratio)))


def get_character_containers(state: CharacterState) -> list[dict]:
    """Return character's configured containers merged with built-in defaults."""
    by_name: dict[str, dict] = {}
    for c in DEFAULT_CONTAINERS:
        by_name[c["name"].lower()] = dict(c)
    for c in state.containers:
        if isinstance(c, dict):
            cname = str(c.get("name") or "").strip()
            if cname:
                by_name[cname.lower()] = {
                    "name": cname,
                    "ignore_weight": bool(c.get("ignore_weight", False)),
                    "notes": str(c.get("notes") or ""),
                }
    return list(by_name.values())


def is_container_weightless(container_name: str, state: CharacterState) -> bool:
    target = (container_name or "").strip().lower()
    if not target:
        return False
    for c in get_character_containers(state):
        if c["name"].lower() == target:
            return bool(c.get("ignore_weight", False))
    return False


def _match_class_key(class_name: str) -> str:
    low = (class_name or "").strip().lower()
    for key in CLASS_STARTING_EQUIPMENT:
        if key in low:
            return key
    return ""


def _resolve_item_by_name(
    name: str,
    repo: ContentRepository,
    ruleset: Optional[str] = None,
) -> Optional[Element]:
    target = name.strip().lower()
    pools = [ruleset, None] if ruleset else [None]
    for rs in pools:
        for etype in ("Weapon", "Armor", "Item", "Magic Item"):
            for el in repo.of_type(etype, ruleset=rs):
                if el.name.strip().lower() == target:
                    return el
        for etype in ("Weapon", "Armor", "Item", "Magic Item"):
            for el in repo.of_type(etype, ruleset=rs):
                if target in el.name.strip().lower():
                    return el
    return None


def _parse_weight_lb(el: Optional[Element]) -> float:
    if el is None:
        return 0.0
    raw = el.setters.get("weight_lb") or el.setters.get("weight") or "0"
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", raw)
    return float(m.group(1)) if m else 0.0


def build_starting_equipment(
    class_name: str,
    background_name: str,
    repo: ContentRepository,
    *,
    ruleset: Optional[str] = None,
) -> tuple[list[InventoryItem], int]:
    """Build standard starting equipment items and starting gold (gp) for class + background."""
    items: list[InventoryItem] = []
    ckey = _match_class_key(class_name)
    spec = CLASS_STARTING_EQUIPMENT.get(ckey, {})
    for item_name, qty in spec.get("items", []):
        el = _resolve_item_by_name(item_name, repo, ruleset=ruleset)
        if el is not None:
            items.append(
                InventoryItem(
                    element_id=el.id,
                    name=el.name,
                    quantity=qty,
                    equipped=(el.type in ("Armor", "Weapon")),
                    weight=_parse_weight_lb(el),
                    category=el.type,
                    container="On Person" if el.type in ("Armor", "Weapon") else "Backpack",
                )
            )
        else:
            item_low = item_name.lower()
            cat = "Armor" if "armor" in item_low or "shield" in item_low or "mail" in item_low else (
                "Weapon" if any(w in item_low for w in ("sword", "axe", "bow", "crossbow", "dagger", "mace", "staff", "javelin", "dart", "rapier", "spear", "hammer")) else "Item"
            )
            items.append(
                InventoryItem(
                    element_id="",
                    name=item_name,
                    quantity=qty,
                    equipped=(cat in ("Armor", "Weapon")),
                    weight=0.0,
                    category=cat,
                    container="On Person" if cat in ("Armor", "Weapon") else "Backpack",
                    custom=True,
                )
            )

    bg_low = (background_name or "").strip().lower()
    bg_gold = 10 if bg_low else 0
    for bkey, val in BACKGROUND_STARTING_GOLD.items():
        if bkey in bg_low:
            bg_gold = val
            break
    return items, bg_gold


def class_starting_package_gp(class_name: str) -> int:
    """Return default starting gold (gp) bundled with *class_name*'s starting equipment package."""
    ckey = _match_class_key(class_name)
    return int(CLASS_STARTING_EQUIPMENT.get(ckey, {}).get("package_gp", 0))


def match_equipment_pack_key(item_or_name: object) -> str:
    """Return normalized key in EQUIPMENT_PACK_CONTENTS if *item_or_name* is an equipment pack."""
    raw = getattr(item_or_name, "name", item_or_name)
    low = re.sub(r"\s+", " ", str(raw or "").replace("\u2019", "'").strip().lower())
    for key in EQUIPMENT_PACK_CONTENTS:
        if key in low:
            return key
    return ""


def is_equipment_pack(item_or_name: object) -> bool:
    """Return True if *item_or_name* is an unpackable adventuring pack (Dungeoneer's, Explorer's, etc.)."""
    return bool(match_equipment_pack_key(item_or_name))


def get_equipment_pack_contents(item_or_name: object) -> list[tuple[str, int]]:
    """Return the `(item_name, qty)` contents list for a known equipment pack."""
    key = match_equipment_pack_key(item_or_name)
    return list(EQUIPMENT_PACK_CONTENTS.get(key, []))


def unpack_equipment_pack(
    state: CharacterState,
    inv_index: int,
    repo: ContentRepository,
) -> list[InventoryItem]:
    """Open 1 pack at *inv_index*, decrementing/removing the pack and adding its contents."""
    if not (0 <= inv_index < len(state.inventory)):
        return []
    pack_inv = state.inventory[inv_index]
    contents = get_equipment_pack_contents(pack_inv.name)
    if not contents:
        return []

    if int(pack_inv.quantity or 1) > 1:
        pack_inv.quantity = int(pack_inv.quantity) - 1
    else:
        state.inventory.pop(inv_index)

    unpacked: list[InventoryItem] = []
    for item_name, qty in contents:
        el = _resolve_item_by_name(item_name, repo, ruleset=state.ruleset)
        resolved_name = el.name if el is not None else item_name
        resolved_id = el.id if el is not None else ""
        weight = _parse_weight_lb(el)
        cat = el.type if el is not None else "Item"
        low = resolved_name.lower()
        dest_container = "On Person" if ("backpack" in low or "chest" in low) else "Backpack"

        merged = None
        for existing in state.inventory:
            same_id = bool(resolved_id and existing.element_id == resolved_id)
            same_name = existing.name.strip().lower() == resolved_name.strip().lower()
            if (same_id or same_name) and (existing.container or "On Person") == dest_container:
                merged = existing
                break
        if merged is not None:
            merged.quantity = int(merged.quantity or 0) + qty
            unpacked.append(merged)
        else:
            new_item = InventoryItem(
                element_id=resolved_id,
                name=resolved_name,
                quantity=qty,
                equipped=False,
                weight=weight,
                category=cat,
                container=dest_container,
                custom=(el is None),
            )
            state.inventory.append(new_item)
            unpacked.append(new_item)
    return unpacked


def sync_class_starting_equipment(
    state: CharacterState,
    class_name: str,
    repo: ContentRepository,
) -> list[InventoryItem]:
    """Replace auto-added class starting gear and starting gold with *class_name*'s package."""
    old_class_name = ""
    for it in state.inventory:
        note = str(it.notes or "")
        if note.startswith(STARTING_EQUIPMENT_NOTE_PREFIX) and note.endswith(")"):
            old_class_name = note[len(STARTING_EQUIPMENT_NOTE_PREFIX) : -1].strip()
            break

    state.inventory = [
        it
        for it in state.inventory
        if not (it.notes or "").startswith(STARTING_EQUIPMENT_NOTE_PREFIX)
    ]

    old_gp = class_starting_package_gp(old_class_name) if old_class_name else 0
    clean_name = (class_name or "").strip()
    new_gp = class_starting_package_gp(clean_name) if clean_name else 0
    cur_gp = int(state.currency.get("gp", 0) or 0)
    if old_gp > 0 and cur_gp == old_gp:
        state.currency["gp"] = new_gp
    elif old_gp == 0 and cur_gp == 0 and new_gp > 0:
        state.currency["gp"] = new_gp
    elif old_gp > 0 and new_gp != old_gp and cur_gp >= old_gp:
        state.currency["gp"] = max(0, cur_gp - old_gp + new_gp)

    if not clean_name:
        return []
    pkg_items, _ = build_starting_equipment(clean_name, "", repo, ruleset=state.ruleset)
    if not pkg_items:
        return []

    existing_keys = {
        (it.element_id.strip().lower() if it.element_id else it.name.strip().lower())
        for it in state.inventory
    }
    tag = f"{STARTING_EQUIPMENT_NOTE_PREFIX}{clean_name})"
    added: list[InventoryItem] = []
    for it in pkg_items:
        key = it.element_id.strip().lower() if it.element_id else it.name.strip().lower()
        if key in existing_keys:
            continue
        existing_keys.add(key)
        it.notes = tag
        state.inventory.append(it)
        added.append(it)
    return added


def roll_starting_gold(class_name: str, rng: Optional[random.Random] = None) -> int:
    """Roll starting wealth in gp for class_name when choosing gold instead of equipment."""
    ckey = _match_class_key(class_name)
    spec = CLASS_STARTING_EQUIPMENT.get(ckey)
    if not spec:
        return 100
    cnt, sides, mult = spec.get("gold_dice", (4, 4, 10))
    r = rng or random
    return sum(r.randint(1, sides) for _ in range(cnt)) * mult
