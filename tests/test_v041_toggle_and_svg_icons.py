"""Regression tests for custom pill toggle switch and 100% custom SVG icon enforcement."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton, QStyle

from aurora_borealis.loader import ContentRepository
from aurora_borealis.models import CharacterState
from aurora_borealis.ui.dialogs import (
    DuplicateReportDialog,
    NewCharacterDialog,
    RuleOverridesDialog,
    RulesetToggleSwitch,
)
from aurora_borealis.ui.homebrew_editor import HomebrewEditorDialog
from aurora_borealis.ui.icons import (
    AuroraProxyStyle,
    install_aurora_proxy_style,
    set_aurora_proxy_theme,
    svg_icon,
    svg_pixmap,
)


class V041ToggleAndSvgIconsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        install_aurora_proxy_style(cls.app, "dark")

    def test_01_all_custom_svg_icons_exist_and_render(self) -> None:
        expected = (
            "x",
            "save",
            "info",
            "help-circle",
            "x-circle",
            "folder",
            "file",
            "chevron-up",
            "chevron-down",
            "chevron-left",
            "chevron-right",
            "check",
            "menu",
            "filter",
            "plus",
            "minus",
            "refresh",
            "trash",
            "warning",
            "settings",
        )
        for name in expected:
            pix = svg_pixmap(name, "#eef0f3", 18)
            self.assertFalse(pix.isNull(), f"svg_pixmap failed for {name}")
            ic = svg_icon(name, "#eef0f3", 18)
            self.assertFalse(ic.isNull(), f"svg_icon failed for {name}")

    def test_02_proxy_style_replaces_all_qt_standard_icons(self) -> None:
        install_aurora_proxy_style(self.app, "dark")
        style = self.app.style()
        self.assertIsInstance(style, AuroraProxyStyle)

        std_pixmaps = (
            QStyle.StandardPixmap.SP_DialogOkButton,
            QStyle.StandardPixmap.SP_DialogCancelButton,
            QStyle.StandardPixmap.SP_DialogSaveButton,
            QStyle.StandardPixmap.SP_DialogCloseButton,
            QStyle.StandardPixmap.SP_DialogOpenButton,
            QStyle.StandardPixmap.SP_DialogResetButton,
            QStyle.StandardPixmap.SP_DialogHelpButton,
            QStyle.StandardPixmap.SP_MessageBoxWarning,
            QStyle.StandardPixmap.SP_MessageBoxInformation,
            QStyle.StandardPixmap.SP_MessageBoxQuestion,
            QStyle.StandardPixmap.SP_MessageBoxCritical,
            QStyle.StandardPixmap.SP_ArrowLeft,
            QStyle.StandardPixmap.SP_ArrowRight,
            QStyle.StandardPixmap.SP_ArrowUp,
            QStyle.StandardPixmap.SP_ArrowDown,
            QStyle.StandardPixmap.SP_DirIcon,
            QStyle.StandardPixmap.SP_FileIcon,
            QStyle.StandardPixmap.SP_TrashIcon,
            QStyle.StandardPixmap.SP_LineEditClearButton,
        )
        for theme in ("dark", "light"):
            set_aurora_proxy_theme(self.app, theme)
            for sp in std_pixmaps:
                ic = style.standardIcon(sp)
                self.assertFalse(ic.isNull(), f"Null standardIcon for {sp} in {theme}")
                px = style.standardPixmap(sp)
                self.assertFalse(px.isNull(), f"Null standardPixmap for {sp} in {theme}")

        set_aurora_proxy_theme(self.app, "dark")

    def test_03_custom_toggle_switch_and_dialog_button_box_svgs(self) -> None:
        dlg = NewCharacterDialog()
        self.assertIsInstance(dlg.sld_ruleset, RulesetToggleSwitch)
        self.assertEqual(dlg.sld_ruleset.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.assertEqual(dlg.selected_ruleset(), "5e")
        self.assertTrue(bool(dlg.lbl_rs_5e.property("active")))
        self.assertFalse(bool(dlg.lbl_rs_55e.property("active")))

        # Click toggle switch -> flips cleanly to 5.5e
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPoint(27, 14),
            QPoint(27, 14),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        dlg.sld_ruleset.mousePressEvent(ev)
        self.assertEqual(dlg.selected_ruleset(), "5.5e")
        self.assertFalse(bool(dlg.lbl_rs_5e.property("active")))
        self.assertTrue(bool(dlg.lbl_rs_55e.property("active")))

        # Renders cleanly in offscreen mode without errors
        dlg.show()
        self.app.processEvents()
        pix = dlg.sld_ruleset.grab()
        self.assertFalse(pix.isNull())

        # Dialog button box uses our custom SVG icons (check & x)
        bb = dlg.findChild(QDialogButtonBox)
        self.assertIsNotNone(bb)
        ok_btn = bb.button(QDialogButtonBox.StandardButton.Ok)
        cancel_btn = bb.button(QDialogButtonBox.StandardButton.Cancel)
        self.assertEqual(ok_btn.property("_aurora_icon_name"), "check")
        self.assertEqual(cancel_btn.property("_aurora_icon_name"), "x")
        self.assertFalse(ok_btn.icon().isNull())
        self.assertFalse(cancel_btn.icon().isNull())
        dlg.close()

        # Verify other QDialogButtonBox dialogs also get custom SVG icons
        ov_dlg = RuleOverridesDialog(CharacterState())
        ov_bb = ov_dlg.findChild(QDialogButtonBox)
        self.assertEqual(ov_bb.button(QDialogButtonBox.StandardButton.Ok).property("_aurora_icon_name"), "check")
        self.assertEqual(ov_bb.button(QDialogButtonBox.StandardButton.Cancel).property("_aurora_icon_name"), "x")
        ov_dlg.close()

        dup_dlg = DuplicateReportDialog([])
        dup_bb = dup_dlg.findChild(QDialogButtonBox)
        self.assertEqual(dup_bb.button(QDialogButtonBox.StandardButton.Close).property("_aurora_icon_name"), "x")
        dup_dlg.close()

        hb_dlg = HomebrewEditorDialog(Path("/tmp/aurora_test_hb"))
        hb_bb = hb_dlg.findChild(QDialogButtonBox)
        self.assertEqual(hb_bb.button(QDialogButtonBox.StandardButton.Save).property("_aurora_icon_name"), "save")
        self.assertEqual(hb_bb.button(QDialogButtonBox.StandardButton.Close).property("_aurora_icon_name"), "x")
        hb_dlg.close()


if __name__ == "__main__":
    unittest.main()
