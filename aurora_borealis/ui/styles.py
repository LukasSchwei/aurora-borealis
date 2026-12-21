"""Google-inspired neutral Dark & Light stylesheets with live UI scaling for Aurora Borealis."""

from __future__ import annotations

import functools
from pathlib import Path

from ..config import snap_ui_scale
from ..paths import get_assets_dir
from .widgets.item_icons import SPELL_LEVEL_COLORS

_ASSETS_DIR = get_assets_dir()

_DARK_TOKENS = {
    "bg": "#0e0f11",
    "titlebar": "#131417",
    "surface": "#18191d",
    "card": "#1d1f24",
    "card_elev": "#24262c",
    "input": "#121316",
    "border": "#2c2f36",
    "border_subtle": "#23252b",
    "text": "#eef0f3",
    "text_muted": "#9aa0a6",
    "text_dim": "#70757c",
    "accent": "#34d399",
    "accent_soft": "#162a24",
    "accent_border": "#245446",
    "pill_active_bg": "#eef0f3",
    "pill_active_fg": "#111214",
    "pill_active_hover": "#ffffff",
    "btn_bg": "#24262c",
    "btn_hover": "#2e3139",
    "btn_pressed": "#1b1d22",
    "danger_bg": "#2a1618",
    "danger_border": "#6b2228",
    "danger_fg": "#fca5a5",
    "danger_hover": "#3f1c20",
    "warn_border": "#b7791f",
    "warn_fg": "#f6ad55",
    "selection_bg": "#2d333b",
    "selection_fg": "#ffffff",
    "header_bg": "#18191d",
    "scroll_handle": "#343740",
    "scroll_handle_hover": "#484c58",
}

_LIGHT_TOKENS = {
    "bg": "#f4f5f7",
    "titlebar": "#ffffff",
    "surface": "#f8f9fa",
    "card": "#ffffff",
    "card_elev": "#f1f3f4",
    "input": "#f8f9fa",
    "border": "#dadce0",
    "border_subtle": "#e8eaed",
    "text": "#1f1f1f",
    "text_muted": "#5f6368",
    "text_dim": "#80868b",
    "accent": "#0f766e",
    "accent_soft": "#e6f4f1",
    "accent_border": "#99d5c9",
    "pill_active_bg": "#1f1f1f",
    "pill_active_fg": "#ffffff",
    "pill_active_hover": "#33363b",
    "btn_bg": "#f1f3f4",
    "btn_hover": "#e8eaed",
    "btn_pressed": "#dadce0",
    "danger_bg": "#fef2f2",
    "danger_border": "#fca5a5",
    "danger_fg": "#b91c1c",
    "danger_hover": "#fee2e2",
    "warn_border": "#d97706",
    "warn_fg": "#b45309",
    "selection_bg": "#e0f2fe",
    "selection_fg": "#111827",
    "header_bg": "#f1f3f4",
    "scroll_handle": "#cbd5e1",
    "scroll_handle_hover": "#94a3b8",
}


