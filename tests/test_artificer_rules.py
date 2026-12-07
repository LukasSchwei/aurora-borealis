"""Comprehensive unit & integration tests for Artificer 5e and 5.5e rules."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aurora_borealis.companions import compute_companion_stats, create_companion_from_template
from aurora_borealis.engine import RulesEngine, compute_max_attuned_items, manual_prepared_spell_ids
from aurora_borealis.fivetools_importer import _convert_classes, is_official_5etools_source
from aurora_borealis.loader import ContentRepository, is_55e_element
from aurora_borealis.models import CharacterState, ClassLevel, InventoryItem
from aurora_borealis.pdf_export import _compute_weapon_attack_and_damage
from aurora_borealis.planner import summarize_build_plan


_ARTIFICER_XML = """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Light Armor" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_LIGHT_ARMOR"/>
  <element name="Medium Armor" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_MEDIUM_ARMOR"/>
  <element name="Heavy Armor" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_HEAVY_ARMOR"/>
  <element name="Shields" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_SHIELDS"/>
  <element name="Simple Weapons" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_SIMPLE_WEAPONS"/>
  <element name="Martial Weapons" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS"/>
  <element name="Thieves' Tools" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_TOOL_PROFICIENCY_THIEVES_TOOLS"/>
  <element name="Tinker's Tools" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_TOOL_PROFICIENCY_TINKERS_TOOLS"/>
  <element name="Smith's Tools" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_TOOL_PROFICIENCY_SMITHS_TOOLS">
    <supports>Artisan tools</supports>
  </element>
  <element name="Saving Throw (Constitution)" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION"/>
  <element name="Saving Throw (Intelligence)" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE"/>
  <element name="Saving Throw (Strength)" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_SAVINGTHROW_STRENGTH"/>
  <element name="Arcana" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_SKILL_ARCANA"/>
  <element name="Investigation" type="Proficiency" source="Player's Handbook" id="ID_PROFICIENCY_SKILL_INVESTIGATION"/>

  <element name="Fighter" type="Class" source="Player's Handbook" id="ID_WOTC_PHB_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_HEAVY_ARMOR"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_STRENGTH"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION"/>
    </rules>
  </element>

  <element name="Wizard" type="Class" source="Player's Handbook" id="ID_WOTC_PHB_CLASS_WIZARD">
    <setters><set name="hd">d6</set></setters>
    <spellcasting name="Wizard" ability="Intelligence" prepare="true">
      <list>Wizard</list>
    </spellcasting>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE"/>
    </rules>
  </element>

  <element name="Artificer" type="Class" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_ARTIFICER">
    <setters><set name="hd">d8</set></setters>
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_LIGHT_ARMOR"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_MEDIUM_ARMOR"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_ARMOR_PROFICIENCY_SHIELDS"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_SIMPLE_WEAPONS" requirements="!ID_WOTC_TCOE_MULTICLASS_ARTIFICER"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_TOOL_PROFICIENCY_THIEVES_TOOLS"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_TOOL_PROFICIENCY_TINKERS_TOOLS"/>
      <select type="Proficiency" name="Artisan Tool, Artificer" supports="Artisan tools" requirements="!ID_WOTC_TCOE_MULTICLASS_ARTIFICER"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_CONSTITUTION" requirements="!ID_WOTC_TCOE_MULTICLASS_ARTIFICER"/>
      <grant type="Proficiency" id="ID_PROFICIENCY_SAVINGTHROW_INTELLIGENCE" requirements="!ID_WOTC_TCOE_MULTICLASS_ARTIFICER"/>
      <select type="Proficiency" name="Skill Proficiency, Artificer" supports="ID_PROFICIENCY_SKILL_ARCANA|ID_PROFICIENCY_SKILL_INVESTIGATION" number="2" requirements="!ID_WOTC_TCOE_MULTICLASS_ARTIFICER"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_SPELLCASTING" level="1"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSE_ITEM" level="2"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_ARTIFICER_SPECIALIST" level="3"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_ADEPT" level="10"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_SAVANT" level="14"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_MASTER" level="18"/>
      <grant type="Class Feature" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_SOUL_OF_ARTIFICE" level="20"/>
    </rules>
    <multiclass id="ID_WOTC_TCOE_MULTICLASS_ARTIFICER">
      <prerequisite>Intelligence 13</prerequisite>
      <requirements>[int:13]</requirements>
    </multiclass>
  </element>

  <element name="Artificer (5e.tools Fallback)" type="Class" source="5e.tools (TCE)" id="ID_TEST_ARTIFICER_FALLBACK">
    <setters><set name="hd">d8</set></setters>
    <spellcasting name="Artificer" ability="Intelligence">
      <list>Artificer</list>
    </spellcasting>
    <rules>
      <grant type="Class Feature" id="ID_TEST_CF_FALLBACK_SOUL" level="20"/>
    </rules>
  </element>
  <element name="Soul of Artifice" type="Class Feature" source="5e.tools (TCE)" id="ID_TEST_CF_FALLBACK_SOUL">
    <description><p>Soul of Artifice fallback.</p></description>
  </element>

  <element name="Spellcasting" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_SPELLCASTING">
    <spellcasting name="Artificer" ability="Intelligence" prepare="true">
      <list known="true">Artificer</list>
    </spellcasting>
    <rules>
      <select type="Spell" name="Cantrip, Artificer" supports="$(spellcasting:list), 0" number="2" spellcasting="Artificer"/>
      <select type="Spell" name="Cantrip, Artificer" supports="$(spellcasting:list), 0" number="1" spellcasting="Artificer" level="10"/>
      <select type="Spell" name="Cantrip, Artificer" supports="$(spellcasting:list), 0" number="1" spellcasting="Artificer" level="14"/>
    </rules>
  </element>

  <element name="Infuse Item" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSE_ITEM">
    <rules>
      <select type="Class Feature" name="Artificer Infusion (Level 2)" supports="Artificer Infusion, !ERLW Version" number="4" level="2"/>
      <select type="Class Feature" name="Artificer Infusion (Level 6)" supports="Artificer Infusion, !ERLW Version" number="2" level="6"/>
      <select type="Class Feature" name="Artificer Infusion (Level 10)" supports="Artificer Infusion, !ERLW Version" number="2" level="10"/>
      <select type="Class Feature" name="Artificer Infusion (Level 14)" supports="Artificer Infusion, !ERLW Version" number="2" level="14"/>
      <select type="Class Feature" name="Artificer Infusion (Level 16)" supports="Artificer Infusion, !ERLW Version" number="2" level="16"/>
      <stat name="item infusions:max" value="2" level="2"/>
      <stat name="item infusions:max" value="1" level="6"/>
      <stat name="item infusions:max" value="1" level="10"/>
      <stat name="item infusions:max" value="1" level="14"/>
      <stat name="item infusions:max" value="1" level="18"/>
    </rules>
  </element>

  <element name="Enhanced Defense" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_ENHANCED_DEFENSE">
    <supports>Artificer Infusion, TCOE Base</supports>
  </element>
  <element name="Radiant Weapon" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_RADIANT_WEAPON">
    <supports>Artificer Infusion, TCOE Base</supports>
    <requirements>[level:6]</requirements>
  </element>
  <element name="Helm of Awareness" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_HELM_OF_AWARENESS">
    <supports>Artificer Infusion, TCOE Base</supports>
    <requirements>[level:10]</requirements>
  </element>
  <element name="Arcane Propulsion Armor" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_ARCANE_PROPULSION_ARMOR">
    <supports>Artificer Infusion, TCOE Base</supports>
    <requirements>[level:14]</requirements>
  </element>
  <element name="Replicate Magic Item" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM">
    <supports>Artificer Infusion, TCOE Base</supports>
  </element>
  <element name="Replicate Magic Item" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM_2">
    <supports>Artificer Infusion, TCOE Base</supports>
    <requirements>ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM</requirements>
  </element>

  <element name="Artificer Specialist" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_ARTIFICER_SPECIALIST">
    <rules>
      <select type="Archetype" name="Artificer Specialist" supports="Artificer Specialist, !ERLW Version"/>
    </rules>
  </element>

  <element name="Battle Smith" type="Archetype" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_BATTLE_SMITH">
    <supports>Artificer Specialist</supports>
    <rules>
      <grant type="Archetype Feature" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_BATTLE_SMITH_SPELLS" level="3"/>
      <grant type="Archetype Feature" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_BATTLE_SMITH_BATTLE_READY" level="3"/>
    </rules>
  </element>
  <element name="Battle Smith Spells" type="Archetype Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_BATTLE_SMITH_SPELLS">
    <rules>
      <grant type="Spell" id="ID_PHB_SPELL_SHIELD" spellcasting="Artificer" level="3" prepared="true"/>
      <grant type="Spell" id="ID_PHB_SPELL_HEROISM" spellcasting="Artificer" level="3" prepared="true"/>
    </rules>
  </element>
  <element name="Battle Ready" type="Archetype Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_BATTLE_SMITH_BATTLE_READY">
    <rules>
      <grant type="Proficiency" id="ID_PROFICIENCY_WEAPON_PROFICIENCY_MARTIAL_WEAPONS"/>
    </rules>
  </element>

  <element name="Armorer" type="Archetype" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_ARMORER">
    <supports>Artificer Specialist</supports>
    <rules>
      <grant type="Archetype Feature" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_ARMORER_ARMOR_MODEL" level="3"/>
      <grant type="Archetype Feature" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_ARMORER_ARMOR_MODIFICATIONS" level="9"/>
    </rules>
  </element>
  <element name="Armor Model" type="Archetype Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_ARMORER_ARMOR_MODEL"/>
  <element name="Armor Modifications" type="Archetype Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_ARCHETYPE_FEATURE_ARMORER_ARMOR_MODIFICATIONS">
    <rules>
      <stat name="item infusions:max" value="2"/>
    </rules>
  </element>

  <element name="Magic Item Adept" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_ADEPT">
    <rules><stat name="attunement:max" value="4" bonus="base"/></rules>
  </element>
  <element name="Magic Item Savant" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_SAVANT">
    <rules><stat name="attunement:max" value="5" bonus="base"/></rules>
  </element>
  <element name="Magic Item Master" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_MAGIC_ITEM_MASTER">
    <rules><stat name="attunement:max" value="6" bonus="base"/></rules>
  </element>
  <element name="Soul of Artifice" type="Class Feature" source="Tasha’s Cauldron of Everything" id="ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_SOUL_OF_ARTIFICE">
    <rules>
      <stat name="attunement:current" value="0"/>
      <stat name="strength:save:misc" value="attunement:current"/>
      <stat name="dexterity:save:misc" value="attunement:current"/>
      <stat name="constitution:save:misc" value="attunement:current"/>
      <stat name="intelligence:save:misc" value="attunement:current"/>
      <stat name="wisdom:save:misc" value="attunement:current"/>
      <stat name="charisma:save:misc" value="attunement:current"/>
    </rules>
  </element>

  <element name="Mending" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_MENDING">
    <supports>Artificer, Wizard</supports>
    <setters><set name="level">0</set><set name="school">Transmutation</set></setters>
  </element>
  <element name="Cure Wounds" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_CURE_WOUNDS">
    <supports>Artificer, Cleric</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set></setters>
  </element>
  <element name="Cure Wounds" type="Spell" source="5e.tools (XPHB)" id="ID_5ETOOLS_SPELL_XPHB_CURE_WOUNDS">
    <setters><set name="level">1</set><set name="school">Abjuration</set></setters>
  </element>
  <element name="Shield" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_SHIELD">
    <supports>Wizard</supports>
    <setters><set name="level">1</set><set name="school">Abjuration</set></setters>
  </element>
  <element name="Heroism" type="Spell" source="Player's Handbook" id="ID_PHB_SPELL_HEROISM">
    <supports>Bard, Paladin</supports>
    <setters><set name="level">1</set><set name="school">Enchantment</set></setters>
  </element>

  <element name="Longsword" type="Weapon" source="Player's Handbook" id="ID_WPN_LONGSWORD">
    <supports>Martial, Melee</supports>
    <setters><set name="damage">1d8</set><set name="damage_type">slashing</set></setters>
  </element>
  <element name="Thunder Gauntlets" type="Weapon" source="Tasha’s Cauldron of Everything" id="ID_WPN_THUNDER_GAUNTLETS">
    <supports>Simple, Melee</supports>
    <setters><set name="damage">1d8</set><set name="damage_type">thunder</set></setters>
  </element>
  <element name="Lightning Launcher" type="Weapon" source="Tasha’s Cauldron of Everything" id="ID_WPN_LIGHTNING_LAUNCHER">
    <supports>Simple, Ranged</supports>
    <setters><set name="damage">1d6</set><set name="damage_type">lightning</set></setters>
  </element>
  <element name="Cloak of Protection" type="Magic Item" source="Dungeon Master's Guide" id="ID_DMG_CLOAK_PROTECTION">
    <setters><set name="attunement">true</set></setters>
  </element>
  <element name="Ring of Protection" type="Magic Item" source="Dungeon Master's Guide" id="ID_DMG_RING_PROTECTION">
    <setters><set name="attunement">true</set></setters>
  </element>
  <element name="Bag of Holding" type="Magic Item" source="Dungeon Master's Guide" id="ID_DMG_BAG_OF_HOLDING"/>
