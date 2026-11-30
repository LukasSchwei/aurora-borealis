"""Self-contained regression tests for UI Overview, Portrait, Optional Choices, Highlighting, Proficiencies & PDF descriptions."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QComboBox

from aurora_borealis.companions import CompanionState
from aurora_borealis.config import AppConfig
from aurora_borealis.engine import (
    ASI_MODE_FEAT_ID,
    ASI_MODE_PLUS1_PLUS1_ID,
    ASI_MODE_PLUS2_ID,
    RulesEngine,
    is_selection_optional,
)
from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import (
    CharacterState,
    ClassLevel,
    Element,
    GrantRule,
    InventoryItem,
    SelectRule,
    SpellcastingInfo,
)
from aurora_borealis.pdf_export import (
    _format_feature_entry,
    _format_item_with_description,
    build_sheet_html,
    categorize_proficiencies,
    export_character_pdf,
    format_proficiencies,
    validate_character_for_pdf,
)
from aurora_borealis.persistence import encode_portrait_file, parse_character_xml, serialize_character_xml
from aurora_borealis.ui.companion_view import CompanionEditorView
from aurora_borealis.ui.main_window import MainWindow
from aurora_borealis.ui.widgets.catalog_selector import _ROLE_STATE


def _populate_repo(repo: ContentRepository, elements: list[Element]) -> None:
    for el in elements:
        repo.by_id[el.id] = el
        repo.by_type[el.type].append(el)
        repo._type_by_id[el.type][el.id] = el
        repo._by_type_name[(el.type.lower(), el.name.lower())] = el
        repo._index_element_metadata(el)
    repo._sync_type_lists_and_caches()


def _build_rich_repo() -> ContentRepository:
    repo = ContentRepository()
    extra_races = [
        Element(
            id=f"ID_RACE_EXTRA_{i:02d}",
            name=f"Ancestry {i:02d}",
            type="Race",
            source="Supplement",
        )
        for i in range(1, 36)
    ]
    extra_feats = [
        Element(
            id=f"ID_FEAT_EXTRA_{i:02d}",
            name=f"Heroic Feat {i:02d}",
            type="Feat",
            source="Core",
            description_html=f"<p>Feat {i:02d} grants tactical advantage.</p>",
        )
        for i in range(1, 30)
    ]
    _populate_repo(
        repo,
        [
            Element(
                id="ID_RACE_ELF",
                name="Elf",
                type="Race",
                source="PHB",
                grant_rules=[
                    GrantRule(type="Racial Trait", id="ID_RT_DARKVISION"),
                    GrantRule(type="Language", id="ID_LANG_ELVISH"),
                ],
            ),
            *extra_races,
            Element(
                id="ID_RT_DARKVISION",
                name="Darkvision",
                type="Racial Trait",
                source="PHB",
                sheet_description="<p>You can see in dim light within 60 feet as if it were bright light.</p>",
            ),
            Element(
                id="ID_LANG_ELVISH",
                name="Elvish",
                type="Language",
                source="PHB",
            ),
            Element(
                id="ID_CLASS_FTR",
                name="Fighter",
                type="Class",
                source="PHB",
                setters={"hd": "d10"},
                grant_rules=[
                    GrantRule(type="Proficiency", id="ID_PROF_SIMPLE"),
                    GrantRule(type="Proficiency", id="ID_PROF_DAGGER"),
                    GrantRule(type="Proficiency", id="ID_PROF_CLUB"),
                    GrantRule(type="Proficiency", id="ID_PROF_UNARMED"),
                    GrantRule(type="Proficiency", id="ID_PROF_LIGHT_ARMOR"),
                    GrantRule(type="Proficiency", id="ID_PROF_LEATHER"),
                    GrantRule(type="Proficiency", id="ID_PROF_SHIELD"),
                    GrantRule(type="Class Feature", id="ID_CF_SECOND_WIND"),
                ],
            ),
            Element(
                id="ID_CLASS_WIZ",
                name="Wizard",
                type="Class",
                source="PHB",
                setters={"hd": "d6", "spellcastingAbility": "Intelligence", "spellcastingProgression": "Full"},
                spellcasting=SpellcastingInfo(
                    name="Wizard", ability="Intelligence", spell_list="Wizard", prepare=True
                ),
            ),
            Element(
                id="ID_CF_SECOND_WIND",
                name="Second Wind",
                type="Class Feature",
                source="PHB",
                sheet_action="Bonus Action",
                sheet_usage="1/Short Rest",
                sheet_description="<p>Regain 1d10 + Fighter level hit points as a bonus action.</p>",
            ),
            Element(
                id="ID_BG_ACOLYTE",
                name="Acolyte",
                type="Background",
                source="PHB",
                grant_rules=[GrantRule(type="Background Feature", id="ID_BGF_SHELTER")],
                select_rules=[
                    SelectRule(
                        type="List",
                        name="Personality Trait",
                        number=1,
                        items=[("TRAIT_1", "I quote sacred texts in every situation.")],
                    ),
                    SelectRule(
                        type="List",
                        name="Ideal",
                        number=1,
                        items=[("IDEAL_1", "Charity. I always help those in need.")],
                    ),
                    SelectRule(
                        type="List",
                        name="Bond",
                        number=1,
                        items=[("BOND_1", "I owe my life to the priest who took me in.")],
                    ),
                    SelectRule(
                        type="List",
                        name="Flaw",
                        number=1,
                        items=[("FLAW_1", "I judge others harshly.")],
                    ),
                ],
            ),
            Element(
                id="ID_BGF_SHELTER",
                name="Shelter of the Faithful",
                type="Background Feature",
                source="PHB",
                description_html="<p>You and your companions can receive free healing and care at a temple.</p>",
            ),
            Element(id="ID_ALIGN_NG", name="Neutral Good", type="Alignment", source="PHB"),
            Element(id="ID_DEITY_SEHANINE", name="Sehanine Moonbow", type="Deity", source="PHB"),
            Element(id="ID_PROF_SIMPLE", name="Weapon Proficiency (Simple Weapons)", type="Proficiency"),
            Element(id="ID_PROF_DAGGER", name="Weapon Proficiency (Dagger)", type="Proficiency"),
            Element(id="ID_PROF_CLUB", name="Weapon Proficiency (Club)", type="Proficiency"),
            Element(id="ID_PROF_UNARMED", name="Weapon Proficiency (Unarmed Strike)", type="Proficiency"),
            Element(id="ID_PROF_LIGHT_ARMOR", name="Armor Proficiency (Light Armor)", type="Proficiency"),
            Element(id="ID_PROF_LEATHER", name="Armor Proficiency (Leather Armor)", type="Proficiency"),
            Element(id="ID_PROF_SHIELD", name="Armor Proficiency (Shields)", type="Proficiency"),
            Element(
                id="ID_WPN_DAGGER",
                name="Dagger",
                type="Weapon",
                supports=["Simple", "Melee", "Finesse"],
                setters={"damage": "1d4", "damage_type": "piercing", "weight": "1 lb."},
            ),
            Element(
                id="ID_MAG_CLOAK_PROT",
                name="Cloak of Protection",
                type="Magic Item",
                source="DMG",
                setters={"rarity": "Uncommon", "weight": "1 lb."},
                description_html="<p>You gain a +1 bonus to AC and saving throws while you wear this cloak.</p>",
            ),
            Element(
                id="ID_SP_MAGIC_MISSILE",
                name="Magic Missile",
                type="Spell",
                supports=["Wizard"],
                setters={"level": "1", "school": "Evocation", "time": "1 action", "range": "120 feet"},
            ),
            *extra_feats,
        ],
    )
    return repo


class OverviewProficienciesPdfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _make_window(self, repo: ContentRepository, tmp: str) -> MainWindow:
        p = Path(tmp)
        win = MainWindow(
            repo,
            p,
            custom_dir=p / "custom",
            templates_dir=p / "tpl",
            config=AppConfig(characters_dir=str(p / "chars")),
            config_path=p / "cfg.json",
            auto_sync=False,
        )
        return win

    def test_01_optional_roleplay_selections_and_validation(self) -> None:
        repo = _build_rich_repo()
        eng = RulesEngine(repo)

        self.assertTrue(is_selection_optional(SelectRule(type="List", name="Ideal")))
        self.assertTrue(is_selection_optional(SelectRule(type="Ideal", name="Ideal")))
        self.assertTrue(is_selection_optional(SelectRule(type="Bond", name="Bonds")))
        self.assertTrue(is_selection_optional(SelectRule(type="Flaw", name="Flaw")))
        self.assertTrue(is_selection_optional(SelectRule(type="Personality Trait", name="Personality Traits")))
        # Mechanical features must stay required unless marked optional
        self.assertFalse(is_selection_optional(SelectRule(type="Class Feature", name="Weapon Bond")))
        self.assertFalse(is_selection_optional(SelectRule(type="Proficiency", name="Skill Choice")))

        state = CharacterState(
            name="Lyra",
            ruleset="5e",
            race_id="ID_RACE_ELF",
            classes=[ClassLevel("ID_CLASS_FTR", 1)],
            background_id="ID_BG_ACOLYTE",
            alignment_id="ID_ALIGN_NG",
        )
        state.sync_from_classes()
        comp = eng.evaluate(state)
        self.assertEqual(validate_character_for_pdf(state, comp, repo), [])

        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)
            win.state = state
            win._recalculate_and_refresh()
            self.assertIn("All required choices selected", win.lbl_choices_pending.text())
            self.assertIn("All required choices resolved", win.btn_card_choices.text())
            # None of the roleplay List cards should have ChoiceCardPending
            pending_cards = [
                w
                for w in win.selections_container.findChildren(type(win.sidebar_panel.parentWidget() or win.selections_container))
                if w.objectName() == "ChoiceCardPending"
            ]
            self.assertEqual(pending_cards, [])
            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()

    def test_02_proficiency_collapse_and_unarmed_strike_removal(self) -> None:
        raw = [
            "Weapon Proficiency (Simple Weapons)",
            "Weapon Proficiency (Dagger)",
            "Weapon Proficiency (Club)",
            "Weapon Proficiency (Quarterstaves)",
            "Weapon Proficiency (Crossbow, Light)",
            "Weapon Proficiency (Unarmed Strike)",
            "Armor Proficiency (Light Armor)",
            "Armor Proficiency (Leather Armor)",
            "Armor Proficiency (Studded Leather)",
            "Armor Proficiency (Shields)",
            "Tool Proficiency (Thieves' Tools)",
        ]
        cleaned = format_proficiencies(raw)
        self.assertEqual(cleaned, ["Simple Weapons", "Light Armor", "Shields", "Thieves' Tools"])
        self.assertNotIn("Unarmed Strike", cleaned)
        self.assertNotIn("Dagger", cleaned)

        # Martial Weapons collapses martial weapons too
        martial = format_proficiencies([
            "Weapon Proficiency (Martial Weapons)",
            "Weapon Proficiency (Longsword)",
            "Weapon Proficiency (Heavy Crossbow)",
            "Weapon Proficiency (Rapier)",
        ])
        self.assertEqual(martial, ["Martial Weapons"])

        cats = categorize_proficiencies(raw)
        self.assertEqual(cats["armor"], ["Light Armor", "Shields"])
        self.assertEqual(cats["weapons"], ["Simple Weapons"])
        self.assertEqual(cats["tools"], ["Thieves' Tools"])

    def test_03_custom_deity_ui_and_xml_roundtrip(self) -> None:
        repo = _build_rich_repo()
        with tempfile.TemporaryDirectory() as tmp:
            win = self._make_window(repo, tmp)
            win.state = CharacterState(
                name="Kaelen",
                race_id="ID_RACE_ELF",
                classes=[ClassLevel("ID_CLASS_FTR", 1)],
                background_id="ID_BG_ACOLYTE",
            )
            win.state.sync_from_classes()
            win._recalculate_and_refresh()

            # Type a custom deity
            win.cmb_deity.setEditText("Corellon Larethian (Custom)")
            self.app.processEvents()
            self.assertEqual(win.state.deity_id, "")
            self.assertEqual(win.state.deity_custom, "Corellon Larethian (Custom)")
            self.assertIn("Corellon Larethian (Custom)", win.lbl_overview_identity.text())
            self.assertIn("Corellon Larethian (Custom)", win.lbl_ov_details.text())

            # XML roundtrip preserves custom deity
            xml_bytes = serialize_character_xml(win.state, repo, win.computed)
            reloaded = parse_character_xml(xml_bytes, repo)
            self.assertEqual(reloaded.deity_id, "")
            self.assertEqual(reloaded.deity_custom, "Corellon Larethian (Custom)")

            # Selecting a preset deity sets deity_id and clears deity_custom
            idx = win.cmb_deity.findData("ID_DEITY_SEHANINE")
            self.assertGreaterEqual(idx, 0)
            win.cmb_deity.setCurrentIndex(idx)
            self.app.processEvents()
            self.assertEqual(win.state.deity_id, "ID_DEITY_SEHANINE")
            self.assertEqual(win.state.deity_custom, "")

            win._dirty = False
            win.current_file = Path(tmp) / "dummy.dnd5e"
            win.close()

    def test_04_overview_sidebar_portrait_highlighting_and_tab_scroll_preserve(self) -> None:
        repo = _build_rich_repo()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            img_path = p / "portrait.png"
            img = QImage(160, 120, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.darkCyan)
            img.save(str(img_path))
            b64 = encode_portrait_file(img_path)

            win = self._make_window(repo, tmp)
            win.state = CharacterState(
                name="Theren",
                ruleset="5e",
                race_id="ID_RACE_ELF",
                classes=[ClassLevel("ID_CLASS_FTR", 3), ClassLevel("ID_CLASS_WIZ", 2)],
                background_id="ID_BG_ACOLYTE",
                alignment_id="ID_ALIGN_NG",
                deity_custom="The Silver Flame",
                portrait_base64=b64,
                known_spells=["ID_SP_MAGIC_MISSILE"],
                inventory=[
                    InventoryItem(element_id="ID_WPN_DAGGER", name="Dagger", category="Weapon", equipped=True),
                    InventoryItem(
                        element_id="ID_MAG_CLOAK_PROT",
                        name="Cloak of Protection",
                        category="Magic Item",
                        equipped=True,
                        attuned=True,
                    ),
                ],
                currency={"pp": 1, "gp": 45, "ep": 0, "sp": 12, "cp": 5},
            )
            win.state.sync_from_classes()
            win._recalculate_and_refresh()
            win.resize(1400, 900)
            win.show()
            self.app.processEvents()

            # Larger sidebar portrait while preserving sidebar min width
            self.assertGreaterEqual(win.lbl_rail_portrait.width(), 140)
            self.assertGreaterEqual(win.lbl_rail_portrait.height(), 140)
            self.assertFalse(win.lbl_rail_portrait.isHidden())
            self.assertEqual(win.sidebar_panel.minimumWidth(), 265)
            win.apply_scale(1.2, persist=False)
            self.app.processEvents()
            self.assertEqual(win.sidebar_panel.minimumWidth(), round(265 * 1.2))
            self.assertGreater(win.lbl_rail_portrait.width(), 168)
            win.apply_scale(1.0, persist=False)
            self.app.processEvents()

            # Full Overview content
            self.assertIs(win.overview_scroll, win.builder_tabs_stack.widget(0))
            self.assertIn("Elf", win.lbl_overview_identity.text())
            self.assertIn("Fighter 3 / Wizard 2", win.lbl_overview_identity.text())
            self.assertIn("The Silver Flame", win.lbl_overview_identity.text())
            self.assertIn("Dagger", win.lbl_ov_weapons.text())
            self.assertIn("Save DC", win.lbl_ov_spellcasting.text())
            self.assertIn("Simple Weapons", win.lbl_ov_profs_langs.text())
            self.assertNotIn("Unarmed Strike", win.lbl_ov_profs_langs.text())
            self.assertIn("Second Wind", win.lbl_ov_features.text())
            self.assertIn("Cloak of Protection", win.lbl_ov_equipment.text())
            self.assertIn("45 GP", win.lbl_ov_currency.text())

            # Selection highlighting on Race & Class (including Multiclass badge)
            self.assertTrue(bool(win.tab_race.selected_banner.property("selected")))
            race_states = {
                win.tab_race.lst_items.item(i).data(Qt.ItemDataRole.UserRole): win.tab_race.lst_items.item(i).data(_ROLE_STATE)
                for i in range(win.tab_race.lst_items.count())
            }
            self.assertEqual(race_states.get("ID_RACE_ELF"), "selected")
            cls_states = {
                win.tab_class.lst_items.item(i).data(Qt.ItemDataRole.UserRole): win.tab_class.lst_items.item(i).data(_ROLE_STATE)
                for i in range(win.tab_class.lst_items.count())
            }
            self.assertEqual(cls_states.get("ID_CLASS_FTR"), "selected")
            self.assertEqual(cls_states.get("ID_CLASS_WIZ"), "multiclass")

            # Tab switch preserves list scroll position on Race tab and Feat browser
            win._switch_builder_tab(1)
            self.app.processEvents()
            race_sb = win.tab_race.lst_items.verticalScrollBar()
            self.assertGreater(race_sb.maximum(), 0)
            target_scroll = max(1, race_sb.maximum() // 2)
            race_sb.setValue(target_scroll)
            self.app.processEvents()
            saved_val = race_sb.value()

            win._switch_builder_tab(5)  # Choices & Feats
            self.app.processEvents()
            feat_sb = win.lst_feats_browser.verticalScrollBar()
            self.assertGreater(feat_sb.maximum(), 0)
            feat_sb.setValue(max(1, feat_sb.maximum() // 2))
            saved_feat_scroll = feat_sb.value()

            win._switch_builder_tab(0)
            win._recalculate_and_refresh()
            self.app.processEvents()

            win._switch_builder_tab(1)
            self.app.processEvents()
            self.assertEqual(win.tab_race.lst_items.verticalScrollBar().value(), saved_val)

            win._switch_builder_tab(5)
            self.app.processEvents()
            self.assertEqual(win.lst_feats_browser.verticalScrollBar().value(), saved_feat_scroll)

            # Features, Proficiencies & Languages tab improvements
            win._switch_builder_tab(6)
            self.app.processEvents()
            self.assertIn("Simple Weapons", win.lbl_prof_lang_summary.text())
            self.assertIn("Elvish", win.lbl_prof_lang_summary.text())
            self.assertNotIn("Unarmed Strike", win.lbl_prof_lang_summary.text())
            self.assertGreaterEqual(win.lst_features.count(), 3)

            win.txt_feature_search.setText("Second Wind")
            self.app.processEvents()
            self.assertEqual(win.lst_features.count(), 1)
            self.assertIn("Regain 1d10 + Fighter level hit points", win.feat_desc_browser.toPlainText())
            self.assertIn("Bonus Action", win.feat_desc_browser.toPlainText())

            win._dirty = False
            win.current_file = p / "dummy.dnd5e"
            win.close()

    def test_05_pdf_feature_and_magic_item_descriptions_5e_and_55e(self) -> None:
        repo = _build_rich_repo()
        eng = RulesEngine(repo)
        state = CharacterState(
            name="Aelar",
            ruleset="5e",
            race_id="ID_RACE_ELF",
            classes=[ClassLevel("ID_CLASS_FTR", 2)],
            background_id="ID_BG_ACOLYTE",
            alignment_id="ID_ALIGN_NG",
            deity_custom="Lathander",
            inventory=[
                InventoryItem(element_id="ID_WPN_DAGGER", name="Dagger", category="Weapon", equipped=True),
                InventoryItem(
                    element_id="ID_MAG_CLOAK_PROT",
                    name="Cloak of Protection",
                    category="Magic Item",
                    equipped=True,
                    attuned=True,
                ),
            ],
            selections={},
        )
        state.sync_from_classes()
        # Add an optional ideal selection too
        comp0 = eng.evaluate(state)
        ideal_sel = next(s for s in comp0.active_selections if s.rule.name == "Ideal")
        state.selections[ideal_sel.key] = ["IDEAL_1"]
        comp = eng.evaluate(state)

        with tempfile.TemporaryDirectory() as tmp:
            p5e = Path(tmp) / "aelar_5e.pdf"
            export_character_pdf(state, comp, repo, p5e)
            self.assertTrue(p5e.is_file())

            probe = subprocess.run(
                ["qpdf", "--json", "--json-key=acroform", "--json-key=qpdf", str(p5e)],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(probe.stdout)
            objs = data["qpdf"][1]
            vals: dict[str, str] = {}
            for f in data["acroform"]["fields"]:
                fn = f.get("fullname", "")
                v = str(objs.get("obj:" + f.get("object", ""), {}).get("value", {}).get("/V") or "")
                vals[fn] = v[2:] if v.startswith("u:") else v

            self.assertIn("Simple Weapons", vals.get("ProficienciesLang", ""))
            self.assertNotIn("Dagger", vals.get("ProficienciesLang", ""))
            self.assertNotIn("Unarmed Strike", vals.get("ProficienciesLang", ""))
            self.assertIn("Charity.", vals.get("Ideals", ""))

            feat_combined = vals.get("Features and Traits", "") + "\n" + vals.get("Feat+Traits", "")
            self.assertIn("Second Wind", feat_combined)
            self.assertIn("Regain 1d10 + Fighter level hit points", feat_combined)
            self.assertIn("Darkvision", feat_combined)
            self.assertIn("dim light within 60 feet", feat_combined)

            self.assertIn("Cloak of Protection", vals.get("Treasure", ""))
            self.assertIn("+1 bonus to AC and saving throws", vals.get("Treasure", ""))
            self.assertIn("+1 bonus to AC and saving throws", vals.get("Equipment", ""))

            # 5.5e PDF export keeps strictly 2 pages and helper outputs include descriptions
            state.ruleset = "5.5e"
            state.background_asi = {"strength": 2, "constitution": 1}
            comp55 = eng.evaluate(state)
            p55e = Path(tmp) / "aelar_55e.pdf"
            export_character_pdf(state, comp55, repo, p55e)
            self.assertTrue(p55e.is_file())
            pg_probe = subprocess.run(
                ["qpdf", "--json", "--json-key=pages", str(p55e)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(len(json.loads(pg_probe.stdout).get("pages", [])), 2)

            cf_el = repo.get("ID_CF_SECOND_WIND")
            assert cf_el is not None
            self.assertIn("Regain 1d10 + Fighter level hit points", _format_feature_entry(cf_el, comp55))
            cloak_el = repo.get("ID_MAG_CLOAK_PROT")
            cloak_inv = state.inventory[1]
            self.assertIn("+1 bonus to AC and saving throws", _format_item_with_description(cloak_inv, cloak_el))

            html_sheet = build_sheet_html(state, comp55, repo)
            self.assertIn("Lathander", html_sheet)
            self.assertIn("Regain 1d10 + Fighter level hit points", html_sheet)
            self.assertIn("+1 bonus to AC and saving throws", html_sheet)

    def test_06_two_step_asi_modes_and_save_status_indicator(self) -> None:
        repo = _build_rich_repo()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            win = self._make_window(repo, tmp)
            win.state = CharacterState(
                name="Varek",
                ruleset="5e",
                race_id="ID_RACE_ELF",
                classes=[ClassLevel("ID_CLASS_FTR", 4)],
                background_id="ID_BG_ACOLYTE",
                abilities={
                    "strength": 15,
                    "dexterity": 13,
                    "constitution": 14,
                    "intelligence": 10,
                    "wisdom": 10,
                    "charisma": 8,
                },
            )
            win.state.sync_from_classes()
            win._recalculate_and_refresh()
            win._switch_builder_tab(5)
            self.app.processEvents()

            # Initial ASI prompt offers only the 3 mode choices (+2, +1/+1, Feat)
            asi_sel = next(s for s in win.computed.active_selections if "Ability Score Improvement" in s.rule.name)
            self.assertEqual(
                [oid for oid, _ in asi_sel.options],
                [ASI_MODE_PLUS2_ID, ASI_MODE_PLUS1_PLUS1_ID, ASI_MODE_FEAT_ID],
            )
            combos = win.selections_container.findChildren(QComboBox)
            asi_cmb = next(c for c in combos if c.findData(ASI_MODE_PLUS2_ID) >= 0)

            # 1. Pick +2 -> spawns 1 ability (+2) combo
            asi_cmb.setCurrentIndex(asi_cmb.findData(ASI_MODE_PLUS2_ID))
            self.app.processEvents()
            child_plus2 = next(s for s in win.computed.active_selections if s.key.endswith("::asi_plus2"))
            self.assertEqual(len(child_plus2.options), 6)
            combos = win.selections_container.findChildren(QComboBox)
            c_plus2 = next(c for c in combos if c.findData("ID_AURORA_ASI_PLUS2_STRENGTH") >= 0)
            c_plus2.setCurrentIndex(c_plus2.findData("ID_AURORA_ASI_PLUS2_STRENGTH"))
            self.app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 17)

            # 2. Switch to +1 / +1 -> clears old +2 bonus and spawns 2 distinct ability (+1) combos
            combos = win.selections_container.findChildren(QComboBox)
            asi_cmb = next(c for c in combos if c.findData(ASI_MODE_PLUS1_PLUS1_ID) >= 0)
            asi_cmb.setCurrentIndex(asi_cmb.findData(ASI_MODE_PLUS1_PLUS1_ID))
            self.app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 15)
            child_11 = next(s for s in win.computed.active_selections if s.key.endswith("::asi_plus1_plus1"))
            self.assertEqual(child_11.rule.number, 2)
            combos = win.selections_container.findChildren(QComboBox)
            pair_combos = [c for c in combos if c.findData("ID_AURORA_ASI_PLUS1_STRENGTH") >= 0]
            self.assertEqual(len(pair_combos), 2)
            pair_combos[0].setCurrentIndex(pair_combos[0].findData("ID_AURORA_ASI_PLUS1_STRENGTH"))
            self.app.processEvents()
            # Second +1 combo excludes Strength so you cannot pick the same ability twice in +1 / +1
            pair_combos = [c for c in win.selections_container.findChildren(QComboBox) if c.findData("ID_AURORA_ASI_PLUS1_DEXTERITY") >= 0]
            self.assertEqual(pair_combos[1].findData("ID_AURORA_ASI_PLUS1_STRENGTH"), -1)
            pair_combos[1].setCurrentIndex(pair_combos[1].findData("ID_AURORA_ASI_PLUS1_DEXTERITY"))
            self.app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 16)
            self.assertEqual(win.computed.ability_totals["dexterity"], 14)

            # 3. Switch to Feat -> clears +1/+1 bonuses and spawns Feat combo
            combos = win.selections_container.findChildren(QComboBox)
            asi_cmb = next(c for c in combos if c.findData(ASI_MODE_FEAT_ID) >= 0)
            asi_cmb.setCurrentIndex(asi_cmb.findData(ASI_MODE_FEAT_ID))
            self.app.processEvents()
            self.assertEqual(win.computed.ability_totals["strength"], 15)
            self.assertEqual(win.computed.ability_totals["dexterity"], 13)
            combos = win.selections_container.findChildren(QComboBox)
            c_feat = next(c for c in combos if c.findData("ID_FEAT_EXTRA_01") >= 0)
            c_feat.setCurrentIndex(c_feat.findData("ID_FEAT_EXTRA_01"))
            self.app.processEvents()
            self.assertTrue(any(e.id == "ID_FEAT_EXTRA_01" for e in win.computed.granted_elements))

            # 4. Save Status indicator lifecycle directly on btn_save in MainWindow (Issue #10)
            self.assertFalse(hasattr(win, "lbl_save_status"))
            self.assertEqual(win.btn_save.property("save_state"), "unsaved")
            self.assertIn("Unsaved", win.btn_save.text())
            self.assertTrue(win.save_character())
            self.assertEqual(win.btn_save.property("save_state"), "saved_flash")
            self.assertIn("Saved", win.btn_save.text())
            self.assertEqual(win.btn_save.cursor().shape(), Qt.CursorShape.PointingHandCursor)

            win._finish_save_flash()
            self.assertEqual(win.btn_save.property("save_state"), "saved")
            self.assertIn("Saved", win.btn_save.text())

            # Editing flips indicator back to unsaved
            win.txt_overview_name.setText("Varek Edited")
            self.app.processEvents()
            self.assertEqual(win.btn_save.property("save_state"), "unsaved")
            self.assertIn("Unsaved", win.btn_save.text())

            # CompanionEditorView save indicator directly on btn_save
            comp_view = CompanionEditorView()
            self.assertFalse(hasattr(comp_view, "lbl_save_status"))
            comp_file = p / "chars" / "wolf.dndcomp"
            comp_view.load_companion(CompanionState(name="Fang"), path=comp_file)
            self.assertEqual(comp_view.btn_save.property("save_state"), "saved")
            self.assertIn("Saved", comp_view.btn_save.text())
            self.assertTrue(comp_view.save_companion())
            self.assertEqual(comp_view.btn_save.property("save_state"), "saved_flash")
            self.assertIn("Saved", comp_view.btn_save.text())
            comp_view._finish_save_flash()
            self.assertEqual(comp_view.btn_save.property("save_state"), "saved")
            comp_view.txt_name.setText("Fang II")
            self.app.processEvents()
            self.assertEqual(comp_view.btn_save.property("save_state"), "unsaved")
            self.assertIn("Unsaved", comp_view.btn_save.text())
            comp_view.close()

            win._dirty = False
            win.close()


if __name__ == "__main__":
    unittest.main()
