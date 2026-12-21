"""Main window for Aurora Borealis with 4 screens and 10-tab clickable builder."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
    QTextBrowser, QVBoxLayout, QWidget,
)

from ..config import (
    UI_ZOOM_STAGES,
    AppConfig,
    get_zoom_stage_index,
    load_config,
    save_config,
    snap_ui_scale,
)
from ..engine import RulesEngine
from ..loader import ContentRepository
from ..models import CharacterState, ComputedCharacter, Element
from ..paths import get_assets_dir, get_config_path, get_custom_dir, get_templates_dir
from ..platform_utils import apply_windows_taskbar_icon, destroy_windows_icons, enable_windows_frameless_snap, handle_windows_frameless_native_event, is_windows
from .character_select import CharacterSelectView
from .companion_view import CompanionEditorView
from .github_view import GitHubContentView
from .homebrew_editor import HomebrewEditorWidget
from .icons import (
    apply_button_icon,
    build_app_icon,
    install_aurora_proxy_style,
    make_icon_button,
    refresh_themed_icons,
    set_aurora_proxy_theme,
)
from .settings_view import SettingsView
from .styles import get_stylesheet
from .tabs.abilities_tab import AbilitiesTabMixin
from .tabs.animal_forms_tab import AnimalFormsTabMixin
from .tabs.choices_tab import ChoicesTabMixin
from .tabs.companions_tab import CompanionsTabMixin
from .tabs.equipment_tab import EquipmentTabMixin
from .tabs.library_io import LibraryIOMixin
from .tabs.notes_tab import NotesTabMixin
from .tabs.overview_tab import OverviewTabMixin
from .tabs.playing_tab import PlayingTabMixin
from .tabs.sidebar import SidebarMixin
from .tabs.skills_features_tab import SkillsFeaturesTabMixin
from .tabs.spells_tab import SpellsTabMixin
from .ui_helpers import (
    apply_widget_stylesheet, configure_dropdown_combo, ensure_widgets_fit,
    fit_button, install_global_wheel_filter, refit_buttons,
    refresh_spinbox_margins, rescale_table_cell_widget_rows, set_global_ui_scale,
    suspend_style_events,
)
from .widgets.catalog_selector import ChoiceCatalogPanel, _CatalogSelectorTab
from .widgets.hub_bar import build_builder_top_bar, build_hub_tab_bar
from .widgets.item_icons import (
    _equip_rarity_icon, _equip_type_icon, _fmt_mod, _item_rarity_info,
    _make_magic_sparkles_pixmap, _safe_filename, _spell_level_icon,
    _spell_school_icon, _spell_tags_icon,
)
from .widgets.title_bar import (
    _ResizableStackedWidget,
    _ResizeGrip,
    _WindowTitleBar,
    create_resize_grips,
    position_resize_grips,
)

__all__ = [
    "MainWindow", "_CatalogSelectorTab", "_ResizeGrip", "_WindowTitleBar",
    "_equip_rarity_icon", "_equip_type_icon", "_fmt_mod", "_item_rarity_info",
    "_make_magic_sparkles_pixmap", "_safe_filename", "_spell_level_icon",
    "_spell_school_icon", "_spell_tags_icon",
]


class MainWindow(
    OverviewTabMixin,
    PlayingTabMixin,
    AbilitiesTabMixin,
    ChoicesTabMixin,
    SkillsFeaturesTabMixin,
    EquipmentTabMixin,
    SpellsTabMixin,
    NotesTabMixin,
    AnimalFormsTabMixin,
    CompanionsTabMixin,
    SidebarMixin,
    LibraryIOMixin,
    QMainWindow,
):
    def __init__(
        self,
        repo: ContentRepository,
        data_dir: Path,
        msi_path: Optional[Path] = None,
        initial_file: Optional[Path] = None,
        custom_dir: Optional[Path] = None,
        templates_dir: Optional[Path] = None,
        config: Optional[AppConfig] = None,
        config_path: Optional[Path] = None,
        auto_sync: bool = False,
    ) -> None:
        super().__init__()
        self.repo = repo
        self.engine = RulesEngine(repo)
        self.data_dir = Path(data_dir)
        self.custom_dir = Path(custom_dir) if custom_dir else get_custom_dir()
        self.templates_dir = Path(templates_dir) if templates_dir else get_templates_dir()
        self.config_path = Path(config_path) if config_path else get_config_path()
        self.config = config if config is not None else load_config(self.config_path)
        self.msi_path = Path(msi_path) if msi_path else None
        self.current_file: Optional[Path] = None
        self._updating = False
        self._dirty = False
        self._equip_sort_col: int = 1
        self._equip_sort_order: Qt.SortOrder = Qt.SortOrder.AscendingOrder
        self._spell_sort_col: int = 0
        self._spell_sort_order: Qt.SortOrder = Qt.SortOrder.AscendingOrder
        self._known_spell_sort_col: int = 1
        self._known_spell_sort_order: Qt.SortOrder = Qt.SortOrder.AscendingOrder
        self._play_spell_sort_col: int = 1
        self._play_spell_sort_order: Qt.SortOrder = Qt.SortOrder.AscendingOrder
        self._choices_sig: Optional[tuple] = None
        self._spell_catalog_sig: Optional[tuple] = None
        self._equip_catalog_sig: Optional[tuple] = None
        self._select_view_scale_dirty: bool = False
        self._applied_scale: Optional[float] = None
        self._tab_scroll_positions: dict[int, dict[int, int]] = {}
        self._save_flash_timer = QTimer(self)
        self._save_flash_timer.setSingleShot(True)
        self._save_flash_timer.timeout.connect(self._finish_save_flash)
        self._init_live_timers()
        self.engine.variant_encumbrance = bool(getattr(self.config, "variant_encumbrance", False))
        self.state = CharacterState()
        self.computed: ComputedCharacter = self.engine.evaluate(self.state)
        self._reset_undo_history()

        self.setWindowTitle("Aurora Borealis — D&D 5e / 5.5e Character Builder")
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setMouseTracking(True)
        assets_dir = get_assets_dir()
        self._icon_path = assets_dir / "aurora-borealis.svg"
        self._ico_path = assets_dir / "aurora-borealis.ico"
        self._win_hicons: tuple[int, int] = (0, 0)
        self._win_snap_enabled: bool = False
        app_icon = build_app_icon(assets_dir)
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        install_global_wheel_filter(QApplication.instance())
        self.setMinimumSize(760, 520)
        self.resize(1520, 940)

        self.config.theme = "light" if str(self.config.theme).lower() == "light" else "dark"
        clamped_scale = snap_ui_scale(self.config.ui_scale)
        self.config.ui_scale = clamped_scale
        self._applied_scale = clamped_scale
        install_aurora_proxy_style(QApplication.instance(), self.config.theme)
        set_global_ui_scale(QApplication.instance(), clamped_scale)

        self._build_shortcuts()
        with suspend_style_events(QApplication.instance()):
            self._build_screens()
            apply_widget_stylesheet(self, get_stylesheet(self.config.theme, clamped_scale))
            ensure_widgets_fit(self, include_buttons=False)
        self._sync_theme_views(self.config.theme)
        self.title_bar.set_scale_value(clamped_scale)
        self._rescale_fixed_widgets(clamped_scale)

        self.github_view.set_installed_indexes(self.config.installed_indexes)
        self.github_view.set_duplicate_count(len(self.repo.duplicates))

        if initial_file and Path(initial_file).is_file():
            self.refresh_library()
            init_path = Path(initial_file)
            if init_path.suffix.lower() == ".dndcomp":
                self.open_companion_file(init_path)
            else:
                self.open_character_file(init_path)
        else:
            self._recalculate_and_refresh()
            self.refresh_library()
            self.screen_stack.setCurrentWidget(self.select_view)
            self.title_bar.set_breadcrumb("Library")

        if auto_sync and not self.config.auto_imported_official:
            QTimer.singleShot(350, self._trigger_auto_official_sync)
        if auto_sync and getattr(self.config, "auto_check_updates", True):
            QTimer.singleShot(1200, self._trigger_startup_update_check)

    # ------------------------------------------------------------------
    # Keyboard Shortcuts (no top File/Tools menu bar) & 4-Screen Stack
    # ------------------------------------------------------------------
    def _build_shortcuts(self) -> None:
        self.menuBar().setVisible(False)
        shortcuts = [
            ("Ctrl+N", self.new_character_with_dialog), ("Ctrl+O", self.open_dialog),
            ("Ctrl+S", self.save_character), ("Ctrl+Shift+S", self.save_character_as),
            ("Ctrl+P", self.export_pdf_dialog),
            ("Ctrl+Z", lambda: self.undo_character(from_shortcut=True)),
            ("Ctrl+Y", lambda: self.redo_character(from_shortcut=True)),
            ("Ctrl+Shift+Z", lambda: self.redo_character(from_shortcut=True)),
        ]
        for seq, slot in shortcuts:
            act = QAction(self)
            act.setShortcut(seq)
            act.triggered.connect(slot)
            self.addAction(act)

    def _build_screens(self) -> None:
        shell = QWidget()
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self.title_bar = _WindowTitleBar(self, self._icon_path)
        self.title_bar.btn_theme.clicked.connect(self.toggle_theme)
        self.title_bar.btn_scale_minus.clicked.connect(lambda: self._step_scale_stage(-1))
        self.title_bar.btn_scale_plus.clicked.connect(lambda: self._step_scale_stage(1))
        self.title_bar.cmb_scale_stage.currentIndexChanged.connect(self._on_scale_stage_selected)
        shell_layout.addWidget(self.title_bar)
        shell_layout.addWidget(build_hub_tab_bar(self))

        self.screen_stack = _ResizableStackedWidget()
        shell_layout.addWidget(self.screen_stack, 1)
        self.setCentralWidget(shell)
        self._resize_grips: dict[Qt.Edge, _ResizeGrip] = create_resize_grips(self)

        # Screen 0: Library
        self.select_view = CharacterSelectView()
        self.select_view.open_character_requested.connect(self.open_character_file)
        self.select_view.open_companion_requested.connect(self.open_companion_file)
        self.select_view.new_character_requested.connect(self.new_character_with_dialog)
        self.select_view.new_companion_requested.connect(self.new_companion)
        self.select_view.import_dnd5e_requested.connect(self.import_dnd5e_to_library)
        self.select_view.export_pdf_requested.connect(self._export_pdf_for_path)
        self.select_view.export_companion_pdf_requested.connect(self._export_companion_pdf_for_path)
        self.select_view.duplicate_character_requested.connect(self._duplicate_library_char)
        self.select_view.delete_character_requested.connect(self._delete_library_char)
        self.select_view.toggle_favorite_requested.connect(self._toggle_favorite)
        self.select_view.change_folder_requested.connect(self._change_characters_folder)
        self.select_view.refresh_requested.connect(self.refresh_library)
        self.select_view.open_github_requested.connect(self.show_github_manager)
        self.select_view.open_homebrew_requested.connect(self.show_homebrew_tab)

        # Screen 1: Content (GitHub & 5e.tools Content Manager)
        self.github_view = GitHubContentView(self.custom_dir)
        self.github_view.back_requested.connect(self.show_character_select)
        self.github_view.import_local_folder_requested.connect(self.import_custom_folder)
        self.github_view.show_duplicates_requested.connect(self.show_duplicates_dialog)
        self.github_view.open_homebrew_requested.connect(self.show_homebrew_tab)
        self.github_view.content_changed.connect(self._on_github_content_changed)

        # Screen 2: Homebrew Tab
        self.homebrew_view = HomebrewEditorWidget(self.custom_dir, repo=self.repo)
        self.homebrew_view.pack_saved.connect(self._on_homebrew_pack_saved)

        # Screen 3: Settings Tab
        self.settings_view = SettingsView()
        self.settings_view.change_folder_requested.connect(self._change_characters_folder)
        self.settings_view.refresh_library_requested.connect(self.refresh_library)
        self.settings_view.default_overrides_changed.connect(self._on_default_overrides_changed)
        self.settings_view.enforce_attunement_changed.connect(self._on_settings_attunement_changed)
        self.settings_view.short_rest_hit_dice_changed.connect(self._on_settings_short_rest_hit_dice_changed)
        self.settings_view.allow_multiple_inspiration_changed.connect(self._on_settings_multiple_inspiration_changed)
        self.settings_view.auto_save_changed.connect(self._on_settings_auto_save_changed)
        self.settings_view.variant_encumbrance_changed.connect(self._on_settings_variant_encumbrance_changed)
        self.settings_view.currency_rates_changed.connect(self._on_settings_currency_rates_changed)
        self.settings_view.theme_changed.connect(lambda th: self.apply_theme(th, persist=True))
        self.settings_view.scale_changed.connect(lambda sc: self.apply_scale(sc, persist=True))
        self.settings_view.import_custom_folder_requested.connect(self.import_custom_folder)
        self.settings_view.remove_custom_folder_requested.connect(self.remove_custom_folder)
        self.settings_view.show_duplicates_requested.connect(self.show_duplicates_dialog)
        self.settings_view.reload_content_requested.connect(self.reload_repository)
        self.settings_view.auto_check_updates_changed.connect(self._on_settings_auto_update_changed)
        self.settings_view.auto_restart_after_update_changed.connect(self._on_settings_auto_restart_changed)
        self.settings_view.check_updates_now_requested.connect(self.check_for_updates_manual)

        # Screen 4: 10-Tab Clickable Character Builder
        self.builder_view = self._build_builder_screen()

        # Screen 5: Standalone Companion Sheet & Editor (.dndcomp)
        self._editing_attached_companion_idx: Optional[int] = None
        self.companion_view = CompanionEditorView()
        self.companion_view.set_characters_dir(self._characters_dir())
        self.companion_view.back_requested.connect(self._on_companion_back)
        self.companion_view.saved.connect(self._on_companion_saved)
        self.companion_view.deleted.connect(lambda _p: self.refresh_library())

        self.screen_stack.addWidget(self.select_view)
        self.screen_stack.addWidget(self.github_view)
        self.screen_stack.addWidget(self.homebrew_view)
        self.screen_stack.addWidget(self.settings_view)
        self.screen_stack.addWidget(self.builder_view)
        self.screen_stack.addWidget(self.companion_view)
        self.screen_stack.currentChanged.connect(self._sync_hub_tabs)
        self._sync_hub_tabs()
        self._update_status_summary()
        self._position_resize_grips()

    def _sync_hub_tabs(self) -> None:
        if not hasattr(self, "hub_tab_bar"):
            return
        cur = self.screen_stack.currentWidget()
        hub_map = (
            (self.btn_hub_library, self.select_view),
            (self.btn_hub_content, self.github_view),
            (self.btn_hub_homebrew, self.homebrew_view),
            (self.btn_hub_settings, self.settings_view),
        )
        is_hub = any(cur is page for _btn, page in hub_map)
        self.hub_tab_bar.setVisible(is_hub)
        for btn, page in hub_map:
            want_active = cur is page
            if bool(btn.property("active")) != want_active:
                btn.setProperty("active", want_active)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
                refresh_themed_icons(btn, self.config.theme)
                fit_button(btn)

    def _on_homebrew_pack_saved(self, saved_path: Path) -> None:
        self.reload_repository()
        self.statusBar().showMessage(f"Saved homebrew pack {saved_path.name} and reloaded content")

    def _sync_theme_views(self, normalized: str) -> None:
        if hasattr(self, "title_bar"):
            self.title_bar.set_theme_icon(normalized)
        refresh_themed_icons(self, normalized)
        for view in (
            self.tab_race,
            self.tab_class,
            self.tab_background,
            getattr(self, "select_view", None),
            getattr(self, "github_view", None),
            getattr(self, "homebrew_view", None),
            getattr(self, "settings_view", None),
            getattr(self, "companion_view", None),
            getattr(self, "notes_session_panel", None),
            getattr(self, "play_session_notes_panel", None),
        ):
            if view is not None and hasattr(view, "set_theme"):
                view.set_theme(normalized)
        for panel in self.findChildren(ChoiceCatalogPanel):
            panel.set_theme(normalized)
        self._sync_dice_roller_theme(normalized)
        if hasattr(self, "_sync_playing_live_only"):
            self._play_buffs_sig = None
            self._play_buffs_btn_sig = None
            self._play_custom_buffs_panel_sig = None
            self._play_cond_sig = None
            self._play_inv_sig = None
            self._play_actions_sig = None
            self._play_spellbook_sig = None
            self._play_left_sig = None
            self._sync_playing_live_only()

    def apply_theme(self, theme: str, persist: bool = True) -> None:
        normalized = "light" if str(theme).lower() == "light" else "dark"
        self.config.theme = normalized
        set_aurora_proxy_theme(QApplication.instance(), normalized)
        self.setUpdatesEnabled(False)
        try:
            with suspend_style_events(QApplication.instance()):
                apply_widget_stylesheet(self, get_stylesheet(normalized, self.config.ui_scale))
                self._sync_theme_views(normalized)
                refresh_spinbox_margins(self, self.config.ui_scale)
        finally:
            self.setUpdatesEnabled(True)
        if persist:
            save_config(self.config, self.config_path)

    def toggle_theme(self) -> None:
        next_theme = "light" if self.config.theme == "dark" else "dark"
        self.apply_theme(next_theme, persist=True)

    def _step_scale_stage(self, step: int) -> None:
        cur_idx = get_zoom_stage_index(self.config.ui_scale)
        nxt_idx = max(0, min(len(UI_ZOOM_STAGES) - 1, cur_idx + step))
        self.apply_scale(UI_ZOOM_STAGES[nxt_idx][0], persist=True)

    def _on_scale_stage_selected(self, idx: int) -> None:
        val = self.title_bar.cmb_scale_stage.itemData(idx)
        if val is not None:
            self.apply_scale(float(val), persist=True)

    def apply_scale(self, scale: float, persist: bool = True) -> None:
        clamped = snap_ui_scale(scale)
        self.config.ui_scale = clamped
        if self._applied_scale is not None and abs(clamped - self._applied_scale) < 1e-6:
            if hasattr(self, "title_bar"):
                self.title_bar.set_scale_value(clamped)
            if persist:
                save_config(self.config, self.config_path)
            return
        self._applied_scale = clamped
        set_global_ui_scale(QApplication.instance(), clamped)
        self.setUpdatesEnabled(False)
        try:
            with suspend_style_events(QApplication.instance()):
                apply_widget_stylesheet(self, get_stylesheet(self.config.theme, clamped))
                if hasattr(self, "title_bar"):
                    self.title_bar.set_scale_value(clamped)
                self._rescale_fixed_widgets(clamped)
                if hasattr(self, "select_view") and hasattr(self.select_view, "set_ui_scale"):
                    if self.screen_stack.currentWidget() is self.select_view:
                        self.select_view.set_ui_scale(clamped)
                        self._select_view_scale_dirty = False
                    else:
                        self._select_view_scale_dirty = True
                if hasattr(self, "settings_view"):
                    self.settings_view.sync_from_config(
                        self.config,
                        element_count=len(self.repo.by_id),
                        dup_count=len(self.repo.duplicates),
                    )
        finally:
            self.setUpdatesEnabled(True)
        if persist:
            save_config(self.config, self.config_path)

    def _rescale_fixed_widgets(self, s: float) -> None:
        for cat_tab in (getattr(self, "tab_race", None), getattr(self, "tab_class", None), getattr(self, "tab_background", None)):
            if cat_tab is not None and hasattr(cat_tab, "_item_delegate"):
                cat_tab._item_delegate.set_scale(s)
        for panel in self.findChildren(ChoiceCatalogPanel):
            panel.set_scale(s)
        if hasattr(self, "sidebar_panel"):
            self.sidebar_panel.setMinimumWidth(round(265 * s))
            self.sidebar_panel.setMaximumWidth(round(340 * s))
        if hasattr(self, "companion_view"):
            self.companion_view.apply_scale(s)
        if hasattr(self, "btn_rail_portrait") and hasattr(self, "_sidebar_portrait_size"):
            psz = self._sidebar_portrait_size(s)
            self.btn_rail_portrait.setFixedSize(psz, psz)
            self.lbl_rail_portrait.setFixedSize(psz, psz)
            if hasattr(self, "_sync_sidebar"):
                self._sync_sidebar()
        if hasattr(self, "spn_level"):
            self.spn_level.setFixedWidth(max(68, round(68 * s)))
        if hasattr(self, "ab_spinboxes"):
            ab_w = max(68, round(68 * s))
            for spn in self.ab_spinboxes.values():
                spn.setFixedWidth(ab_w)
        if hasattr(self, "spn_exhaustion"):
            self.spn_exhaustion.setFixedWidth(max(84, round(84 * s)))
        if hasattr(self, "spn_xp"):
            self.spn_xp.setFixedWidth(max(132, round(132 * s)))

        row_h = max(22, round(22 * s))
        hdr_h = max(24, round(24 * s))
        if hasattr(self, "skills_left_scroll"):
            self.skills_left_scroll.setMinimumWidth(round(415 * s))
        if hasattr(self, "skills_splitter"):
            lw = max(round(435 * s), 445)
            self.skills_splitter.setSizes([lw, max(500, 1040 - lw)])
        if hasattr(self, "tab_bar_scroll") and self.tab_bar_scroll.widget() is not None:
            tw = self.tab_bar_scroll.widget()
            tw.ensurePolished()
            self.tab_bar_scroll.setFixedHeight(max(round(44 * s), tw.sizeHint().height() + 6))
        if hasattr(self, "tbl_saves"):
            sh = self.tbl_saves.horizontalHeader()
            sh.setMinimumHeight(hdr_h)
            sh.setFixedHeight(hdr_h)
            self.tbl_saves.setColumnWidth(1, round(46 * s))
            self.tbl_saves.setColumnWidth(2, round(72 * s))
            self.tbl_saves.setColumnWidth(3, round(58 * s))
            vh = self.tbl_saves.verticalHeader()
            vh.setMinimumSectionSize(row_h)
            vh.setDefaultSectionSize(row_h)
            for r in range(6):
                self.tbl_saves.setRowHeight(r, row_h)
            self.tbl_saves.setFixedHeight(hdr_h + 6 * row_h + 2 * self.tbl_saves.frameWidth() + 2)
        if hasattr(self, "tbl_skills"):
            kh = self.tbl_skills.horizontalHeader()
            kh.setMinimumHeight(hdr_h)
            kh.setFixedHeight(hdr_h)
            self.tbl_skills.setColumnWidth(1, round(48 * s))
            self.tbl_skills.setColumnWidth(2, round(54 * s))
            self.tbl_skills.setColumnWidth(3, round(52 * s))
            self.tbl_skills.setColumnWidth(4, round(58 * s))
            kvh = self.tbl_skills.verticalHeader()
            kvh.setMinimumSectionSize(row_h)
            kvh.setDefaultSectionSize(row_h)
            for r in range(18):
                self.tbl_skills.setRowHeight(r, row_h)
            self.tbl_skills.setFixedHeight(hdr_h + 18 * row_h + 2 * self.tbl_skills.frameWidth() + 2)
        if hasattr(self, "_sync_playing_scale"):
            self._sync_playing_scale()

        if hasattr(self, "tbl_spell_catalog"):
            self.tbl_spell_catalog.verticalHeader().setDefaultSectionSize(max(30, round(34 * s)))
            self.tbl_spell_catalog.setColumnWidth(1, round(68 * s))
            self.tbl_spell_catalog.setColumnWidth(2, round(138 * s))
            self.tbl_spell_catalog.setColumnWidth(3, round(76 * s))
        if hasattr(self, "tbl_equip_catalog"):
            self.tbl_equip_catalog.verticalHeader().setDefaultSectionSize(max(32, round(36 * s)))
            self.tbl_equip_catalog.setColumnWidth(0, round(54 * s))
            self.tbl_equip_catalog.setColumnWidth(2, round(98 * s))
            self.tbl_equip_catalog.setColumnWidth(3, round(78 * s))
            self.tbl_equip_catalog.setColumnWidth(4, round(88 * s))
        if hasattr(self, "tbl_inventory"):
            rescale_table_cell_widget_rows(
                self.tbl_inventory, 2, max(42, round(42 * s)),
                min_col_w=max(96, round(96 * s)), cell_min_w=max(84, round(84 * s)),
            )
        if hasattr(self, "tbl_spells"):
            rescale_table_cell_widget_rows(self.tbl_spells, 5, max(34, round(34 * s)))
        if hasattr(self, "tbl_hp_rolls"):
            self.tbl_hp_rolls.setColumnWidth(0, round(50 * s))
            self.tbl_hp_rolls.setColumnWidth(2, round(62 * s))
            self.tbl_hp_rolls.setColumnWidth(3, round(196 * s))
            self.tbl_hp_rolls.setColumnWidth(4, round(62 * s))
            self.tbl_hp_rolls.setColumnWidth(5, round(72 * s))
            if self.state.hp_mode == "rolled":
                self._sync_hp_panel()
        if hasattr(self, "top_bar_scroll"):
            tb_w = self.top_bar_scroll.widget()
            tb_h = (tb_w.sizeHint().height() + 4) if tb_w is not None else round(54 * s)
            self.top_bar_scroll.setFixedHeight(max(50, round(52 * s), tb_h))
        if hasattr(self, "tab_bar_scroll"):
            self.tab_bar_scroll.setFixedHeight(max(44, round(46 * s)))
        refit_buttons(self)

    def show_character_select(self) -> None:
        if not self.confirm_leave_character():
            return
        self._library_dirty = False
        self.refresh_library()
        if self._select_view_scale_dirty and hasattr(self.select_view, "set_ui_scale"):
            self.select_view.set_ui_scale(self.config.ui_scale)
            self._select_view_scale_dirty = False
        self.screen_stack.setCurrentWidget(self.select_view)
        self.title_bar.set_breadcrumb("Library")

    def show_github_manager(self) -> None:
        if not self.confirm_leave_character():
            return
        self.github_view.set_duplicate_count(len(self.repo.duplicates))
        self.screen_stack.setCurrentWidget(self.github_view)
        self.title_bar.set_breadcrumb("Content")

    def show_homebrew_tab(self) -> None:
        if not self.confirm_leave_character():
            return
        self.homebrew_view.refresh_packs()
        self.screen_stack.setCurrentWidget(self.homebrew_view)
        self.title_bar.set_breadcrumb("Homebrew")

    def show_settings_tab(self) -> None:
        if not self.confirm_leave_character():
            return
        self.settings_view.sync_from_config(
            self.config,
            element_count=len(self.repo.by_id),
            dup_count=len(self.repo.duplicates),
        )
        self.screen_stack.setCurrentWidget(self.settings_view)
        self.title_bar.set_breadcrumb("Settings")

    def show_builder(self) -> None:
        self.screen_stack.setCurrentWidget(self.builder_view)
        self.title_bar.set_breadcrumb(self.state.name or "New Adventurer")

    def _position_resize_grips(self) -> None:
        position_resize_grips(self, getattr(self, "_resize_grips", {}))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_resize_grips()

    def changeEvent(self, event) -> None:  # type: ignore[override]
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._position_resize_grips()
            if hasattr(self, "title_bar"):
                self.title_bar._refresh_kde_icons()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._position_resize_grips()
        if is_windows():
            if not self._win_snap_enabled:
                self._win_snap_enabled = enable_windows_frameless_snap(int(self.winId()))
            if self._win_hicons == (0, 0):
                try:
                    self._win_hicons = apply_windows_taskbar_icon(int(self.winId()), self._ico_path)
                except Exception:
                    pass

    def nativeEvent(self, eventType, message):  # type: ignore[override]
        handled = handle_windows_frameless_native_event(self, eventType, message) if is_windows() else None
        return handled if handled is not None else super().nativeEvent(eventType, message)

    def _mark_dirty(self) -> None:
        if not self._updating:
            self._dirty = True
            self._on_character_marked_dirty()
            if not self._in_undo_redo:
                self._undo_timer.start()
                if (
                    getattr(self.config, "auto_save_enabled", False)
                    and self.current_file is not None
                ):
                    self._auto_save_timer.start()

    def confirm_leave_character(self) -> bool:
        if self.screen_stack.currentWidget() is not self.builder_view:
            return True
        if not self._dirty and self.current_file is not None:
            return True
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle("Leave Character Customisation")
        msg.setText(f"Do you want to save '{self.state.name or 'New Adventurer'}' before leaving?")
        btn_save = msg.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        btn_dont_save = msg.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
        msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_save)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked is btn_save:
            self.save_character()
            return not self._dirty
        if clicked is btn_dont_save:
            self._dirty = False
            return True
        return False

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.confirm_leave_character():
            self._close_dice_roller_dialog()
            event.accept()
            destroy_windows_icons(self._win_hicons)
            self._win_hicons = (0, 0)
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # Screen 4: 10-Tab Clickable Character Builder
    # ------------------------------------------------------------------
    def _build_builder_screen(self) -> QWidget:
        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Row 1: Identity & Actions Bar
        root_layout.addWidget(build_builder_top_bar(self))

        # Row 2: Dedicated 10-Tab Clickable Bar
        tab_bar = QFrame()
        tab_bar.setObjectName("SubBar")
        tab_layout = QHBoxLayout(tab_bar)
        tab_layout.setContentsMargins(14, 6, 14, 6)
        tab_layout.setSpacing(4)

        self.builder_tabs_stack = _ResizableStackedWidget()
        self.nav_buttons: list[QPushButton] = []

        self.tab_race = _CatalogSelectorTab(
            self.repo,
            "Race",
            "Race",
            on_select_id=self.select_race_by_id,
            on_clear_id=lambda: self.select_race_by_id(""),
        )

        cls_top_widget = QWidget()
        cls_top_v = QVBoxLayout(cls_top_widget)
        cls_top_v.setContentsMargins(0, 0, 0, 0)
        cls_top_v.setSpacing(8)

        clw = QHBoxLayout()
        clw.setContentsMargins(0, 0, 0, 0)
        clw.addWidget(QLabel("Character Level:"))
        btn_lvl_m = make_icon_button("minus", object_name="StepperBtn", tooltip="Decrease Level", size=13)
        btn_lvl_m.clicked.connect(lambda: self.spn_level.setValue(max(1, self.spn_level.value() - 1)))
        self.spn_level = QSpinBox()
        self.spn_level.setObjectName("StepperSpin")
        self.spn_level.setRange(1, 20)
        self.spn_level.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spn_level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spn_level.setFixedWidth(68)
        self.spn_level.valueChanged.connect(self._on_level_changed)
        btn_lvl_p = make_icon_button("plus", object_name="StepperBtn", tooltip="Increase Level", size=13)
        btn_lvl_p.clicked.connect(lambda: self.spn_level.setValue(min(20, self.spn_level.value() + 1)))
        self.btn_class_level_up = QPushButton("Level Up Wizard")
        apply_button_icon(self.btn_class_level_up, "arrow-up-circle", size=15)
        self.btn_class_level_up.clicked.connect(self.open_level_up_wizard)
        clw.addWidget(btn_lvl_m)
        clw.addWidget(self.spn_level)
        clw.addWidget(btn_lvl_p)
        clw.addSpacing(8)
        clw.addWidget(self.btn_class_level_up)
        clw.addStretch()
        cls_top_v.addLayout(clw)

        self.multiclass_group = QGroupBox("Classes && Multiclassing")
        mc_v = QVBoxLayout(self.multiclass_group)
        mc_v.setContentsMargins(8, 8, 8, 8)
        mc_v.setSpacing(6)
        self.multiclass_rows_layout = QVBoxLayout()
        self.multiclass_rows_layout.setSpacing(4)
        mc_v.addLayout(self.multiclass_rows_layout)

        mc_add_row = QHBoxLayout()
        self.cmb_add_multiclass = QComboBox()
        self.btn_add_multiclass = make_icon_button("plus", "Add Multiclass", size=14)
        self.btn_add_multiclass.clicked.connect(self._on_add_multiclass_clicked)
        mc_add_row.addWidget(self.cmb_add_multiclass, 1)
        mc_add_row.addWidget(self.btn_add_multiclass)
        mc_v.addLayout(mc_add_row)
        cls_top_v.addWidget(self.multiclass_group)

        self.tab_class = _CatalogSelectorTab(
            self.repo,
            "Class",
            "Class",
            on_select_id=self.select_class_by_id,
            on_clear_id=lambda: self.select_class_by_id(""),
            extra_top_widget=cls_top_widget,
        )

        # 5.5e Official Background ASI controls inside Background tab
        self.bg_asi_group = QGroupBox("5.5e Background Attribute Points")
        asi_layout = QVBoxLayout(self.bg_asi_group)
        self.lbl_bg_asi_allowed = QLabel("Allowed abilities: —")
        self.lbl_bg_asi_allowed.setObjectName("AccentText")
        asi_layout.addWidget(self.lbl_bg_asi_allowed)

        mode_row = QHBoxLayout()
        self.btn_asi_21 = QPushButton("+2 / +1")
        self.btn_asi_111 = QPushButton("+1 / +1 / +1")
        self.btn_asi_21.clicked.connect(lambda: self._set_bg_asi_mode("21"))
        self.btn_asi_111.clicked.connect(lambda: self._set_bg_asi_mode("111"))
        mode_row.addWidget(self.btn_asi_21)
        mode_row.addWidget(self.btn_asi_111)
        mode_row.addStretch()
        asi_layout.addLayout(mode_row)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(6)
        lbl_p2 = QLabel("+2:")
        lbl_p2.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.cmb_asi_plus2 = QComboBox()
        configure_dropdown_combo(self.cmb_asi_plus2, max_visible=10)
        self.cmb_asi_plus2.currentIndexChanged.connect(self._on_bg_asi_combo_changed)
        lbl_p1 = QLabel("+1:")
        lbl_p1.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.cmb_asi_plus1 = QComboBox()
        configure_dropdown_combo(self.cmb_asi_plus1, max_visible=10)
        self.cmb_asi_plus1.currentIndexChanged.connect(self._on_bg_asi_combo_changed)
        pick_row.addWidget(lbl_p2)
        pick_row.addWidget(self.cmb_asi_plus2, 1)
        pick_row.addSpacing(12)
        pick_row.addWidget(lbl_p1)
        pick_row.addWidget(self.cmb_asi_plus1, 1)
        asi_layout.addLayout(pick_row)
        self.lbl_bg_asi_summary = QLabel("")
        self.lbl_bg_asi_summary.setObjectName("MutedText")
        asi_layout.addWidget(self.lbl_bg_asi_summary)

        self.tab_background = _CatalogSelectorTab(
            self.repo,
            "Background",
            "Background",
            on_select_id=self.select_background_by_id,
            on_clear_id=lambda: self.select_background_by_id(""),
            extra_top_widget=self.bg_asi_group,
        )

        tab_specs = [
            ("Overview", self._build_tab_overview()),
            ("Race / Species", self.tab_race),
            ("Class", self.tab_class),
            ("Background", self.tab_background),
            ("Abilities", self._build_tab_abilities()),
            ("Choices && Feats", self._build_tab_choices_feats()),
            ("Skills && Features", self._build_tab_skills_features()),
            ("Equipment", self._build_tab_equipment()),
            ("Spells", self._build_tab_spells()),
            ("Details && Notes", self._build_tab_notes()),
            ("Playing", self._build_tab_playing()),
        ]
        for idx, (label, page) in enumerate(tab_specs):
            self.builder_tabs_stack.addWidget(page)
            btn = QPushButton(label)
            btn.setObjectName("NavTabBtn")
            btn.setProperty("active", idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_builder_tab(i))
            self.nav_buttons.append(btn)
            if idx == 10:
                apply_button_icon(btn, "dice", theme=self.config.theme, size=14)
                tab_layout.insertWidget(1, btn)
            else:
                tab_layout.addWidget(btn)
        tab_layout.addStretch()
        self.tab_bar_scroll = QScrollArea()
        self.tab_bar_scroll.setWidgetResizable(True)
        self.tab_bar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.tab_bar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tab_bar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tab_bar_scroll.setWidget(tab_bar)
        self.tab_bar_scroll.setFixedHeight(max(44, tab_bar.sizeHint().height() + 4))
        root_layout.addWidget(self.tab_bar_scroll)

        body = QSplitter(Qt.Orientation.Horizontal)
        body.addWidget(self._build_sidebar())
        body.addWidget(self.builder_tabs_stack)
        body.setSizes([290, 1090])
        root_layout.addWidget(body, 1)
        return root

    def _switch_builder_tab(self, index: int) -> None:
        old_idx = self.builder_tabs_stack.currentIndex()
        old_page = self.builder_tabs_stack.widget(old_idx)
        if old_page is not None and old_idx != index:
            self._tab_scroll_positions[old_idx] = {
                id(sa): sa.verticalScrollBar().value()
                for sa in old_page.findChildren(QAbstractScrollArea)
                if sa.verticalScrollBar() is not None
            }

        self.builder_tabs_stack.setCurrentIndex(index)
        if hasattr(self, "sidebar_panel"):
            self.sidebar_panel.setVisible(index != 10)
        for i, btn in enumerate(self.nav_buttons):
            want_active = i == index
            if bool(btn.property("active")) != want_active:
                btn.setProperty("active", want_active)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
                refresh_themed_icons(btn, self.config.theme)
                fit_button(btn)

        saved_map = self._tab_scroll_positions.get(index)
        new_page = self.builder_tabs_stack.widget(index)
        if saved_map and new_page is not None:
            def _restore_tab_scrolls() -> None:
                for sa in new_page.findChildren(QAbstractScrollArea):
                    pos = saved_map.get(id(sa))
                    if pos is not None:
                        sb = sa.verticalScrollBar()
                        if sb is not None:
                            sb.setValue(min(pos, sb.maximum()))

            _restore_tab_scrolls()
            QTimer.singleShot(0, _restore_tab_scrolls)

    def _populate_element_combo(
        self,
        combo: QComboBox,
        element_type: str,
        allow_none: bool = False,
        ruleset: Optional[str] = None,
    ) -> None:
        combo.blockSignals(True)
        combo.clear()
        if allow_none:
            combo.addItem("— None —", "")
        for el in self.repo.of_type(element_type, ruleset=ruleset):
            combo.addItem(el.name, el.id)
        combo.blockSignals(False)

    def _show_element_description(self, el: Element, browser: QTextBrowser) -> None:
        resolved = getattr(self.computed, "resolved_descriptions", {}).get(el.id, "")
        body = resolved or el.description_html or el.sheet_description or "<p>No description available.</p>"
        html_doc = f"<h3>{el.name}</h3><p style='color:#7dd3fc;'>{el.type} — {el.source}</p>{body}"
        browser.setHtml(html_doc)

    # ------------------------------------------------------------------
    # State <-> UI Synchronization
    # ------------------------------------------------------------------
    def _recalculate_and_refresh(self) -> None:
        self.computed = self.engine.evaluate(self.state)
        self._updating = True
        try:
            self._sync_sidebar()
            self._sync_overview_and_selectors()
            self._sync_choices_tab()
            self._sync_abilities_tab()
            self._sync_skills_features_tab()
            self._sync_equipment_tab()
            self._sync_spells_tab()
            self._sync_notes_tab()
            self._sync_playing_tab()
        finally:
            self._updating = False

    def _set_combo_by_data(self, combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        elif combo.count() > 0:
            combo.setCurrentIndex(0)