</elements>
"""


def _load_artificer_repo(tmp_dir: Path) -> ContentRepository:
    xml_path = tmp_dir / "artificer_test.xml"
    xml_path.write_text(_ARTIFICER_XML, encoding="utf-8")
    repo = ContentRepository()
    repo.load_directory(tmp_dir, use_cache=False)
    return repo


class ArtificerRulesTests(unittest.TestCase):
    def test_01_5e_spellcasting_slots_prepared_and_cantrips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)

            # Lv 1 INT 16 (+3) -> 2 level-1 slots, 2 cantrips, 3 prepared (3 + 0)
            st1 = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=1,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 16, "wisdom": 10, "charisma": 8},
            )
            c1 = eng.evaluate(st1)
            self.assertIsNotNone(c1.spellcasting)
            self.assertEqual(c1.spellcasting.slots, {1: 2})
            self.assertEqual(c1.spellcasting.max_cantrips, 2)
            self.assertEqual(c1.spellcasting.max_prepared_spells, 3)

            # Lv 1 INT 8 (-1) -> minimum 1 prepared spell
            st1_low = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=1,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 8, "wisdom": 10, "charisma": 8},
            )
            c1_low = eng.evaluate(st1_low)
            self.assertEqual(c1_low.spellcasting.max_prepared_spells, 1)

            # Lv 10 INT 18 (+4) -> 3 cantrips, 9 prepared (4 + 5), slots {1:4, 2:3, 3:2}
            st10 = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=10,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
            )
            c10 = eng.evaluate(st10)
            self.assertEqual(c10.spellcasting.slots, {1: 4, 2: 3, 3: 2})
            self.assertEqual(c10.spellcasting.max_cantrips, 3)
            self.assertEqual(c10.spellcasting.max_prepared_spells, 9)

            # Lv 17 fallback Artificer (XML omits prepare="true") -> still a prepared caster, 4 cantrips
            st17 = CharacterState(
                ruleset="5e",
                class_id="ID_TEST_ARTIFICER_FALLBACK",
                level=17,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 20, "wisdom": 10, "charisma": 8},
            )
            c17 = eng.evaluate(st17)
            self.assertTrue(c17.spellcasting.prepare)
            self.assertEqual(c17.spellcasting.max_cantrips, 4)
            self.assertEqual(c17.spellcasting.max_prepared_spells, 13)  # 5 + 17//2
            self.assertEqual(c17.spellcasting.slots, {1: 4, 2: 3, 3: 3, 4: 3, 5: 1})

    def test_02_55e_artificer_prepared_table_notes_and_spell_tag_inheritance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)

            expected_prep = {1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 9: 9, 14: 11, 20: 15}
            for lvl, prep_cnt in expected_prep.items():
                st = CharacterState(
                    ruleset="5.5e",
                    class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                    level=lvl,
                    abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
                )
                comp = eng.evaluate(st)
                self.assertEqual(comp.spellcasting.max_prepared_spells, prep_cnt, f"Failed at Lv {lvl}")

            st6 = CharacterState(
                ruleset="5.5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=6,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
            )
            comp6 = eng.evaluate(st6)
            self.assertTrue(any("Artificer (5.5e): 6 Plans Known • 3 Replicated Items • 3 Attunements • Tool Expertise (2× PB)" in n for n in comp6.ruleset_55e_notes))

            # XPHB Cure Wounds inherits "Artificer" class support tag from 5e Cure Wounds
            xphb_cw = repo.get("ID_5ETOOLS_SPELL_XPHB_CURE_WOUNDS")
            self.assertIsNotNone(xphb_cw)
            self.assertIn("Artificer", xphb_cw.supports)

    def test_03_specialist_always_prepared_spells_excluded_from_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)
            spec_key = "ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_ARTIFICER_SPECIALIST::Archetype::Artificer Specialist::1::0"
            st = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=3,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 16, "wisdom": 10, "charisma": 8},
                selections={spec_key: ["ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_BATTLE_SMITH"]},
                prepared_spells=["ID_PHB_SPELL_SHIELD", "ID_PHB_SPELL_HEROISM", "ID_PHB_SPELL_CURE_WOUNDS"],
            )
            comp = eng.evaluate(st)
            ap = set(comp.spellcasting.always_prepared_spell_ids)
            self.assertIn("ID_PHB_SPELL_SHIELD", ap)
            self.assertIn("ID_PHB_SPELL_HEROISM", ap)
            manual = manual_prepared_spell_ids(st.prepared_spells, ap, repo, st.ruleset)
            self.assertEqual(manual, ["ID_PHB_SPELL_CURE_WOUNDS"])

    def test_04_multiclass_slots_round_up_proficiencies_and_planner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)

            # Artificer 1 / Wizard 1 -> MC Caster Lv ceil(1/2) + 1 = 2 (3x 1st-level slots)
            st_a1_w1 = CharacterState(
                ruleset="5e",
                classes=[ClassLevel("ID_WOTC_TCOE_CLASS_ARTIFICER", 1), ClassLevel("ID_WOTC_PHB_CLASS_WIZARD", 1)],
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 16, "wisdom": 10, "charisma": 8},
            )
            c_a1_w1 = eng.evaluate(st_a1_w1)
            self.assertEqual(c_a1_w1.spellcasting.multiclass_caster_level, 2)
            self.assertEqual(c_a1_w1.spellcasting.slots, {1: 3})

            # Fighter 2 / Artificer 2 -> gains Light, Medium, Shields, Thieves' Tools, Tinker's Tools; NO Simple Weapons or INT save
            st_f2_a2 = CharacterState(
                ruleset="5e",
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_FIGHTER", 2), ClassLevel("ID_WOTC_TCOE_CLASS_ARTIFICER", 2)],
                abilities={"strength": 16, "dexterity": 12, "constitution": 14, "intelligence": 14, "wisdom": 10, "charisma": 8},
            )
            c_f2_a2 = eng.evaluate(st_f2_a2)
            profs_low = {p.lower() for p in c_f2_a2.proficiencies}
            self.assertIn("light armor", profs_low)
            self.assertIn("medium armor", profs_low)
            self.assertIn("shields", profs_low)
            self.assertIn("thieves' tools", profs_low)
            self.assertIn("tinker's tools", profs_low)
            self.assertNotIn("simple weapons", profs_low)
            self.assertFalse(c_f2_a2.saving_throws["intelligence"].proficient)

            # Fallback class without <multiclass> block also grants MC proficiencies
            st_f2_fb = CharacterState(
                ruleset="5e",
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_FIGHTER", 2), ClassLevel("ID_TEST_ARTIFICER_FALLBACK", 2)],
                abilities={"strength": 16, "dexterity": 12, "constitution": 14, "intelligence": 14, "wisdom": 10, "charisma": 8},
            )
            c_f2_fb = eng.evaluate(st_f2_fb)
            profs_fb = {p.lower() for p in c_f2_fb.proficiencies}
            self.assertIn("thieves' tools", profs_fb)
            self.assertIn("tinker's tools", profs_fb)

            # Build Planner uses ceil(cnt / 2) for Artificer
            plan = [
                {"level": 1, "class_id": "ID_WOTC_TCOE_CLASS_ARTIFICER"},
                {"level": 2, "class_id": "ID_WOTC_TCOE_CLASS_ARTIFICER"},
                {"level": 3, "class_id": "ID_WOTC_TCOE_CLASS_ARTIFICER"},
                {"level": 4, "class_id": "ID_WOTC_PHB_CLASS_WIZARD"},
                {"level": 5, "class_id": "ID_WOTC_PHB_CLASS_WIZARD"},
            ]
            summary = summarize_build_plan(plan, repo)
            self.assertEqual(summary["caster_level"], 4)  # ceil(3/2) + 2 = 4

    def test_05_infusions_levels_requirements_and_replicate_chaining(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)

            # Fighter 10 / Artificer 2: Artificer class level is 2, so Lv 6/10/14 infusions must NOT appear!
            st_f10_a2 = CharacterState(
                ruleset="5e",
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_FIGHTER", 10), ClassLevel("ID_WOTC_TCOE_CLASS_ARTIFICER", 2)],
                abilities={"strength": 16, "dexterity": 12, "constitution": 14, "intelligence": 14, "wisdom": 10, "charisma": 8},
            )
            c_f10_a2 = eng.evaluate(st_f10_a2)
            inf_sel = next(
                s for s in c_f10_a2.active_selections if "Artificer Infusion (Level 2)" in s.rule.name
            )
            opt_ids = {oid for oid, _ in inf_sel.options}
            self.assertIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_ENHANCED_DEFENSE", opt_ids)
            self.assertIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM", opt_ids)
            self.assertNotIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_RADIANT_WEAPON", opt_ids)
            self.assertNotIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_HELM_OF_AWARENESS", opt_ids)
            self.assertNotIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_ARCANE_PROPULSION_ARMOR", opt_ids)
            self.assertNotIn("ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM_2", opt_ids)

            # Selecting Replicate Magic Item unlocks Replicate Magic Item 2 on fixed-point cascade
            st_f10_a2.selections[inf_sel.key] = [
                "ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM"
            ]
            c_chained = eng.evaluate(st_f10_a2)
            inf_sel_2 = next(s for s in c_chained.active_selections if s.key == inf_sel.key)
            self.assertIn(
                "ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_INFUSION_REPLICATE_MAGIC_ITEM_2",
                {oid for oid, _ in inf_sel_2.options},
            )

            # Tasha's XML Lv 16 typo on "Artificer Infusion (Level 16)" is shifted to Lv 18
            st17 = CharacterState(ruleset="5e", class_id="ID_WOTC_TCOE_CLASS_ARTIFICER", level=17)
            c17 = eng.evaluate(st17)
            self.assertFalse(any("Infusion (Level 16)" in s.rule.name for s in c17.active_selections))
            st18 = CharacterState(ruleset="5e", class_id="ID_WOTC_TCOE_CLASS_ARTIFICER", level=18)
            c18 = eng.evaluate(st18)
            self.assertTrue(any("Infusion (Level 16)" in s.rule.name for s in c18.active_selections))

            # Armorer Lv 9 Armor Modifications adds +2 to item infusions:max (3 + 2 = 5)
            spec_key = "ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_ARTIFICER_SPECIALIST::Archetype::Artificer Specialist::1::0"
            st9_arm = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=9,
                selections={spec_key: ["ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_ARMORER"]},
            )
            c9_arm = eng.evaluate(st9_arm)
            self.assertEqual(int(round(c9_arm.stats["item infusions:max"])), 5)

    def test_06_attunement_scaling_and_soul_of_artifice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)

            for lvl, exp_att in ((9, 3), (10, 4), (14, 5), (18, 6)):
                st = CharacterState(ruleset="5e", class_id="ID_WOTC_TCOE_CLASS_ARTIFICER", level=lvl)
                self.assertEqual(compute_max_attuned_items(st, repo), exp_att)

            # Lv 20 with 2 attuned items (+2 to all saves via Soul of Artifice, ignoring non-attuned Bag of Holding)
            inv = [
                InventoryItem(element_id="ID_DMG_CLOAK_PROTECTION", name="Cloak of Protection", attuned=True, equipped=False),
                InventoryItem(element_id="ID_DMG_RING_PROTECTION", name="Ring of Protection", attuned=True, equipped=False),
                InventoryItem(element_id="ID_DMG_BAG_OF_HOLDING", name="Bag of Holding", attuned=False, equipped=True),
            ]
            st20 = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=20,
                abilities={"strength": 10, "dexterity": 10, "constitution": 10, "intelligence": 20, "wisdom": 10, "charisma": 10},
                inventory=inv,
            )
            c20 = eng.evaluate(st20)
            self.assertEqual(int(round(c20.stats["attunement:current"])), 2)
            # STR save: mod 0 + 2 Soul of Artifice = +2; INT save: mod +5 + PB +6 + 2 = +13
            self.assertEqual(c20.saving_throws["strength"].bonus, 2)
            self.assertEqual(c20.saving_throws["intelligence"].bonus, 13)

            # Fallback Artificer Lv 20 (no XML stat rules) also gets Soul of Artifice +2
            st20_fb = CharacterState(
                ruleset="5e",
                class_id="ID_TEST_ARTIFICER_FALLBACK",
                level=20,
                abilities={"strength": 10, "dexterity": 10, "constitution": 10, "intelligence": 20, "wisdom": 10, "charisma": 10},
                inventory=inv,
            )
            c20_fb = eng.evaluate(st20_fb)
            self.assertEqual(c20_fb.saving_throws["strength"].bonus, 2)
            self.assertEqual(c20_fb.saving_throws["wisdom"].bonus, 2)

    def test_07_battle_ready_and_armorer_weapon_attacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)
            spec_key = "ID_WOTC_TCOE_CLASS_FEATURE_ARTIFICER_ARTIFICER_SPECIALIST::Archetype::Artificer Specialist::1::0"

            # Battle Smith Lv 5, STR 10 (0), INT 18 (+4), PB +3
            st_bs = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=5,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
                selections={spec_key: ["ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_BATTLE_SMITH"]},
            )
            c_bs = eng.evaluate(st_bs)
            ls_el = repo.get("ID_WPN_LONGSWORD")

            mundane_ls = InventoryItem(element_id="ID_WPN_LONGSWORD", name="Longsword", equipped=True, magic_bonus=0)
            atk_m, dmg_m, _ = _compute_weapon_attack_and_damage(mundane_ls, ls_el, c_bs, repo)
            self.assertEqual(atk_m, 3)  # STR 0 + PB 3
            self.assertEqual(dmg_m, "1d8")

            magic_ls = InventoryItem(element_id="ID_WPN_LONGSWORD", name="Longsword (+1)", equipped=True, magic_bonus=1)
            atk_mag, dmg_mag, _ = _compute_weapon_attack_and_damage(magic_ls, ls_el, c_bs, repo)
            self.assertEqual(atk_mag, 8)  # INT 4 + PB 3 + 1
            self.assertEqual(dmg_mag, "1d8+5")

            # Armorer Thunder Gauntlets & Lightning Launcher use INT
            st_arm = CharacterState(
                ruleset="5e",
                class_id="ID_WOTC_TCOE_CLASS_ARTIFICER",
                level=5,
                abilities={"strength": 10, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
                selections={spec_key: ["ID_WOTC_TCOE_ARCHETYPE_ARTIFICER_ARMORER"]},
            )
            c_arm = eng.evaluate(st_arm)
            tg_el = repo.get("ID_WPN_THUNDER_GAUNTLETS")
            ll_el = repo.get("ID_WPN_LIGHTNING_LAUNCHER")
            atk_tg, dmg_tg, _ = _compute_weapon_attack_and_damage(
                InventoryItem(element_id="ID_WPN_THUNDER_GAUNTLETS", name="Thunder Gauntlets", equipped=True),
                tg_el,
                c_arm,
                repo,
            )
            self.assertEqual(atk_tg, 7)  # INT 4 + PB 3
            self.assertEqual(dmg_tg, "1d8+4")
            atk_ll, dmg_ll, _ = _compute_weapon_attack_and_damage(
                InventoryItem(element_id="ID_WPN_LIGHTNING_LAUNCHER", name="Lightning Launcher", equipped=True),
                ll_el,
                c_arm,
                repo,
            )
            self.assertEqual(atk_ll, 7)
            self.assertEqual(dmg_ll, "1d6+4")

    def test_08_artificer_companions_scaling_and_hit_dice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _load_artificer_repo(Path(tmp))
            eng = RulesEngine(repo)
            # Fighter 5 / Artificer 15 (total 20, PB +6, INT +4)
            st = CharacterState(
                ruleset="5e",
                classes=[ClassLevel("ID_WOTC_PHB_CLASS_FIGHTER", 5), ClassLevel("ID_WOTC_TCOE_CLASS_ARTIFICER", 15)],
                abilities={"strength": 16, "dexterity": 12, "constitution": 14, "intelligence": 18, "wisdom": 10, "charisma": 8},
            )
            comp = eng.evaluate(st)

            sd = create_companion_from_template("steel_defender", st, comp)
            self.assertEqual(sd.owner_level, 15)  # Artificer level, not total 20
            self.assertEqual(sd.owner_ability_mod, 4)  # INT +4
            sd_stats = compute_companion_stats(sd)
            self.assertEqual(sd_stats["ac"], 17)  # 15 + 2 Improved Defender at Lv 15
            self.assertEqual(sd_stats["max_hp"], 81)  # 2 + 5*15 + 4
            self.assertEqual(sd_stats["skills"]["Perception"], 12)  # 0 + 2*6 PB

            hom = create_companion_from_template("homunculus", st, comp)
            self.assertEqual(hom.hit_dice, "15d4")
            hom_stats = compute_companion_stats(hom)
            self.assertEqual(hom_stats["max_hp"], 20)  # 1 + 15 + 4
            self.assertEqual(hom_stats["skills"]["Perception"], 12)

    def test_09_fivetools_importer_efa_and_artificer_class(self) -> None:
        self.assertTrue(is_official_5etools_source("EFA"))
        sample_class = {
            "class": [
                {
                    "name": "Artificer",
                    "source": "EFA",
                    "hd": {"faces": 8},
                    "proficiency": ["con", "int"],
                    "spellcastingAbility": "int",
                    "startingProficiencies": {
                        "armor": ["light", "medium", "shields"],
                        "weapons": ["simple"],
                        "tools": ["thieves' tools", "tinker's tools", "one type of artisan's tools of your choice"],
                    },
                }
            ]
        }
        elems = _convert_classes(sample_class)
        self.assertEqual(len(elems), 1)
        art_xml_el = elems[0]
        sc_node = art_xml_el.find("spellcasting")
        self.assertIsNotNone(sc_node)
        self.assertEqual(sc_node.get("prepare"), "true")
        self.assertEqual(sc_node.get("allowRituals"), "true")

        grants = [g.get("id") for g in art_xml_el.findall("./rules/grant")]
        self.assertIn("ID_PROFICIENCY_TOOL_PROFICIENCY_THIEVES_TOOLS", grants)
        self.assertIn("ID_PROFICIENCY_TOOL_PROFICIENCY_TINKERS_TOOLS", grants)
        selects = [s.get("supports") for s in art_xml_el.findall("./rules/select")]
        self.assertIn("Artisan tools", selects)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "efa.xml"
            from lxml import etree
            root = etree.Element("elements")
            root.append(art_xml_el)
            p.write_bytes(etree.tostring(root, encoding="utf-8", xml_declaration=True))
            repo = ContentRepository()
            repo.load_directory(Path(tmp), use_cache=False)
            loaded = repo.get("ID_5ETOOLS_CLASS_EFA_ARTIFICER")
            self.assertIsNotNone(loaded)
            self.assertTrue(is_55e_element(loaded))


if __name__ == "__main__":
    unittest.main()
