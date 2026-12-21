"""Standalone Companion Editor & Live Character Sheet View (.dndcomp & PDF export)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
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

from ..companions import (
    COMPANION_TEMPLATES,
    CompanionAction,
    CompanionState,
    CompanionTrait,
    compute_companion_scaling_hint,
    compute_companion_stats,
    create_companion_from_template,
    export_companion_pdf,
    render_companion_sheet_html,
    save_dndcomp,
)
from ..models import ABILITIES, ABILITY_ABBR, SKILLS
from ..paths import get_os_downloads_dir
from ..persistence import encode_portrait_file
from .dialogs import pixmap_from_portrait
from .icons import apply_button_icon, refresh_themed_icons
from .ui_helpers import ensure_widgets_fit, fit_button


def _fmt_mod(val: int) -> str:
    return f"+{val}" if val >= 0 else str(val)


_TRAIT_PRESETS: dict[str, tuple[str, str]] = {
    "Pack Tactics": (
        "Pack Tactics",
        "The companion has Advantage on an attack roll against a creature if at least one of its allies is within 5 feet of the creature and the ally isn't Incapacitated.",
    ),
    "Flyby": (
        "Flyby",
        "The companion doesn't provoke opportunity attacks when it flies out of an enemy's reach.",
    ),
    "Keen Hearing and Sight": (
        "Keen Hearing and Sight",
        "The companion has Advantage on Wisdom (Perception) checks that rely on hearing or sight.",
    ),
    "Magic Resistance": (
        "Magic Resistance",
        "The companion has Advantage on saving throws against spells and other magical effects.",
    ),
    "Amphibious": (
        "Amphibious",
        "The companion can breathe air and water.",
    ),
    "Evasion": (
        "Evasion",
        "If the companion is subjected to an effect that allows it to make a Dexterity saving throw to take only half damage, it instead takes no damage on a success and only half damage on a failure.",
    ),
    "Spider Climb": (
        "Spider Climb",
        "The companion can climb difficult surfaces, including upside down on ceilings, without needing to make an ability check.",
    ),
    "Telepathy": (
        "Telepathy",
        "The companion can communicate telepathically with its master within 1 mile as long as both are on the same plane.",
    ),
}

_ACTION_PRESETS: dict[str, tuple[str, str, str, str]] = {
    "Bite": ("Bite", "+4", "1d6+2 piercing", "Melee Weapon Attack: reach 5 ft., one target."),
    "Claws": ("Claws", "+4", "1d6+2 slashing", "Melee Weapon Attack: reach 5 ft., one target."),
    "Slam": ("Slam", "Spell Attack", "1d8 + PB bludgeoning", "Melee Weapon Attack: reach 5 ft., one target."),
    "Multiattack": ("Multiattack", "", "", "The companion makes two attacks on its turn."),
    "Breath Weapon": (
        "Breath Weapon (Recharge 5-6)",
        "DC 13 DEX",
        "3d6 fire",
        "15-foot cone. Each creature makes a Dexterity saving throw, taking full damage on a failure or half on a success.",
    ),
    "Help": ("Help", "", "", "Grants Advantage on the next attack roll made by an ally against a target within 5 feet."),
}

_CREATURE_TYPES = [
    "Beast",
    "Construct",
    "Dragon",
    "Elemental",
    "Fey",
    "Fiend",
    "Celestial",
    "Undead",
    "Monstrosity",
    "Plant",
    "Aberration",
    "Ooze",
    "Humanoid",
]

_SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]


class CompanionEditorView(QWidget):
    """Screen 4: Standalone Companion Character Sheet & Editor (.dndcomp)."""

    back_requested = Signal()
    saved = Signal(Path)
    deleted = Signal(Path)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.comp = CompanionState()
        self.current_file: Optional[Path] = None
        self._characters_dir: Optional[Path] = None
        self._updating = False
        self._dirty = False
        self._theme: str = "dark"
        self._save_flash_timer = QTimer(self)
        self._save_flash_timer.setSingleShot(True)
        self._save_flash_timer.timeout.connect(self._finish_save_flash)
        self._build_ui()

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        refresh_themed_icons(self, self._theme)
        self._refresh_sheet_html()

    def apply_scale(self, scale: float) -> None:
        s = max(0.8, min(1.2, float(scale)))
        if hasattr(self, "left_rail_scroll"):
            self.left_rail_scroll.setMinimumWidth(round(320 * s))
            self.left_rail_scroll.setMaximumWidth(round(420 * s))
        if hasattr(self, "ab_spins"):
            ab_w = max(64, round(72 * s))
            for sp in self.ab_spins.values():
                sp.setFixedWidth(ab_w)

    def set_characters_dir(self, folder: Path) -> None:
        self._characters_dir = Path(folder)

    def load_companion(self, comp: CompanionState, path: Optional[Path] = None) -> None:
        self.comp = comp
        self.current_file = Path(path) if path else (Path(comp.file_path) if comp.file_path else None)
        self._dirty = False
        self._sync_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top_bar = QFrame()
        top_bar.setObjectName("TopNavBar")
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(14, 8, 14, 8)
        tb.setSpacing(8)
        btn_back = QPushButton("Characters")
        apply_button_icon(btn_back, "arrow-left", theme=self._theme, size=15)
        btn_back.clicked.connect(self.back_requested.emit)
        self.lbl_title = QLabel("Companion")
        self.lbl_title.setObjectName("TitleText")
        self.lbl_badge = QLabel("Companion")
        self.lbl_badge.setObjectName("RulesetPill")

        self.btn_save = QPushButton("Unsaved")
        self.btn_save.setObjectName("SaveStatusBtn")
        self.btn_save.setProperty("save_state", "unsaved")
        self.btn_save.setToolTip("Unsaved changes — click to save (.dndcomp)")
        apply_button_icon(self.btn_save, "save", theme=self._theme, size=14)
        self.btn_save.clicked.connect(self.save_companion)

        self.btn_save_as = QPushButton("Save As")
        apply_button_icon(self.btn_save_as, "save", theme=self._theme, size=14)
        self.btn_save_as.clicked.connect(self.save_companion_as)

        self.btn_pdf = QPushButton("Export PDF")
        self.btn_pdf.setToolTip("Export Companion Sheet PDF")
        apply_button_icon(self.btn_pdf, "file", theme=self._theme, size=14)
        self.btn_pdf.clicked.connect(self.export_pdf_dialog)

        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("DangerBtn")
        apply_button_icon(self.btn_delete, "trash", theme=self._theme, size=14)
        self.btn_delete.clicked.connect(self._delete_current)

        tb.addWidget(btn_back)
        tb.addWidget(self.lbl_title)
        tb.addWidget(self.lbl_badge)
        tb.addStretch()
        tb.addWidget(self.btn_save)
        tb.addWidget(self.btn_save_as)
        tb.addWidget(self.btn_pdf)
        tb.addWidget(self.btn_delete)
        root.addWidget(top_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left_rail())
        splitter.addWidget(self._build_right_tabs())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([355, 1005])
        root.addWidget(splitter, 1)
        ensure_widgets_fit(self)
        self.cmb_template.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_template.setMinimumWidth(0)
        for cmb in (self.cmb_trait_preset, self.cmb_action_preset):
            cmb.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            cmb.setMinimumWidth(150)
            cmb.setMaximumWidth(230)

    def _build_left_rail(self) -> QWidget:
        scroll = QScrollArea()
        self.left_rail_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(320)
        scroll.setMaximumWidth(420)

        panel = QWidget()
        vl = QVBoxLayout(panel)
        vl.setContentsMargins(10, 10, 10, 12)
        vl.setSpacing(10)

        # Identity + Clickable Portrait Card
        card = QFrame()
        card.setObjectName("SidebarCard")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(10)

        portrait_wrap = QVBoxLayout()
        portrait_wrap.setSpacing(4)
        self.btn_portrait = QPushButton("Add\nPhoto")
        self.btn_portrait.setObjectName("RailPortraitBtn")
        self.btn_portrait.setFixedSize(84, 84)
        self.btn_portrait.setToolTip("Click to choose or change companion portrait")
        self.btn_portrait.clicked.connect(self._pick_portrait)
        self.lbl_portrait = QLabel()
        self.lbl_portrait.setObjectName("PortraitFrame")
        self.lbl_portrait.setFixedSize(84, 84)
        self.lbl_portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_portrait.hide()
        self.btn_clear_portrait = QPushButton("")
        self.btn_clear_portrait.setObjectName("IconActionBtn")
        self.btn_clear_portrait.setToolTip("Remove portrait")
        apply_button_icon(self.btn_clear_portrait, "x", theme=self._theme, size=13)
        self.btn_clear_portrait.clicked.connect(self._clear_portrait)
        self.btn_clear_portrait.hide()

        p_top = QHBoxLayout()
        p_top.setSpacing(4)
        p_top.addWidget(self.btn_portrait)
        p_top.addWidget(self.lbl_portrait)
        portrait_wrap.addLayout(p_top)
        portrait_wrap.addWidget(self.btn_clear_portrait, alignment=Qt.AlignmentFlag.AlignCenter)

        ncol = QVBoxLayout()
        ncol.setSpacing(3)
        self.lbl_rail_name = QLabel("Companion")
        self.lbl_rail_name.setObjectName("CharTitle")
        self.lbl_rail_name.setWordWrap(True)
        self.lbl_rail_sub = QLabel("")
        self.lbl_rail_sub.setObjectName("CharSubtitle")
        self.lbl_rail_sub.setWordWrap(True)
        self.lbl_rail_owner = QLabel("")
        self.lbl_rail_owner.setObjectName("MutedText")
        self.lbl_rail_owner.setWordWrap(True)
        ncol.addWidget(self.lbl_rail_name)
        ncol.addWidget(self.lbl_rail_sub)
        ncol.addWidget(self.lbl_rail_owner)
        ncol.addStretch()

        cl.addLayout(portrait_wrap)
        cl.addLayout(ncol, 1)
        vl.addWidget(card)

        # Quick Vitals Grid (2 columns x 3 rows — never crowds horizontally)
        stats_card = QFrame()
        stats_card.setObjectName("SidebarCard")
        sg = QGridLayout(stats_card)
        sg.setContentsMargins(10, 10, 10, 10)
        sg.setSpacing(6)
        sg.setColumnStretch(0, 1)
        sg.setColumnStretch(1, 1)
        self.lbl_ac = QLabel("13")
        self.lbl_hp = QLabel("15")
        self.lbl_init = QLabel("+2")
        self.lbl_spd = QLabel("40 ft.")
        self.lbl_spd.setWordWrap(True)
        self.lbl_pb = QLabel("+2")
        self.lbl_pp = QLabel("11")
        for lbl, title, r, c in (
            (self.lbl_ac, "Armor Class", 0, 0),
            (self.lbl_hp, "Max HP", 0, 1),
            (self.lbl_init, "Initiative", 1, 0),
            (self.lbl_spd, "Speed", 1, 1),
            (self.lbl_pb, "Prof. Bonus", 2, 0),
            (self.lbl_pp, "Passive Perc.", 2, 1),
        ):
            pill = QFrame()
            pill.setObjectName("StatPillBox")
            pl = QVBoxLayout(pill)
            pl.setContentsMargins(6, 6, 6, 6)
            pl.setSpacing(1)
            lbl.setObjectName("StatValue")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tl = QLabel(title)
            tl.setObjectName("StatLabel")
            tl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pl.addWidget(lbl)
            pl.addWidget(tl)
            sg.addWidget(pill, r, c)
        vl.addWidget(stats_card)

        # Interactive Hit Points Tracker Card
        hp_card = QFrame()
        hp_card.setObjectName("SidebarCard")
        hl = QVBoxLayout(hp_card)
        hl.setContentsMargins(10, 10, 10, 10)
        hl.setSpacing(6)

        hp_hdr = QHBoxLayout()
        hp_hdr.addWidget(QLabel("<b>Hit Points</b>"))
        hp_hdr.addStretch()
        self.lbl_hp_fraction = QLabel("15 / 15")
        self.lbl_hp_fraction.setObjectName("AccentText")
        hp_hdr.addWidget(self.lbl_hp_fraction)
        hl.addLayout(hp_hdr)

        self.hp_bar = QProgressBar()
        self.hp_bar.setObjectName("HpBar")
        self.hp_bar.setTextVisible(False)
        self.hp_bar.setProperty("hp_state", "high")
        hl.addWidget(self.hp_bar)

        hp_btn_grid = QGridLayout()
        hp_btn_grid.setSpacing(4)
        self.hp_adjust_buttons: list[QPushButton] = []
        for idx, (label, delta) in enumerate((("-5", -5), ("-1", -1), ("+1", 1), ("+5", 5))):
            b = QPushButton(label)
            b.setObjectName("CompactCardBtn")
            b.clicked.connect(lambda _=False, d=delta: self._adjust_hp(d))
            r, c = divmod(idx, 2)
            hp_btn_grid.addWidget(b, r, c)
            self.hp_adjust_buttons.append(b)
        hp_btn_grid.setColumnStretch(0, 1)
        hp_btn_grid.setColumnStretch(1, 1)
        self.btn_hp_full = QPushButton("Restore Full HP")
        self.btn_hp_full.setObjectName("CompactCardBtn")
        self.btn_hp_full.clicked.connect(self._restore_full_hp)
        hp_btn_grid.addWidget(self.btn_hp_full, 2, 0, 1, 2)
        hl.addLayout(hp_btn_grid)
        vl.addWidget(hp_card)

        # Template & Master Scaling
        tpl_box = QGroupBox("Template && Master Scaling")
        tpl_v = QVBoxLayout(tpl_box)
        tpl_v.setContentsMargins(10, 12, 10, 10)
        tpl_v.setSpacing(6)

        tpl_v.addWidget(QLabel("Template:"))
        self.cmb_template = QComboBox()
        for key, tpl in COMPANION_TEMPLATES.items():
            self.cmb_template.addItem(tpl["name"], key)
        tpl_v.addWidget(self.cmb_template)

        btn_apply_tpl = QPushButton("Apply Template")
        btn_apply_tpl.setObjectName("PrimaryBtn")
        btn_apply_tpl.setToolTip("Reset stats, traits, and actions from selected template")
        btn_apply_tpl.clicked.connect(self._apply_template)
        tpl_v.addWidget(btn_apply_tpl)

        tl = QFormLayout()
        tl.setSpacing(6)
        tl.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.txt_owner = QLineEdit()
        self.txt_owner.setMinimumWidth(0)
        self.txt_owner.setPlaceholderText("Character / Master name")
        self.txt_owner.textChanged.connect(self._on_meta_changed)
        tl.addRow("Owner / Master:", self.txt_owner)

        self.txt_comp_campaign = QLineEdit()
        self.txt_comp_campaign.setMinimumWidth(0)
        self.txt_comp_campaign.setPlaceholderText("Optional campaign / group tag")
        self.txt_comp_campaign.textChanged.connect(self._on_meta_changed)
        tl.addRow("Campaign / Group:", self.txt_comp_campaign)

        self.chk_scale = QCheckBox("Scale with Owner Level && PB")
        self.chk_scale.stateChanged.connect(self._on_meta_changed)
        tl.addRow(self.chk_scale)

        self.spn_owner_lvl = QSpinBox()
        self.spn_owner_lvl.setRange(1, 20)
        self.spn_owner_lvl.setMinimumWidth(0)
        self.spn_owner_lvl.valueChanged.connect(self._on_owner_level_changed)
        tl.addRow("Owner Level:", self.spn_owner_lvl)

        self.spn_owner_pb = QSpinBox()
        self.spn_owner_pb.setRange(2, 6)
        self.spn_owner_pb.setMinimumWidth(0)
        self.spn_owner_pb.valueChanged.connect(self._on_meta_changed)
        tl.addRow("Owner PB:", self.spn_owner_pb)

        self.spn_owner_mod = QSpinBox()
        self.spn_owner_mod.setRange(-2, 10)
        self.spn_owner_mod.setMinimumWidth(0)
        self.spn_owner_mod.valueChanged.connect(self._on_meta_changed)
        tl.addRow("Spell/Ability Mod:", self.spn_owner_mod)

        self.spn_owner_atk = QSpinBox()
        self.spn_owner_atk.setRange(-2, 20)
        self.spn_owner_atk.setMinimumWidth(0)
        self.spn_owner_atk.valueChanged.connect(self._on_meta_changed)
        tl.addRow("Owner Spell Attack:", self.spn_owner_atk)

        tpl_v.addLayout(tl)

        self.lbl_scaling_hint = QLabel("")
        self.lbl_scaling_hint.setObjectName("MutedText")
        self.lbl_scaling_hint.setWordWrap(True)
        tpl_v.addWidget(self.lbl_scaling_hint)

        vl.addWidget(tpl_box)
        vl.addStretch()
        scroll.setWidget(panel)
        return scroll

    def _build_right_tabs(self) -> QTabWidget:
        self.tabs = QTabWidget()

        # Tab 0: Live Character Sheet
        sheet_w = QWidget()
        sl = QVBoxLayout(sheet_w)
        self.sheet_browser = QTextBrowser()
        self.sheet_browser.setOpenExternalLinks(True)
        sl.addWidget(self.sheet_browser)
        self.tabs.addTab(sheet_w, "Character Sheet")

        # Tab 1: Stats & Defenses
        stats_scroll = QScrollArea()
        self.stats_scroll = stats_scroll
        stats_scroll.setWidgetResizable(True)
        stats_scroll.setFrameShape(QFrame.Shape.NoFrame)
        stats_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        stats_host = QWidget()
        stl = QVBoxLayout(stats_host)
        stl.setSpacing(10)

        id_box = QGroupBox("Identity && Combat")
        idf = QGridLayout(id_box)
        idf.setSpacing(8)
        self.txt_name = QLineEdit()
        self.txt_type = QLineEdit()
        self.txt_creature_type = QLineEdit()
        ct_comp = QCompleter(_CREATURE_TYPES, self.txt_creature_type)
        ct_comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.txt_creature_type.setCompleter(ct_comp)
        self.txt_size = QLineEdit()
        sz_comp = QCompleter(_SIZES, self.txt_size)
        sz_comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.txt_size.setCompleter(sz_comp)
        self.txt_cr = QLineEdit()
        self.cmb_ruleset = QComboBox()
        self.cmb_ruleset.addItems(["5e", "5.5e"])
        self.cmb_ruleset.currentIndexChanged.connect(self._on_meta_changed)
        self.txt_speed = QLineEdit()
        self.txt_hit_dice = QLineEdit()
        self.spn_ac = QSpinBox()
        self.spn_ac.setRange(1, 30)
        self.spn_max_hp = QSpinBox()
        self.spn_max_hp.setRange(1, 999)
        self.spn_cur_hp = QSpinBox()
        self.spn_cur_hp.setRange(0, 999)
        self.spn_tmp_hp = QSpinBox()
        self.spn_tmp_hp.setRange(0, 999)

        fields = [
            ("Name:", self.txt_name, 0, 0),
            ("Role / Type:", self.txt_type, 0, 2),
            ("Creature Type:", self.txt_creature_type, 1, 0),
            ("Size:", self.txt_size, 1, 2),
            ("CR:", self.txt_cr, 2, 0),
            ("Ruleset:", self.cmb_ruleset, 2, 2),
            ("Speed:", self.txt_speed, 3, 0),
            ("Hit Dice:", self.txt_hit_dice, 3, 2),
            ("Armor Class:", self.spn_ac, 4, 0),
            ("Max HP:", self.spn_max_hp, 4, 2),
            ("Current HP:", self.spn_cur_hp, 5, 0),
            ("Temp HP:", self.spn_tmp_hp, 5, 2),
        ]
        for label, w, r, c in fields:
            idf.addWidget(QLabel(label), r, c)
            idf.addWidget(w, r, c + 1)
            if w in (self.spn_ac, self.spn_max_hp):
                w.valueChanged.connect(self._on_manual_combat_stat_changed)
            elif isinstance(w, QLineEdit):
                w.textChanged.connect(self._on_meta_changed)
            elif isinstance(w, QSpinBox):
                w.valueChanged.connect(self._on_meta_changed)
        stl.addWidget(id_box)

        ab_box = QGroupBox("Ability Scores && Saving Throws")
        abl = QGridLayout(ab_box)
        abl.setSpacing(6)
        abl.setColumnStretch(0, 1)
        abl.setColumnStretch(1, 1)
        self.ab_spins: dict[str, QSpinBox] = {}
        self.ab_mod_labels: dict[str, QLabel] = {}
        self.save_checks: dict[str, QCheckBox] = {}
        for idx, ab in enumerate(ABILITIES):
            r, c = divmod(idx, 2)
            cell = QFrame()
            cell.setObjectName("StatPillBox")
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(8, 6, 8, 6)
            cl.setSpacing(6)
            lbl_ab = QLabel(f"<b>{ABILITY_ABBR[ab]}</b>")
            sp = QSpinBox()
            sp.setRange(1, 30)
            sp.setFixedWidth(72)
            sp.valueChanged.connect(self._on_meta_changed)
            mod_lbl = QLabel("+0")
            mod_lbl.setObjectName("AccentText")
            chk = QCheckBox("Save (+0)")
            chk.stateChanged.connect(self._on_meta_changed)
            cl.addWidget(lbl_ab)
            cl.addWidget(sp)
            cl.addWidget(mod_lbl)
            cl.addWidget(chk, 1)
            abl.addWidget(cell, r, c)
            self.ab_spins[ab] = sp
            self.ab_mod_labels[ab] = mod_lbl
            self.save_checks[ab] = chk
        stl.addWidget(ab_box)

        skills_box = QGroupBox("Skill Proficiencies")
        skl_v = QVBoxLayout(skills_box)
        skl_v.setSpacing(8)
        sk_grid = QGridLayout()
        sk_grid.setSpacing(6)
        self.skill_checks: dict[str, QCheckBox] = {}
        for idx, (sk_name, ab) in enumerate(SKILLS):
            chk = QCheckBox(f"{sk_name} (+0)")
            chk.stateChanged.connect(self._on_skill_check_toggled)
            self.skill_checks[sk_name] = chk
            sk_grid.addWidget(chk, idx // 3, idx % 3)
        skl_v.addLayout(sk_grid)

        sk_txt_row = QHBoxLayout()
        sk_txt_row.addWidget(QLabel("Skills List:"))
        self.txt_skills = QLineEdit()
        self.txt_skills.setPlaceholderText("Comma-separated skill proficiencies, e.g. Perception, Stealth")
        self.txt_skills.textChanged.connect(self._on_meta_changed)
        sk_txt_row.addWidget(self.txt_skills, 1)
        skl_v.addLayout(sk_txt_row)
        stl.addWidget(skills_box)

        prof_box = QGroupBox("Senses, Languages && Defenses")
        pf = QFormLayout(prof_box)
        pf.setSpacing(8)
        self.txt_senses = QLineEdit()
        self.txt_languages = QLineEdit()
        self.txt_dmg_res = QLineEdit()
        self.txt_dmg_res.setPlaceholderText("e.g. Fire, Cold, Poison")
        self.txt_dmg_imm = QLineEdit()
        self.txt_cond_imm = QLineEdit()
        for w in (self.txt_senses, self.txt_languages, self.txt_dmg_res, self.txt_dmg_imm, self.txt_cond_imm):
            w.textChanged.connect(self._on_meta_changed)
        pf.addRow("Senses:", self.txt_senses)
        pf.addRow("Languages:", self.txt_languages)
        pf.addRow("Damage Resistances:", self.txt_dmg_res)
        pf.addRow("Damage Immunities:", self.txt_dmg_imm)
        pf.addRow("Condition Immunities:", self.txt_cond_imm)
        stl.addWidget(prof_box)
        stl.addStretch()
        stats_scroll.setWidget(stats_host)
        self.tabs.addTab(stats_scroll, "Stats && Defenses")

        # Tab 2: Traits & Actions (with Preset insertion, Reordering, and Detail Editor)
        ta_w = QWidget()
        tal = QVBoxLayout(ta_w)
        tal.setSpacing(10)

        # Traits Section
        tr_box = QGroupBox("Traits")
        trl = QVBoxLayout(tr_box)
        trl.setSpacing(6)

        tr_btns = QHBoxLayout()
        b_add_tr = QPushButton("Add Trait")
        apply_button_icon(b_add_tr, "plus", theme=self._theme, size=14)
        b_add_tr.clicked.connect(self._add_trait_row)

        self.cmb_trait_preset = QComboBox()
        for key in _TRAIT_PRESETS:
            self.cmb_trait_preset.addItem(key, key)
        b_preset_tr = QPushButton("Insert Preset")
        b_preset_tr.clicked.connect(self._add_trait_preset)

        b_dup_tr = QPushButton("")
        b_dup_tr.setObjectName("IconActionBtn")
        b_dup_tr.setToolTip("Duplicate selected trait")
        apply_button_icon(b_dup_tr, "copy", theme=self._theme, size=14)
        b_dup_tr.clicked.connect(self._duplicate_trait_row)

        b_up_tr = QPushButton("")
        b_up_tr.setObjectName("IconActionBtn")
        b_up_tr.setToolTip("Move trait up")
        apply_button_icon(b_up_tr, "chevron-up", theme=self._theme, size=14)
        b_up_tr.clicked.connect(lambda: self._move_trait_row(-1))

        b_dn_tr = QPushButton("")
        b_dn_tr.setObjectName("IconActionBtn")
        b_dn_tr.setToolTip("Move trait down")
        apply_button_icon(b_dn_tr, "chevron-down", theme=self._theme, size=14)
        b_dn_tr.clicked.connect(lambda: self._move_trait_row(1))

        b_rem_tr = QPushButton("")
        b_rem_tr.setObjectName("TrashBtn")
        b_rem_tr.setToolTip("Remove selected trait")
        apply_button_icon(b_rem_tr, "trash", theme=self._theme, size=14)
        b_rem_tr.clicked.connect(self._remove_trait_row)

        tr_btns.addWidget(b_add_tr)
        tr_btns.addWidget(self.cmb_trait_preset)
        tr_btns.addWidget(b_preset_tr)
        tr_btns.addStretch()
        tr_btns.addWidget(b_dup_tr)
        tr_btns.addWidget(b_up_tr)
        tr_btns.addWidget(b_dn_tr)
        tr_btns.addWidget(b_rem_tr)
        trl.addLayout(tr_btns)

        self.tbl_traits = QTableWidget(0, 2)
        self.tbl_traits.setHorizontalHeaderLabels(["Trait Name", "Description"])
        self.tbl_traits.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_traits.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_traits.verticalHeader().setVisible(False)
        self.tbl_traits.setWordWrap(True)
        self.tbl_traits.itemChanged.connect(self._on_traits_actions_edited)
        self.tbl_traits.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._load_selected_trait_detail(r))
        trl.addWidget(self.tbl_traits, 1)

        tr_detail = QFrame()
        tr_detail.setObjectName("StatPillBox")
        tdl = QFormLayout(tr_detail)
        tdl.setContentsMargins(10, 8, 10, 8)
        tdl.setSpacing(6)
        self.txt_trait_name = QLineEdit()
        self.txt_trait_name.setPlaceholderText("Selected trait name")
        self.txt_trait_name.textChanged.connect(self._on_trait_detail_edited)
        self.txt_trait_desc = QPlainTextEdit()
        self.txt_trait_desc.setMaximumHeight(64)
        self.txt_trait_desc.setPlaceholderText("Edit full trait description")
        self.txt_trait_desc.textChanged.connect(self._on_trait_detail_edited)
        tdl.addRow("Trait Name:", self.txt_trait_name)
        tdl.addRow("Details:", self.txt_trait_desc)
        trl.addWidget(tr_detail)
        tal.addWidget(tr_box, 1)

        # Actions Section
        act_box = QGroupBox("Actions")
        acl = QVBoxLayout(act_box)
        acl.setSpacing(6)

        ac_btns = QHBoxLayout()
        b_add_ac = QPushButton("Add Action")
        apply_button_icon(b_add_ac, "plus", theme=self._theme, size=14)
        b_add_ac.clicked.connect(self._add_action_row)

        self.cmb_action_preset = QComboBox()
        for key in _ACTION_PRESETS:
            self.cmb_action_preset.addItem(key, key)
        b_preset_ac = QPushButton("Insert Preset")
        b_preset_ac.clicked.connect(self._add_action_preset)

        b_dup_ac = QPushButton("")
        b_dup_ac.setObjectName("IconActionBtn")
        b_dup_ac.setToolTip("Duplicate selected action")
        apply_button_icon(b_dup_ac, "copy", theme=self._theme, size=14)
        b_dup_ac.clicked.connect(self._duplicate_action_row)

        b_up_ac = QPushButton("")
        b_up_ac.setObjectName("IconActionBtn")
        b_up_ac.setToolTip("Move action up")
        apply_button_icon(b_up_ac, "chevron-up", theme=self._theme, size=14)
        b_up_ac.clicked.connect(lambda: self._move_action_row(-1))

        b_dn_ac = QPushButton("")
        b_dn_ac.setObjectName("IconActionBtn")
        b_dn_ac.setToolTip("Move action down")
        apply_button_icon(b_dn_ac, "chevron-down", theme=self._theme, size=14)
        b_dn_ac.clicked.connect(lambda: self._move_action_row(1))

        b_rem_ac = QPushButton("")
        b_rem_ac.setObjectName("TrashBtn")
        b_rem_ac.setToolTip("Remove selected action")
        apply_button_icon(b_rem_ac, "trash", theme=self._theme, size=14)
        b_rem_ac.clicked.connect(self._remove_action_row)

        ac_btns.addWidget(b_add_ac)
        ac_btns.addWidget(self.cmb_action_preset)
        ac_btns.addWidget(b_preset_ac)
        ac_btns.addStretch()
        ac_btns.addWidget(b_dup_ac)
        ac_btns.addWidget(b_up_ac)
        ac_btns.addWidget(b_dn_ac)
        ac_btns.addWidget(b_rem_ac)
        acl.addLayout(ac_btns)

        self.tbl_actions = QTableWidget(0, 4)
        self.tbl_actions.setHorizontalHeaderLabels(["Action Name", "Attack", "Damage", "Description"])
        self.tbl_actions.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_actions.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_actions.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_actions.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_actions.verticalHeader().setVisible(False)
        self.tbl_actions.setWordWrap(True)
        self.tbl_actions.itemChanged.connect(self._on_traits_actions_edited)
        self.tbl_actions.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._load_selected_action_detail(r))
        acl.addWidget(self.tbl_actions, 1)

        ac_detail = QFrame()
        ac_detail.setObjectName("StatPillBox")
        adl = QGridLayout(ac_detail)
        adl.setContentsMargins(10, 8, 10, 8)
        adl.setSpacing(6)
        self.txt_action_name = QLineEdit()
        self.txt_action_name.setPlaceholderText("Action name")
        self.txt_action_atk = QLineEdit()
        self.txt_action_atk.setPlaceholderText("+5 or Spell Attack")
        self.txt_action_dmg = QLineEdit()
        self.txt_action_dmg.setPlaceholderText("1d8 + PB slashing")
        self.txt_action_desc = QPlainTextEdit()
        self.txt_action_desc.setMaximumHeight(64)
        self.txt_action_desc.setPlaceholderText("Edit full action description")
        for w in (self.txt_action_name, self.txt_action_atk, self.txt_action_dmg, self.txt_action_desc):
            if isinstance(w, QLineEdit):
                w.textChanged.connect(self._on_action_detail_edited)
            else:
                w.textChanged.connect(self._on_action_detail_edited)
        adl.addWidget(QLabel("Name:"), 0, 0)
        adl.addWidget(self.txt_action_name, 0, 1, 1, 3)
        adl.addWidget(QLabel("Attack:"), 1, 0)
        adl.addWidget(self.txt_action_atk, 1, 1)
        adl.addWidget(QLabel("Damage:"), 1, 2)
        adl.addWidget(self.txt_action_dmg, 1, 3)
        adl.addWidget(QLabel("Details:"), 2, 0)
        adl.addWidget(self.txt_action_desc, 2, 1, 1, 3)
        acl.addWidget(ac_detail)

        tal.addWidget(act_box, 1)
        self.tabs.addTab(ta_w, "Traits && Actions")

        # Tab 3: Notes
        notes_w = QWidget()
        nl = QVBoxLayout(notes_w)
        nl.setContentsMargins(10, 10, 10, 10)
        nl.setSpacing(6)
        nl.addWidget(QLabel("<b>Companion Backstory, Roleplay && Tactical Notes</b>"))
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setPlaceholderText("Record personality, summoning rules, bonded items, or combat tactics.")
        self.txt_notes.textChanged.connect(self._on_meta_changed)
        nl.addWidget(self.txt_notes, 1)
        self.tabs.addTab(notes_w, "Notes")

        return self.tabs

    def _refresh_sheet_html(self) -> None:
        if hasattr(self, "sheet_browser"):
            self.sheet_browser.setHtml(
                render_companion_sheet_html(self.comp, for_pdf=False, theme=self._theme)
            )

    def _set_save_status(self, status: str, label: Optional[str] = None) -> None:
        if not hasattr(self, "btn_save"):
            return
        if status == "unsaved":
            text = label if label is not None else "Unsaved"
            tip = "Unsaved changes — click to save (.dndcomp)"
            icon_name = "save"
        elif status == "saved_flash":
            text = label if label is not None else "Saved!"
            tip = "Saved!"
            icon_name = "check"
        else:
            status = "saved"
            text = label if label is not None else "Saved"
            tip = "All changes saved (.dndcomp)"
            icon_name = "check"
        self.btn_save.setText(text)
        self.btn_save.setToolTip(tip)
        self.btn_save.setProperty("save_state", status)
        self.btn_save.style().unpolish(self.btn_save)
        self.btn_save.style().polish(self.btn_save)
        apply_button_icon(self.btn_save, icon_name, theme=self._theme, size=14)
        fit_button(self.btn_save)

    def _show_saved_feedback(self) -> None:
        self._save_flash_timer.stop()
        self._set_save_status("saved_flash")
        self._save_flash_timer.start(2200)

    def _finish_save_flash(self) -> None:
        self._save_flash_timer.stop()
        self._set_save_status("unsaved" if self._dirty else "saved")

    def _mark_dirty(self) -> None:
        self._dirty = True
        if self._save_flash_timer.isActive():
            self._save_flash_timer.stop()
        self._set_save_status("unsaved")

    def _set_line_edit_safe(self, widget: QLineEdit, value: str) -> None:
        if widget.hasFocus():
            return
        if widget.text() != value:
            widget.setText(value)

    def _sync_hp_tracker(self, stats: dict) -> None:
        max_hp = max(1, int(stats["max_hp"]))
        cur_hp = max(0, int(self.comp.current_hp))
        self.hp_bar.setRange(0, max_hp)
        self.hp_bar.setValue(min(cur_hp, max_hp))
        ratio = cur_hp / float(max_hp)
        hp_state = "high" if ratio > 0.5 else ("mid" if ratio > 0.25 else "low")
        if self.hp_bar.property("hp_state") != hp_state:
            self.hp_bar.setProperty("hp_state", hp_state)
            self.hp_bar.style().unpolish(self.hp_bar)
            self.hp_bar.style().polish(self.hp_bar)
        temp_part = f" (+{self.comp.temp_hp} tmp)" if self.comp.temp_hp > 0 else ""
        self.lbl_hp_fraction.setText(f"{cur_hp} / {max_hp}{temp_part}")

    def _sync_derived_displays(self, stats: dict) -> None:
        c = self.comp
        self.lbl_title.setText(c.name or "New Companion")
        self.lbl_badge.setText(c.companion_type or "Companion")
        self.lbl_rail_name.setText(c.name or "New Companion")
        self.lbl_rail_sub.setText(f"{c.size} {c.creature_type} • CR {c.cr}")
        self.lbl_rail_owner.setText(
            f"Master: {c.owner_name} (Lv {c.owner_level})" if c.owner_name else f"Owner Level {c.owner_level}"
        )
        self.lbl_ac.setText(str(stats["ac"]))
        self.lbl_hp.setText(str(stats["max_hp"]))
        self.lbl_init.setText(_fmt_mod(stats["mods"]["dexterity"]))
        self.lbl_spd.setText(c.speed)
        self.lbl_pb.setText(f"+{stats['proficiency']}")
        self.lbl_pp.setText(str(stats["passive_perception"]))
        self.lbl_scaling_hint.setText(compute_companion_scaling_hint(c))
        self._sync_hp_tracker(stats)

        for ab in ABILITIES:
            self.ab_mod_labels[ab].setText(_fmt_mod(stats["mods"][ab]))
            self.save_checks[ab].setText(f"Save ({_fmt_mod(stats['saves'][ab])})")

        for sk_name, _ab in SKILLS:
            chk = self.skill_checks.get(sk_name)
            if chk is not None:
                chk.setText(f"{sk_name} ({_fmt_mod(stats['skills'][sk_name])})")
                should_check = sk_name.lower() in {s.lower() for s in c.skill_profs}
                if chk.isChecked() != should_check:
                    chk.blockSignals(True)
                    chk.setChecked(should_check)
                    chk.blockSignals(False)

        self.spn_ac.setEnabled(True)
        self.spn_max_hp.setEnabled(True)
        self._refresh_sheet_html()

    def _sync_ui(self) -> None:
        if not self._save_flash_timer.isActive():
            self._set_save_status("unsaved" if self._dirty else "saved")
        self._updating = True
        try:
            c = self.comp
            stats = compute_companion_stats(c)
            self._sync_derived_displays(stats)

            pix = pixmap_from_portrait(c.portrait_base64, c.portrait_path, size=84)
            if pix:
                self.btn_portrait.setText("")
                self.btn_portrait.setIcon(QIcon(pix))
                self.btn_portrait.setIconSize(QSize(80, 80))
                self.lbl_portrait.setPixmap(pix)
                self.lbl_portrait.hide()
                self.btn_portrait.show()
                self.btn_clear_portrait.show()
            else:
                self.btn_portrait.setIcon(QIcon())
                self.btn_portrait.setText("Add\nPhoto")
                self.lbl_portrait.hide()
                self.btn_portrait.show()
                self.btn_clear_portrait.hide()

            idx = self.cmb_template.findData(c.template_key)
            if idx >= 0:
                self.cmb_template.setCurrentIndex(idx)
            self._set_line_edit_safe(self.txt_owner, c.owner_name)
            self._set_line_edit_safe(self.txt_comp_campaign, c.campaign)
            self.chk_scale.setChecked(c.scale_with_owner)
            self.spn_owner_lvl.setValue(max(1, min(20, c.owner_level)))
            self.spn_owner_pb.setValue(max(2, min(6, c.owner_proficiency)))
            self.spn_owner_mod.setValue(max(-2, min(10, c.owner_ability_mod)))
            self.spn_owner_atk.setValue(max(-2, min(20, c.owner_spell_attack)))

            self._set_line_edit_safe(self.txt_name, c.name)
            self._set_line_edit_safe(self.txt_type, c.companion_type)
            self._set_line_edit_safe(self.txt_creature_type, c.creature_type)
            self._set_line_edit_safe(self.txt_size, c.size)
            self._set_line_edit_safe(self.txt_cr, c.cr)
            rs_idx = self.cmb_ruleset.findText(c.ruleset or "5e")
            if rs_idx >= 0:
                self.cmb_ruleset.setCurrentIndex(rs_idx)
            self._set_line_edit_safe(self.txt_speed, c.speed)
            self._set_line_edit_safe(self.txt_hit_dice, c.hit_dice)
            if c.scale_with_owner and c.template_key != "custom":
                c.ac = int(stats["ac"])
                c.max_hp = int(stats["max_hp"])
            self.spn_ac.setValue(max(1, min(30, c.ac)))
            self.spn_max_hp.setValue(max(1, min(999, c.max_hp)))
            self.spn_cur_hp.setValue(max(0, min(999, c.current_hp)))
            self.spn_tmp_hp.setValue(max(0, min(999, c.temp_hp)))

            for ab in ABILITIES:
                self.ab_spins[ab].setValue(c.abilities.get(ab, 10))
                self.save_checks[ab].setChecked(ab in c.saving_throw_profs)

            self._set_line_edit_safe(self.txt_skills, ", ".join(c.skill_profs))
            self._set_line_edit_safe(self.txt_senses, c.senses)
            self._set_line_edit_safe(self.txt_languages, c.languages)
            self._set_line_edit_safe(self.txt_dmg_res, c.damage_resistances)
            self._set_line_edit_safe(self.txt_dmg_imm, c.damage_immunities)
            self._set_line_edit_safe(self.txt_cond_imm, c.condition_immunities)
            if not self.txt_notes.hasFocus() and self.txt_notes.toPlainText() != c.notes:
                self.txt_notes.setPlainText(c.notes)

            prev_tr = self.tbl_traits.currentRow()
            self.tbl_traits.setRowCount(len(c.traits))
            for r, tr in enumerate(c.traits):
                self.tbl_traits.setItem(r, 0, QTableWidgetItem(tr.name))
                self.tbl_traits.setItem(r, 1, QTableWidgetItem(tr.description))
            self.tbl_traits.resizeRowsToContents()
            if c.traits:
                tr_row = max(0, min(prev_tr if prev_tr >= 0 else 0, len(c.traits) - 1))
                self.tbl_traits.setCurrentCell(tr_row, 0)
                self._load_selected_trait_detail(tr_row)
            else:
                self._load_selected_trait_detail(-1)

            prev_ac = self.tbl_actions.currentRow()
            self.tbl_actions.setRowCount(len(c.actions))
            for r, act in enumerate(c.actions):
                self.tbl_actions.setItem(r, 0, QTableWidgetItem(act.name))
                self.tbl_actions.setItem(r, 1, QTableWidgetItem(act.attack_bonus))
                self.tbl_actions.setItem(r, 2, QTableWidgetItem(act.damage))
                self.tbl_actions.setItem(r, 3, QTableWidgetItem(act.description))
            self.tbl_actions.resizeRowsToContents()
            if c.actions:
                ac_row = max(0, min(prev_ac if prev_ac >= 0 else 0, len(c.actions) - 1))
                self.tbl_actions.setCurrentCell(ac_row, 0)
                self._load_selected_action_detail(ac_row)
            else:
                self._load_selected_action_detail(-1)
        finally:
            self._updating = False

    def _on_owner_level_changed(self, lvl: int) -> None:
        if self._updating:
            return
        if self.chk_scale.isChecked():
            auto_pb = max(2, 2 + (lvl - 1) // 4)
            self.spn_owner_pb.blockSignals(True)
            self.spn_owner_pb.setValue(auto_pb)
            self.spn_owner_pb.blockSignals(False)
        self._on_meta_changed()

    def _on_skill_check_toggled(self) -> None:
        if self._updating:
            return
        valid_lower = {s.lower(): s for s, _ in SKILLS}
        extras = [
            tok.strip()
            for tok in self.txt_skills.text().split(",")
            if tok.strip() and tok.strip().lower() not in valid_lower
        ]
        checked = [sk_name for sk_name, _ab in SKILLS if self.skill_checks[sk_name].isChecked()]
        self.comp.skill_profs = checked + extras
        self._updating = True
        try:
            self.txt_skills.setText(", ".join(self.comp.skill_profs))
            stats = compute_companion_stats(self.comp)
            self._sync_derived_displays(stats)
        finally:
            self._updating = False
        self._mark_dirty()

    def _adjust_hp(self, delta: int) -> None:
        stats = compute_companion_stats(self.comp)
        max_hp = max(1, int(stats["max_hp"]))
        self.comp.current_hp = max(0, min(max_hp + 100, self.comp.current_hp + delta))
        self._dirty = True
        self._sync_ui()

    def _restore_full_hp(self) -> None:
        stats = compute_companion_stats(self.comp)
        self.comp.current_hp = max(1, int(stats["max_hp"]))
        self._dirty = True
        self._sync_ui()

    def _on_manual_combat_stat_changed(self) -> None:
        if self._updating:
            return
        if self.comp.scale_with_owner and self.comp.template_key != "custom":
            scaled = compute_companion_stats(self.comp)
            sender = self.sender()
            if sender is self.spn_max_hp:
                self.spn_ac.blockSignals(True)
                self.spn_ac.setValue(max(1, min(30, int(scaled["ac"]))))
                self.spn_ac.blockSignals(False)
            elif sender is self.spn_ac:
                self.spn_max_hp.blockSignals(True)
                self.spn_max_hp.setValue(max(1, min(999, int(scaled["max_hp"]))))
                self.spn_max_hp.blockSignals(False)
            self.chk_scale.blockSignals(True)
            self.chk_scale.setChecked(False)
            self.chk_scale.blockSignals(False)
            self.comp.scale_with_owner = False
        self._on_meta_changed()

    def _on_meta_changed(self) -> None:
        if self._updating:
            return
        c = self.comp
        c.name = self.txt_name.text().strip() or "New Companion"
        c.companion_type = self.txt_type.text().strip() or "Companion"
        c.creature_type = self.txt_creature_type.text().strip() or "Beast"
        c.size = self.txt_size.text().strip() or "Medium"
        c.cr = self.txt_cr.text().strip() or "1/4"
        c.ruleset = self.cmb_ruleset.currentText() or "5e"
        c.speed = self.txt_speed.text().strip() or "30 ft."
        c.hit_dice = self.txt_hit_dice.text().strip() or "1d8"
        c.owner_name = self.txt_owner.text().strip()
        c.campaign = self.txt_comp_campaign.text().strip()
        c.scale_with_owner = self.chk_scale.isChecked()
        c.owner_level = self.spn_owner_lvl.value()
        c.owner_proficiency = self.spn_owner_pb.value()
        c.owner_ability_mod = self.spn_owner_mod.value()
        c.owner_spell_attack = self.spn_owner_atk.value()
        c.ac = self.spn_ac.value()
        c.max_hp = self.spn_max_hp.value()
        c.current_hp = self.spn_cur_hp.value()
        c.temp_hp = self.spn_tmp_hp.value()
        for ab in ABILITIES:
            c.abilities[ab] = self.ab_spins[ab].value()
        c.saving_throw_profs = [ab for ab in ABILITIES if self.save_checks[ab].isChecked()]
        valid_skills = {s.lower(): s for s, _ in SKILLS}
        c.skill_profs = [
            valid_skills.get(tok.strip().lower(), tok.strip())
            for tok in self.txt_skills.text().split(",")
            if tok.strip()
        ]
        c.senses = self.txt_senses.text().strip()
        c.languages = self.txt_languages.text().strip()
        c.damage_resistances = self.txt_dmg_res.text().strip()
        c.damage_immunities = self.txt_dmg_imm.text().strip()
        c.condition_immunities = self.txt_cond_imm.text().strip()
        c.notes = self.txt_notes.toPlainText()
        self._mark_dirty()
        self._updating = True
        try:
            stats = compute_companion_stats(c)
            if c.scale_with_owner and c.template_key != "custom":
                c.ac = int(stats["ac"])
                c.max_hp = int(stats["max_hp"])
                self.spn_ac.blockSignals(True)
                self.spn_ac.setValue(max(1, min(30, c.ac)))
                self.spn_ac.blockSignals(False)
                self.spn_max_hp.blockSignals(True)
                self.spn_max_hp.setValue(max(1, min(999, c.max_hp)))
                self.spn_max_hp.blockSignals(False)
            self._sync_derived_displays(stats)
        finally:
            self._updating = False

    def _on_traits_actions_edited(self) -> None:
        if self._updating:
            return
        self.comp.traits = [
            CompanionTrait(
                (self.tbl_traits.item(r, 0).text() if self.tbl_traits.item(r, 0) else "").strip(),
                (self.tbl_traits.item(r, 1).text() if self.tbl_traits.item(r, 1) else "").strip(),
            )
            for r in range(self.tbl_traits.rowCount())
        ]
        self.comp.actions = [
            CompanionAction(
                (self.tbl_actions.item(r, 0).text() if self.tbl_actions.item(r, 0) else "").strip(),
                (self.tbl_actions.item(r, 1).text() if self.tbl_actions.item(r, 1) else "").strip(),
                (self.tbl_actions.item(r, 2).text() if self.tbl_actions.item(r, 2) else "").strip(),
                (self.tbl_actions.item(r, 3).text() if self.tbl_actions.item(r, 3) else "").strip(),
            )
            for r in range(self.tbl_actions.rowCount())
        ]
        self._mark_dirty()
        self._load_selected_trait_detail(self.tbl_traits.currentRow())
        self._load_selected_action_detail(self.tbl_actions.currentRow())
        self._refresh_sheet_html()

    def _load_selected_trait_detail(self, row: int) -> None:
        was_updating = self._updating
        self._updating = True
        try:
            valid = 0 <= row < len(self.comp.traits)
            self.txt_trait_name.setEnabled(valid)
            self.txt_trait_desc.setEnabled(valid)
            if valid:
                tr = self.comp.traits[row]
                self._set_line_edit_safe(self.txt_trait_name, tr.name)
                if not self.txt_trait_desc.hasFocus() and self.txt_trait_desc.toPlainText() != tr.description:
                    self.txt_trait_desc.setPlainText(tr.description)
            else:
                if not self.txt_trait_name.hasFocus():
                    self.txt_trait_name.clear()
                if not self.txt_trait_desc.hasFocus():
                    self.txt_trait_desc.clear()
        finally:
            self._updating = was_updating

    def _on_trait_detail_edited(self) -> None:
        if self._updating:
            return
        r = self.tbl_traits.currentRow()
        if not (0 <= r < len(self.comp.traits)):
            return
        name = self.txt_trait_name.text()
        desc = self.txt_trait_desc.toPlainText()
        self.comp.traits[r] = CompanionTrait(name.strip(), desc.strip())
        self._updating = True
        try:
            if self.tbl_traits.item(r, 0) is not None:
                self.tbl_traits.item(r, 0).setText(name)
            if self.tbl_traits.item(r, 1) is not None:
                self.tbl_traits.item(r, 1).setText(desc)
            self.tbl_traits.resizeRowToContents(r)
        finally:
            self._updating = False
        self._mark_dirty()
        self._refresh_sheet_html()

    def _load_selected_action_detail(self, row: int) -> None:
        was_updating = self._updating
        self._updating = True
        try:
            valid = 0 <= row < len(self.comp.actions)
            for w in (self.txt_action_name, self.txt_action_atk, self.txt_action_dmg, self.txt_action_desc):
                w.setEnabled(valid)
            if valid:
                act = self.comp.actions[row]
                self._set_line_edit_safe(self.txt_action_name, act.name)
                self._set_line_edit_safe(self.txt_action_atk, act.attack_bonus)
                self._set_line_edit_safe(self.txt_action_dmg, act.damage)
                if not self.txt_action_desc.hasFocus() and self.txt_action_desc.toPlainText() != act.description:
                    self.txt_action_desc.setPlainText(act.description)
            else:
                for w in (self.txt_action_name, self.txt_action_atk, self.txt_action_dmg):
                    if not w.hasFocus():
                        w.clear()
                if not self.txt_action_desc.hasFocus():
                    self.txt_action_desc.clear()
        finally:
            self._updating = was_updating

    def _on_action_detail_edited(self) -> None:
        if self._updating:
            return
        r = self.tbl_actions.currentRow()
        if not (0 <= r < len(self.comp.actions)):
            return
        name = self.txt_action_name.text()
        atk = self.txt_action_atk.text()
        dmg = self.txt_action_dmg.text()
        desc = self.txt_action_desc.toPlainText()
        self.comp.actions[r] = CompanionAction(name.strip(), atk.strip(), dmg.strip(), desc.strip())
        self._updating = True
        try:
            for col, val in enumerate((name, atk, dmg, desc)):
                if self.tbl_actions.item(r, col) is not None:
                    self.tbl_actions.item(r, col).setText(val)
            self.tbl_actions.resizeRowToContents(r)
        finally:
            self._updating = False
        self._mark_dirty()
        self._refresh_sheet_html()

    def _add_trait_row(self) -> None:
        self.comp.traits.append(CompanionTrait("New Trait", "Describe this trait."))
        self._dirty = True
        self._sync_ui()
        self.tbl_traits.setCurrentCell(len(self.comp.traits) - 1, 0)

    def _add_trait_preset(self) -> None:
        key = self.cmb_trait_preset.currentData() or ""
        preset = _TRAIT_PRESETS.get(key)
        if preset:
            self.comp.traits.append(CompanionTrait(preset[0], preset[1]))
            self._dirty = True
            self._sync_ui()
            self.tbl_traits.setCurrentCell(len(self.comp.traits) - 1, 0)

    def _duplicate_trait_row(self) -> None:
        r = self.tbl_traits.currentRow()
        if 0 <= r < len(self.comp.traits):
            src = self.comp.traits[r]
            self.comp.traits.insert(r + 1, CompanionTrait(f"{src.name} (Copy)", src.description))
            self._dirty = True
            self._sync_ui()
            self.tbl_traits.setCurrentCell(r + 1, 0)

    def _move_trait_row(self, delta: int) -> None:
        r = self.tbl_traits.currentRow()
        nr = r + delta
        if 0 <= r < len(self.comp.traits) and 0 <= nr < len(self.comp.traits):
            self.comp.traits[r], self.comp.traits[nr] = self.comp.traits[nr], self.comp.traits[r]
            self._dirty = True
            self._sync_ui()
            self.tbl_traits.setCurrentCell(nr, 0)

    def _remove_trait_row(self) -> None:
        r = self.tbl_traits.currentRow()
        if 0 <= r < len(self.comp.traits):
            self.comp.traits.pop(r)
            self._dirty = True
            self._sync_ui()

    def _add_action_row(self) -> None:
        self.comp.actions.append(CompanionAction("New Action", "+4", "1d6+2", "Melee Weapon Attack."))
        self._dirty = True
        self._sync_ui()
        self.tbl_actions.setCurrentCell(len(self.comp.actions) - 1, 0)

    def _add_action_preset(self) -> None:
        key = self.cmb_action_preset.currentData() or ""
        preset = _ACTION_PRESETS.get(key)
        if preset:
            self.comp.actions.append(CompanionAction(*preset))
            self._dirty = True
            self._sync_ui()
            self.tbl_actions.setCurrentCell(len(self.comp.actions) - 1, 0)

    def _duplicate_action_row(self) -> None:
        r = self.tbl_actions.currentRow()
        if 0 <= r < len(self.comp.actions):
            src = self.comp.actions[r]
            self.comp.actions.insert(
                r + 1, CompanionAction(f"{src.name} (Copy)", src.attack_bonus, src.damage, src.description)
            )
            self._dirty = True
            self._sync_ui()
            self.tbl_actions.setCurrentCell(r + 1, 0)

    def _move_action_row(self, delta: int) -> None:
        r = self.tbl_actions.currentRow()
        nr = r + delta
        if 0 <= r < len(self.comp.actions) and 0 <= nr < len(self.comp.actions):
            self.comp.actions[r], self.comp.actions[nr] = self.comp.actions[nr], self.comp.actions[r]
            self._dirty = True
            self._sync_ui()
            self.tbl_actions.setCurrentCell(nr, 0)

    def _remove_action_row(self) -> None:
        r = self.tbl_actions.currentRow()
        if 0 <= r < len(self.comp.actions):
            self.comp.actions.pop(r)
            self._dirty = True
            self._sync_ui()

    def _apply_template(self) -> None:
        key = self.cmb_template.currentData() or "custom"
        fresh = create_companion_from_template(key)
        fresh.owner_name = self.comp.owner_name
        fresh.owner_level = self.comp.owner_level
        fresh.owner_proficiency = self.comp.owner_proficiency
        fresh.owner_ability_mod = self.comp.owner_ability_mod
        fresh.owner_spell_attack = self.comp.owner_spell_attack
        fresh.ruleset = self.comp.ruleset
        fresh.portrait_path = self.comp.portrait_path
        fresh.portrait_base64 = self.comp.portrait_base64
        self.comp = fresh
        self._dirty = True
        self._sync_ui()

    def _pick_portrait(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Companion Portrait",
            str(get_os_downloads_dir()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)",
        )
        if not path:
            return
        self.comp.portrait_path = path
        self.comp.portrait_base64 = encode_portrait_file(Path(path))
        self._dirty = True
        self._sync_ui()

    def _clear_portrait(self) -> None:
        if not self.comp.portrait_path and not self.comp.portrait_base64:
            return
        self.comp.portrait_path = ""
        self.comp.portrait_base64 = ""
        self._dirty = True
        self._sync_ui()

    def save_companion(self) -> bool:
        if self.current_file is None:
            return self.save_companion_as()
        save_dndcomp(self.comp, self.current_file)
        self.comp.file_path = str(self.current_file)
        self._dirty = False
        self._show_saved_feedback()
        self.saved.emit(self.current_file)
        return True

    def save_companion_as(self) -> bool:
        base_dir = self._characters_dir if self._characters_dir and self._characters_dir.is_dir() else get_os_downloads_dir()
        slug = "".join(
            ch if ch.isalnum() or ch in ("_", "-") else "_"
            for ch in (self.comp.name or "companion").lower()
        ).strip("_") or "companion"
        default_path = str(base_dir / f"{slug}.dndcomp")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Companion (.dndcomp)", default_path, "Aurora Companion (*.dndcomp)"
        )
        if not path:
            return False
        if not path.lower().endswith(".dndcomp"):
            path += ".dndcomp"
        self.current_file = Path(path)
        return self.save_companion()

    def export_pdf_dialog(self) -> None:
        slug = "".join(
            ch if ch.isalnum() or ch in ("_", "-") else "_"
            for ch in (self.comp.name or "companion")
        ).strip("._") or "companion"
        default_path = str(get_os_downloads_dir() / f"{slug}.pdf")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Companion Sheet PDF", default_path, "PDF Files (*.pdf)"
        )
        if path:
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            export_companion_pdf(self.comp, Path(path))

    def _delete_current(self) -> None:
        if self.current_file is None or not self.current_file.is_file():
            self.back_requested.emit()
            return
        reply = QMessageBox.question(
            self, "Delete Companion", f"Delete {self.current_file.name}?"
        )
        if reply == QMessageBox.StandardButton.Yes:
            p = self.current_file
            p.unlink(missing_ok=True)
            self.current_file = None
            self._dirty = False
            self.deleted.emit(p)
            self.back_requested.emit()
