"""Settings tab view for Character Folder, Rule Overrides, Appearance, and Content Maintenance."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import DEFAULT_CURRENCY_RATES, UI_ZOOM_STAGES, AppConfig, get_zoom_stage_index, normalize_currency_rates
from .dialogs import RULE_OVERRIDE_SPECS
from .icons import apply_button_icon, refresh_themed_icons
from .ui_helpers import configure_dropdown_combo, ensure_widgets_fit, fit_button


class SettingsView(QWidget):
    """Top-level Settings hub tab: character storage, rule overrides, appearance, custom content."""

    change_folder_requested = Signal()
    refresh_library_requested = Signal()
    default_overrides_changed = Signal(dict)
    enforce_attunement_changed = Signal(bool)
    short_rest_hit_dice_changed = Signal(bool)
    allow_multiple_inspiration_changed = Signal(bool)
    theme_changed = Signal(str)
    scale_changed = Signal(float)
    import_custom_folder_requested = Signal()
    remove_custom_folder_requested = Signal(str)
    show_duplicates_requested = Signal()
    reload_content_requested = Signal()
    auto_check_updates_changed = Signal(bool)
    auto_restart_after_update_changed = Signal(bool)
    check_updates_now_requested = Signal()
    auto_save_changed = Signal(bool)
    variant_encumbrance_changed = Signal(bool)
    currency_rates_changed = Signal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._theme: str = "dark"
        self._syncing: bool = False
        self._current_folder: str = ""
        self._override_checks: dict[str, QCheckBox] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area = scroll

        host = QWidget()
        outer = QHBoxLayout(host)
        outer.setContentsMargins(24, 20, 24, 24)
        outer.addStretch()

        col_w = QWidget()
        col_w.setMaximumWidth(940)
        col_w.setMinimumWidth(520)
        col = QVBoxLayout(col_w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        hdr_t = QLabel("Settings")
        hdr_t.setObjectName("TitleText")
        hdr_sub = QLabel(
            "Configure your character library folder, default rule overrides, appearance, and custom XML sources."
        )
        hdr_sub.setObjectName("MutedText")
        hdr_sub.setWordWrap(True)
        col.addWidget(hdr_t)
        col.addWidget(hdr_sub)

        # 1. Character Storage
        storage_card = QFrame()
        storage_card.setObjectName("SidebarCard")
        st_l = QVBoxLayout(storage_card)
        st_l.setContentsMargins(16, 14, 16, 14)
        st_l.setSpacing(10)

        st_title = QLabel("<b>Character Storage</b>")
        st_desc = QLabel(
            "Characters (.dnd5e / .dnd55e) and standalone companions (.dndcomp) are read from and saved to this folder."
        )
        st_desc.setObjectName("MutedText")
        st_desc.setWordWrap(True)
        st_l.addWidget(st_title)
        st_l.addWidget(st_desc)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        self.lbl_folder = QLabel("")
        self.lbl_folder.setObjectName("FolderChip")
        self.lbl_folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_change_folder = QPushButton("Change Folder")
        self.btn_change_folder.setObjectName("PrimaryBtn")
        self.btn_change_folder.clicked.connect(self.change_folder_requested.emit)
        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.clicked.connect(self._open_characters_folder)
        self.btn_refresh_lib = QPushButton("Refresh Library")
        apply_button_icon(self.btn_refresh_lib, "refresh", theme=self._theme, size=15)
        self.btn_refresh_lib.clicked.connect(self.refresh_library_requested.emit)
        folder_row.addWidget(self.lbl_folder, 1)
        folder_row.addWidget(self.btn_change_folder)
        folder_row.addWidget(self.btn_open_folder)
        folder_row.addWidget(self.btn_refresh_lib)
        st_l.addLayout(folder_row)

        self.chk_auto_save = QCheckBox("Auto-save open characters after changes")
        self.chk_auto_save.setStyleSheet("font-weight:bold;")
        self.chk_auto_save.stateChanged.connect(self._on_auto_save_toggled)
        as_hint = QLabel(
            "Automatically saves changes (2 s after editing) to characters that already have a saved file."
        )
        as_hint.setObjectName("MutedText")
        as_hint.setWordWrap(True)
        as_hint.setContentsMargins(22, 0, 0, 2)
        st_l.addWidget(self.chk_auto_save)
        st_l.addWidget(as_hint)
        col.addWidget(storage_card)

        # 2. Rule Overrides (Global + New Character Defaults)
        ov_card = QFrame()
        ov_card.setObjectName("SidebarCard")
        ov_l = QVBoxLayout(ov_card)
        ov_l.setContentsMargins(16, 14, 16, 14)
        ov_l.setSpacing(8)

        ov_hdr = QHBoxLayout()
        ov_title_col = QVBoxLayout()
        ov_title_col.setSpacing(2)
        ov_title_col.addWidget(QLabel("<b>Rule Overrides &amp; House Rules</b>"))
        ov_sub = QLabel(
            "Global rules apply immediately; character overrides serve as defaults for newly created characters."
        )
        ov_sub.setObjectName("MutedText")
        ov_sub.setWordWrap(True)
        ov_title_col.addWidget(ov_sub)
        ov_hdr.addLayout(ov_title_col, 1)

        self.btn_enable_all_ov = QPushButton("Enable All")
        self.btn_enable_all_ov.clicked.connect(lambda: self._set_all_overrides(True))
        self.btn_reset_all_ov = QPushButton("Reset All to Rules-Legal")
        self.btn_reset_all_ov.clicked.connect(lambda: self._set_all_overrides(False))
        ov_hdr.addWidget(self.btn_enable_all_ov)
        ov_hdr.addWidget(self.btn_reset_all_ov)
        ov_l.addLayout(ov_hdr)

        self.chk_enforce_attunement = QCheckBox("Enforce Magic Item Attunement Rules (max 3)")
        self.chk_enforce_attunement.setStyleSheet("font-weight:bold;")
        self.chk_enforce_attunement.stateChanged.connect(self._on_attunement_toggled)
        att_hint = QLabel(
            "Enforce the standard 3-item attunement limit (scaling up for Artificers) across all characters."
        )
        att_hint.setObjectName("MutedText")
        att_hint.setWordWrap(True)
        att_hint.setContentsMargins(22, 0, 0, 6)
        ov_l.addWidget(self.chk_enforce_attunement)
        ov_l.addWidget(att_hint)

        self.chk_short_rest_hit_dice = QCheckBox(
            "Use Hit Dice on Short Rest (instead of Half Max HP)"
        )
        self.chk_short_rest_hit_dice.setStyleSheet("font-weight:bold;")
        self.chk_short_rest_hit_dice.stateChanged.connect(self._on_short_rest_hit_dice_toggled)
        sr_hint = QLabel(
            "By default, a Short Rest heals half Max HP and a Long Rest heals Full HP. "
            "Enable this to roll and spend Hit Dice during Short Rests."
        )
        sr_hint.setObjectName("MutedText")
        sr_hint.setWordWrap(True)
        sr_hint.setContentsMargins(22, 0, 0, 6)
        ov_l.addWidget(self.chk_short_rest_hit_dice)
        ov_l.addWidget(sr_hint)

        self.chk_allow_multiple_inspiration = QCheckBox("Allow Multiple Inspiration Points")
        self.chk_allow_multiple_inspiration.setStyleSheet("font-weight:bold;")
        self.chk_allow_multiple_inspiration.stateChanged.connect(
            self._on_allow_multiple_inspiration_toggled
        )
        insp_hint = QLabel(
            "By default, a character can hold at most 1 Inspiration point (0–1). "
            "Enable this to track multiple Inspiration points (0–99)."
        )
        insp_hint.setObjectName("MutedText")
        insp_hint.setWordWrap(True)
        insp_hint.setContentsMargins(22, 0, 0, 6)
        ov_l.addWidget(self.chk_allow_multiple_inspiration)
        ov_l.addWidget(insp_hint)

        self.chk_variant_encumbrance = QCheckBox(
            "Use Variant Encumbrance Rules (5× / 10× / 15× STR)"
        )
        self.chk_variant_encumbrance.setStyleSheet("font-weight:bold;")
        self.chk_variant_encumbrance.stateChanged.connect(self._on_variant_encumbrance_toggled)
        ve_hint = QLabel(
            "Applies -10 ft Speed above 5× STR lb (Encumbered) and -20 ft Speed above 10× STR lb (Heavily Encumbered)."
        )
        ve_hint.setObjectName("MutedText")
        ve_hint.setWordWrap(True)
        ve_hint.setContentsMargins(22, 0, 0, 6)
        ov_l.addWidget(self.chk_variant_encumbrance)
        ov_l.addWidget(ve_hint)

        for key, label, desc in RULE_OVERRIDE_SPECS:
            chk = QCheckBox(label)
            chk.setStyleSheet("font-weight:bold;")
            chk.stateChanged.connect(self._on_default_overrides_changed)
            hint = QLabel(desc)
            hint.setObjectName("MutedText")
            hint.setWordWrap(True)
            hint.setContentsMargins(22, 0, 0, 4)
            ov_l.addWidget(chk)
            ov_l.addWidget(hint)
            self._override_checks[key] = chk
        col.addWidget(ov_card)

        # 2b. Currency Conversion Rates
        cur_card = QFrame()
        cur_card.setObjectName("SidebarCard")
        cur_l = QVBoxLayout(cur_card)
        cur_l.setContentsMargins(16, 14, 16, 14)
        cur_l.setSpacing(8)
        cur_hdr = QHBoxLayout()
        cur_title_col = QVBoxLayout()
        cur_title_col.setSpacing(2)
        cur_title_col.addWidget(QLabel("<b>Currency Conversion Rates</b>"))
        cur_sub = QLabel(
            "Used by the Currency Converter, Buy (Deduct Coins), and Sell (50%) across all characters."
        )
        cur_sub.setObjectName("MutedText")
        cur_sub.setWordWrap(True)
        cur_title_col.addWidget(cur_sub)
        cur_hdr.addLayout(cur_title_col, 1)

        self.btn_rates_std = QPushButton("Standard D&&D (10)")
        self.btn_rates_std.clicked.connect(
            lambda: self._apply_currency_preset({"cp_per_sp": 10, "sp_per_gp": 10, "ep_per_gp": 2, "gp_per_pp": 10})
        )
        self.btn_rates_dec = QPushButton("Decimal (100)")
        self.btn_rates_dec.clicked.connect(
            lambda: self._apply_currency_preset({"cp_per_sp": 100, "sp_per_gp": 100, "ep_per_gp": 2, "gp_per_pp": 100})
        )
        fit_button(self.btn_rates_std)
        fit_button(self.btn_rates_dec)
        cur_hdr.addWidget(self.btn_rates_std)
        cur_hdr.addWidget(self.btn_rates_dec)
        cur_l.addLayout(cur_hdr)

        rgrid = QGridLayout()
        rgrid.setSpacing(8)
        self._rate_spins: dict[str, QSpinBox] = {}
        rate_specs = (
            ("cp_per_sp", "1 SP =", "CP", 0, 0),
            ("sp_per_gp", "1 GP =", "SP", 0, 3),
            ("ep_per_gp", "1 GP =", "EP", 1, 0),
            ("gp_per_pp", "1 PP =", "GP", 1, 3),
        )
        for key, prefix, suffix, r, c in rate_specs:
            spn = QSpinBox()
            spn.setRange(1, 10000)
            spn.setValue(DEFAULT_CURRENCY_RATES[key])
            spn.setMinimumWidth(84)
            spn.valueChanged.connect(self._on_currency_rates_changed)
            rgrid.addWidget(QLabel(prefix), r, c)
            rgrid.addWidget(spn, r, c + 1)
            rgrid.addWidget(QLabel(suffix), r, c + 2)
            self._rate_spins[key] = spn
        rgrid.setColumnStretch(6, 1)
        cur_l.addLayout(rgrid)
        col.addWidget(cur_card)

        # 3. Appearance
        app_card = QFrame()
        app_card.setObjectName("SidebarCard")
        ap_l = QVBoxLayout(app_card)
        ap_l.setContentsMargins(16, 14, 16, 14)
        ap_l.setSpacing(10)
        ap_l.addWidget(QLabel("<b>Appearance</b>"))

        ap_row = QHBoxLayout()
        ap_row.setSpacing(10)
        ap_row.addWidget(QLabel("Theme:"))
        self.btn_theme_dark = QPushButton("Dark")
        apply_button_icon(self.btn_theme_dark, "moon", theme=self._theme, size=14)
        self.btn_theme_dark.clicked.connect(lambda: self._emit_theme("dark"))
        self.btn_theme_light = QPushButton("Light")
        apply_button_icon(self.btn_theme_light, "sun", theme=self._theme, size=14)
        self.btn_theme_light.clicked.connect(lambda: self._emit_theme("light"))
        ap_row.addWidget(self.btn_theme_dark)
        ap_row.addWidget(self.btn_theme_light)
        ap_row.addSpacing(20)
        ap_row.addWidget(QLabel("UI Scale:"))
        self.cmb_scale = QComboBox()
        for val, name in UI_ZOOM_STAGES:
            self.cmb_scale.addItem(f"{name} ({round(val * 100)}%)", val)
        configure_dropdown_combo(self.cmb_scale, max_visible=len(UI_ZOOM_STAGES))
        self.cmb_scale.currentIndexChanged.connect(self._on_scale_selected)
        ap_row.addWidget(self.cmb_scale)
        ap_row.addStretch()
        ap_l.addLayout(ap_row)
        col.addWidget(app_card)

        # 4. Application Updates
        upd_card = QFrame()
        upd_card.setObjectName("SidebarCard")
        up_l = QVBoxLayout(upd_card)
        up_l.setContentsMargins(16, 14, 16, 14)
        up_l.setSpacing(8)
        up_l.addWidget(QLabel(f"<b>Application Updates</b> (v{__version__})"))

        self.chk_auto_updates = QCheckBox("Automatically check for updates on startup")
        self.chk_auto_updates.setStyleSheet("font-weight:bold;")
        self.chk_auto_updates.stateChanged.connect(self._on_auto_updates_toggled)
        up_hint = QLabel(
            "Checks GitHub Releases in the background when Aurora Borealis starts."
        )
        up_hint.setObjectName("MutedText")
        up_hint.setWordWrap(True)
        up_hint.setContentsMargins(22, 0, 0, 4)
        up_l.addWidget(self.chk_auto_updates)
        up_l.addWidget(up_hint)

        self.chk_auto_restart_updates = QCheckBox(
            "Automatically restart after installing an update"
        )
        self.chk_auto_restart_updates.setStyleSheet("font-weight:bold;")
        self.chk_auto_restart_updates.stateChanged.connect(self._on_auto_restart_updates_toggled)
        restart_hint = QLabel(
            "When disabled, Aurora Borealis shows a Restart button after an update is installed instead of restarting automatically."
        )
        restart_hint.setObjectName("MutedText")
        restart_hint.setWordWrap(True)
        restart_hint.setContentsMargins(22, 0, 0, 4)
        up_l.addWidget(self.chk_auto_restart_updates)
        up_l.addWidget(restart_hint)

        upd_row = QHBoxLayout()
        upd_row.setSpacing(10)
        self.btn_check_updates = QPushButton("Check for Updates Now")
        apply_button_icon(self.btn_check_updates, "refresh", theme=self._theme, size=14)
        self.btn_check_updates.clicked.connect(self.check_updates_now_requested.emit)
        self.lbl_update_status = QLabel("")
        self.lbl_update_status.setObjectName("MutedText")
        self.lbl_update_status.setWordWrap(True)
        upd_row.addWidget(self.btn_check_updates)
        upd_row.addWidget(self.lbl_update_status, 1)
        up_l.addLayout(upd_row)
        col.addWidget(upd_card)

        # 5. Custom Content & Maintenance
        cust_card = QFrame()
        cust_card.setObjectName("SidebarCard")
        cu_l = QVBoxLayout(cust_card)
        cu_l.setContentsMargins(16, 14, 16, 14)
        cu_l.setSpacing(8)
        cu_l.addWidget(QLabel("<b>Custom XML Folders &amp; Maintenance</b>"))

        self.lst_custom_dirs = QListWidget()
        self.lst_custom_dirs.setMaximumHeight(110)
        cu_l.addWidget(self.lst_custom_dirs)

        cu_btns1 = QHBoxLayout()
        self.btn_add_custom_dir = QPushButton("Add Custom XML Folder")
        apply_button_icon(self.btn_add_custom_dir, "plus", theme=self._theme, size=14)
        self.btn_add_custom_dir.clicked.connect(self.import_custom_folder_requested.emit)
        self.btn_rem_custom_dir = QPushButton("Remove Selected")
        self.btn_rem_custom_dir.clicked.connect(self._on_remove_custom_dir)
        self.btn_dups = QPushButton("Duplicates (0)")
        self.btn_dups.clicked.connect(self.show_duplicates_requested.emit)
        self.btn_reload_content = QPushButton("Reload Content")
        apply_button_icon(self.btn_reload_content, "refresh", theme=self._theme, size=14)
        self.btn_reload_content.clicked.connect(self.reload_content_requested.emit)
        cu_btns1.addWidget(self.btn_add_custom_dir)
        cu_btns1.addWidget(self.btn_rem_custom_dir)
        cu_btns1.addStretch()
        cu_l.addLayout(cu_btns1)

        cu_btns2 = QHBoxLayout()
        cu_btns2.addWidget(self.btn_dups)
        cu_btns2.addWidget(self.btn_reload_content)
        cu_btns2.addStretch()
        cu_l.addLayout(cu_btns2)
        col.addWidget(cust_card)

        col.addStretch()
        outer.addWidget(col_w, 1)
        outer.addStretch()
        scroll.setWidget(host)
        root.addWidget(scroll, 1)
        ensure_widgets_fit(self)

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        self.btn_theme_dark.setObjectName("PrimaryBtn" if self._theme == "dark" else "")
        self.btn_theme_light.setObjectName("PrimaryBtn" if self._theme == "light" else "")
        for btn in (self.btn_theme_dark, self.btn_theme_light):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        refresh_themed_icons(self, self._theme)

    def sync_from_config(
        self,
        config: AppConfig,
        *,
        element_count: int = 0,
        dup_count: int = 0,
    ) -> None:
        self._syncing = True
        try:
            self._current_folder = str(config.characters_dir or "")
            self.lbl_folder.setText(self._current_folder)
            self.chk_enforce_attunement.setChecked(bool(config.enforce_attunement))
            self.chk_short_rest_hit_dice.setChecked(
                bool(getattr(config, "short_rest_use_hit_dice", False))
            )
            self.chk_allow_multiple_inspiration.setChecked(
                bool(getattr(config, "allow_multiple_inspiration", False))
            )
            self.chk_auto_save.setChecked(
                bool(getattr(config, "auto_save_enabled", False))
            )
            self.chk_variant_encumbrance.setChecked(
                bool(getattr(config, "variant_encumbrance", False))
            )
            rates = normalize_currency_rates(getattr(config, "currency_conversion_rates", None))
            for rkey, spn in self._rate_spins.items():
                spn.setValue(rates[rkey])
            self.chk_auto_updates.setChecked(
                bool(getattr(config, "auto_check_updates", True))
            )
            self.chk_auto_restart_updates.setChecked(
                bool(getattr(config, "auto_restart_after_update", False))
            )
            defaults = getattr(config, "default_rule_overrides", {}) or {}
            for key, chk in self._override_checks.items():
                chk.setChecked(bool(defaults.get(key, False)))

            idx = get_zoom_stage_index(config.ui_scale)
            self.cmb_scale.setCurrentIndex(idx)
            self.set_theme(config.theme)

            self.lst_custom_dirs.clear()
            for cdir in config.custom_dirs:
                self.lst_custom_dirs.addItem(cdir)
            self.btn_dups.setText(f"Duplicates ({dup_count})")
            fit_button(self.btn_dups)
            if element_count:
                self.btn_reload_content.setToolTip(f"{element_count} loaded elements")
        finally:
            self._syncing = False

    def _open_characters_folder(self) -> None:
        if not self._current_folder:
            return
        folder = Path(self._current_folder)
        folder.mkdir(parents=True, exist_ok=True)
        from ..platform_utils import open_external_target

        if not open_external_target(str(folder)):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_attunement_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.enforce_attunement_changed.emit(bool(state))

    def _on_short_rest_hit_dice_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.short_rest_hit_dice_changed.emit(bool(state))

    def _on_allow_multiple_inspiration_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.allow_multiple_inspiration_changed.emit(bool(state))

    def _on_auto_updates_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.auto_check_updates_changed.emit(bool(state))

    def _on_auto_restart_updates_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.auto_restart_after_update_changed.emit(bool(state))

    def _on_auto_save_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.auto_save_changed.emit(bool(state))

    def _on_variant_encumbrance_toggled(self, state: int) -> None:
        if self._syncing:
            return
        self.variant_encumbrance_changed.emit(bool(state))

    def _on_currency_rates_changed(self) -> None:
        if self._syncing:
            return
        self.currency_rates_changed.emit(
            {k: int(spn.value()) for k, spn in self._rate_spins.items()}
        )

    def _apply_currency_preset(self, preset: dict[str, int]) -> None:
        self._syncing = True
        try:
            for k, spn in self._rate_spins.items():
                if k in preset:
                    spn.setValue(int(preset[k]))
        finally:
            self._syncing = False
        self._on_currency_rates_changed()

    def set_update_status(self, message: str) -> None:
        self.lbl_update_status.setText(str(message or ""))

    def _on_default_overrides_changed(self) -> None:
        if self._syncing:
            return
        self.default_overrides_changed.emit(
            {k: chk.isChecked() for k, chk in self._override_checks.items() if chk.isChecked()}
        )

    def _set_all_overrides(self, enabled: bool) -> None:
        self._syncing = True
        try:
            for chk in self._override_checks.values():
                chk.setChecked(enabled)
        finally:
            self._syncing = False
        self._on_default_overrides_changed()

    def _emit_theme(self, theme: str) -> None:
        if not self._syncing:
            self.theme_changed.emit(theme)

    def _on_scale_selected(self, idx: int) -> None:
        if self._syncing:
            return
        val = self.cmb_scale.itemData(idx)
        if val is not None:
            self.scale_changed.emit(float(val))

    def _on_remove_custom_dir(self) -> None:
        it = self.lst_custom_dirs.currentItem()
        if it is not None and it.text():
            self.remove_custom_folder_requested.emit(it.text())
