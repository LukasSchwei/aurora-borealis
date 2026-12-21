"""Equipment, Currency, Containers, Starting Equipment & Weapon Mastery tab mixin (1.C)."""

from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...engine import compute_max_attuned_items, is_equipment_proficient, parse_weight_lb
from ...equipment import (
    STARTING_EQUIPMENT_NOTE_PREFIX,
    add_currency_cp,
    deduct_currency,
    element_cost_cp,
    format_cp,
    get_character_containers,
    get_equipment_pack_contents,
    is_equipment_pack,
    sell_item_value_cp,
    unpack_equipment_pack,
)
from ...models import Element, InventoryItem
from ...rules_55e import WEAPON_MASTERY_TABLE, get_weapon_mastery
from ..dialogs import (
    CurrencyConverterDialog,
    CustomItemDialog,
    MagicGearDialog,
    ManageContainersDialog,
    StartingEquipmentDialog,
)
from ..icons import apply_button_icon
from ..ui_helpers import clear_table_cell_widgets, fit_button
from ..widgets.item_icons import (
    _equip_rarity_icon,
    _equip_type_icon,
    _item_cost_gp,
    _item_rarity_info,
)


class EquipmentTabMixin:
    def _build_tab_equipment(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)

        cur_group = QGroupBox("Currency && Encumbrance")
        cur_layout = QHBoxLayout(cur_group)
        self.cur_spins: dict[str, QSpinBox] = {}
        for coin in ("cp", "sp", "ep", "gp", "pp"):
            cur_layout.addWidget(QLabel(coin.upper() + ":"))
            spn = QSpinBox()
            spn.setRange(0, 999999)
            spn.setMinimumWidth(88)
            spn.valueChanged.connect(self._on_currency_changed)
            cur_layout.addWidget(spn)
            self.cur_spins[coin] = spn
        self.lbl_total_weight = QLabel("Total Weight: 0.0 / 150 lb (Normal)")
        self.lbl_total_weight.setObjectName("AccentText")
        self.btn_convert_currency = QPushButton("Convert Coins")
        self.btn_convert_currency.setObjectName("CompactCardBtn")
        self.btn_convert_currency.setToolTip("Convert coins or consolidate up using Settings conversion rates")
        self.btn_convert_currency.clicked.connect(self._open_currency_converter)
        fit_button(self.btn_convert_currency)
        cur_layout.addWidget(self.btn_convert_currency)
        cur_layout.addStretch()
        cur_layout.addWidget(self.lbl_total_weight)
        layout.addWidget(cur_group)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        cat_box = QGroupBox("Equipment Catalog")
        cat_layout = QVBoxLayout(cat_box)
        filter_row = QHBoxLayout()
        self.txt_equip_search = QLineEdit()
        self.txt_equip_search.setPlaceholderText("Search weapons, armor, gear, magic items…")
        self.txt_equip_search.textChanged.connect(self._refresh_equip_catalog)
        self.cmb_equip_type = QComboBox()
        self.cmb_equip_type.addItems(["All", "Weapon", "Armor", "Item", "Magic Item"])
        self.cmb_equip_type.currentIndexChanged.connect(self._refresh_equip_catalog)
        filter_row.addWidget(self.txt_equip_search, 2)
        filter_row.addWidget(self.cmb_equip_type, 1)
        cat_layout.addLayout(filter_row)

        filter_row2 = QHBoxLayout()
        self.cmb_equip_category = QComboBox()
        self.cmb_equip_category.addItems([
            "All Categories",
            "Consumables",
            "Potions",
            "Scrolls",
            "Adventuring Gear",
            "Tools",
            "Ammunition",
            "Wondrous Items",
            "Rings, Rods & Staves",
        ])
        self.cmb_equip_category.currentIndexChanged.connect(self._refresh_equip_catalog)
        self.cmb_equip_rarity = QComboBox()
        self.cmb_equip_rarity.addItems([
            "All Rarities",
            "Common",
            "Uncommon",
            "Rare",
            "Very Rare",
            "Legendary",
            "Artifact",
        ])
        self.cmb_equip_rarity.currentIndexChanged.connect(self._refresh_equip_catalog)
        self.cmb_equip_proficiency = QComboBox()
        self.cmb_equip_proficiency.addItem("All Proficiency", "all")
        self.cmb_equip_proficiency.addItem("Proficient Only", "proficient")
        self.cmb_equip_proficiency.addItem("Proficient & General Gear", "usable")
        self.cmb_equip_proficiency.addItem("Not Proficient", "not_proficient")
        self.cmb_equip_proficiency.currentIndexChanged.connect(self._refresh_equip_catalog)
        filter_row2.addWidget(self.cmb_equip_category, 1)
        filter_row2.addWidget(self.cmb_equip_rarity, 1)
        filter_row2.addWidget(self.cmb_equip_proficiency, 1)
        cat_layout.addLayout(filter_row2)

        self.tbl_equip_catalog = QTableWidget(0, 5)
        self.tbl_equip_catalog.setHorizontalHeaderLabels(["Type", "Name", "Rarity", "Weight", "Cost"])
        self.tbl_equip_catalog.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tbl_equip_catalog.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_equip_catalog.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_equip_catalog.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_equip_catalog.verticalHeader().setVisible(False)
        self.tbl_equip_catalog.verticalHeader().setDefaultSectionSize(36)
        self.tbl_equip_catalog.setIconSize(QSize(28, 28))
        eq_hdr = self.tbl_equip_catalog.horizontalHeader()
        eq_hdr.setSectionsClickable(True)
        eq_hdr.setSortIndicatorShown(True)
        eq_hdr.setSortIndicator(self._equip_sort_col, self._equip_sort_order)
        eq_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        eq_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        eq_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        eq_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        eq_hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_equip_catalog.setColumnWidth(0, 54)
        self.tbl_equip_catalog.setColumnWidth(2, 98)
        self.tbl_equip_catalog.setColumnWidth(3, 78)
        self.tbl_equip_catalog.setColumnWidth(4, 88)
        eq_hdr.sectionClicked.connect(self._on_equip_header_clicked)
        self.tbl_equip_catalog.currentCellChanged.connect(self._on_equip_preview)
        self.tbl_equip_catalog.cellDoubleClicked.connect(lambda _r, _c: self._add_selected_equipment())
        cat_layout.addWidget(self.tbl_equip_catalog)

        eq_btn_grid = QGridLayout()
        eq_btn_grid.setSpacing(6)
        btn_add_eq = QPushButton("Add to Inventory")
        btn_add_eq.setObjectName("PrimaryBtn")
        btn_add_eq.clicked.connect(self._add_selected_equipment)
        self.btn_buy_equip = QPushButton("Buy (Deduct Coins)")
        self.btn_buy_equip.clicked.connect(self._buy_selected_equipment)
        self.btn_magic_gear = QPushButton("Magic / Infused")
        apply_button_icon(self.btn_magic_gear, "sparkles", size=15)
        self.btn_magic_gear.clicked.connect(self._open_magic_gear_dialog)
        self.btn_custom_item = QPushButton("Custom Item")
        apply_button_icon(self.btn_custom_item, "plus", size=14)
        self.btn_custom_item.clicked.connect(self._add_custom_item_dialog)
        self.btn_starting_equip = QPushButton("Starting Equipment")
        self.btn_starting_equip.clicked.connect(self._open_starting_equipment_dialog)
        self.btn_manage_containers = QPushButton("Containers")
        self.btn_manage_containers.clicked.connect(self._open_containers_dialog)
        for btn in (
            btn_add_eq,
            self.btn_buy_equip,
            self.btn_magic_gear,
            self.btn_custom_item,
            self.btn_starting_equip,
            self.btn_manage_containers,
        ):
            fit_button(btn)
        eq_btn_grid.addWidget(btn_add_eq, 0, 0)
        eq_btn_grid.addWidget(self.btn_buy_equip, 0, 1)
        eq_btn_grid.addWidget(self.btn_magic_gear, 1, 0)
        eq_btn_grid.addWidget(self.btn_custom_item, 1, 1)
        eq_btn_grid.addWidget(self.btn_starting_equip, 2, 0)
        eq_btn_grid.addWidget(self.btn_manage_containers, 2, 1)
        cat_layout.addLayout(eq_btn_grid)

        right_eq_scroll = QScrollArea()
        right_eq_scroll.setWidgetResizable(True)
        right_eq_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_eq_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_eq = QWidget()
        right_eq_l = QVBoxLayout(right_eq)
        right_eq_l.setContentsMargins(0, 0, 4, 0)
        right_eq_l.setSpacing(8)

        inv_box = QGroupBox("Character Inventory")
        inv_layout = QVBoxLayout(inv_box)

        attune_row = QHBoxLayout()
        self.lbl_attunement = QLabel("Attuned: 0 / 3")
        self.lbl_attunement.setObjectName("AccentText")
        attune_row.addWidget(self.lbl_attunement)
        attune_row.addStretch()
        inv_layout.addLayout(attune_row)

        cont_filter_row = QHBoxLayout()
        cont_filter_row.addWidget(QLabel("Container Filter:"))
        self.cmb_inv_container = QComboBox()
        self.cmb_inv_container.addItem("All Containers", "")
        self.cmb_inv_container.currentIndexChanged.connect(self._sync_equipment_tab)
        cont_filter_row.addWidget(self.cmb_inv_container, 1)
        inv_layout.addLayout(cont_filter_row)

        # Keep columns 0..5 exact for backwards test compatibility; add Container & Notes at 6..7
        self.tbl_inventory = QTableWidget(0, 8)
        self.tbl_inventory.setMinimumHeight(180)
        self.tbl_inventory.setHorizontalHeaderLabels(
            ["Item", "Type", "Qty", "Equipped", "Attuned", "Weight", "Container", "Notes / Charges"]
        )
        self.tbl_inventory.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_inventory.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_inventory.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        inv_hdr = self.tbl_inventory.horizontalHeader()
        inv_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 8):
            inv_hdr.setSectionResizeMode(
                col,
                QHeaderView.ResizeMode.Fixed if col == 2 else QHeaderView.ResizeMode.ResizeToContents,
            )
        self.tbl_inventory.setColumnWidth(2, max(96, round(96 * self.config.ui_scale)))
        inv_vh = self.tbl_inventory.verticalHeader()
        inv_vh.setVisible(False)
        inv_row_h = max(42, round(42 * self.config.ui_scale))
        inv_vh.setMinimumSectionSize(inv_row_h)
        inv_vh.setDefaultSectionSize(inv_row_h)
        self.tbl_inventory.currentCellChanged.connect(self._on_inventory_preview)
        self.tbl_inventory.cellClicked.connect(self._on_inventory_preview)
        self.tbl_inventory.cellDoubleClicked.connect(lambda _r, _c: self._edit_selected_inventory_item())
        inv_layout.addWidget(self.tbl_inventory)

        inv_btns = QHBoxLayout()
        self.btn_open_pack = QPushButton("Open Pack")
        self.btn_open_pack.setObjectName("PrimaryBtn")
        self.btn_open_pack.clicked.connect(self._open_selected_inventory_pack)
        fit_button(self.btn_open_pack)
        self.btn_open_pack.setVisible(False)
        self.btn_edit_inventory = QPushButton("Edit Item / Container")
        self.btn_edit_inventory.clicked.connect(self._edit_selected_inventory_item)
        self.btn_sell_inventory = QPushButton("Sell (50%)")
        self.btn_sell_inventory.setToolTip("Sell 1 unit of selected item for 50% of its catalog cost")
        self.btn_sell_inventory.clicked.connect(self._sell_selected_inventory)
        fit_button(self.btn_sell_inventory)
        btn_rem_eq = QPushButton("Remove Selected Item")
        btn_rem_eq.setObjectName("DangerBtn")
        btn_rem_eq.clicked.connect(self._remove_selected_inventory)
        inv_btns.addWidget(self.btn_open_pack)
        inv_btns.addWidget(self.btn_edit_inventory)
        inv_btns.addWidget(self.btn_sell_inventory)
        inv_btns.addWidget(btn_rem_eq)
        inv_layout.addLayout(inv_btns)

        eq_desc_box = QGroupBox("Item Details")
        eq_dl = QVBoxLayout(eq_desc_box)
        self.equip_desc_browser = QTextBrowser()
        self.equip_desc_browser.setMinimumHeight(110)
        eq_dl.addWidget(self.equip_desc_browser)

        self.mastery_55e_group = QGroupBox("5.5e Weapon Masteries")
        self.mastery_55e_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        m55_l = QVBoxLayout(self.mastery_55e_group)
        m55_top = QHBoxLayout()
        self.lbl_mastery_limit = QLabel("Masteries: 0 / 0")
        self.lbl_mastery_limit.setObjectName("AccentText")
        m55_top.addWidget(self.lbl_mastery_limit, 1)
        m55_l.addLayout(m55_top)
        m55_pick = QHBoxLayout()
        self.cmb_mastery_weapon = QComboBox()
        for wname, mprop in sorted(WEAPON_MASTERY_TABLE.items()):
            self.cmb_mastery_weapon.addItem(f"{wname.title()} ({mprop})", wname.title())
        self.btn_add_mastery = QPushButton("Add Mastery")
        apply_button_icon(self.btn_add_mastery, "plus", size=14)
        self.btn_add_mastery.clicked.connect(self._add_weapon_mastery)
        fit_button(self.btn_add_mastery)
        self.btn_rem_mastery = QPushButton("Remove")
        self.btn_rem_mastery.clicked.connect(self._remove_weapon_mastery)
        fit_button(self.btn_rem_mastery)
        m55_pick.addWidget(self.cmb_mastery_weapon, 1)
        m55_pick.addWidget(self.btn_add_mastery)
        m55_pick.addWidget(self.btn_rem_mastery)
        m55_l.addLayout(m55_pick)
        self.lbl_mastery_active = QLabel("Active Masteries: None")
        self.lbl_mastery_active.setObjectName("MutedText")
        self.lbl_mastery_active.setWordWrap(True)
        m55_l.addWidget(self.lbl_mastery_active)

        right_eq_l.addWidget(inv_box, 2)
        right_eq_l.addWidget(self.mastery_55e_group)
        right_eq_l.addWidget(eq_desc_box, 1)
        right_eq_scroll.setWidget(right_eq)

        splitter.addWidget(cat_box)
        splitter.addWidget(right_eq_scroll)
        splitter.setSizes([490, 490])
        layout.addWidget(splitter, 1)
        return tab

    def _max_attuned_items(self) -> int:
        return compute_max_attuned_items(
            self.state,
            self.repo,
            getattr(self.computed, "stats", None),
        )

    def _sync_equipment_tab(self) -> None:
        for coin, spn in self.cur_spins.items():
            spn.blockSignals(True)
            spn.setValue(self.state.currency.get(coin, 0))
            spn.blockSignals(False)
        cap = getattr(self.computed, "carrying_capacity", 150.0)
        enc_status = getattr(self.computed, "encumbrance_status", "Normal")
        self.lbl_total_weight.setText(
            f"Carried: {self.computed.total_weight:.1f} / {cap:.0f} lb ({enc_status})"
        )

        if hasattr(self, "cmb_inv_container"):
            prev_c = self.cmb_inv_container.currentData() or ""
            self.cmb_inv_container.blockSignals(True)
            self.cmb_inv_container.clear()
            self.cmb_inv_container.addItem("All Containers", "")
            for cinfo in get_character_containers(self.state):
                cname = cinfo["name"]
                suffix = " [0 lb]" if cinfo.get("ignore_weight") else ""
                self.cmb_inv_container.addItem(f"{cname}{suffix}", cname)
            idx = self.cmb_inv_container.findData(prev_c)
            self.cmb_inv_container.setCurrentIndex(idx if idx >= 0 else 0)
            self.cmb_inv_container.blockSignals(False)
            cont_filter = (self.cmb_inv_container.currentData() or "").strip().lower()
        else:
            cont_filter = ""

        max_att = self._max_attuned_items()
        cur_att = sum(1 for it in self.state.inventory if it.attuned)
        if hasattr(self, "lbl_attunement"):
            self.lbl_attunement.setText(
                f"Attuned: {cur_att} / {max_att}"
                if self.config.enforce_attunement
                else f"Attuned: {cur_att} (Unlimited)"
            )

        is_55e = self.state.ruleset == "5.5e"
        self.mastery_55e_group.setVisible(is_55e)
        if is_55e:
            limit = self.computed.weapon_mastery_limit
            ov_mastery = self.state.has_override("override_weapon_mastery")
            self.lbl_mastery_limit.setText(
                f"Masteries: {len(self.state.weapon_masteries)} / {'∞ (Override)' if ov_mastery else limit}"
            )
            if self.computed.weapon_mastery_details:
                self.lbl_mastery_active.setText(
                    "Active Masteries: "
                    + ", ".join(f"{d['weapon']} ({d['mastery']})" for d in self.computed.weapon_mastery_details)
                )
            elif self.state.weapon_masteries:
                self.lbl_mastery_active.setText(
                    "Active Masteries: "
                    + ", ".join(f"{w} ({get_weapon_mastery(w) or 'Mastery'})" for w in self.state.weapon_masteries)
                )
            else:
                self.lbl_mastery_active.setText(
                    "Active Masteries: None (select a weapon above and click + Add Mastery)"
                )

        visible_items: list[tuple[int, InventoryItem]] = [
            (orig_idx, inv)
            for orig_idx, inv in enumerate(self.state.inventory)
            if not cont_filter or (inv.container or "On Person").strip().lower() == cont_filter
        ]

        inv_sig = (
            cont_filter,
            round(float(self.config.ui_scale), 2),
            bool(self.config.enforce_attunement),
            tuple(
                (
                    orig_idx,
                    inv.element_id,
                    inv.name,
                    inv.quantity,
                    inv.equipped,
                    inv.attuned,
                    inv.weight,
                    inv.category,
                    inv.container,
                    inv.charges,
                    inv.max_charges,
                    inv.ignore_weight,
                    inv.notes,
                )
                for orig_idx, inv in visible_items
            ),
        )
        if inv_sig == getattr(self, "_inv_table_sig", None):
            self._refresh_equip_catalog()
            return
        self._inv_table_sig = inv_sig

        inv_sb = self.tbl_inventory.verticalScrollBar()
        prev_inv_scroll = inv_sb.value() if inv_sb is not None else 0
        self.tbl_inventory.setUpdatesEnabled(False)
        clear_table_cell_widgets(self.tbl_inventory, (2, 3, 4))
        self.tbl_inventory.setRowCount(0)
        self.tbl_inventory.setRowCount(len(visible_items))
        inv_row_h = max(42, round(42 * self.config.ui_scale))
        col2_w = max(96, round(96 * self.config.ui_scale))
        for row, (orig_idx, inv) in enumerate(visible_items):
            name_it = QTableWidgetItem(inv.name)
            name_it.setData(Qt.ItemDataRole.UserRole, orig_idx)
            self.tbl_inventory.setItem(row, 0, name_it)
            self.tbl_inventory.setItem(row, 1, QTableWidgetItem(inv.category or "Item"))

            qty_spin = QSpinBox()
            qty_spin.setRange(1, 9999)
            qty_spin.setMinimumWidth(max(84, round(84 * self.config.ui_scale)))
            qty_spin.setValue(inv.quantity)

            def make_qty_handler(r_idx: int):
                def _on_qty(val: int) -> None:
                    if self._updating or r_idx >= len(self.state.inventory):
                        return
                    self.state.inventory[r_idx].quantity = val
                    self._mark_dirty()
                    self._recalculate_and_refresh()

                return _on_qty

            qty_spin.valueChanged.connect(make_qty_handler(orig_idx))
            self.tbl_inventory.setCellWidget(row, 2, qty_spin)
            qty_spin.ensurePolished()
            qty_spin.updateGeometry()
            inv_row_h = max(inv_row_h, qty_spin.sizeHint().height() + 6)
            col2_w = max(col2_w, qty_spin.sizeHint().width() + 8)

            chk = QCheckBox()
            chk.setChecked(inv.equipped)

            def make_eq_handler(r_idx: int):
                def _on_eq(checked: int) -> None:
                    if self._updating or r_idx >= len(self.state.inventory):
                        return
                    self.state.inventory[r_idx].equipped = bool(checked)
                    self._mark_dirty()
                    self._recalculate_and_refresh()
                    self._show_inventory_item_details(r_idx)

                return _on_eq

            chk.stateChanged.connect(make_eq_handler(orig_idx))
            self.tbl_inventory.setCellWidget(row, 3, chk)

            chk_att = QCheckBox()
            chk_att.setChecked(inv.attuned)

            def make_att_handler(r_idx: int, cb_ref: QCheckBox):
                def _on_att(checked: int) -> None:
                    if self._updating or r_idx >= len(self.state.inventory):
                        return
                    want = bool(checked)
                    if want and self.config.enforce_attunement:
                        limit = self._max_attuned_items()
                        others = sum(
                            1 for idx, it in enumerate(self.state.inventory)
                            if idx != r_idx and it.attuned
                        )
                        if others >= limit:
                            self._updating = True
                            cb_ref.setChecked(False)
                            self._updating = False
                            QMessageBox.information(
                                self,
                                "Attunement Limit Reached",
                                f"You can only attune to {limit} magic item(s) at a time under D&D attunement rules.\n"
                                "Uncheck another attuned item or disable 'Enforce Magic Item Attunement Rules'.",
                            )
                            return
                    self.state.inventory[r_idx].attuned = want
                    self._mark_dirty()
                    self._recalculate_and_refresh()
                    self._show_inventory_item_details(r_idx)

                return _on_att

            chk_att.stateChanged.connect(make_att_handler(orig_idx, chk_att))
            self.tbl_inventory.setCellWidget(row, 4, chk_att)

            self.tbl_inventory.setItem(
                row, 5, QTableWidgetItem(f"{inv.weight * inv.quantity:.1f} lb")
            )
            self.tbl_inventory.setItem(row, 6, QTableWidgetItem(inv.container or "On Person"))
            extra_parts = []
            if inv.max_charges > 0 or inv.charges > 0:
                extra_parts.append(f"[{inv.charges}/{inv.max_charges or inv.charges} chg]")
            if inv.ignore_weight:
                extra_parts.append("[0 lb]")
            if inv.notes:
                extra_parts.append(inv.notes)
            self.tbl_inventory.setItem(row, 7, QTableWidgetItem(" ".join(extra_parts)))
        inv_vh = self.tbl_inventory.verticalHeader()
        inv_vh.setMinimumSectionSize(inv_row_h)
        inv_vh.setDefaultSectionSize(inv_row_h)
        self.tbl_inventory.setColumnWidth(2, col2_w)
        for r in range(len(visible_items)):
            self.tbl_inventory.setRowHeight(r, inv_row_h)
        self.tbl_inventory.setUpdatesEnabled(True)
        if inv_sb is not None:
            inv_sb.setValue(min(prev_inv_scroll, inv_sb.maximum()))
        self._update_open_pack_button()
        self._refresh_equip_catalog()

    def _add_weapon_mastery(self) -> None:
        wname = self.cmb_mastery_weapon.currentData()
        if not wname:
            return
        cur = list(self.state.weapon_masteries)
        if any(w.lower() == wname.lower() for w in cur):
            return
        limit = self.computed.weapon_mastery_limit
        if not self.state.has_override("override_weapon_mastery") and len(cur) >= limit:
            QMessageBox.information(
                self,
                "Weapon Mastery Limit Reached",
                f"Your current classes grant {limit} Weapon Mastery slot(s).\n"
                "Enable 'Override 5.5e Weapon Mastery Limits' in Menu (☰) → Rule Overrides to add more.",
            )
            return
        cur.append(wname)
        self.state.weapon_masteries = cur
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _remove_weapon_mastery(self) -> None:
        wname = self.cmb_mastery_weapon.currentData()
        cur = [w for w in self.state.weapon_masteries if w.lower() != (wname or "").lower()]
        if len(cur) == len(self.state.weapon_masteries) and self.state.weapon_masteries:
            cur = self.state.weapon_masteries[:-1]
        if cur != self.state.weapon_masteries:
            self.state.weapon_masteries = cur
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _on_currency_changed(self) -> None:
        if self._updating:
            return
        for coin, spn in self.cur_spins.items():
            self.state.currency[coin] = spn.value()
        self._mark_dirty()

    def _render_item_details_html(
        self, el: Optional[Element], inv: Optional[InventoryItem] = None
    ) -> str:
        if el is not None:
            w = inv.weight if (inv is not None and inv.weight > 0) else parse_weight_lb(el)
            cost = el.setters.get("cost", "")
            cur = el.setters.get("currency", "")
            cost_txt = f"{cost} {cur}".strip() if cost else "—"
            _rank, _r_letter, r_label, _rfg, _rbg = _item_rarity_info(el)
            extra = f" | Rarity: {r_label} | Cost: {cost_txt} | Weight: {w:.1f} lb"
            if el.setters.get("armorClass"):
                extra += f" | AC: {el.setters['armorClass']}"
            if el.setters.get("damage"):
                extra += f" | Damage: {el.setters['damage']} {el.setters.get('damage_type', '')}".rstrip()
            prof_status = is_equipment_proficient(el, getattr(self, "computed", None), self.repo)
            if prof_status is True:
                extra += " | Proficiency: Proficient"
            elif prof_status is False:
                extra += " | Proficiency: Not Proficient"

            meta_lines: list[str] = []
            if inv is not None:
                status_tags = [t for t in ("Equipped" if inv.equipped else "", "Attuned" if inv.attuned else "") if t]
                meta_lines.append(f"<b>Quantity:</b> {inv.quantity}")
                if status_tags:
                    meta_lines.append(f"<b>Status:</b> {', '.join(status_tags)}")
                if inv.container:
                    meta_lines.append(f"<b>Container:</b> {html.escape(inv.container)}")
                if inv.max_charges > 0 or inv.charges > 0:
                    meta_lines.append(f"<b>Charges:</b> {inv.charges} / {inv.max_charges or inv.charges}")
                if inv.magic_bonus:
                    meta_lines.append(f"<b>Magic Bonus:</b> +{inv.magic_bonus}")
                if inv.enchantment:
                    meta_lines.append(f"<b>Enchantment:</b> {html.escape(inv.enchantment)}")
                if inv.notes:
                    meta_lines.append(f"<b>Notes:</b> {html.escape(inv.notes)}")

            title = inv.name if inv is not None else el.name
            meta_html = ("<p>" + " &bull; ".join(meta_lines) + "</p>") if meta_lines else ""
            resolved = getattr(getattr(self, "computed", None), "resolved_descriptions", {}).get(el.id, "")
            body = resolved or el.description_html or el.sheet_description or "<p>No description available.</p>"
            pack_items = get_equipment_pack_contents(inv.name if inv is not None else el.name)
            pack_html = ""
            if pack_items:
                lis = "".join(f"<li>{html.escape(n)} (&times;{q})</li>" for n, q in pack_items)
                pack_html = f"<p><b>Pack Contents:</b></p><ul>{lis}</ul>"
            return (
                f"<h3>{html.escape(title)}</h3>"
                f"<p style='color:#7dd3fc;'>{html.escape(el.type)} — {html.escape(el.source)}{html.escape(extra)}</p>"
                f"{meta_html}{pack_html}{body}"
            )

        if inv is not None:
            meta_parts = [f"Category: {html.escape(inv.category or 'Item')}", f"Qty: {inv.quantity}"]
            if inv.weight > 0:
                meta_parts.append(f"Weight: {inv.weight:.1f} lb")
            if inv.container:
                meta_parts.append(f"Container: {html.escape(inv.container)}")
            if inv.equipped:
                meta_parts.append("Equipped")
            if inv.attuned:
                meta_parts.append("Attuned")
            extra_lines: list[str] = []
            pack_items = get_equipment_pack_contents(inv.name)
            if pack_items:
                lis = "".join(f"<li>{html.escape(n)} (&times;{q})</li>" for n, q in pack_items)
                extra_lines.append(f"<p><b>Pack Contents:</b></p><ul>{lis}</ul>")
            if inv.max_charges > 0 or inv.charges > 0:
                extra_lines.append(f"<p><b>Charges:</b> {inv.charges} / {inv.max_charges or inv.charges}</p>")
            if inv.magic_bonus:
                extra_lines.append(f"<p><b>Magic Bonus:</b> +{inv.magic_bonus}</p>")
            if inv.enchantment:
                extra_lines.append(f"<p><b>Enchantment:</b> {html.escape(inv.enchantment)}</p>")
            if inv.notes:
                extra_lines.append(f"<p>{html.escape(inv.notes)}</p>")
            body = "".join(extra_lines) or "<p>No description available.</p>"
            return (
                f"<h3>{html.escape(inv.name)}</h3>"
                f"<p style='color:#7dd3fc;'>{' | '.join(meta_parts)}</p>{body}"
            )
        return "<p>No description available.</p>"

    def _update_open_pack_button(self, orig_idx: Optional[int] = None) -> None:
        if not hasattr(self, "btn_open_pack"):
            return
        if orig_idx is None:
            row = self.tbl_inventory.currentRow()
            if 0 <= row < self.tbl_inventory.rowCount():
                name_it = self.tbl_inventory.item(row, 0)
                orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
        is_pack = (
            isinstance(orig_idx, int)
            and 0 <= orig_idx < len(self.state.inventory)
            and is_equipment_pack(self.state.inventory[orig_idx])
        )
        self.btn_open_pack.setVisible(is_pack)

    def _open_selected_inventory_pack(self) -> None:
        row = self.tbl_inventory.currentRow()
        if row < 0 or row >= self.tbl_inventory.rowCount():
            return
        name_it = self.tbl_inventory.item(row, 0)
        orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
        if isinstance(orig_idx, int) and 0 <= orig_idx < len(self.state.inventory):
            unpacked = unpack_equipment_pack(self.state, orig_idx, self.repo)
            if unpacked:
                self._mark_dirty()
                self._recalculate_and_refresh()

    def _show_inventory_item_details(self, orig_idx: int) -> None:
        if not (0 <= orig_idx < len(self.state.inventory)):
            self._update_open_pack_button(-1)
            return
        self._update_open_pack_button(orig_idx)
        inv = self.state.inventory[orig_idx]
        el = self.repo.get(inv.element_id) if inv.element_id else None
        self.equip_desc_browser.setHtml(self._render_item_details_html(el, inv))

    def _on_inventory_preview(
        self, row: int, _col: int = 0, _prev_row: int = -1, _prev_col: int = -1
    ) -> None:
        if row < 0 or row >= self.tbl_inventory.rowCount():
            return
        name_it = self.tbl_inventory.item(row, 0)
        orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
        if isinstance(orig_idx, int):
            self._show_inventory_item_details(orig_idx)

    def _on_equip_preview(
        self, row: int, _col: int, _prev_row: int = -1, _prev_col: int = -1
    ) -> None:
        if row < 0 or row >= self.tbl_equip_catalog.rowCount():
            return
        name_item = self.tbl_equip_catalog.item(row, 1)
        eid = name_item.data(Qt.ItemDataRole.UserRole) if name_item else ""
        el = self.repo.get(eid or "")
        if el:
            self.equip_desc_browser.setHtml(self._render_item_details_html(el))

    def _on_equip_header_clicked(self, col: int) -> None:
        if col == self._equip_sort_col:
            self._equip_sort_order = (
                Qt.SortOrder.DescendingOrder
                if self._equip_sort_order == Qt.SortOrder.AscendingOrder
                else Qt.SortOrder.AscendingOrder
            )
        else:
            self._equip_sort_col = col
            self._equip_sort_order = Qt.SortOrder.AscendingOrder
        self.tbl_equip_catalog.horizontalHeader().setSortIndicator(
            self._equip_sort_col, self._equip_sort_order
        )
        self._refresh_equip_catalog()

    @staticmethod
    def _matches_equip_category(el: Element, category_filter: str) -> bool:
        if not category_filter or category_filter == "All Categories":
            return True
        blob = " ".join([
            el.name,
            el.type,
            el.setters.get("category", ""),
            el.setters.get("type", ""),
            el.setters.get("slot", ""),
            " ".join(el.supports),
        ]).lower()
        if category_filter == "Consumables":
            if el.setters.get("consumable", "").lower() == "true":
                return True
            return any(
                kw in blob
                for kw in (
                    "consumable", "potion", "scroll", "elixir", "poison", "oil",
                    "ammunition", "arrow", "bolt", "ration", "torch", "alchemist",
                    "acid", "antitoxin", "holy water", "dust", "bead", "feather token",
                )
            )
        if category_filter == "Potions":
            return any(kw in blob for kw in ("potion", "elixir", "oil", "philter"))
        if category_filter == "Scrolls":
            return "scroll" in blob
        if category_filter == "Adventuring Gear":
            return "adventuring gear" in blob or (el.type == "Item" and "tool" not in blob and "ammo" not in blob)
        if category_filter == "Tools":
            return any(kw in blob for kw in ("tool", "kit", "musical instrument", "gaming set", "artisan"))
        if category_filter == "Ammunition":
            return any(kw in blob for kw in ("ammunition", "arrow", "bolt", "sling bullet", "blowgun needle"))
        if category_filter == "Wondrous Items":
            return "wondrous" in blob
        if category_filter == "Rings, Rods & Staves":
            return any(kw in blob for kw in ("ring", "rod", "staff", "wand"))
        return True

    def _refresh_equip_catalog(self) -> None:
        query = self.txt_equip_search.text()
        cat = self.cmb_equip_type.currentText()
        sub_cat = self.cmb_equip_category.currentText() if hasattr(self, "cmb_equip_category") else "All Categories"
        rarity_filter = self.cmb_equip_rarity.currentText() if hasattr(self, "cmb_equip_rarity") else "All Rarities"
        prof_filter = self.cmb_equip_proficiency.currentData() if hasattr(self, "cmb_equip_proficiency") else "all"
        computed_now = getattr(self, "computed", None)
        prof_key: object = None
        if prof_filter and prof_filter != "all" and computed_now is not None:
            prof_key = tuple(sorted(e.id for e in computed_now.granted_elements))
        query_key = (
            query,
            cat,
            sub_cat,
            rarity_filter,
            prof_filter,
            self.state.ruleset,
            self._equip_sort_col,
            int(self._equip_sort_order.value),
            len(self.repo.by_id),
            prof_key,
        )
        if (
            getattr(self, "_equip_catalog_sig", None) is not None
            and getattr(self, "_equip_query_key", None) == query_key
        ):
            return
        self._equip_query_key = query_key

        types = ["Weapon", "Armor", "Item", "Magic Item"] if cat == "All" else [cat]
        results = self.repo.search(query, types, ruleset=self.state.ruleset)
        if sub_cat != "All Categories":
            results = [e for e in results if self._matches_equip_category(e, sub_cat)]
        if rarity_filter != "All Rarities":
            results = [e for e in results if _item_rarity_info(e)[2].lower() == rarity_filter.lower()]
        if prof_filter and prof_filter != "all" and computed_now is not None:
            if prof_filter == "proficient":
                results = [e for e in results if is_equipment_proficient(e, computed_now, self.repo) is True]
            elif prof_filter == "usable":
                results = [e for e in results if is_equipment_proficient(e, computed_now, self.repo) is not False]
            elif prof_filter == "not_proficient":
                results = [e for e in results if is_equipment_proficient(e, computed_now, self.repo) is False]
        reverse = self._equip_sort_order == Qt.SortOrder.DescendingOrder
        if self._equip_sort_col == 0:
            results.sort(key=lambda e: (e.type.lower(), e.name.lower()), reverse=reverse)
        elif self._equip_sort_col == 2:
            results.sort(key=lambda e: (_item_rarity_info(e)[0], e.name.lower()), reverse=reverse)
        elif self._equip_sort_col == 3:
            results.sort(key=lambda e: (parse_weight_lb(e), e.name.lower()), reverse=reverse)
        elif self._equip_sort_col == 4:
            results.sort(key=lambda e: (_item_cost_gp(e), e.name.lower()), reverse=reverse)
        else:
            results.sort(key=lambda e: e.name.lower(), reverse=reverse)

        self.tbl_equip_catalog.setUpdatesEnabled(False)
        limit = 1500 if (sub_cat == "Scrolls" or query.strip()) else 300
        shown = results[:limit]
        equip_sig = tuple((e.id, self._equip_sort_col, int(self._equip_sort_order.value)) for e in shown)
        if equip_sig != self._equip_catalog_sig:
            self._equip_catalog_sig = equip_sig
            self.tbl_equip_catalog.setRowCount(len(shown))
            for row, el in enumerate(shown):
                type_item = QTableWidgetItem(_equip_type_icon(el.type), "")
                type_item.setToolTip(el.type)
                type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_equip_catalog.setItem(row, 0, type_item)

                name_item = QTableWidgetItem(el.name)
                name_item.setData(Qt.ItemDataRole.UserRole, el.id)
                self.tbl_equip_catalog.setItem(row, 1, name_item)

                _rank, r_letter, r_label, r_fg, r_bg = _item_rarity_info(el)
                r_item = QTableWidgetItem(_equip_rarity_icon(r_letter, r_fg, r_bg), "")
                r_item.setToolTip(r_label)
                r_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_equip_catalog.setItem(row, 2, r_item)

                w = parse_weight_lb(el)
                w_item = QTableWidgetItem(f"{w:.1f} lb" if w > 0 else "—")
                w_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tbl_equip_catalog.setItem(row, 3, w_item)

                cost = el.setters.get("cost", "")
                cur = el.setters.get("currency", "")
                c_item = QTableWidgetItem(f"{cost} {cur}".strip() if cost else "—")
                c_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tbl_equip_catalog.setItem(row, 4, c_item)
        self.tbl_equip_catalog.setUpdatesEnabled(True)

    def _open_magic_gear_dialog(self) -> None:
        initial_el: Optional[Element] = None
        row = self.tbl_equip_catalog.currentRow()
        if row >= 0:
            name_item = self.tbl_equip_catalog.item(row, 1)
            eid = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
            cand = self.repo.get(eid) if eid else None
            if cand is not None and cand.type in ("Armor", "Weapon"):
                initial_el = cand
        dlg = MagicGearDialog(
            self.repo,
            initial_element=initial_el,
            computed=getattr(self, "computed", None),
            ruleset=self.state.ruleset,
            parent=self,
        )
        if dlg.exec() == dlg.DialogCode.Accepted:
            inv_item = dlg.build_inventory_item()
            if inv_item is not None:
                self.state.inventory.append(inv_item)
                self._mark_dirty()
                self._recalculate_and_refresh()

    def _selected_catalog_equipment(self) -> Optional[Element]:
        row = self.tbl_equip_catalog.currentRow()
        if row < 0:
            return None
        name_item = self.tbl_equip_catalog.item(row, 1)
        eid = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
        return self.repo.get(eid) if eid else None

    def _add_selected_equipment(self) -> None:
        el = self._selected_catalog_equipment()
        if el is None:
            return
        self.state.inventory.append(
            InventoryItem(
                element_id=el.id,
                name=el.name,
                quantity=1,
                equipped=(el.type in ("Armor", "Weapon")),
                weight=parse_weight_lb(el),
                category=el.type,
                container="On Person" if el.type in ("Armor", "Weapon") else "Backpack",
            )
        )
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _buy_selected_equipment(self) -> None:
        el = self._selected_catalog_equipment()
        if el is None:
            return
        rates = getattr(self.config, "currency_conversion_rates", None)
        cost_cp = element_cost_cp(el, rates=rates)
        if cost_cp > 0:
            ok, new_cur = deduct_currency(self.state.currency, cost_cp, rates=rates)
            if not ok:
                QMessageBox.warning(
                    self,
                    "Insufficient Funds",
                    f"{el.name} costs {format_cp(cost_cp, rates=rates)}, which exceeds your current coins.",
                )
                return
            self.state.currency = new_cur
        self.state.inventory.append(
            InventoryItem(
                element_id=el.id,
                name=el.name,
                quantity=1,
                equipped=(el.type in ("Armor", "Weapon")),
                weight=parse_weight_lb(el),
                category=el.type,
                container="On Person" if el.type in ("Armor", "Weapon") else "Backpack",
            )
        )
        self._mark_dirty()
        self._recalculate_and_refresh()

    def _add_custom_item_dialog(self) -> None:
        dlg = CustomItemDialog(get_character_containers(self.state), parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.state.inventory.append(dlg.build_item())
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _edit_selected_inventory_item(self) -> None:
        row = self.tbl_inventory.currentRow()
        if row < 0 or row >= self.tbl_inventory.rowCount():
            return
        name_it = self.tbl_inventory.item(row, 0)
        orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
        if not isinstance(orig_idx, int) or not (0 <= orig_idx < len(self.state.inventory)):
            return
        dlg = CustomItemDialog(
            get_character_containers(self.state),
            initial_item=self.state.inventory[orig_idx],
            parent=self,
        )
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.state.inventory[orig_idx] = dlg.build_item()
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _open_containers_dialog(self) -> None:
        dlg = ManageContainersDialog(self.state, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.state.containers = dlg.containers()
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _open_starting_equipment_dialog(self) -> None:
        dlg = StartingEquipmentDialog(self.state, self.repo, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            items, gold_gp, replace = dlg.selected_result()
            if replace:
                self.state.inventory.clear()
            elif items:
                self.state.inventory = [
                    it
                    for it in self.state.inventory
                    if not (it.notes or "").startswith(STARTING_EQUIPMENT_NOTE_PREFIX)
                ]
            self.state.inventory.extend(items)
            if gold_gp > 0:
                self.state.currency["gp"] = self.state.currency.get("gp", 0) + gold_gp
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _open_currency_converter(self) -> None:
        rates = getattr(self.config, "currency_conversion_rates", None)
        dlg = CurrencyConverterDialog(self.state.currency, rates=rates, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            self.state.currency = dlg.updated_currency()
            self._mark_dirty()
            self._recalculate_and_refresh()

    def _sell_selected_inventory(self) -> None:
        row = self.tbl_inventory.currentRow()
        if not (0 <= row < self.tbl_inventory.rowCount()):
            return
        name_it = self.tbl_inventory.item(row, 0)
        orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
        if not isinstance(orig_idx, int) or not (0 <= orig_idx < len(self.state.inventory)):
            return
        inv = self.state.inventory[orig_idx]
        el = self.repo.get(inv.element_id) if inv.element_id else None
        rates = getattr(self.config, "currency_conversion_rates", None)
        gain_cp = sell_item_value_cp(inv, el, rates=rates, ratio=0.5)
        if gain_cp <= 0:
            QMessageBox.information(
                self,
                "No Resale Value",
                f"{inv.name} has no catalog price to calculate a 50% resale value.",
            )
            return
        self.state.currency = add_currency_cp(self.state.currency, gain_cp, rates=rates)
        item_name = inv.name
        if inv.quantity > 1:
            inv.quantity -= 1
        else:
            self.state.inventory.pop(orig_idx)
        self._mark_dirty()
        self._recalculate_and_refresh()
        if hasattr(self, "statusBar"):
            self.statusBar().showMessage(
                f"Sold 1× {item_name} for {format_cp(gain_cp, rates=rates)}."
            )

    def _remove_selected_inventory(self) -> None:
        row = self.tbl_inventory.currentRow()
        if 0 <= row < self.tbl_inventory.rowCount():
            name_it = self.tbl_inventory.item(row, 0)
            orig_idx = name_it.data(Qt.ItemDataRole.UserRole) if name_it else row
            if isinstance(orig_idx, int) and 0 <= orig_idx < len(self.state.inventory):
                self.state.inventory.pop(orig_idx)
                self._mark_dirty()
                self._recalculate_and_refresh()
