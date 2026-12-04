"""Regression tests for GitHub issues #13, #14, and #15."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from aurora_borealis.config import AppConfig
from aurora_borealis.engine import RulesEngine
from aurora_borealis.fivetools_importer import import_5etools_directory, render_5etools_text
from aurora_borealis.loader import ContentRepository, filter_elements_for_ruleset, is_55e_element
from aurora_borealis.models import CharacterState, ClassLevel
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.tabs.playing_tab import compute_upcast_spell_formula
from aurora_borealis.ui.updater_dialog import UpdateDialog
from aurora_borealis.updater import UpdateInfo

_APP = QApplication.instance() or QApplication(sys.argv)


class GitHubIssues13To15Tests(unittest.TestCase):
    def test_issue_13_update_dialog_renders_markdown_notes(self) -> None:
        info = UpdateInfo(
            current_version="1.0.3",
            latest_version="1.0.4",
            tag_name="v1.0.4",
            release_url="https://example.invalid/release",
            release_notes=(
                "## What's New in v1.0.4\n\n"
                "- **Version Filter**: Fixed 5e vs 5.5e selection\n"
                "- **Upcasting**: Scales `8d6` spell damage via [PR #15](https://example.invalid/15)\n"
            ),
            published_at="",
            install_mode="appimage",
            is_update_available=True,
        )
        dlg = UpdateDialog(info)
        rendered_html = dlg.txt_notes.toHtml()
        plain = dlg.txt_notes.toPlainText()

        self.assertIn("<h2", rendered_html)
        self.assertIn("font-weight:700", rendered_html)
        self.assertIn("https://example.invalid/15", rendered_html)
        self.assertNotIn("## ", plain)
        self.assertNotIn("**Version Filter**", plain)
        self.assertNotIn("[PR #15]", plain)
        dlg.close()

    def test_issue_14_version_select_filters_2024_content_for_5e_and_preserves_editions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_dir = root / "elements"
            xml_dir.mkdir()

            (xml_dir / "01_phb_2014.xml").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Human" type="Race" source="Player's Handbook" id="ID_WOTC_PHB_RACE_HUMAN">
    <description><p>2014 Human.</p></description>
  </element>
  <element name="Fighter" type="Class" source="Player's Handbook" id="ID_WOTC_PHB_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <select type="Archetype" name="Martial Archetype" supports="Fighter" level="3"/>
    </rules>
  </element>
  <element name="Champion" type="Archetype" source="Player's Handbook" id="ID_WOTC_PHB_ARCH_CHAMPION">
    <supports>Fighter</supports>
  </element>
  <element name="Artificer" type="Class" source="Tasha's Cauldron of Everything" id="ID_WOTC_TCE_CLASS_ARTIFICER">
    <setters><set name="hd">d8</set></setters>
  </element>
  <element name="Acolyte" type="Background" source="Player's Handbook" id="ID_WOTC_PHB_BG_ACOLYTE">
    <description><p>2014 Acolyte.</p></description>
  </element>
  <element name="Alert" type="Feat" source="Player's Handbook" id="ID_WOTC_PHB_FEAT_ALERT">
    <description><p>2014 Alert.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="5e.tools (PHB)" id="ID_5ETOOLS_SPELL_PHB_FIREBALL">
    <supports>Wizard, Sorcerer</supports>
    <setters><set name="level">3</set><set name="school">Evocation</set></setters>
    <description><p>2014 Fireball 8d6.</p></description>
  </element>
</elements>
""",
                encoding="utf-8",
            )

            (xml_dir / "02_phb_2024.xml").write_text(
                """<?xml version="1.0" encoding="utf-8"?>
<elements>
  <element name="Human" type="Race" source="Player's Handbook (2024)" id="ID_WOTC_PHB24_RACE_HUMAN">
    <description><p>2024 Human.</p></description>
  </element>
  <element name="Goliath (2024)" type="Race" source="Player's Handbook 2024" id="ID_WOTC_PHB24_RACE_GOLIATH">
    <description><p>2024 Goliath.</p></description>
  </element>
  <element name="Fighter" type="Class" source="Player's Handbook (2024)" id="ID_WOTC_PHB24_CLASS_FIGHTER">
    <setters><set name="hd">d10</set></setters>
    <rules>
      <select type="Archetype" name="Fighter Subclass" supports="Fighter" level="3"/>
    </rules>
  </element>
  <element name="Brawler" type="Archetype" source="Player's Handbook (2024)" id="ID_WOTC_PHB24_ARCH_BRAWLER">
    <supports>Fighter</supports>
  </element>
  <element name="Acolyte" type="Background" source="Player's Handbook (2024)" id="ID_WOTC_PHB24_BG_ACOLYTE">
    <description><p>2024 Acolyte.</p></description>
  </element>
  <element name="Alert" type="Feat" source="5e.tools (XPHB)" id="ID_5ETOOLS_FEAT_XPHB_ALERT">
    <description><p>2024 Origin Alert.</p></description>
  </element>
  <element name="Fireball" type="Spell" source="5e.tools (XPHB)" id="ID_5ETOOLS_SPELL_XPHB_FIREBALL">
    <supports>Wizard, Sorcerer</supports>
    <setters><set name="level">3</set><set name="school">Evocation</set></setters>
    <description><p>2024 Fireball 8d6.</p></description>
  </element>
  <element name="Starlight Burst" type="Spell" source="5e.tools (XPHB)" id="ID_5ETOOLS_SPELL_XPHB_STARLIGHT_BURST">
    <supports>Wizard</supports>
    <setters><set name="level">1</set><set name="school">Evocation</set></setters>
    <description><p>2024 XPHB spell.</p></description>
  </element>
</elements>
""",
                encoding="utf-8",
            )

            repo = ContentRepository()
            repo.load_directory(xml_dir)

            # Both 5e and 5.5e editions coexist in the repository without overwriting one another
            self.assertEqual(len(repo.of_type("Class")), 3)
            self.assertEqual(len(repo.of_type("Race")), 3)
            self.assertTrue(is_55e_element(repo.get("ID_WOTC_PHB24_RACE_HUMAN")))
            self.assertFalse(is_55e_element(repo.get("ID_WOTC_PHB_RACE_HUMAN")))

            # 5e filtering strictly excludes all 2024 / XPHB elements
            races_5e = repo.of_type("Race", ruleset="5e")
            self.assertEqual([e.id for e in races_5e], ["ID_WOTC_PHB_RACE_HUMAN"])
            classes_5e = repo.of_type("Class", ruleset="5e")
            self.assertEqual(
                sorted(e.id for e in classes_5e),
                ["ID_WOTC_PHB_CLASS_FIGHTER", "ID_WOTC_TCE_CLASS_ARTIFICER"],
            )
            spells_5e = repo.search("", ["Spell"], ruleset="5e")
            self.assertEqual([e.id for e in spells_5e], ["ID_5ETOOLS_SPELL_PHB_FIREBALL"])

            # 5.5e filtering prefers 2024 variants over same-named 2014 ones, while keeping 5e supplements
            classes_55e = repo.of_type("Class", ruleset="5.5e")
            self.assertEqual(
                sorted(e.id for e in classes_55e),
                ["ID_WOTC_PHB24_CLASS_FIGHTER", "ID_WOTC_TCE_CLASS_ARTIFICER"],
            )
            spells_55e = repo.search("", ["Spell"], ruleset="5.5e")
            self.assertEqual(
                sorted(e.id for e in spells_55e),
                ["ID_5ETOOLS_SPELL_XPHB_FIREBALL", "ID_5ETOOLS_SPELL_XPHB_STARLIGHT_BURST"],
            )

            # Engine selections also respect active ruleset
            engine = RulesEngine(repo)
            comp_5e = engine.evaluate(
                CharacterState(
                    name="Borin",
                    ruleset="5e",
                    level=3,
                    classes=[ClassLevel("ID_WOTC_PHB_CLASS_FIGHTER", 3)],
                )
            )
            arch_sel_5e = [s for s in comp_5e.active_selections if s.rule.type == "Archetype"][0]
            self.assertEqual([oid for oid, _ in arch_sel_5e.options], ["ID_WOTC_PHB_ARCH_CHAMPION"])

            # Full MainWindow UI verification when switching between 5e and 5.5e
            win = MainWindow(
                repo,
                xml_dir,
                custom_dir=root / "custom",
                templates_dir=root / "templates",
                config=AppConfig(characters_dir=str(root / "chars")),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                win.state = CharacterState(name="Borin", ruleset="5e")
                win._recalculate_and_refresh()

                race_ids_5e = [
                    win.tab_race.lst_items.item(i).data(256)
                    for i in range(win.tab_race.lst_items.count())
                ]
                self.assertEqual(race_ids_5e, ["ID_WOTC_PHB_RACE_HUMAN"])
                race_sources_5e = [
                    win.tab_race.cmb_source.itemData(i)
                    for i in range(win.tab_race.cmb_source.count())
                ]
                self.assertNotIn("Player's Handbook (2024)", race_sources_5e)

                feat_ids_5e = [
                    win.lst_feats_browser.item(i).data(256)
                    for i in range(win.lst_feats_browser.count())
                ]
                self.assertEqual(feat_ids_5e, ["ID_WOTC_PHB_FEAT_ALERT"])

                spell_ids_5e = [
                    win.tbl_spell_catalog.item(r, 0).data(256)
                    for r in range(win.tbl_spell_catalog.rowCount())
                ]
                self.assertEqual(spell_ids_5e, ["ID_5ETOOLS_SPELL_PHB_FIREBALL"])

                # Switch to 5.5e in Overview combo
                idx_55e = win.cmb_ruleset.findData("5.5e")
                self.assertGreaterEqual(idx_55e, 0)
                win.cmb_ruleset.setCurrentIndex(idx_55e)

                race_ids_55e = sorted(
                    win.tab_race.lst_items.item(i).data(256)
                    for i in range(win.tab_race.lst_items.count())
                )
                self.assertEqual(
                    race_ids_55e,
                    ["ID_WOTC_PHB24_RACE_GOLIATH", "ID_WOTC_PHB24_RACE_HUMAN"],
                )
                spell_ids_55e = sorted(
                    win.tbl_spell_catalog.item(r, 0).data(256)
                    for r in range(win.tbl_spell_catalog.rowCount())
                )
                self.assertEqual(
                    spell_ids_55e,
                    ["ID_5ETOOLS_SPELL_XPHB_FIREBALL", "ID_5ETOOLS_SPELL_XPHB_STARLIGHT_BURST"],
                )
            finally:
                win._dirty = False
                win.close()

    def test_issue_15_spell_upcast_formula_and_drawer_button_update(self) -> None:
        # 1. Pure formula scaling checks across standard 5e & 2024 PHB descriptions
        fireball_html = (
            "<p>A target takes 8d6 fire damage on a failed save.</p>"
            "<p><b>At Higher Levels.</b> When you cast this spell using a spell slot of 4th level or higher, "
            "the damage increases by 1d6 for each slot level above 3rd.</p>"
        )
        self.assertEqual(compute_upcast_spell_formula(fireball_html, 3, 3), "8d6")
        self.assertEqual(compute_upcast_spell_formula(fireball_html, 3, 4), "9d6")
        self.assertEqual(compute_upcast_spell_formula(fireball_html, 3, 6), "11d6")

        cure_2024_html = (
            "<p>A creature you touch regains a number of Hit Points equal to 2d8 plus your spellcasting ability modifier.</p>"
            "<p><h4>Using a Higher-Level Spell Slot</h4>The healing increases by 2d8 for each slot level above 1.</p>"
        )
        self.assertEqual(compute_upcast_spell_formula(cure_2024_html, 1, 1), "2d8")
        self.assertEqual(compute_upcast_spell_formula(cure_2024_html, 1, 3), "6d8")

        spiritual_html = (
            "<p>The weapon deals 1d8 force damage.</p>"
            "<p><b>At Higher Levels.</b> When you cast this spell using a spell slot of 3rd level or higher, "
            "the damage increases by 1d8 for every two slot levels above 2nd.</p>"
        )
        self.assertEqual(compute_upcast_spell_formula(spiritual_html, 2, 3), "1d8")
        self.assertEqual(compute_upcast_spell_formula(spiritual_html, 2, 4), "2d8")
        self.assertEqual(compute_upcast_spell_formula(spiritual_html, 2, 6), "3d8")

        disintegrate_html = (
            "<p>The target takes 10d6 + 40 force damage.</p>"
            "<p><b>At Higher Levels.</b> The damage increases by 3d6 for each slot level above 6th.</p>"
        )
        self.assertEqual(compute_upcast_spell_formula(disintegrate_html, 6, 7), "13d6+40")

        hold_person_html = (
            "<p>The target must succeed on a Wisdom saving throw or be paralyzed.</p>"
            "<p><b>At Higher Levels.</b> You can target one additional humanoid for each slot level above 2nd.</p>"
        )
        self.assertEqual(compute_upcast_spell_formula(hold_person_html, 2, 4), "")

        # 2. 5e.tools importer preserves entriesHigherLevel & renders @scaledamage increment
        self.assertEqual(
            render_5etools_text("Damage increases by {@scaledamage 8d6|3-9|1d6} per slot."),
            "Damage increases by 1d6 per slot.",
        )

        # 3. Live Playing tab UI updates Roll button when upcast slot or Pact Magic slot is chosen
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "5etools"
            (src_dir / "spells").mkdir(parents=True)
            (src_dir / "class").mkdir(parents=True)
            (src_dir / "spells" / "spells-phb.json").write_text(
                json.dumps(
                    {
                        "spell": [
                            {
                                "name": "Fireball",
                                "source": "PHB",
                                "level": 3,
                                "school": "V",
                                "classes": {"fromClassList": [{"name": "Wizard"}]},
                                "entries": ["Each creature takes {@damage 8d6} fire damage."],
                                "entriesHigherLevel": [
                                    {
                                        "type": "entries",
                                        "name": "At Higher Levels",
                                        "entries": [
                                            "When you cast this spell using a spell slot of 4th level or higher, "
                                            "the damage increases by {@scaledamage 8d6|3-9|1d6} for each slot level above 3rd."
                                        ],
                                    }
                                ],
                            },
                            {
                                "name": "Hellish Rebuke",
                                "source": "PHB",
                                "level": 1,
                                "school": "V",
                                "classes": {"fromClassList": [{"name": "Warlock"}]},
                                "entries": ["The creature takes {@damage 2d10} fire damage."],
                                "entriesHigherLevel": [
                                    {
                                        "type": "entries",
                                        "name": "At Higher Levels",
                                        "entries": [
                                            "The damage increases by {@scaledamage 2d10|1-9|1d10} for each slot level above 1st."
                                        ],
                                    }
                                ],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (src_dir / "class" / "index.json").write_text(
                json.dumps({"Wizard": "class-wizard.json", "Warlock": "class-warlock.json"}),
                encoding="utf-8",
            )
            (src_dir / "class" / "class-wizard.json").write_text(
                json.dumps(
                    {
                        "class": [
                            {
                                "name": "Wizard",
                                "source": "PHB",
                                "hd": {"faces": 6},
                                "proficiency": ["int", "wis"],
                                "spellcastingAbility": "int",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (src_dir / "class" / "class-warlock.json").write_text(
                json.dumps(
                    {
                        "class": [
                            {
                                "name": "Warlock",
                                "source": "PHB",
                                "hd": {"faces": 8},
                                "proficiency": ["wis", "cha"],
                                "spellcastingAbility": "cha",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            custom_dir = root / "custom"
            import_5etools_directory(src_dir, custom_dir)
            repo = ContentRepository()
            repo.load_directory(custom_dir)

            win = MainWindow(
                repo,
                root / "empty_elements",
                custom_dir=custom_dir,
                templates_dir=root / "templates",
                config=AppConfig(characters_dir=str(root / "chars")),
                config_path=root / "config.json",
                auto_sync=False,
            )
            try:
                win.state = CharacterState(
                    name="Kael",
                    ruleset="5e",
                    level=9,
                    classes=[ClassLevel("ID_5ETOOLS_CLASS_PHB_WIZARD", 9)],
                    known_spells=["ID_5ETOOLS_SPELL_PHB_FIREBALL"],
                    prepared_spells=["ID_5ETOOLS_SPELL_PHB_FIREBALL"],
                )
                win._recalculate_and_refresh()

                win._play_selected_spell_id = "ID_5ETOOLS_SPELL_PHB_FIREBALL"
                win._refresh_play_spell_drawer()
                self.assertEqual(win.btn_play_roll_spell_dmg.text(), "Roll 8d6")
                self.assertEqual(win.btn_play_roll_spell_dmg.property("_formula"), "8d6")

                idx_lv5 = next(
                    (
                        i
                        for i in range(win.cmb_play_cast_level.count())
                        if win.cmb_play_cast_level.itemData(i) == ("slot", 5)
                    ),
                    -1,
                )
                self.assertGreaterEqual(idx_lv5, 0)
                win.cmb_play_cast_level.setCurrentIndex(idx_lv5)
                self.assertEqual(win.btn_play_roll_spell_dmg.text(), "Roll 10d6")
                self.assertEqual(win.btn_play_roll_spell_dmg.property("_formula"), "10d6")

                # Pact Magic slot upcasting (Warlock Lv 7 casts Lv 1 Hellish Rebuke at Pact Lv 4 -> 5d10)
                win.state = CharacterState(
                    name="Vex",
                    ruleset="5e",
                    level=7,
                    classes=[ClassLevel("ID_5ETOOLS_CLASS_PHB_WARLOCK", 7)],
                    known_spells=["ID_5ETOOLS_SPELL_PHB_HELLISH_REBUKE"],
                )
                win._recalculate_and_refresh()
                win._play_selected_spell_id = "ID_5ETOOLS_SPELL_PHB_HELLISH_REBUKE"
                win._refresh_play_spell_drawer()
                self.assertEqual(win.btn_play_roll_spell_dmg.text(), "Roll 5d10")
                self.assertEqual(win.btn_play_roll_spell_dmg.property("_formula"), "5d10")
            finally:
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
