"""Modular top-level Hub Tab Bar and Builder Top Navigation Bar helpers."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
)

from ..icons import apply_button_icon, svg_file_pixmap


def build_hub_tab_bar(win) -> QFrame:
    """Create the top-level Hub Tab Bar (Library, Content, Homebrew, Settings)."""
    hub_tab_bar = QFrame()
    hub_tab_bar.setObjectName("HubTabBar")
    win.hub_tab_bar = hub_tab_bar

    hub_l = QHBoxLayout(hub_tab_bar)
    hub_l.setContentsMargins(18, 8, 18, 8)
    hub_l.setSpacing(6)

    hub_badge = QLabel()
    hub_badge.setFixedSize(24, 24)
    hub_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if win._icon_path.is_file():
        hub_badge.setPixmap(svg_file_pixmap(win._icon_path, 24))
    hub_brand = QLabel("Aurora Borealis")
    hub_brand.setObjectName("WindowTitleText")
    hub_l.addWidget(hub_badge)
    hub_l.addWidget(hub_brand)
    hub_l.addSpacing(12)

    win.btn_hub_library = QPushButton("Library")
    win.btn_hub_library.setObjectName("NavTabBtn")
    win.btn_hub_library.setProperty("active", True)
    win.btn_hub_library.clicked.connect(win.show_character_select)

    win.btn_hub_content = QPushButton("Content")
    win.btn_hub_content.setObjectName("NavTabBtn")
    win.btn_hub_content.setProperty("active", False)
    win.btn_hub_content.clicked.connect(win.show_github_manager)

    win.btn_hub_homebrew = QPushButton("Homebrew")
    win.btn_hub_homebrew.setObjectName("NavTabBtn")
    win.btn_hub_homebrew.setProperty("active", False)
    win.btn_hub_homebrew.clicked.connect(win.show_homebrew_tab)

    win.btn_hub_settings = QPushButton("Settings")
    win.btn_hub_settings.setObjectName("NavTabBtn")
    win.btn_hub_settings.setProperty("active", False)
    win.btn_hub_settings.clicked.connect(win.show_settings_tab)

    win._hub_nav_buttons = (
        win.btn_hub_library,
        win.btn_hub_content,
        win.btn_hub_homebrew,
        win.btn_hub_settings,
    )
    for hbtn in win._hub_nav_buttons:
        hub_l.addWidget(hbtn)

    hub_l.addStretch()
    win.lbl_hub_stats = QLabel("")
    win.lbl_hub_stats.setObjectName("MutedText")
    hub_l.addWidget(win.lbl_hub_stats)
    return hub_tab_bar


def build_builder_top_bar(win) -> QScrollArea:
    """Create the Character Builder identity & actions top bar with split export and ☰ menu."""
    top_bar = QFrame()
    top_bar.setObjectName("TopNavBar")
    tb_layout = QHBoxLayout(top_bar)
    tb_layout.setContentsMargins(14, 8, 14, 8)
    tb_layout.setSpacing(8)

    btn_back = QPushButton("Library")
    apply_button_icon(btn_back, "arrow-left", size=15)
    btn_back.clicked.connect(win.show_character_select)
    win.lbl_top_name = QLabel("New Adventurer")
    win.lbl_top_name.setObjectName("TitleText")
    win.lbl_top_sub = QLabel("Lv 1")
    win.lbl_top_sub.setObjectName("RulesetPill")
    win.lbl_top_ruleset = QLabel("5e")
    win.lbl_top_ruleset.setObjectName("RulesetPill")

    tb_layout.addWidget(btn_back)
    tb_layout.addWidget(win.lbl_top_name)
    tb_layout.addWidget(win.lbl_top_sub)
    tb_layout.addWidget(win.lbl_top_ruleset)
    tb_layout.addStretch()

    win.btn_level_up = QPushButton("Level Up")
    apply_button_icon(win.btn_level_up, "arrow-up-circle", size=15)
    win.btn_level_up.clicked.connect(win.open_level_up_wizard)

    win.btn_save = QPushButton("Unsaved")
    win.btn_save.setObjectName("SaveStatusBtn")
    win.btn_save.setProperty("save_state", "unsaved")
    win.btn_save.setToolTip("Unsaved changes — click to save (Ctrl+S)")
    apply_button_icon(win.btn_save, "save", size=14)
    win.btn_save.clicked.connect(win.save_character)

    win.export_split_group = QFrame()
    win.export_split_group.setObjectName("SplitBtnGroup")
    ex_l = QHBoxLayout(win.export_split_group)
    ex_l.setContentsMargins(0, 0, 0, 0)
    ex_l.setSpacing(0)
    win.btn_export_pdf = QPushButton("Export PDF")
    win.btn_export_pdf.setObjectName("SplitBtnMain")
    win.btn_export_pdf.clicked.connect(win.export_pdf_dialog)
    win.btn_export_menu = QPushButton("")
    win.btn_export_menu.setObjectName("SplitBtnArrow")
    win.btn_export_menu.setToolTip("More export options")
    apply_button_icon(win.btn_export_menu, "chevron-down", size=14)

    win.export_menu = QMenu(win)
    win.act_export_pdf = QAction("Export PDF", win)
    win.act_export_pdf.triggered.connect(win.export_pdf_dialog)
    win.act_export_bundle = QAction("Export Bundle", win)
    win.act_export_bundle.triggered.connect(win.export_bundle_dialog)
    win.export_menu.addAction(win.act_export_pdf)
    win.export_menu.addAction(win.act_export_bundle)
    win.btn_export_menu.clicked.connect(
        lambda: win.export_menu.exec(
            win.export_split_group.mapToGlobal(QPoint(0, win.export_split_group.height() + 4))
        )
    )
    ex_l.addWidget(win.btn_export_pdf)
    ex_l.addWidget(win.btn_export_menu)

    win.btn_editor_menu = QPushButton("")
    win.btn_editor_menu.setObjectName("IconMenuBtn")
    win.btn_editor_menu.setToolTip("Character Tools & Overrides")
    apply_button_icon(win.btn_editor_menu, "menu", size=17)

    win.editor_menu = QMenu(win)
    win.act_editor_undo = QAction("Undo (Ctrl+Z)", win)
    win.act_editor_undo.triggered.connect(win.undo_character)
    win.act_editor_redo = QAction("Redo (Ctrl+Y)", win)
    win.act_editor_redo.triggered.connect(win.redo_character)
    win.editor_menu.addAction(win.act_editor_undo)
    win.editor_menu.addAction(win.act_editor_redo)
    win.editor_menu.addSeparator()
    win.act_editor_rule_overrides = QAction("Rule Overrides…", win)
    win.act_editor_rule_overrides.triggered.connect(win.open_rule_overrides_dialog)
    win.act_editor_build_planner = QAction("Build Planner…", win)
    win.act_editor_build_planner.triggered.connect(win.open_build_planner)
    win.act_editor_homebrew = QAction("Homebrew Editor…", win)
    win.act_editor_homebrew.triggered.connect(win.open_homebrew_editor)
    win.act_editor_content = QAction("Content Manager", win)
    win.act_editor_content.triggered.connect(win.show_github_manager)
    win.editor_menu.addAction(win.act_editor_rule_overrides)
    win.editor_menu.addAction(win.act_editor_build_planner)
    win.editor_menu.addAction(win.act_editor_homebrew)
    win.editor_menu.addSeparator()
    win.editor_menu.addAction(win.act_editor_content)
    win.btn_editor_menu.clicked.connect(
        lambda: win.editor_menu.exec(
            win.btn_editor_menu.mapToGlobal(QPoint(0, win.btn_editor_menu.height() + 4))
        )
    )

    tb_layout.addWidget(win.btn_level_up)
    tb_layout.addWidget(win.btn_save)
    tb_layout.addWidget(win.export_split_group)
    tb_layout.addWidget(win.btn_editor_menu)

    top_bar_scroll = QScrollArea()
    top_bar_scroll.setWidgetResizable(True)
    top_bar_scroll.setFrameShape(QFrame.Shape.NoFrame)
    top_bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    top_bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    top_bar_scroll.setWidget(top_bar)
    top_bar_scroll.setFixedHeight(max(50, top_bar.sizeHint().height() + 4))
    win.top_bar_scroll = top_bar_scroll
    return top_bar_scroll