def _build_stylesheet(t: dict[str, str], scale: float = 1.0, is_light: bool = False) -> str:
    s = max(0.8, min(1.2, float(scale)))
    suffix = "dark" if is_light else "light"
    assets_dir = get_assets_dir()
    up_svg = (assets_dir / f"chevron-up-{suffix}.svg").as_posix()
    down_svg = (assets_dir / f"chevron-down-{suffix}.svg").as_posix()
    check_svg = (assets_dir / f"check-{'light' if is_light else 'dark'}.svg").as_posix()

    def pt(val: float) -> str:
        return f"{val * s:.1f}pt"

    def px(val: float) -> str:
        return f"{max(1, round(val * s))}px"

    crit_border = "#d97706" if is_light else "#eab308"
    crit_fg = "#b45309" if is_light else "#facc15"
    fumble_border = "#dc2626" if is_light else "#ef4444"
    fumble_fg = "#dc2626" if is_light else "#f87171"
    spell_slot_level_qss = "".join(
        f"""
QPushButton#SpellSlotPip[spell_level="{lv}"] {{
    background-color: transparent;
    border: 1.5px solid {fg};
    color: {fg};
}}
QPushButton#SpellSlotPip[spell_level="{lv}"][available="true"] {{
    background-color: {fg};
    border-color: {fg};
    color: #111214;
}}
QPushButton#SpellSlotPip[spell_level="{lv}"][available="true"]:hover {{
    background-color: #ffffff;
    border-color: {fg};
    color: #111214;
}}
QPushButton#SpellSlotPip[spell_level="{lv}"][available="false"]:hover {{
    background-color: {bg};
    border-color: #ffffff;
}}
"""
        for lv in ("1", "2", "3", "4", "5", "6", "7", "8", "9")
        for fg, bg in (SPELL_LEVEL_COLORS[lv],)
    )

    return f"""
QMainWindow, QWidget, QDialog {{
    background-color: {t["surface"]};
    color: {t["text"]};
    font-family: "Inter", "Google Sans", "Noto Sans", "Segoe UI", sans-serif;
    font-size: {pt(11.0)};
}}
QMainWindow {{
    background-color: {t["bg"]};
}}
QLabel {{
    background-color: transparent;
}}
QMenuBar {{
    background-color: {t["titlebar"]};
    border: none;
}}
QMenu {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(10)};
    padding: {px(4)};
}}
QMenu::item {{
    padding: {px(7)} {px(16)};
    border-radius: {px(7)};
}}
QMenu::item:selected {{
    background-color: {t["btn_hover"]};
}}

/* Compact In-App Header Bar (OS provides native window buttons) */
QFrame#WindowTitleBar {{
    background-color: {t["titlebar"]};
    border-bottom: 1px solid {t["border_subtle"]};
}}
QLabel#WindowTitleText {{
    font-size: {pt(11.5)};
    font-weight: 700;
    color: {t["text"]};
    background: transparent;
}}
QLabel#WindowBreadcrumb {{
    font-size: {pt(9.8)};
    color: {t["text_muted"]};
    background: transparent;
}}
QPushButton#ThemeToggleBtn {{
    background-color: {t["btn_bg"]};
    border: 1px solid {t["border"]};
    border-radius: {px(13)};
    color: {t["text"]};
    min-width: {px(26)};
    max-width: {px(26)};
    min-height: {px(26)};
    max-height: {px(26)};
    padding: 0px;
    font-size: {pt(11.0)};
    font-weight: 700;
}}
QPushButton#ThemeToggleBtn:hover {{
    background-color: {t["btn_hover"]};
    border-color: {t["accent"]};
}}
QComboBox#ScaleStageCombo {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border"]};
    border-radius: {px(11)};
    color: {t["text"]};
    font-size: {pt(9.0)};
    font-weight: 600;
    padding: {px(2)} {px(22)} {px(2)} {px(9)};
    min-height: {px(22)};
}}
QComboBox#ScaleStageCombo:hover {{
    border-color: {t["accent"]};
}}
QPushButton#KdeWinBtn {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    margin: 0px;
    color: {t["text_muted"]};
    min-width: {px(40)};
    max-width: {px(40)};
    min-height: {px(34)};
    max-height: {px(56)};
    padding: 0px;
}}
QPushButton#KdeWinBtn:hover {{
    background-color: {t["btn_hover"]};
    color: {t["text"]};
}}
QPushButton#KdeCloseBtn {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    margin: 0px;
    color: {t["text_muted"]};
    min-width: {px(40)};
    max-width: {px(40)};
    min-height: {px(34)};
    max-height: {px(56)};
    padding: 0px;
}}
QPushButton#KdeCloseBtn:hover {{
    background-color: #da4453;
    color: #ffffff;
}}

/* Top Nav & Sub Nav Bars */
QFrame#TopNavBar, QFrame#HubTabBar {{
    background-color: {t["titlebar"]};
    border-bottom: 1px solid {t["border_subtle"]};
}}
QFrame#SubBar {{
    background-color: {t["titlebar"]};
    border-bottom: 1px solid {t["border_subtle"]};
}}

/* Cards & Panels */
QFrame#SidebarCard, QFrame#ChoiceCard, QFrame#OverviewHeroCard, QFrame#ProfSummaryCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(14)};
}}
QFrame#SelectedBanner {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(10)};
    padding: {px(6)} {px(10)};
}}
QFrame#SelectedBanner[selected="true"] {{
    background-color: {t["accent_soft"]};
    border: 1.5px solid {t["accent_border"]};
}}
QFrame#CharCard {{
    background-color: {t["card"]};
    border: 2px solid {t["border"]};
    border-radius: {px(14)};
}}
QFrame#CharCard:hover {{
    border-color: {t["accent"]};
}}
QWidget#CharCardBody {{
    background-color: transparent;
    border: none;
}}
QFrame#ChoiceCardPending {{
    background-color: {t["card"]};
    border: 1.5px solid {t["warn_border"]};
    border-radius: {px(14)};
}}
QFrame#ChoicePickerPanel {{
    background-color: {t["card_elev"]};
    border: 1.5px solid {t["accent_border"]};
    border-radius: {px(10)};
}}
QFrame#StatPillBox {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border_subtle"]};
    border-radius: {px(9)};
}}
QFrame#PlayVitalPill {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border_subtle"]};
    border-radius: {px(9)};
}}
QPushButton#NewCharDashedCard {{
    background-color: {t["card"]};
    border: 2px dashed {t["border"]};
    border-radius: {px(14)};
    color: {t["text_muted"]};
    padding: {px(18)};
    font-size: {pt(11.5)};
}}
QPushButton#NewCharDashedCard:hover {{
    border-color: {t["accent"]};
    color: {t["text"]};
    background-color: {t["card_elev"]};
}}
QPushButton#CharPortraitBtn {{
    background-color: {t["card_elev"]};
    border: none;
    border-top-left-radius: {px(12)};
    border-top-right-radius: {px(12)};
    border-bottom-left-radius: 0px;
    border-bottom-right-radius: 0px;
    color: {t["accent"]};
    font-size: {pt(28.0)};
    font-weight: 800;
    padding: 0px;
}}
QPushButton#CharPortraitBtn:hover {{
    background-color: {t["btn_hover"]};
}}
QPushButton#OverviewCard {{
    text-align: left;
    padding: {px(16)};
    border-radius: {px(14)};
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    color: {t["text"]};
    font-size: {pt(10.8)};
    font-weight: 500;
}}
QPushButton#OverviewCard:hover {{
    border-color: {t["accent"]};
    background-color: {t["card_elev"]};
}}
QPushButton#RailPortraitBtn {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border"]};
    border-radius: {px(12)};
    color: {t["accent"]};
    font-weight: 700;
    padding: 0px;
}}
QPushButton#RailPortraitBtn:hover {{
    border-color: {t["accent"]};
}}

/* Group Boxes */
QGroupBox {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(14)};
    margin-top: {px(13)};
    padding-top: {px(15)};
    font-weight: 600;
    color: {t["text"]};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: {px(12)};
    padding: 0 {px(6)};
    color: {t["text_muted"]};
}}

/* Inputs, Lists, Tables */
QLineEdit, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
    background-color: {t["input"]};
    border: 1px solid {t["border"]};
    border-radius: {px(9)};
    padding: {px(6)} {px(11)};
    color: {t["text"]};
    selection-background-color: {t["selection_bg"]};
    selection-color: {t["selection_fg"]};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border-color: {t["accent"]};
}}
QTableWidget {{
    padding: 0px;
    gridline-color: {t["border_subtle"]};
    alternate-background-color: {t["card_elev"]};
}}
QRadioButton, QCheckBox {{
    spacing: {px(8)};
    background-color: transparent;
}}
QRadioButton::indicator {{
    width: {px(16)};
    height: {px(16)};
    border-radius: {px(9)};
    border: 1.5px solid {t["text_dim"]};
    background-color: {t["input"]};
}}
QRadioButton::indicator:hover {{
    border-color: {t["accent"]};
}}
QRadioButton::indicator:checked {{
    border: 1.5px solid {t["accent"]};
    background-color: qradialgradient(
        cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5,
        stop: 0 {t["accent"]},
        stop: 0.44 {t["accent"]},
        stop: 0.48 {t["input"]},
        stop: 1 {t["input"]}
    );
}}
QCheckBox::indicator {{
    width: {px(15)};
    height: {px(15)};
    border-radius: {px(4)};
    border: 1.5px solid {t["text_dim"]};
    background-color: {t["input"]};
}}
QCheckBox::indicator:hover {{
    border-color: {t["accent"]};
}}
QCheckBox::indicator:checked {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    image: url("{check_svg}");
}}
QSpinBox[buttonSymbols="0"] {{
    padding: {px(4)} {px(22)} {px(4)} 0px;
    min-height: {px(26)};
}}
QSpinBox[buttonSymbols="0"]::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: {px(18)};
    border: none;
    border-left: 1px solid {t["border_subtle"]};
    border-top-right-radius: {px(8)};
    background-color: transparent;
}}
QSpinBox[buttonSymbols="0"]::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: {px(18)};
    border: none;
    border-left: 1px solid {t["border_subtle"]};
    border-bottom-right-radius: {px(8)};
    background-color: transparent;
}}
QSpinBox[buttonSymbols="0"]::up-button:hover, QSpinBox[buttonSymbols="0"]::down-button:hover {{
    background-color: {t["btn_hover"]};
}}
QSpinBox[buttonSymbols="0"]::up-arrow {{
    image: url("{up_svg}");
    width: {px(9)};
    height: {px(6)};
}}
QSpinBox[buttonSymbols="0"]::down-arrow {{
    image: url("{down_svg}");
    width: {px(9)};
    height: {px(6)};
}}
QSpinBox#StepperSpin {{
    padding: {px(2)} {px(4)};
    min-height: {px(26)};
}}
QSpinBox#StepperSpin::up-button, QSpinBox#StepperSpin::down-button {{
    subcontrol-origin: border;
    width: 0px;
    height: 0px;
    border: none;
}}
QSpinBox QLineEdit {{
    border: none;
    padding: 0px;
    background: transparent;
}}
QComboBox {{
    combobox-popup: 0;
    padding-right: {px(26)};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: {px(24)};
}}
QComboBox::down-arrow {{
    image: url("{down_svg}");
    width: {px(10)};
    height: {px(6)};
}}
QComboBox QAbstractItemView {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(8)};
    padding: {px(4)};
    outline: 0;
    selection-background-color: {t["btn_hover"]};
    selection-color: {t["text"]};
}}
QComboBox QAbstractItemView::item {{
    min-height: {px(24)};
    padding: {px(4)} {px(8)};
}}

/* Buttons (Chubby Google Material Pill style) */
QPushButton {{
    background-color: {t["btn_bg"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: {px(16)};
    padding: {px(7)} {px(15)};
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {t["btn_hover"]};
    border-color: {t["text_dim"]};
}}
QPushButton:pressed {{
    background-color: {t["btn_pressed"]};
}}
QPushButton#PrimaryBtn {{
    background-color: {t["pill_active_bg"]};
    border: 1px solid {t["pill_active_bg"]};
    color: {t["pill_active_fg"]};
}}
QPushButton#PrimaryBtn:hover {{
    background-color: {t["pill_active_hover"]};
    border-color: {t["pill_active_hover"]};
}}
QPushButton#DangerBtn, QPushButton#TrashBtn {{
    background-color: {t["danger_bg"]};
    border: 1px solid {t["danger_border"]};
    color: {t["danger_fg"]};
}}
QPushButton#DangerBtn:hover, QPushButton#TrashBtn:hover {{
    background-color: {t["danger_hover"]};
    border-color: #ef4444;
}}
QPushButton#TrashBtn {{
    padding: {px(4)};
    border-radius: {px(10)};
    min-width: {px(32)};
    max-width: {px(32)};
    min-height: {px(30)};
    max-height: {px(30)};
}}
QPushButton#IconActionBtn {{
    background-color: {t["btn_bg"]};
    border: 1px solid {t["border"]};
    color: {t["text"]};
    padding: {px(4)};
    border-radius: {px(10)};
    min-width: {px(32)};
    max-width: {px(32)};
    min-height: {px(30)};
    max-height: {px(30)};
}}
QPushButton#IconActionBtn:hover {{
    background-color: {t["btn_hover"]};
    border-color: {t["accent"]};
}}
QPushButton#IconActionBtn:pressed {{
    background-color: {t["btn_pressed"]};
}}
QPushButton#IconActionBtn:disabled, QPushButton#TrashBtn:disabled {{
    opacity: 0.45;
}}
QProgressBar#HpBar {{
    background-color: {t["input"]};
    border: 1px solid {t["border"]};
    border-radius: {px(6)};
    min-height: {px(10)};
    max-height: {px(10)};
    text-align: center;
}}
QProgressBar#HpBar::chunk {{
    border-radius: {px(5)};
    background-color: {t["accent"]};
}}
QProgressBar#HpBar[hp_state="mid"]::chunk {{
    background-color: #f59e0b;
}}
QProgressBar#HpBar[hp_state="low"]::chunk {{
    background-color: #ef4444;
}}
QPushButton#CompactCardBtn, QPushButton[compact="true"] {{
    padding: {px(4)} {px(9)};
    border-radius: {px(10)};
    font-size: {pt(9.5)};
}}
QTableWidget QPushButton#CompactCardBtn {{
    min-width: {px(24)};
    padding: {px(2)} {px(7)};
    border-radius: {px(7)};
    font-size: {pt(9.0)};
    min-height: {px(20)};
    max-height: {px(24)};
}}
QSpinBox#HpAmountSpin {{
    min-height: {px(30)};
    font-size: {pt(11.5)};
    font-weight: 700;
}}
QPushButton[hp_btn="true"] {{
    min-width: {px(28)};
    padding: {px(5)} {px(8)};
    border-radius: {px(14)};
    font-size: {pt(10.0)};
    font-weight: 700;
    min-height: {px(28)};
}}
QPushButton#HpQuickBtn {{
    min-width: {px(58)};
    padding: {px(4)} {px(14)};
    border-radius: {px(12)};
    font-size: {pt(9.5)};
    font-weight: 700;
    min-height: {px(28)};
    max-height: {px(30)};
}}
QPushButton#TableStepperBtn {{
    padding: 0px;
    font-size: {pt(11.0)};
    font-weight: bold;
    border-radius: {px(10)};
    min-width: {px(21)};
    max-width: {px(21)};
    min-height: {px(21)};
    max-height: {px(21)};
}}
QPushButton#TableStepperBtn:disabled {{
    color: {t["text_dim"]};
    border-color: {t["border_subtle"]};
    background-color: {t["surface"]};
}}
QPushButton#StepperBtn {{
    padding: 0px;
    font-size: {pt(13.0)};
    font-weight: bold;
    border-radius: {px(13)};
    min-width: {px(26)};
    max-width: {px(26)};
    min-height: {px(26)};
    max-height: {px(26)};
}}
QPushButton#StepperBtn:disabled {{
    color: {t["text_dim"]};
    border-color: {t["border_subtle"]};
    background-color: {t["surface"]};
}}
QPushButton#NavTabBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t["text_muted"]};
    padding: {px(6)} {px(15)};
    border-radius: {px(16)};
    font-weight: 500;
}}
QPushButton#NavTabBtn:hover {{
    color: {t["text"]};
    background-color: {t["btn_bg"]};
}}
QPushButton#NavTabBtn[active="true"] {{
    background-color: {t["pill_active_bg"]};
    color: {t["pill_active_fg"]};
    border-color: {t["pill_active_bg"]};
    font-weight: 600;
}}
QPushButton#FavBtn {{
    background: transparent;
    border: none;
    font-size: {pt(14.5)};
    padding: 0px;
    color: {t["text_dim"]};
}}
QPushButton#FavBtn[fav="true"] {{
    color: #f59e0b;
}}
QPushButton#IconMenuBtn {{
    background-color: {t["btn_bg"]};
    border: 1px solid {t["border"]};
    border-radius: {px(15)};
    min-width: {px(32)};
    max-width: {px(32)};
    min-height: {px(30)};
    max-height: {px(30)};
    padding: 0px;
}}
QPushButton#IconMenuBtn:hover {{
    background-color: {t["btn_hover"]};
    border-color: {t["accent"]};
}}
QPushButton#SaveStatusBtn {{
    background-color: {t["card_elev"]};
    color: {t["text_muted"]};
    border: 1px solid {t["border"]};
    border-radius: {px(16)};
    padding: {px(6)} {px(15)};
    font-weight: 700;
}}
QPushButton#SaveStatusBtn[save_state="unsaved"] {{
    background-color: {t["pill_active_bg"]};
    color: {t["pill_active_fg"]};
    border: 1.5px solid {t["warn_border"]};
}}
QPushButton#SaveStatusBtn[save_state="unsaved"]:hover {{
    background-color: {t["pill_active_hover"]};
}}
QPushButton#SaveStatusBtn[save_state="saved"] {{
    background-color: {t["accent_soft"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
}}
QPushButton#SaveStatusBtn[save_state="saved"]:hover {{
    background-color: {t["btn_hover"]};
}}
QPushButton#SaveStatusBtn[save_state="saved_flash"] {{
    background-color: {t["accent"]};
    color: {t["pill_active_fg"]};
    border: 1px solid {t["accent"]};
}}
QFrame#SplitBtnGroup {{
    background-color: {t["btn_bg"]};
    border: 1px solid {t["border"]};
    border-radius: {px(16)};
}}
QFrame#SplitBtnGroup:hover {{
    border-color: {t["text_dim"]};
}}
QPushButton#SplitBtnMain {{
    background-color: transparent;
    border: none;
    border-top-left-radius: {px(15)};
    border-bottom-left-radius: {px(15)};
    border-top-right-radius: 0px;
    border-bottom-right-radius: 0px;
    padding: {px(6)} {px(12)};
    font-weight: 600;
}}
QPushButton#SplitBtnMain:hover {{
    background-color: {t["btn_hover"]};
}}
QPushButton#SplitBtnArrow {{
    background-color: transparent;
    border: none;
    border-left: 1px solid {t["border"]};
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
    border-top-right-radius: {px(15)};
    border-bottom-right-radius: {px(15)};
    min-width: {px(28)};
    max-width: {px(28)};
    min-height: {px(28)};
    padding: 0px;
}}
QPushButton#SplitBtnArrow:hover {{
    background-color: {t["btn_hover"]};
}}

/* Headers & Table Items */
QHeaderView::section {{
    background-color: {t["header_bg"]};
    color: {t["text_muted"]};
    border: none;
    border-bottom: 1px solid {t["border_subtle"]};
    padding: {px(4)} {px(9)};
    font-weight: 600;
}}
QTableWidget::item {{
    padding: 0px {px(8)};
}}
QTableWidget#CompactScoreTable::item {{
    padding: 0px {px(4)};
}}
QTableWidget#CompactScoreTable QHeaderView::section {{
    padding: {px(3)} {px(4)};
}}
QListWidget::item {{
    padding: {px(4)} {px(8)};
    border-radius: {px(6)};
}}
QListWidget::item:hover {{
    background-color: {t["card_elev"]};
}}
QTableWidget::item:selected,
QTableWidget::item:selected:!active,
QListWidget::item:selected,
QListWidget::item:selected:!active {{
    background-color: {t["accent_soft"]};
    color: {t["text"]};
    border-left: 3px solid {t["accent"]};
}}
QScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: {px(9)};
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    border-radius: {px(4)};
    min-height: {px(28)};
}}
QScrollBar::handle:vertical:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: {px(9)};
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t["scroll_handle"]};
    border-radius: {px(4)};
    min-width: {px(28)};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* Semantic Typography Labels */
QLabel#StatValue {{
    font-size: {pt(16.5)};
    font-weight: 700;
    color: {t["accent"]};
    background: transparent;
}}
QLabel#OverviewBigMod {{
    font-size: {pt(15.0)};
    font-weight: 700;
    color: {t["accent"]};
    background: transparent;
}}
QLabel#OverviewSubStat {{
    font-size: {pt(8.8)};
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#StatLabel {{
    font-size: {pt(9.2)};
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#PlayVitalLabel {{
    font-size: {pt(9.2)};
    font-weight: 600;
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#PlayVitalValue {{
    font-size: {pt(19.5)};
    font-weight: 800;
    color: {t["accent"]};
    background: transparent;
}}
QLabel#CharTitle, QLabel#TitleText {{
    font-size: {pt(13.5)};
    font-weight: 700;
    color: {t["text"]};
    background: transparent;
}}
QLabel#CharSubtitle, QLabel#AccentText {{
    font-size: {pt(10.2)};
    font-weight: 600;
    color: {t["accent"]};
    background: transparent;
}}
QLabel#TempHpText {{
    font-size: {pt(10.2)};
    font-weight: 700;
    color: {"#0284c7" if is_light else "#38bdf8"};
    background: transparent;
}}
QLabel#MutedText {{
    font-size: {pt(9.2)};
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#MonoDimText {{
    font-size: {pt(9.0)};
    color: {t["text_dim"]};
    font-family: monospace;
    background: transparent;
}}
QLabel#WarnText {{
    font-size: {pt(9.2)};
    font-weight: 600;
    color: {t["warn_fg"]};
    background: transparent;
}}
QLabel#SectionHeading {{
    font-weight: 600;
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#FolderChip {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border"]};
    border-radius: {px(9)};
    padding: {px(5)} {px(11)};
    color: {t["text_muted"]};
    font-family: monospace;
    font-size: {pt(9.2)};
}}
QLabel#RulesetPill {{
    background-color: {t["accent_soft"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(11)};
    padding: {px(2)} {px(10)};
    font-size: {pt(9.0)};
    font-weight: 700;
}}
QLabel#CampaignPill {{
    background-color: {t["card_elev"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: {px(10)};
    padding: {px(2)} {px(8)};
    font-size: {pt(8.2)};
    font-weight: 600;
}}
QLabel#SaveStatusPill {{
    background-color: {t["card_elev"]};
    color: {t["text_muted"]};
    border: 1px solid {t["border"]};
    border-radius: {px(11)};
    padding: {px(3)} {px(10)};
    font-size: {pt(9.0)};
    font-weight: 600;
}}
QLabel#SaveStatusPill[status="saved"] {{
    background-color: {t["accent_soft"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
}}
QLabel#SaveStatusPill[status="saved_flash"] {{
    background-color: {t["accent"]};
    color: {t["pill_active_fg"]};
    border: 1px solid {t["accent"]};
    font-weight: 700;
}}
QLabel#SaveStatusPill[status="unsaved"] {{
    background-color: {t["card_elev"]};
    color: {t["warn_fg"]};
    border: 1px solid {t["warn_border"]};
}}
QLabel#PortraitFrame {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border"]};
    border-radius: {px(12)};
    color: {t["accent"]};
    font-weight: 700;
}}
QLabel#CreateCharPortraitBox {{
    background-color: {t["card_elev"]};
    border: 2px dashed {t["border"]};
    border-radius: {px(14)};
    color: {t["text_muted"]};
    font-weight: 600;
}}
QLabel#CreateCharPortraitBox:hover {{
    border-color: {t["accent"]};
    color: {t["text"]};
}}
QLabel#RulesetSliderLabel {{
    font-size: {pt(10.5)};
    font-weight: 600;
    color: {t["text_muted"]};
    padding: {px(2)} {px(6)};
}}
QLabel#RulesetSliderLabel[active="true"] {{
    color: {t["accent"]};
    font-weight: 700;
}}
QSplitter::handle {{
    background-color: {t["border_subtle"]};
    width: 1px;
    height: 1px;
}}

/* D&D Beyond-Style Playing Tab */
QFrame#PlayVitalsCard, QFrame#PlayAbilityCard {{
    background-color: {t["card"]};
    border: 1px solid {t["border"]};
    border-radius: {px(12)};
}}
QFrame#ConcentrationBanner {{
    background-color: {t["accent_soft"]};
    border: 1.5px solid {t["accent_border"]};
    border-radius: {px(10)};
}}
QFrame#WildShapeBanner {{
    background-color: {t["accent_soft"]};
    border: 1.5px solid {t["accent"]};
    border-radius: {px(10)};
}}
QFrame#BuffsBanner {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(10)};
}}
QPushButton#PlayRollBtn {{
    background-color: {t["card_elev"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(10)};
    padding: {px(3)} {px(8)};
    font-weight: 700;
    min-height: {px(24)};
}}
QPushButton#PlayRollBtn:hover {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
}}
QPushButton#PlayVitalRollBtn {{
    background-color: {t["card_elev"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(9)};
    padding: {px(2)} {px(8)};
    font-size: {pt(15.0)};
    font-weight: 800;
    min-height: {px(28)};
}}
QPushButton#PlayVitalRollBtn:hover {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
}}
QPushButton#DeathSaveBox {{
    background-color: {t["input"]};
    color: rgba(154, 160, 166, 0.55);
    border: 1.5px solid {t["border"]};
    border-radius: {px(5)};
    min-width: {px(24)};
    max-width: {px(24)};
    min-height: {px(24)};
    max-height: {px(24)};
    padding: 0px;
    font-size: {pt(11.0)};
    font-weight: 700;
}}
QPushButton#DeathSaveBox:hover {{
    border-color: {t["accent"]};
    color: {t["text_muted"]};
}}
QPushButton#DeathSaveBox:checked {{
    background-color: #22c55e;
    border-color: #16a34a;
    color: #000000;
}}
QPushButton#DeathSaveBox[ds_kind="fail"]:checked {{
    background-color: #ef4444;
    border-color: #dc2626;
    color: #000000;
}}
QPushButton#PlayTableRollBtn {{
    background-color: {t["card_elev"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(6)};
    padding: {px(1)} {px(6)};
    font-size: {pt(9.0)};
    font-weight: 700;
    min-width: {px(24)};
    min-height: {px(20)};
    max-height: {px(22)};
}}
QPushButton#PlayTableRollBtn:hover {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
}}
QPushButton#PlayTableDmgBtn {{
    background-color: {t["btn_bg"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: {px(6)};
    padding: {px(1)} {px(6)};
    font-size: {pt(9.0)};
    font-weight: 600;
    min-width: {px(24)};
    min-height: {px(20)};
    max-height: {px(22)};
}}
QPushButton#PlayTableDmgBtn:hover {{
    background-color: {t["btn_hover"]};
    border-color: {t["accent"]};
}}
QPushButton#PlaySkillRollBtn {{
    background-color: {t["card_elev"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(7)};
    padding: {px(1)} {px(5)};
    font-size: {pt(9.5)};
    font-weight: 700;
    min-height: {px(18)};
    max-height: {px(21)};
}}
QPushButton#PlaySkillRollBtn:hover {{
    background-color: {t["accent_soft"]};
    border-color: {t["accent"]};
}}
QPushButton#SpellSlotPip {{
    background-color: {t["input"]};
    border: 1.5px solid {t["border"]};
    border-radius: {px(4)};
    min-width: {px(18)};
    max-width: {px(18)};
    min-height: {px(18)};
    max-height: {px(18)};
    padding: 0px;
    font-size: {pt(8.0)};
    font-weight: 700;
    color: {t["text_dim"]};
}}
QPushButton#SpellSlotPip[available="true"] {{
    background-color: {t["accent"]};
    border-color: {t["accent"]};
    color: {t["pill_active_fg"]};
}}
QPushButton#SpellSlotPip[available="true"]:hover {{
    background-color: {t["pill_active_hover"]};
}}
QPushButton#SpellSlotPip[available="false"]:hover {{
    border-color: {t["accent"]};
}}
QFrame#SpellSlotGroup {{
    background-color: {t["card_elev"]};
    border: 1px solid {t["border_subtle"]};
    border-radius: {px(7)};
}}{spell_slot_level_qss}
QFrame#RollPopupCard {{
    background-color: {t["card"]};
    border: 2px solid {t["accent"]};
    border-radius: {px(14)};
}}
QFrame#RollPopupCard[nat="crit"] {{
    border-color: {crit_border};
}}
QFrame#RollPopupCard[nat="fumble"] {{
    border-color: {fumble_border};
}}
QLabel#RollPopupTotal {{
    font-size: {pt(21.0)};
    font-weight: 800;
    color: {t["accent"]};
    background: transparent;
}}
QLabel#RollPopupTotal[nat="crit"] {{
    color: {crit_fg};
}}
QLabel#RollPopupTotal[nat="fumble"] {{
    color: {fumble_fg};
}}
QLabel#RollPopupExpr {{
    color: {t["accent"]};
    font-weight: 600;
    background: transparent;
}}
QLabel#RollPopupExpr[nat="crit"] {{
    color: {crit_fg};
}}
QLabel#RollPopupExpr[nat="fumble"] {{
    color: {fumble_fg};
}}
QPushButton#CastSpellBtn {{
    background-color: {t["accent_soft"]};
    color: {t["accent"]};
    border: 1px solid {t["accent_border"]};
    border-radius: {px(7)};
    padding: {px(1)} {px(7)};
    font-size: {pt(9.0)};
    font-weight: 700;
    min-width: {px(28)};
    min-height: {px(20)};
    max-height: {px(22)};
}}
QPushButton#CastSpellBtn:hover {{
    background-color: {t["accent"]};
    color: {t["pill_active_fg"]};
}}
QPushButton#CastSpellBtn:disabled {{
    color: {t["text_dim"]};
    border-color: {t["border_subtle"]};
    background-color: {t["surface"]};
}}
QPushButton#ConditionChip {{
    background-color: {t["card_elev"]};
    color: {t["warn_fg"]};
    border: 1px solid {t["warn_border"]};
    border-radius: {px(11)};
    padding: {px(2)} {px(9)};
    font-size: {pt(9.0)};
    font-weight: 600;
}}
QPushButton#ConditionChip:hover {{
    background-color: {t["danger_bg"]};
    border-color: {t["danger_border"]};
    color: {t["danger_fg"]};
}}
"""


DARK_STYLESHEET = _build_stylesheet(_DARK_TOKENS, 1.0, is_light=False)
LIGHT_STYLESHEET = _build_stylesheet(_LIGHT_TOKENS, 1.0, is_light=True)


@functools.lru_cache(maxsize=32)
def _cached_stylesheet(is_light: bool, scale_pct: int) -> str:
    tokens = _LIGHT_TOKENS if is_light else _DARK_TOKENS
    return _build_stylesheet(tokens, scale_pct / 100.0, is_light=is_light)


def get_stylesheet(theme: str = "dark", scale: float = 1.0) -> str:
    is_light = str(theme).lower() == "light"
    snapped = snap_ui_scale(scale)
    scale_pct = round(snapped * 100)
    return _cached_stylesheet(is_light, scale_pct)
