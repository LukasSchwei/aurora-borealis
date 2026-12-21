"""Companion / Familiar / Mount state, templates, scaling engine, .dndcomp XML persistence & PDF sheet."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lxml import etree
from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from .models import ABILITIES, ABILITY_ABBR, SKILLS, CharacterState, ComputedCharacter


@dataclass
class CompanionTrait:
    name: str
    description: str


@dataclass
class CompanionAction:
    name: str
    attack_bonus: str = ""
    damage: str = ""
    description: str = ""


@dataclass
class CompanionState:
    name: str = "New Companion"
    template_key: str = "custom"
    companion_type: str = "Companion"
    creature_type: str = "Beast"
    size: str = "Medium"
    cr: str = "1/4"
    ruleset: str = "5e"
    owner_name: str = ""
    owner_level: int = 1
    owner_proficiency: int = 2
    owner_spell_attack: int = 5
    owner_ability_mod: int = 3
    scale_with_owner: bool = True
    campaign: str = ""
    conditions: list[str] = field(default_factory=list)
    portrait_path: str = ""
    portrait_base64: str = ""

    ac: int = 13
    max_hp: int = 15
    current_hp: int = 15
    temp_hp: int = 0
    hit_dice: str = "3d8"
    speed: str = "40 ft."
    abilities: dict[str, int] = field(
        default_factory=lambda: {
            "strength": 14,
            "dexterity": 14,
            "constitution": 14,
            "intelligence": 8,
            "wisdom": 12,
            "charisma": 10,
        }
    )
    saving_throw_profs: list[str] = field(default_factory=list)
    skill_profs: list[str] = field(default_factory=list)
    senses: str = "Darkvision 60 ft."
    languages: str = "Understands the languages you speak"
    damage_resistances: str = ""
    damage_immunities: str = ""
    condition_immunities: str = ""
    traits: list[CompanionTrait] = field(default_factory=list)
    actions: list[CompanionAction] = field(default_factory=list)
    notes: str = ""
    file_path: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "template_key": self.template_key,
            "companion_type": self.companion_type,
            "creature_type": self.creature_type,
            "size": self.size,
            "cr": self.cr,
            "ruleset": self.ruleset,
            "owner_name": self.owner_name,
            "owner_level": self.owner_level,
            "owner_proficiency": self.owner_proficiency,
            "owner_spell_attack": self.owner_spell_attack,
            "owner_ability_mod": self.owner_ability_mod,
            "scale_with_owner": self.scale_with_owner,
            "campaign": self.campaign,
            "conditions": list(self.conditions),
            "portrait_path": self.portrait_path,
            "portrait_base64": self.portrait_base64,
            "ac": self.ac,
            "max_hp": self.max_hp,
            "current_hp": self.current_hp,
            "temp_hp": self.temp_hp,
            "hit_dice": self.hit_dice,
            "speed": self.speed,
            "abilities": dict(self.abilities),
            "saving_throw_profs": list(self.saving_throw_profs),
            "skill_profs": list(self.skill_profs),
            "senses": self.senses,
            "languages": self.languages,
            "damage_resistances": self.damage_resistances,
            "damage_immunities": self.damage_immunities,
            "condition_immunities": self.condition_immunities,
            "traits": [{"name": t.name, "description": t.description} for t in self.traits],
            "actions": [
                {
                    "name": a.name,
                    "attack_bonus": a.attack_bonus,
                    "damage": a.damage,
                    "description": a.description,
                }
                for a in self.actions
            ],
            "notes": self.notes,
            "file_path": self.file_path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> CompanionState:
        ab_raw = data.get("abilities") or {}
        abilities = {ab: int(ab_raw.get(ab, 10)) for ab in ABILITIES}
        traits = [
            CompanionTrait(str(t.get("name", "")), str(t.get("description", "")))
            for t in data.get("traits", [])
            if isinstance(t, dict)
        ]
        actions = [
            CompanionAction(
                str(a.get("name", "")),
                str(a.get("attack_bonus", "")),
                str(a.get("damage", "")),
                str(a.get("description", "")),
            )
            for a in data.get("actions", [])
            if isinstance(a, dict)
        ]
        return cls(
            name=str(data.get("name") or "New Companion"),
            template_key=str(data.get("template_key") or "custom"),
            companion_type=str(data.get("companion_type") or "Companion"),
            creature_type=str(data.get("creature_type") or "Beast"),
            size=str(data.get("size") or "Medium"),
            cr=str(data.get("cr") or "1/4"),
            ruleset=str(data.get("ruleset") or "5e"),
            owner_name=str(data.get("owner_name") or ""),
            owner_level=int(data.get("owner_level", 1)),
            owner_proficiency=int(data.get("owner_proficiency", 2)),
            owner_spell_attack=int(data.get("owner_spell_attack", 5)),
            owner_ability_mod=int(data.get("owner_ability_mod", 3)),
            scale_with_owner=bool(data.get("scale_with_owner", True)),
            campaign=str(data.get("campaign") or ""),
            conditions=[str(c).strip() for c in data.get("conditions", []) if str(c).strip()],
            portrait_path=str(data.get("portrait_path") or ""),
            portrait_base64=str(data.get("portrait_base64") or ""),
            ac=int(data.get("ac", 13)),
            max_hp=int(data.get("max_hp", 15)),
            current_hp=int(data.get("current_hp", data.get("max_hp", 15))),
            temp_hp=int(data.get("temp_hp", 0)),
            hit_dice=str(data.get("hit_dice") or "3d8"),
            speed=str(data.get("speed") or "40 ft."),
            abilities=abilities,
            saving_throw_profs=[str(x) for x in data.get("saving_throw_profs", [])],
            skill_profs=[str(x) for x in data.get("skill_profs", [])],
            senses=str(data.get("senses") or ""),
            languages=str(data.get("languages") or ""),
            damage_resistances=str(data.get("damage_resistances") or ""),
            damage_immunities=str(data.get("damage_immunities") or ""),
            condition_immunities=str(data.get("condition_immunities") or ""),
            traits=traits,
            actions=actions,
            notes=str(data.get("notes") or ""),
            file_path=str(data.get("file_path") or ""),
        )


COMPANION_TEMPLATES: dict[str, dict] = {
    "beast_land": {
        "name": "Primal Companion (Beast of the Land)",
        "companion_type": "Primal Companion",
        "creature_type": "Beast",
        "size": "Medium",
        "cr": "PB",
        "ac_base": 13,
        "ac_pb": True,
        "hp_base": 5,
        "hp_per_lvl": 5,
        "speed": "40 ft., climb 40 ft.",
        "abilities": {"strength": 14, "dexterity": 14, "constitution": 15, "intelligence": 8, "wisdom": 14, "charisma": 11},
        "senses": "Darkvision 60 ft.",
        "traits": [("Primal Bond", "Add your Proficiency Bonus to any ability check or saving throw the beast makes."), ("Charge", "If the beast moves at least 20 ft straight toward a target and hits with Maul, it deals +1d6 slashing and knocks Prone.")],
        "actions": [("Maul", "Spell Attack", "1d8 + 2 + PB", "Melee Weapon Attack: your spell attack modifier to hit.")],
    },
    "beast_sea": {
        "name": "Primal Companion (Beast of the Sea)",
        "companion_type": "Primal Companion",
        "creature_type": "Beast",
        "size": "Medium",
        "cr": "PB",
        "ac_base": 13,
        "ac_pb": True,
        "hp_base": 5,
        "hp_per_lvl": 5,
        "speed": "5 ft., swim 60 ft.",
        "abilities": {"strength": 14, "dexterity": 14, "constitution": 15, "intelligence": 8, "wisdom": 14, "charisma": 11},
        "senses": "Darkvision 60 ft.",
        "traits": [("Amphibious", "Can breathe air and water."), ("Primal Bond", "Add your Proficiency Bonus to ability checks and saving throws.")],
        "actions": [("Binding Strike", "Spell Attack", "1d6 + 2 + PB", "Melee Weapon Attack; target is Grappled (escape DC = Spell Save DC).")],
    },
    "beast_sky": {
        "name": "Primal Companion (Beast of the Sky)",
        "companion_type": "Primal Companion",
        "creature_type": "Beast",
        "size": "Small",
        "cr": "PB",
        "ac_base": 13,
        "ac_pb": True,
        "hp_base": 4,
        "hp_per_lvl": 4,
        "speed": "10 ft., fly 60 ft.",
        "abilities": {"strength": 6, "dexterity": 16, "constitution": 13, "intelligence": 8, "wisdom": 14, "charisma": 11},
        "senses": "Darkvision 60 ft.",
        "traits": [("Flyby", "Does not provoke opportunity attacks when flying out of enemy reach."), ("Primal Bond", "Add your Proficiency Bonus to ability checks and saving throws.")],
        "actions": [("Shred", "Spell Attack", "1d4 + 3 + PB", "Melee Weapon Attack: your spell attack modifier to hit.")],
    },
    "steel_defender": {
        "name": "Steel Defender",
        "companion_type": "Artificer Companion",
        "creature_type": "Construct",
        "size": "Medium",
        "cr": "PB",
        "ac_base": 15,
        "ac_pb": False,
        "hp_base": 2,
        "hp_per_lvl": 5,
        "hp_add_mod": True,
        "speed": "40 ft.",
        "abilities": {"strength": 14, "dexterity": 12, "constitution": 14, "intelligence": 4, "wisdom": 10, "charisma": 6},
        "saving_throw_profs": ["dexterity", "constitution"],
        "skill_profs": ["Athletics", "Perception"],
        "senses": "Darkvision 60 ft.",
        "damage_immunities": "Poison",
        "condition_immunities": "Charmed, Exhaustion, Poisoned",
        "traits": [("Vigilant", "The defender can't be surprised.")],
        "actions": [
            ("Force-Empowered Rend", "Spell Attack", "1d8 + PB force", "Melee Weapon Attack: your spell attack modifier to hit."),
            ("Repair (3/Day)", "", "2d8 + PB", "Restores hit points to itself or a construct/object within 5 ft."),
            ("Deflect Attack (Reaction)", "", "", "Imposes Disadvantage on an attack roll against another target within 5 ft."),
        ],
    },
    "homunculus": {
        "name": "Homunculus Servant",
        "companion_type": "Artificer Companion",
        "creature_type": "Construct",
        "size": "Tiny",
        "cr": "PB",
        "ac_base": 13,
        "ac_pb": False,
        "hp_base": 1,
        "hp_per_lvl": 1,
        "hp_add_mod": True,
        "speed": "20 ft., fly 30 ft.",
        "abilities": {"strength": 4, "dexterity": 15, "constitution": 12, "intelligence": 10, "wisdom": 10, "charisma": 7},
        "saving_throw_profs": ["dexterity"],
        "skill_profs": ["Perception", "Stealth"],
        "senses": "Darkvision 60 ft.",
        "damage_immunities": "Poison",
        "condition_immunities": "Exhaustion, Poisoned",
        "traits": [("Evasion", "Takes no damage on successful DEX save, half on fail."), ("Channel Magic", "Delivers touch spells cast by you within 120 ft.")],
        "actions": [("Force Strike", "Spell Attack", "1d4 + PB force", "Ranged Weapon Attack (30 ft.): your spell attack modifier to hit.")],
    },
    "drake": {
        "name": "Drake Companion",
        "companion_type": "Drakewarden Companion",
        "creature_type": "Dragon",
        "size": "Small",
        "cr": "PB",
        "ac_base": 14,
        "ac_pb": True,
        "hp_base": 5,
        "hp_per_lvl": 5,
        "speed": "40 ft.",
        "abilities": {"strength": 16, "dexterity": 12, "constitution": 15, "intelligence": 8, "wisdom": 14, "charisma": 8},
        "saving_throw_profs": ["dexterity", "wisdom"],
        "senses": "Darkvision 60 ft.",
        "languages": "Draconic",
        "traits": [("Draconic Essence", "Resistance to chosen elemental damage type (Acid, Cold, Fire, Lightning, or Poison)."), ("Infused Strikes (Reaction)", "Add +1d6 elemental damage to a nearby ally's weapon hit.")],
        "actions": [("Bite", "+3 + PB", "1d6 + PB", "Melee Weapon Attack: +3 + your Proficiency Bonus to hit.")],
    },
    "wildfire_spirit": {
        "name": "Wildfire Spirit",
        "companion_type": "Druid Spirit",
        "creature_type": "Elemental",
        "size": "Small",
        "cr": "PB",
        "ac_base": 13,
        "ac_pb": False,
        "hp_base": 5,
        "hp_per_lvl": 5,
        "speed": "30 ft., fly 30 ft. (hover)",
        "abilities": {"strength": 10, "dexterity": 14, "constitution": 14, "intelligence": 13, "wisdom": 15, "charisma": 11},
        "senses": "Darkvision 60 ft.",
        "damage_immunities": "Fire",
        "condition_immunities": "Charmed, Frightened, Grappled, Prone, Restrained",
        "traits": [("Enhanced Bond", "Add +1d8 to fire damage or healing spells cast through the spirit.")],
        "actions": [
            ("Flame Seed", "Spell Attack", "1d6 + PB fire", "Ranged Weapon Attack (60 ft.)."),
            ("Fiery Teleportation", "", "1d6 + PB fire", "Teleport 15 ft; deals fire damage to enemies within 5 ft."),
        ],
    },
    "otherworldly_steed": {
        "name": "Otherworldly Steed (2024)",
        "companion_type": "Paladin Steed",
        "creature_type": "Celestial / Fey / Fiend",
        "size": "Large",
        "cr": "Spell Level",
        "ac_base": 14,
        "ac_pb": False,
        "hp_base": 15,
        "hp_per_lvl": 5,
        "speed": "60 ft.",
        "abilities": {"strength": 18, "dexterity": 12, "constitution": 14, "intelligence": 10, "wisdom": 12, "charisma": 8},
        "senses": "Telepathy 1 mile",
        "traits": [("Life Bond", "When you regain HP from a spell, the steed also regains the same amount while within 5 ft.")],
        "actions": [("Otherworldly Slam", "Spell Attack", "1d8 + Spell Level", "Celestial (radiant), Fey (psychic), or Fiend (necrotic).")],
    },
    "familiar_owl": {
        "name": "Owl Familiar",
        "companion_type": "Familiar",
        "creature_type": "Beast / Fey",
        "size": "Tiny",
        "cr": "0",
        "ac_base": 11,
        "ac_pb": False,
        "hp_base": 1,
        "hp_per_lvl": 0,
        "speed": "5 ft., fly 60 ft.",
        "abilities": {"strength": 3, "dexterity": 13, "constitution": 8, "intelligence": 2, "wisdom": 12, "charisma": 7},
        "skill_profs": ["Perception", "Stealth"],
        "senses": "Darkvision 120 ft.",
        "traits": [("Flyby", "Does not provoke opportunity attacks when flying out of enemy reach."), ("Keen Hearing and Sight", "Advantage on Perception checks relying on hearing or sight.")],
        "actions": [("Help", "", "", "Grants Advantage on ally's next attack roll.")],
    },
    "familiar_cat": {
        "name": "Cat Familiar",
        "companion_type": "Familiar",
        "creature_type": "Beast / Fey",
        "size": "Tiny",
        "cr": "0",
        "ac_base": 12,
        "ac_pb": False,
        "hp_base": 2,
        "hp_per_lvl": 0,
        "speed": "40 ft., climb 30 ft.",
        "abilities": {"strength": 3, "dexterity": 15, "constitution": 10, "intelligence": 3, "wisdom": 12, "charisma": 7},
        "skill_profs": ["Perception", "Stealth"],
        "senses": "Darkvision 60 ft.",
        "traits": [("Keen Smell", "Advantage on Perception checks relying on smell.")],
        "actions": [("Claws", "+0", "1 slashing", "Melee Weapon Attack.")],
    },
    "familiar_imp": {
        "name": "Imp Familiar (Pact of the Chain)",
        "companion_type": "Familiar",
        "creature_type": "Fiend",
        "size": "Tiny",
        "cr": "1",
        "ac_base": 13,
        "ac_pb": False,
        "hp_base": 10,
        "hp_per_lvl": 0,
        "speed": "20 ft., fly 40 ft.",
        "abilities": {"strength": 6, "dexterity": 17, "constitution": 13, "intelligence": 11, "wisdom": 12, "charisma": 14},
        "skill_profs": ["Deception", "Insight", "Persuasion", "Stealth"],
        "senses": "Darkvision 120 ft.",
        "damage_resistances": "Cold",
        "damage_immunities": "Fire, Poison",
        "condition_immunities": "Poisoned",
        "traits": [("Devil's Sight", "Magical darkness doesn't impede darkvision."), ("Magic Resistance", "Advantage on saving throws against spells.")],
        "actions": [("Sting", "+5", "1d4+3 piercing + 3d6 poison", "CON save DC 11 for half poison damage.")],
    },
    "warhorse": {
        "name": "Warhorse Mount",
        "companion_type": "Mount",
        "creature_type": "Beast",
        "size": "Large",
        "cr": "1/2",
        "ac_base": 11,
        "ac_pb": False,
        "hp_base": 19,
        "hp_per_lvl": 0,
        "speed": "60 ft.",
        "abilities": {"strength": 18, "dexterity": 12, "constitution": 13, "intelligence": 2, "wisdom": 12, "charisma": 7},
        "senses": "Passive Perception 11",
        "traits": [("Trampling Charge", "If moving 20+ ft straight, DC 14 STR save or Prone + bonus Hooves attack.")],
        "actions": [("Hooves", "+6", "2d6+4 bludgeoning", "Melee Weapon Attack.")],
    },
    "familiar_pseudodragon": {
        "name": "Pseudodragon Familiar (Pact of the Chain)",
        "companion_type": "Familiar",
        "creature_type": "Dragon",
        "size": "Tiny",
        "cr": "1/4",
        "ac_base": 13,
        "ac_pb": False,
        "hp_base": 7,
        "hp_per_lvl": 0,
        "speed": "15 ft., fly 60 ft.",
        "abilities": {"strength": 6, "dexterity": 15, "constitution": 13, "intelligence": 10, "wisdom": 12, "charisma": 10},
        "skill_profs": ["Perception", "Stealth"],
        "senses": "Blindsight 10 ft., Darkvision 60 ft.",
        "traits": [
            ("Keen Senses", "Advantage on Wisdom (Perception) checks relying on sight, hearing, or smell."),
            ("Magic Resistance", "Advantage on saving throws against spells and other magical effects."),
            ("Limited Telepathy", "Communicates simple ideas, emotions, and images telepathically within 100 ft."),
        ],
        "actions": [
            ("Bite", "+4", "1d4+2 piercing", "Melee Weapon Attack."),
            ("Sting", "+4", "1d4+2 piercing", "Target makes DC 11 CON save or is Poisoned for 1 hour (unconscious on fail by 5+)."),
        ],
    },
    "familiar_sprite": {
        "name": "Sprite Familiar (Pact of the Chain)",
        "companion_type": "Familiar",
        "creature_type": "Fey",
        "size": "Tiny",
        "cr": "1/4",
        "ac_base": 15,
        "ac_pb": False,
        "hp_base": 2,
        "hp_per_lvl": 0,
        "speed": "10 ft., fly 40 ft.",
        "abilities": {"strength": 3, "dexterity": 18, "constitution": 10, "intelligence": 14, "wisdom": 13, "charisma": 11},
        "skill_profs": ["Perception", "Stealth"],
        "senses": "Passive Perception 13",
        "traits": [
            ("Heart Sight", "Touches a creature to learn its emotional state and alignment (CHA save DC 10)."),
        ],
        "actions": [
            ("Longsword", "+2", "1 slashing", "Melee Weapon Attack."),
            ("Shortbow", "+6", "1 piercing", "Ranged Weapon Attack (40/160 ft.); DC 10 CON save or Poisoned for 1 minute."),
            ("Invisibility", "", "", "Magically turns invisible until it attacks, casts a spell, or loses concentration."),
        ],
    },
    "eldritch_cannon": {
        "name": "Eldritch Cannon",
        "companion_type": "Artillerist Construct",
        "creature_type": "Construct",
        "size": "Small",
        "cr": "PB",
        "ac_base": 18,
        "ac_pb": False,
        "hp_base": 0,
        "hp_per_lvl": 5,
        "speed": "15 ft., climb 15 ft.",
        "abilities": {"strength": 10, "dexterity": 10, "constitution": 10, "intelligence": 10, "wisdom": 10, "charisma": 10},
        "senses": "None",
        "damage_immunities": "Poison, Psychic",
        "condition_immunities": "All Conditions",
        "traits": [
            ("Magical Object", "Can be Tiny (held in one hand) or Small (walks 15 ft.); uses your Spell Attack & Save DC."),
        ],
        "actions": [
            ("Force Ballista", "Spell Attack", "2d8 force", "Ranged Spell Attack (120 ft.); pushes target 5 ft. away."),
            ("Flamethrower", "", "2d8 fire", "15-ft. cone; DEX save for half damage."),
            ("Protector", "", "1d8 + Mod temp HP", "Grants temporary HP to creatures of your choice within 10 ft."),
        ],
    },
    "find_steed_mastiff": {
        "name": "Find Steed (Mastiff)",
        "companion_type": "Mount",
        "creature_type": "Celestial / Fey / Fiend",
        "size": "Medium",
        "cr": "1/8",
        "ac_base": 12,
        "ac_pb": False,
        "hp_base": 5,
        "hp_per_lvl": 0,
        "speed": "40 ft.",
        "abilities": {"strength": 13, "dexterity": 14, "constitution": 12, "intelligence": 6, "wisdom": 12, "charisma": 7},
        "skill_profs": ["Perception"],
        "senses": "Passive Perception 13",
        "traits": [
            ("Keen Hearing and Smell", "Advantage on Wisdom (Perception) checks relying on hearing or smell."),
            ("Bonded Mount", "Communicates telepathically within 1 mile; spells targeting only you can also target your steed."),
        ],
        "actions": [("Bite", "+3", "1d6+1 piercing", "Melee Weapon Attack; target must succeed on DC 11 STR save or be knocked Prone.")],
    },
    "sidekick_warrior": {
        "name": "Warrior Sidekick",
        "companion_type": "Sidekick",
        "creature_type": "Humanoid",
        "size": "Medium",
        "cr": "Level",
        "ac_base": 15,
        "ac_pb": False,
        "hp_base": 6,
        "hp_per_lvl": 6,
        "speed": "30 ft.",
        "abilities": {"strength": 16, "dexterity": 13, "constitution": 14, "intelligence": 10, "wisdom": 11, "charisma": 10},
        "saving_throw_profs": ["strength", "constitution"],
        "skill_profs": ["Athletics", "Perception"],
        "senses": "Passive Perception 10",
        "traits": [
            ("Martial Role (Attacker / Defender)", "+2 bonus to attack rolls OR reaction to impose Disadvantage on attacks near you."),
            ("Second Wind", "Bonus action to regain 1d10 + sidekick level HP (1/Short or Long Rest)."),
        ],
        "actions": [("Longsword", "+3 + PB", "1d8+3 slashing", "Melee Weapon Attack (1d10+3 versatile).")],
    },
    "custom": {
        "name": "Custom Companion",
        "companion_type": "Custom",
        "creature_type": "Beast",
        "size": "Medium",
        "cr": "1",
        "ac_base": 13,
        "ac_pb": False,
        "hp_base": 10,
        "hp_per_lvl": 4,
        "speed": "30 ft.",
        "abilities": {"strength": 12, "dexterity": 14, "constitution": 14, "intelligence": 8, "wisdom": 12, "charisma": 10},
        "senses": "Darkvision 60 ft.",
        "traits": [],
        "actions": [("Strike", "+4", "1d6+2", "Melee Weapon Attack.")],
    },
}


def create_companion_from_template(
    template_key: str,
    owner_state: Optional[CharacterState] = None,
    owner_comp: Optional[ComputedCharacter] = None,
) -> CompanionState:
    actual_key = template_key if template_key in COMPANION_TEMPLATES else "custom"
    tpl = COMPANION_TEMPLATES[actual_key]
    owner_lvl = owner_state.level if owner_state else 1
    if actual_key in ("steel_defender", "homunculus", "eldritch_cannon") and owner_comp is not None:
        art_lvls = [
            clvl for _cid, cname, clvl in owner_comp.class_levels if "artificer" in cname.lower()
        ]
        if art_lvls:
            owner_lvl = max(art_lvls)
    owner_pb = owner_comp.proficiency_bonus if owner_comp else 2
    owner_sc = owner_comp.spellcasting if owner_comp else None
    owner_atk = owner_sc.attack_bonus if owner_sc else (owner_pb + 3)
    if actual_key in ("steel_defender", "homunculus", "eldritch_cannon") and owner_comp is not None:
        owner_mod = owner_comp.ability_modifiers.get("intelligence", owner_sc.ability_mod if owner_sc else 3)
    else:
        owner_mod = owner_sc.ability_mod if owner_sc else 3

    ac_val = tpl["ac_base"] + (owner_pb if tpl.get("ac_pb") else 0)
    if actual_key == "steel_defender" and owner_lvl >= 15:
        ac_val += 2
    hp_val = tpl["hp_base"] + tpl.get("hp_per_lvl", 0) * owner_lvl + (owner_mod if tpl.get("hp_add_mod") else 0)
    hp_val = max(1, hp_val)
    if actual_key == "homunculus":
        hit_dice_str = f"{max(1, owner_lvl)}d4"
    elif tpl.get("hp_per_lvl", 0) > 0:
        hit_dice_str = f"{max(1, owner_lvl)}d8"
    else:
        hit_dice_str = "1d4"

    return CompanionState(
        name=tpl["name"],
        template_key=actual_key,
        companion_type=tpl["companion_type"],
        creature_type=tpl["creature_type"],
        size=tpl["size"],
        cr=tpl["cr"],
        ruleset=owner_state.ruleset if owner_state else "5e",
        owner_name=owner_state.name if owner_state else "",
        owner_level=owner_lvl,
        owner_proficiency=owner_pb,
        owner_spell_attack=owner_atk,
        owner_ability_mod=owner_mod,
        scale_with_owner=actual_key != "custom" and (tpl.get("hp_per_lvl", 0) > 0 or bool(tpl.get("ac_pb"))),
        ac=ac_val,
        max_hp=hp_val,
        current_hp=hp_val,
        hit_dice=hit_dice_str,
        speed=tpl["speed"],
        abilities=dict(tpl["abilities"]),
        saving_throw_profs=list(tpl.get("saving_throw_profs", [])),
        skill_profs=list(tpl.get("skill_profs", [])),
        senses=tpl.get("senses", ""),
        damage_resistances=tpl.get("damage_resistances", ""),
        damage_immunities=tpl.get("damage_immunities", ""),
        condition_immunities=tpl.get("condition_immunities", ""),
        traits=[CompanionTrait(n, d) for n, d in tpl.get("traits", [])],
        actions=[CompanionAction(n, ab, dmg, desc) for n, ab, dmg, desc in tpl.get("actions", [])],
    )


def compute_companion_stats(comp: CompanionState) -> dict:
    """Compute effective AC, HP, modifiers, saves, skills, and scaled attack strings."""
    pb = comp.owner_proficiency if comp.scale_with_owner else max(2, 2 + (comp.owner_level - 1) // 4)
    tpl = COMPANION_TEMPLATES.get(comp.template_key)
    eff_ac = comp.ac
    eff_hp = comp.max_hp
    if comp.scale_with_owner and tpl is not None and comp.template_key != "custom":
        eff_ac = tpl["ac_base"] + (pb if tpl.get("ac_pb") else 0)
        if comp.template_key == "steel_defender" and comp.owner_level >= 15:
            eff_ac += 2
        eff_hp = max(
            1,
            tpl["hp_base"]
            + tpl.get("hp_per_lvl", 0) * comp.owner_level
            + (comp.owner_ability_mod if tpl.get("hp_add_mod") else 0),
        )

    mods = {ab: (comp.abilities.get(ab, 10) - 10) // 2 for ab in ABILITIES}
    saves = {
        ab: mods[ab] + (pb if ab in comp.saving_throw_profs else 0)
        for ab in ABILITIES
    }
    skills = {
        sk_name: mods[ab]
        + (
            (2 * pb if (sk_name == "Perception" and comp.template_key in ("steel_defender", "homunculus")) else pb)
            if sk_name in comp.skill_profs
            else 0
        )
        for sk_name, ab in SKILLS
    }
    passive_perc = 10 + skills.get("Perception", mods["wisdom"])
    return {
        "ac": eff_ac,
        "max_hp": eff_hp,
        "proficiency": pb,
        "mods": mods,
        "saves": saves,
        "skills": skills,
        "passive_perception": passive_perc,
    }


def compute_companion_scaling_hint(comp: CompanionState) -> str:
    """Return a concise human-readable scaling formula for the active template."""
    if not comp.scale_with_owner:
        return "Manual AC & Max HP (owner scaling disabled)"
    tpl = COMPANION_TEMPLATES.get(comp.template_key)
    if tpl is None or comp.template_key == "custom":
        return f"Custom stats • PB +{comp.owner_proficiency} (Lv {comp.owner_level})"
    ac_part = f"{tpl['ac_base']} + PB" if tpl.get("ac_pb") else f"{tpl['ac_base']}"
    hp_parts: list[str] = []
    if tpl.get("hp_base", 0):
        hp_parts.append(str(tpl["hp_base"]))
    if tpl.get("hp_per_lvl", 0):
        hp_parts.append(f"{tpl['hp_per_lvl']}×Lv")
    if tpl.get("hp_add_mod"):
        hp_parts.append("Mod")
    hp_part = " + ".join(hp_parts) if hp_parts else str(comp.max_hp)
    return f"Scaling active: AC = {ac_part} • HP = {hp_part} • PB +{comp.owner_proficiency}"


def save_dndcomp(comp: CompanionState, path: Path) -> None:
    """Save a standalone .dndcomp XML companion file."""
    path = Path(path)
    stats = compute_companion_stats(comp)
    root = etree.Element("companion", version="1.0")

    disp = etree.SubElement(root, "display-properties")
    etree.SubElement(disp, "name").text = comp.name
    etree.SubElement(disp, "type").text = comp.companion_type
    etree.SubElement(disp, "creature-type").text = comp.creature_type
    etree.SubElement(disp, "size").text = comp.size
    etree.SubElement(disp, "cr").text = comp.cr
    etree.SubElement(disp, "ruleset").text = comp.ruleset or "5e"
    etree.SubElement(disp, "owner").text = comp.owner_name
    etree.SubElement(disp, "level").text = str(comp.owner_level)
    if comp.campaign:
        etree.SubElement(disp, "campaign").text = comp.campaign
    etree.SubElement(disp, "ac").text = str(stats["ac"])
    etree.SubElement(disp, "hp").text = str(stats["max_hp"])
    etree.SubElement(disp, "speed").text = comp.speed
    if comp.portrait_path:
        etree.SubElement(disp, "portrait").text = comp.portrait_path
    if comp.portrait_base64:
        etree.SubElement(disp, "portrait-data").text = comp.portrait_base64

    body = etree.SubElement(root, "data")
    etree.SubElement(body, "template").text = comp.template_key
    etree.SubElement(body, "scale-with-owner").text = "true" if comp.scale_with_owner else "false"
    etree.SubElement(body, "owner-proficiency").text = str(comp.owner_proficiency)
    etree.SubElement(body, "owner-spell-attack").text = str(comp.owner_spell_attack)
    etree.SubElement(body, "owner-ability-mod").text = str(comp.owner_ability_mod)
    etree.SubElement(body, "ac").text = str(comp.ac)
    etree.SubElement(body, "max-hp").text = str(comp.max_hp)
    etree.SubElement(body, "current-hp").text = str(comp.current_hp)
    etree.SubElement(body, "temp-hp").text = str(comp.temp_hp)
    etree.SubElement(body, "hit-dice").text = comp.hit_dice
    etree.SubElement(body, "speed").text = comp.speed
    etree.SubElement(body, "senses").text = comp.senses
    etree.SubElement(body, "languages").text = comp.languages
    etree.SubElement(body, "damage-resistances").text = comp.damage_resistances
    etree.SubElement(body, "damage-immunities").text = comp.damage_immunities
    etree.SubElement(body, "condition-immunities").text = comp.condition_immunities
    etree.SubElement(body, "notes").text = comp.notes

    ab_node = etree.SubElement(body, "abilities")
    for ab in ABILITIES:
        etree.SubElement(ab_node, ab).text = str(comp.abilities.get(ab, 10))

    saves_node = etree.SubElement(body, "saving-throws")
    for sv in comp.saving_throw_profs:
        etree.SubElement(saves_node, "save").text = sv

    skills_node = etree.SubElement(body, "skills")
    for sk in comp.skill_profs:
        etree.SubElement(skills_node, "skill").text = sk

    traits_node = etree.SubElement(body, "traits")
    for tr in comp.traits:
        tn = etree.SubElement(traits_node, "trait", name=tr.name)
        tn.text = tr.description

    actions_node = etree.SubElement(body, "actions")
    for act in comp.actions:
        an = etree.SubElement(
            actions_node,
            "action",
            name=act.name,
            attack=act.attack_bonus,
            damage=act.damage,
        )
        an.text = act.description

    if comp.conditions:
        conds_node = etree.SubElement(body, "conditions")
        for cond in comp.conditions:
            c_txt = str(cond or "").strip()
            if c_txt:
                etree.SubElement(conds_node, "condition").text = c_txt

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True))


def load_dndcomp(path: Path) -> CompanionState:
    """Load a standalone .dndcomp XML companion file."""
    path = Path(path)
    parser = etree.XMLParser(recover=True, remove_comments=True)
    tree = etree.parse(str(path), parser)
    root = tree.getroot()
    if root is None:
        raise ValueError(f"Invalid .dndcomp file: {path}")

    comp = CompanionState(file_path=str(path))
    disp = root.find("display-properties")
    if disp is not None:
        comp.name = (disp.findtext("name") or comp.name).strip()
        comp.companion_type = (disp.findtext("type") or comp.companion_type).strip()
        comp.creature_type = (disp.findtext("creature-type") or comp.creature_type).strip()
        comp.size = (disp.findtext("size") or comp.size).strip()
        comp.cr = (disp.findtext("cr") or comp.cr).strip()
        comp.ruleset = (disp.findtext("ruleset") or comp.ruleset).strip()
        comp.owner_name = (disp.findtext("owner") or "").strip()
        comp.campaign = (disp.findtext("campaign") or "").strip()
        lvl_s = (disp.findtext("level") or "1").strip()
        if lvl_s.isdigit():
            comp.owner_level = max(1, min(20, int(lvl_s)))
        comp.portrait_path = (disp.findtext("portrait") or "").strip()
        comp.portrait_base64 = (disp.findtext("portrait-data") or "").strip()

    body = root.find("data")
    if body is not None:
        comp.template_key = (body.findtext("template") or comp.template_key).strip()
        comp.scale_with_owner = (body.findtext("scale-with-owner") or "true").strip().lower() == "true"
        for tag, attr in (
            ("owner-proficiency", "owner_proficiency"),
            ("owner-spell-attack", "owner_spell_attack"),
            ("owner-ability-mod", "owner_ability_mod"),
            ("ac", "ac"),
            ("max-hp", "max_hp"),
            ("current-hp", "current_hp"),
            ("temp-hp", "temp_hp"),
        ):
            val = (body.findtext(tag) or "").strip()
            if val.lstrip("-").isdigit():
                setattr(comp, attr, int(val))
        comp.hit_dice = (body.findtext("hit-dice") or comp.hit_dice).strip()
        comp.speed = (body.findtext("speed") or comp.speed).strip()
        comp.senses = (body.findtext("senses") or "").strip()
        comp.languages = (body.findtext("languages") or "").strip()
        comp.damage_resistances = (body.findtext("damage-resistances") or "").strip()
        comp.damage_immunities = (body.findtext("damage-immunities") or "").strip()
        comp.condition_immunities = (body.findtext("condition-immunities") or "").strip()
        comp.notes = (body.findtext("notes") or "").strip()

        ab_node = body.find("abilities")
        if ab_node is not None:
            for ab in ABILITIES:
                v = (ab_node.findtext(ab) or "").strip()
                if v.isdigit():
                    comp.abilities[ab] = int(v)

        comp.saving_throw_profs = [
            (n.text or "").strip().lower()
            for n in body.findall("saving-throws/save")
            if (n.text or "").strip()
        ]
        comp.skill_profs = [
            (n.text or "").strip()
            for n in body.findall("skills/skill")
            if (n.text or "").strip()
        ]
        comp.traits = [
            CompanionTrait(
                name=(n.get("name") or "").strip(),
                description=(n.text or "").strip(),
            )
            for n in body.findall("traits/trait")
        ]
        comp.actions = [
            CompanionAction(
                name=(n.get("name") or "").strip(),
                attack_bonus=(n.get("attack") or "").strip(),
                damage=(n.get("damage") or "").strip(),
                description=(n.text or "").strip(),
            )
            for n in body.findall("actions/action")
        ]
        comp.conditions = [
            (n.text or "").strip()
            for n in body.findall("conditions/condition")
            if (n.text or "").strip()
        ]
    return comp


def _fmt_signed(val: int) -> str:
    return f"+{val}" if val >= 0 else str(val)


def _resolve_companion_formula(text: str, comp: CompanionState, pb: int) -> str:
    """Annotate dynamic template tokens (Spell Attack, + PB, + Mod) with live numbers."""
    raw = (text or "").strip()
    if not raw or not comp.scale_with_owner:
        return raw
    if raw.lower() == "spell attack":
        return f"Spell Attack ({_fmt_signed(comp.owner_spell_attack)})"
    out = raw
    if re.search(r"\bPB\b", out):
        out = f"{out} [PB={pb}]"
    if re.search(r"\bMod\b", out):
        out = f"{out} [Mod={_fmt_signed(comp.owner_ability_mod)}]"
    return out


def render_companion_sheet_html(
    comp: CompanionState, for_pdf: bool = False, theme: str = "dark"
) -> str:
    """Render a full stat-block & character sheet HTML for a Companion."""
    stats = compute_companion_stats(comp)
    is_light = for_pdf or str(theme).lower() == "light"
    fg = "#111827" if for_pdf else ("#1f1f1f" if is_light else "#eef0f3")
    muted = "#4b5563" if for_pdf else ("#5f6368" if is_light else "#9aa0a6")
    card_bg = "#f8fafc" if is_light else "#1d1f24"
    elev_bg = "#f1f3f4" if is_light else "#24262c"
    border = "#cbd5e1" if for_pdf else ("#dadce0" if is_light else "#2c2f36")
    accent = "#0f766e" if is_light else "#34d399"
    header_bg = "#0f3d36" if is_light else "#162a24"
    badge_bg = "#e6f4f1" if is_light else "#162a24"

    ab_cells = "".join(
        f"<td align='center' style='border:1px solid {border}; background:{card_bg}; padding:4px 2px;'>"
        f"<b style='color:{muted}; font-size:8.6pt;'>{ABILITY_ABBR[ab]}</b><br/>"
        f"<span style='font-size:11pt; font-weight:bold;'>{comp.abilities.get(ab, 10)}</span><br/>"
        f"<span style='color:{accent}; font-size:9pt;'>({_fmt_signed(stats['mods'][ab])})</span></td>"
        for ab in ABILITIES
    )
    saves_txt = ", ".join(
        f"{'*' if ab in comp.saving_throw_profs else ''}{ABILITY_ABBR[ab]} {_fmt_signed(stats['saves'][ab])}"
        for ab in ABILITIES
    )
    skills_txt = ", ".join(
        f"<b>{sk}</b> {_fmt_signed(stats['skills'][sk])}"
        for sk in comp.skill_profs
        if sk in stats["skills"]
    ) or "None"

    traits_html = "".join(
        f"<div style='background:{elev_bg}; border:1px solid {border}; border-radius:6px; padding:7px 10px; margin-bottom:6px;'>"
        f"<b>{html.escape(t.name)}.</b> {html.escape(t.description)}</div>"
        for t in comp.traits
    ) or f"<p style='color:{muted};'>None</p>"

    pb = stats["proficiency"]
    actions_rows = []
    for a in comp.actions:
        atk_txt = _resolve_companion_formula(a.attack_bonus, comp, pb)
        dmg_txt = _resolve_companion_formula(a.damage, comp, pb)
        badges = []
        if atk_txt:
            badges.append(
                f"<span style='background:{badge_bg}; color:{accent}; border:1px solid {border}; "
                f"padding:1px 6px; border-radius:4px; font-size:8.8pt;'>{html.escape(atk_txt)}</span>"
            )
        if dmg_txt:
            badges.append(
                f"<span style='background:{card_bg}; color:{fg}; border:1px solid {border}; "
                f"padding:1px 6px; border-radius:4px; font-size:8.8pt;'>{html.escape(dmg_txt)}</span>"
            )
        badge_html = (" &nbsp;" + " ".join(badges)) if badges else ""
        desc_html = f"<div style='margin-top:3px;'>{html.escape(a.description)}</div>" if a.description else ""
        actions_rows.append(
            f"<div style='background:{elev_bg}; border:1px solid {border}; border-radius:6px; padding:7px 10px; margin-bottom:6px;'>"
            f"<b>{html.escape(a.name)}</b>{badge_html}{desc_html}</div>"
        )
    actions_html = "".join(actions_rows) or f"<p style='color:{muted};'>None</p>"

    portrait_td = ""
    if comp.portrait_base64:
        portrait_td = (
            f"<td width='74' align='right' valign='middle'>"
            f"<img src='data:image/png;base64,{comp.portrait_base64}' width='66' height='66' /></td>"
        )

    owner_txt = f" • Master: {comp.owner_name} (Lv {comp.owner_level})" if comp.owner_name else ""
    init_str = _fmt_signed(stats["mods"]["dexterity"])
    notes_html = html.escape(comp.notes).replace("\n", "<br/>")
    return f"""
    <html>
    <body style='font-family:sans-serif; font-size:9.8pt; color:{fg};'>
      <div style='background-color:{header_bg}; color:#ffffff; padding:10px 14px; border-radius:6px;'>
        <table width='100%' cellspacing='0' cellpadding='0'>
          <tr>
            <td valign='middle'>
              <h2 style='margin:0; color:#ffffff;'>{html.escape(comp.name)}</h2>
              <div style='color:#a7f3d0; font-size:9.5pt;'>
                {html.escape(comp.size)} {html.escape(comp.creature_type)} • {html.escape(comp.companion_type)} • CR {html.escape(comp.cr)} • {html.escape(comp.ruleset or '5e')}{html.escape(owner_txt)}
              </div>
            </td>
            {portrait_td}
          </tr>
        </table>
      </div>
      <p style='margin-top:10px; line-height:1.45;'>
        <b>Armor Class:</b> {stats['ac']} &bull;
        <b>Hit Points:</b> {comp.current_hp} / {stats['max_hp']} (Temp: {comp.temp_hp}, Hit Dice: {html.escape(comp.hit_dice)}) &bull;
        <b>Initiative:</b> {init_str} &bull;
        <b>Speed:</b> {html.escape(comp.speed)} &bull;
        <b>PB:</b> +{stats['proficiency']} &bull;
        <b>Passive Perception:</b> {stats['passive_perception']}
      </p>
      <table width='100%' cellspacing='4' cellpadding='2'><tr>{ab_cells}</tr></table>
      <p><b>Saving Throws:</b> {html.escape(saves_txt)}</p>
      <p><b>Skill Proficiencies:</b> {skills_txt}</p>
      <p><b>Senses:</b> {html.escape(comp.senses or '—')} &bull; <b>Languages:</b> {html.escape(comp.languages or '—')}</p>
      {f"<p><b>Damage Resistances:</b> {html.escape(comp.damage_resistances)}</p>" if comp.damage_resistances else ""}
      {f"<p><b>Damage Immunities:</b> {html.escape(comp.damage_immunities)}</p>" if comp.damage_immunities else ""}
      {f"<p><b>Condition Immunities:</b> {html.escape(comp.condition_immunities)}</p>" if comp.condition_immunities else ""}
      <hr/>
      <h3 style='color:{accent}; margin-bottom:6px;'>Traits</h3>
      {traits_html}
      <h3 style='color:{accent}; margin-bottom:6px;'>Actions</h3>
      {actions_html}
      {f"<hr/><h3 style='color:{accent}; margin-bottom:4px;'>Notes</h3><p>{notes_html}</p>" if comp.notes else ""}
    </body>
    </html>
    """


_COMPANION_SPEED_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("walk", "Check Box8", "Text13"),
    ("fly", "Check Box9", "Text14"),
    ("swim", "Check Box10", "Text15"),
    ("climb", "Check Box11", "Text16"),
    ("burrow", "Check Box12", "Text17"),
)

_COMPANION_ABILITY_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("strength", "Text23", "Text24"),
    ("dexterity", "Text22", "Text25"),
    ("constitution", "Text21", "Text26"),
    ("intelligence", "Text20", "Text27"),
    ("wisdom", "Text19", "Text28"),
    ("charisma", "Text18", "Text29"),
)

_COMPANION_SAVE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("strength", "Check Box30.0", "Text31"),
    ("dexterity", "Check Box30.1", "Text32"),
    ("constitution", "Check Box30.2", "Text33"),
    ("intelligence", "Check Box30.3", "Text34"),
    ("wisdom", "Check Box30.4", "Text35"),
    ("charisma", "Check Box30.5", "Text36"),
)

_COMPANION_DAMAGE_LEFT = (
    "bludgeoning",
    "piercing",
    "slashing",
    "cold",
    "fire",
    "poison",
    "acid",
)

_COMPANION_DAMAGE_RIGHT = (
    "psychic",
    "necrotic",
    "radiant",
    "lightning",
    "thunder",
    "force",
)

_COMPANION_CONDITION_FIELDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("blind", "blinded"), "Check Box40.0"),
    (("charm", "charmed"), "Check Box40.1"),
    (("deafen", "deafened"), "Check Box40.2"),
    (("frighten", "frightened"), "Check Box40.3"),
    (("grapple", "grappled"), "Check Box40.4"),
    (("incapacitate", "incapacitated"), "Check Box40.5"),
    (("paralyze", "paralyzed"), "Check Box41.0"),
    (("petrify", "petrified"), "Check Box41.1"),
    (("poison", "poisoned"), "Check Box41.2"),
    (("prone",), "Check Box41.3"),
    (("restrain", "restrained"), "Check Box41.4"),
    (("stun", "stunned"), "Check Box41.5"),
)

_COMPANION_SKILL_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("Acrobatics", "Check Box48.0.0", "Text70.0.0.0"),
    ("Animal Handling", "Check Box48.1.0", "Text70.1.0.0"),
    ("Arcana", "Check Box48.2.0", "Text70.2.0.0"),
    ("Athletics", "Check Box48.3.0", "Text70.3.0.0"),
    ("Deception", "Check Box48.4.0", "Text70.4.0.0"),
    ("History", "Check Box48.5.0", "Text70.5.0.0"),
    ("Insight", "Check Box48.0.1.0", "Text70.0.1"),
    ("Intimidation", "Check Box48.1.1.0", "Text70.1.1"),
    ("Investigation", "Check Box48.2.1.0", "Text70.2.1"),
    ("Medicine", "Check Box48.3.1.0", "Text70.3.1"),
    ("Nature", "Check Box48.4.1.0", "Text70.4.1"),
    ("Perception", "Check Box48.5.1.0", "Text70.5.1"),
    ("Performance", "Check Box48.0.1.1", "Text70.0.0.1"),
    ("Persuasion", "Check Box48.1.1.1", "Text70.1.0.1"),
    ("Religion", "Check Box48.2.1.1", "Text70.2.0.1"),
    ("Sleight of Hand", "Check Box48.3.1.1", "Text70.3.0.1"),
    ("Stealth", "Check Box48.4.1.1", "Text70.4.0.1"),
    ("Survival", "Check Box48.5.1.1", "Text70.5.0.1"),
)

_COMPANION_SENSE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("blindsight", "Check Box69.0", "Text50"),
    ("darkvision", "Check Box69.1", "Text51"),
    ("tremorsense", "Check Box69.2", "Text52"),
    ("truesight", "Check Box69.3", "Text53"),
)

_COMPANION_ACTION_ROWS: tuple[tuple[str, str, str], ...] = (
    ("Text55.0", "Text56", "Text59"),
    ("Text55.1", "Text57", "Text60"),
    ("Text55.2", "Text58", "Text61"),
)

_SIZE_CARRY_MULTIPLIER: dict[str, float] = {
    "tiny": 0.5,
    "small": 1.0,
    "medium": 1.0,
    "large": 2.0,
    "huge": 4.0,
    "gargantuan": 8.0,
}


def _parse_companion_speeds(speed_text: str) -> dict[str, str]:
    """Parse companion speed string into walk/fly/swim/climb/burrow entries."""
    speeds: dict[str, str] = {}
    for raw_part in re.split(r"[,;]", speed_text or ""):
        part = raw_part.strip()
        if not part:
            continue
        low = part.lower()
        matched = False
        for mode in ("fly", "swim", "climb", "burrow", "walk"):
            if low.startswith(mode):
                val = part[len(mode):].strip(" :")
                speeds[mode] = val or part
                matched = True
                break
        if not matched and re.match(r"^\d+", part):
            speeds["walk"] = part
    return speeds


def _parse_companion_senses(senses_text: str) -> tuple[dict[str, str], list[str]]:
    """Parse companion senses into standard PDF sense boxes plus any extra entries."""
    parsed: dict[str, str] = {}
    extra: list[str] = []
    for raw_part in re.split(r"[,;]", senses_text or ""):
        part = raw_part.strip()
        if not part:
            continue
        low = part.lower()
        if low.startswith("passive perception"):
            continue
        matched = False
        for sense_key in ("blindsight", "darkvision", "tremorsense", "truesight"):
            if low.startswith(sense_key):
                val = part[len(sense_key):].strip(" :")
                parsed[sense_key] = val or part
                matched = True
                break
        if not matched:
            extra.append(part)
    return parsed, extra


def _resolve_companion_pb_expr(expr: str, pb: int, spell_attack: int) -> str:
    """Resolve scaling placeholders like 'Spell Attack' or '+3 + PB' into concrete values."""
    text = (expr or "").strip()
    if not text:
        return ""
    if text.lower() in ("spell attack", "your spell attack", "your spell attack modifier"):
        return _fmt_signed(spell_attack)
    if text.upper() == "PB":
        return f"+{pb}"
    text = re.sub(
        r"\b(?:your\s+)?spell\s+attack(?:\s+modifier)?\b",
        _fmt_signed(spell_attack),
        text,
        flags=re.IGNORECASE,
    )
    standalone = re.fullmatch(r"([+-]?\s*\d+)\s*\+\s*PB", text, flags=re.IGNORECASE)
    if standalone:
        base = int(standalone.group(1).replace(" ", ""))
        return _fmt_signed(base + pb)
    text = re.sub(
        r"\+\s*(\d+)\s*\+\s*PB\b",
        lambda m: f"+ {int(m.group(1)) + pb}",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\bPB\b", str(pb), text, flags=re.IGNORECASE)
    return text


def _build_companion_field_map(
    comp: CompanionState,
) -> tuple[dict[str, str], set[str], dict[str, str], dict[str, int]]:
    """Map CompanionState to the 164 AcroForm fields of companion_sheet.pdf."""
    stats = compute_companion_stats(comp)
    text: dict[str, str] = {}
    checked: set[str] = set()
    da_overrides: dict[str, str] = {}
    ff_overrides: dict[str, int] = {}

    owner_bonded = comp.owner_name.strip()
    if owner_bonded and comp.owner_level > 0:
        owner_bonded = f"{owner_bonded} (Lv {comp.owner_level})"

    text["Text1"] = comp.name
    text["Text2"] = comp.companion_type
    text["Text4"] = owner_bonded
    text["Text6"] = comp.size
    text["Text7"] = comp.creature_type

    speeds = _parse_companion_speeds(comp.speed)
    for mode, chk_name, txt_name in _COMPANION_SPEED_FIELDS:
        if mode in speeds:
            checked.add(chk_name)
            text[txt_name] = speeds[mode]

    for ab, score_field, mod_field in _COMPANION_ABILITY_FIELDS:
        score = int(comp.abilities.get(ab, 10))
        mod = int(stats["mods"][ab])
        text[score_field] = str(score)
        text[mod_field] = _fmt_signed(mod)

    save_profs = {s.strip().lower() for s in comp.saving_throw_profs}
    for ab, chk_name, txt_name in _COMPANION_SAVE_FIELDS:
        if ab in save_profs:
            checked.add(chk_name)
        text[txt_name] = _fmt_signed(int(stats["saves"][ab]))

    text["Text43"] = str(stats["ac"])
    text["Text46"] = (
        f"{comp.current_hp} / {stats['max_hp']}"
        if comp.current_hp != stats["max_hp"]
        else str(stats["max_hp"])
    )
    if comp.temp_hp > 0:
        text["Text47"] = str(comp.temp_hp)
    text["Text37"] = _fmt_signed(int(stats["mods"]["dexterity"]))
    text["Text42"] = str(stats["passive_perception"])

    extra_load_notes: list[str] = []

    dmg_left_idx = {name: i for i, name in enumerate(_COMPANION_DAMAGE_LEFT)}
    dmg_right_idx = {name: i for i, name in enumerate(_COMPANION_DAMAGE_RIGHT)}

    def _apply_damage_clauses(raw_text: str, default_col: int, unmatched_prefix: str) -> None:
        if not raw_text.strip():
            return
        for clause in re.split(r"[;\n]", raw_text):
            clause_clean = clause.strip()
            if not clause_clean:
                continue
            low = clause_clean.lower()
            col = default_col
            if "immun" in low:
                col = 0
            elif "resist" in low:
                col = 1
            elif "vulnerab" in low:
                col = 2
            matched_any = False
            for dtype, row in dmg_left_idx.items():
                if re.search(rf"\b{dtype}\b", low):
                    checked.add(f"Check Box38.{row}.{col}")
                    matched_any = True
            for dtype, row in dmg_right_idx.items():
                if re.search(rf"\b{dtype}\b", low):
                    checked.add(f"Check Box39.{row}.{col}")
                    matched_any = True
            if not matched_any:
                extra_load_notes.append(f"{unmatched_prefix}: {clause_clean}")

    _apply_damage_clauses(comp.damage_resistances, 1, "Damage Resistances")
    _apply_damage_clauses(comp.damage_immunities, 0, "Damage")

    if comp.condition_immunities.strip():
        cond_unmatched: list[str] = []
        for raw_cond in re.split(r"[,;\n]", comp.condition_immunities):
            cond = raw_cond.strip()
            if not cond:
                continue
            low = cond.lower()
            matched = False
            for aliases, chk_name in _COMPANION_CONDITION_FIELDS:
                if any(re.search(rf"\b{alias}\b", low) for alias in aliases):
                    checked.add(chk_name)
                    matched = True
                    break
            if not matched:
                cond_unmatched.append(cond)
        if cond_unmatched:
            extra_load_notes.append(f"Condition Immunities: {', '.join(cond_unmatched)}")

    skill_profs = {s.strip().lower() for s in comp.skill_profs}
    for skill_name, chk_name, txt_name in _COMPANION_SKILL_FIELDS:
        if skill_name.lower() in skill_profs:
            checked.add(chk_name)
        if skill_name in stats["skills"]:
            text[txt_name] = _fmt_signed(int(stats["skills"][skill_name]))

    senses_map, extra_senses = _parse_companion_senses(comp.senses)
    for sense_key, chk_name, txt_name in _COMPANION_SENSE_FIELDS:
        if sense_key in senses_map:
            checked.add(chk_name)
            text[txt_name] = senses_map[sense_key]
    if extra_senses:
        extra_load_notes.append(f"Senses: {', '.join(extra_senses)}")

    str_score = int(comp.abilities.get("strength", 10))
    size_mult = _SIZE_CARRY_MULTIPLIER.get((comp.size or "medium").strip().lower(), 1.0)
    carry_cap = int(round(str_score * 15 * size_mult))
    text["Text63"] = f"{carry_cap} lb."

    pb = int(stats["proficiency"])
    cr_display = _resolve_companion_pb_expr(comp.cr or "—", pb, comp.owner_spell_attack)
    load_lines = [
        f"PB: +{pb} | CR: {cr_display} | Hit Dice: {comp.hit_dice or '—'}",
    ]
    if comp.languages.strip():
        load_lines.append(f"Languages: {comp.languages.strip()}")
    load_lines.extend(extra_load_notes)
    if comp.notes.strip():
        load_lines.append(f"Notes: {comp.notes.strip()}")
    text["Text67"] = "\n".join(load_lines)

    atk_actions = [a for a in comp.actions if a.attack_bonus.strip() or a.damage.strip()]
    other_actions = [a for a in comp.actions if a not in atk_actions]
    table_actions = (atk_actions + other_actions)[:3]
    for idx, act in enumerate(table_actions):
        name_f, atk_f, dmg_f = _COMPANION_ACTION_ROWS[idx]
        text[name_f] = act.name
        text[atk_f] = _resolve_companion_pb_expr(act.attack_bonus, pb, comp.owner_spell_attack)
        text[dmg_f] = _resolve_companion_pb_expr(act.damage, pb, comp.owner_spell_attack)

    action_blocks: list[str] = []
    for act in comp.actions:
        atk = _resolve_companion_pb_expr(act.attack_bonus, pb, comp.owner_spell_attack)
        dmg = _resolve_companion_pb_expr(act.damage, pb, comp.owner_spell_attack)
        desc = _resolve_companion_pb_expr(act.description, pb, comp.owner_spell_attack)
        meta_parts = [p for p in (atk, dmg) if p]
        meta = f" ({', '.join(meta_parts)})" if meta_parts else ""
        action_blocks.append(f"{act.name}{meta}: {desc}" if desc else f"{act.name}{meta}")
    if action_blocks:
        text["Text68"] = "\n\n".join(action_blocks)

    trait_blocks = [
        f"{t.name}. {t.description}" if t.description else t.name
        for t in comp.traits
    ]
    if trait_blocks:
        text["Text54"] = "\n\n".join(trait_blocks)

    # Consistent font sizing & flags across compact boxes vs multiline panels
    single_line_da = {
        "Text1": "/Helv 14 Tf 0 g",
        "Text2": "/Helv 9 Tf 0 g",
        "Text3": "/Helv 9 Tf 0 g",
        "Text4": "/Helv 9 Tf 0 g",
        "Text5": "/Helv 9 Tf 0 g",
        "Text6": "/Helv 9 Tf 0 g",
        "Text7": "/Helv 9 Tf 0 g",
        "Text37": "/Helv 15 Tf 0 g",
        "Text42": "/Helv 10 Tf 0 g",
        "Text43": "/Helv 14 Tf 0 g",
        "Text46": "/Helv 13 Tf 0 g",
        "Text47": "/Helv 13 Tf 0 g",
    }
    for _ab, score_f, mod_f in _COMPANION_ABILITY_FIELDS:
        single_line_da[score_f] = "/Helv 14 Tf 0 g"
        single_line_da[mod_f] = "/Helv 6.5 Tf 0 g"
    for fname in (
        "Text13", "Text14", "Text15", "Text16", "Text17",
        "Text31", "Text32", "Text33", "Text34", "Text35", "Text36",
        "Text50", "Text51", "Text52", "Text53",
        "Text62", "Text63", "Text64", "Text65", "Text66",
    ):
        single_line_da[fname] = "/Helv 7.5 Tf 0 g"
    for _sk, _chk, txt_f in _COMPANION_SKILL_FIELDS:
        single_line_da[txt_f] = "/Helv 7.5 Tf 0 g"
    for name_f, atk_f, dmg_f in _COMPANION_ACTION_ROWS:
        single_line_da[name_f] = "/Helv 7.5 Tf 0 g"
        single_line_da[atk_f] = "/Helv 7.5 Tf 0 g"
        single_line_da[dmg_f] = "/Helv 7.5 Tf 0 g"

    for fname, da in single_line_da.items():
        da_overrides[fname] = da
        ff_overrides[fname] = 0  # Clear multiline flag so viewers vertically center single-line text

    for fname in ("Text54", "Text67", "Text68"):
        da_overrides[fname] = "/Helv 7.5 Tf 0 g"
        ff_overrides[fname] = 4096  # Multiline flag (1 << 12), scrollable

    return text, checked, da_overrides, ff_overrides


def _collect_companion_checkbox_rects(
    template_pdf: Path,
) -> dict[str, tuple[float, float, float, float]]:
    """Extract (x, y_top, w, h) in 72-dpi page coordinates for all checkboxes on companion_sheet.pdf."""
    import json
    import subprocess
    from .platform_utils import find_executable, subprocess_no_window_kwargs

    rects: dict[str, tuple[float, float, float, float]] = {}
    qpdf_exe = find_executable("qpdf")
    if qpdf_exe:
        try:
            probe = subprocess.run(
                [qpdf_exe, "--json", "--json-key=acroform", "--json-key=pages", "--json-key=qpdf", str(template_pdf)],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
                **subprocess_no_window_kwargs(),
            )
            if probe.returncode in (0, 3):
                pdata = json.loads(probe.stdout)
                pobjs = pdata["qpdf"][1]
                for f in pdata.get("acroform", {}).get("fields", []):
                    fn = f.get("fullname", "")
                    if not fn.startswith("Check Box"):
                        continue
                    v = pobjs.get(f"obj:{f.get('object', '')}", {}).get("value", {})
                    r = v.get("/Rect")
                    if r and len(r) == 4:
                        rects[fn] = (
                            float(r[0]),
                            792.0 - float(r[3]),
                            float(r[2]) - float(r[0]),
                            float(r[3]) - float(r[1]),
                        )
                return rects
        except Exception:
            pass

    try:
        from pypdf import PdfReader
        from .pdf_export import _pypdf_annot_fullname

        reader = PdfReader(str(template_pdf))
        if reader.pages:
            for annot_ref in reader.pages[0].get("/Annots") or []:
                annot = annot_ref.get_object()
                fn = _pypdf_annot_fullname(annot)
                if not fn.startswith("Check Box"):
                    continue
                r = annot.get("/Rect")
                if r and len(r) == 4:
                    rects[fn] = (
                        float(r[0]),
                        792.0 - float(r[3]),
                        float(r[2]) - float(r[0]),
                        float(r[3]) - float(r[1]),
                    )
    except Exception:
        pass
    return rects


def _make_companion_checkboxes_transparent(filled_pdf: Path) -> None:
    """Clear opaque white /MK /BG fills and /AP streams on checkboxes so vector overlay checkmarks stay visible."""
    import json
    import subprocess
    import tempfile
    from .platform_utils import find_executable, subprocess_no_window_kwargs

    qpdf_exe = find_executable("qpdf")
    if qpdf_exe:
        probe = subprocess.run(
            [
                qpdf_exe,
                "--json",
                "--json-stream-data=inline",
                "--json-key=acroform",
                "--json-key=qpdf",
                str(filled_pdf),
            ],
            capture_output=True,
            text=True,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if probe.returncode in (0, 3):
            data = json.loads(probe.stdout)
            objs = data["qpdf"][1]
            for f in data.get("acroform", {}).get("fields", []):
                if not f.get("fullname", "").startswith("Check Box"):
                    continue
                val_dict = objs.get(f"obj:{f.get('object', '')}", {}).get("value")
                if isinstance(val_dict, dict):
                    val_dict.pop("/MK", None)
                    val_dict.pop("/AP", None)
                    val_dict.pop("/DA", None)
            with tempfile.TemporaryDirectory(prefix="aurora_comp_mk_") as tmpdir:
                jp = Path(tmpdir) / "transparent.json"
                out_tmp = Path(tmpdir) / "transparent.pdf"
                jp.write_text(json.dumps({"qpdf": data["qpdf"]}), encoding="utf-8")
                res = subprocess.run(
                    [qpdf_exe, "--json-input", str(jp), str(out_tmp)],
                    capture_output=True,
                    text=True,
                    check=False,
                    **subprocess_no_window_kwargs(),
                )
                if res.returncode in (0, 3) and out_tmp.is_file():
                    filled_pdf.write_bytes(out_tmp.read_bytes())
                    return

    try:
        from pypdf import PdfReader, PdfWriter
        from .pdf_export import _pypdf_annot_fullname

        reader = PdfReader(str(filled_pdf))
        writer = PdfWriter(clone_from=reader)
        for page in writer.pages:
            for annot_ref in page.get("/Annots") or []:
                annot = annot_ref.get_object()
                if _pypdf_annot_fullname(annot).startswith("Check Box"):
                    for key in ("/MK", "/AP", "/DA"):
                        if key in annot:
                            del annot[key]
        with tempfile.TemporaryDirectory(prefix="aurora_comp_mk_") as tmpdir:
            out_tmp = Path(tmpdir) / "transparent.pdf"
            with out_tmp.open("wb") as fh:
                writer.write(fh)
            filled_pdf.write_bytes(out_tmp.read_bytes())
    except Exception:
        pass


def _overlay_companion_checkboxes(
    filled_pdf: Path,
    template_pdf: Path,
    checked: set[str],
    output_path: Path,
) -> None:
    """Draw crisp square checkbox borders and checkmarks onto page 1 for cross-viewer clarity."""
    import subprocess
    import tempfile
    from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from .pdf_export import _overlay_pdf_pypdf
    from .platform_utils import find_executable, subprocess_no_window_kwargs

    rects = _collect_companion_checkbox_rects(template_pdf)
    if not rects:
        if filled_pdf.resolve() != output_path.resolve():
            output_path.write_bytes(filled_pdf.read_bytes())
        return

    _make_companion_checkboxes_transparent(filled_pdf)

    with tempfile.TemporaryDirectory(prefix="aurora_comp_chk_") as tmpdir:
        overlay_pdf = Path(tmpdir) / "chk_overlay.pdf"
        writer = QPdfWriter(str(overlay_pdf))
        writer.setResolution(72)
        writer.setPageSize(QPageSize(QSizeF(612, 792), QPageSize.Unit.Point))
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Point)
        painter = QPainter(writer)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            box_pen = QPen(QColor("#1f2937"), 0.8)
            box_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            chk_pen = QPen(QColor("#111827"), 1.35)
            chk_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            chk_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

            for fn, (rx, ry, rw, rh) in rects.items():
                painter.setPen(box_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(rx + 0.45, ry + 0.45, max(1.0, rw - 0.9), max(1.0, rh - 0.9)))
                if fn in checked:
                    path = QPainterPath()
                    path.moveTo(QPointF(rx + rw * 0.21, ry + rh * 0.54))
                    path.lineTo(QPointF(rx + rw * 0.43, ry + rh * 0.76))
                    path.lineTo(QPointF(rx + rw * 0.80, ry + rh * 0.24))
                    painter.setPen(chk_pen)
                    painter.drawPath(path)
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
                raise RuntimeError(f"qpdf --overlay (companion checkboxes) failed: {res.stderr.strip()}")
        else:
            _overlay_pdf_pypdf(filled_pdf, overlay_pdf, output_path)


def export_companion_pdf(
    comp: CompanionState,
    output_path: Path,
    templates_dir: Optional[Path] = None,
) -> None:
    """Export a standalone printable Companion character sheet PDF (using bundled official AcroForm sheet)."""
    import tempfile
    from .pdf_export import _can_use_pdf_tools, _resolve_template_pdf, fill_pdf_form_qpdf

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if _can_use_pdf_tools():
        tpl = _resolve_template_pdf("companion_sheet.pdf", templates_dir)
        if tpl is not None:
            text_fields, checked, da_overrides, ff_overrides = _build_companion_field_map(comp)
            with tempfile.TemporaryDirectory(prefix="aurora_comp_fill_") as tmpdir:
                filled_tmp = Path(tmpdir) / "filled.pdf"
                fill_pdf_form_qpdf(
                    tpl,
                    text_fields,
                    checked,
                    filled_tmp,
                    field_da_overrides=da_overrides,
                    field_ff_overrides=ff_overrides,
                )
                _overlay_companion_checkboxes(filled_tmp, tpl, checked, output_path)
            return

    # Fallback HTML export if template PDF or qpdf/pypdf is unavailable
    writer = QPdfWriter(str(output_path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(14, 14, 14, 14), QPageLayout.Unit.Millimeter)
    writer.setTitle(f"{comp.name} — Companion Sheet")
    doc = QTextDocument()
    doc.setHtml(render_companion_sheet_html(comp, for_pdf=True))
    doc.print_(writer)
