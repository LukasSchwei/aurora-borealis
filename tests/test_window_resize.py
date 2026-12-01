"""Tests for frameless MainWindow resizing, minimum size constraints, and edge grips."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from aurora_borealis.config import AppConfig
from aurora_borealis.loader import ContentRepository
from aurora_borealis.ui.main_window import MainWindow


class WindowResizeTests(unittest.TestCase):
    app: QApplication

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _make_window(self, root: Path) -> MainWindow:
        cfg = AppConfig(characters_dir=str(root / "chars"))
        win = MainWindow(
            ContentRepository(),
            root,
            custom_dir=root / "custom",
            templates_dir=root / "tpl",
            config=cfg,
            config_path=root / "cfg.json",
            auto_sync=False,
        )
        return win

    def _drag_grip(self, grip, start_global: QPoint, delta: QPoint) -> None:
        local = QPointF(1, 1)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local,
            QPointF(start_global),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            local + QPointF(delta),
            QPointF(start_global + delta),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            local + QPointF(delta),
            QPointF(start_global + delta),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        grip.mousePressEvent(press)
        grip.mouseMoveEvent(move)
        grip.mouseReleaseEvent(release)

    def test_main_window_minimum_size_and_grips(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_window(Path(td))
            try:
                win.show()
                self.app.processEvents()

                self.assertLessEqual(win.minimumSize().width(), 800)
                self.assertLessEqual(win.minimumSize().height(), 600)
                self.assertLessEqual(win.minimumSizeHint().width(), 800)
                self.assertLessEqual(win.minimumSizeHint().height(), 600)

                win.resize(900, 620)
                self.app.processEvents()
                self.assertEqual(win.size(), QSize(900, 620))

                expected_cursors = {
                    Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor,
                    Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
                    Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor,
                    Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
                    Qt.Edge.LeftEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeFDiagCursor,
                    Qt.Edge.RightEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeFDiagCursor,
                    Qt.Edge.RightEdge | Qt.Edge.TopEdge: Qt.CursorShape.SizeBDiagCursor,
                    Qt.Edge.LeftEdge | Qt.Edge.BottomEdge: Qt.CursorShape.SizeBDiagCursor,
                }
                self.assertEqual(set(win._resize_grips.keys()), set(expected_cursors.keys()))
                for edge, cursor in expected_cursors.items():
                    grip = win._resize_grips[edge]
                    self.assertEqual(grip.cursor().shape(), cursor)
                    self.assertTrue(grip.isVisible())

                win.showMaximized()
                self.app.processEvents()
                for grip in win._resize_grips.values():
                    self.assertFalse(grip.isVisible())

                win.showNormal()
                self.app.processEvents()
                for grip in win._resize_grips.values():
                    self.assertTrue(grip.isVisible())
            finally:
                win._dirty = False
                win.close()

    def test_resize_grips_drag_and_clamp_edges(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            win = self._make_window(Path(td))
            try:
                win.setGeometry(120, 100, 1100, 760)
                win.show()
                self.app.processEvents()

                with mock.patch("aurora_borealis.ui.widgets.title_bar.is_windows", return_value=True):
                    # Right edge shrink
                    self._drag_grip(win._resize_grips[Qt.Edge.RightEdge], QPoint(1220, 400), QPoint(-150, 0))
                    self.assertEqual(win.width(), 950)
                    self.assertEqual(win.x(), 120)

                    # Bottom edge grow
                    self._drag_grip(win._resize_grips[Qt.Edge.BottomEdge], QPoint(500, 860), QPoint(0, 60))
                    self.assertEqual(win.height(), 820)
                    self.assertEqual(win.y(), 100)

                    # Left edge move right (shrinks width, keeps right edge fixed)
                    right_before = win.geometry().right()
                    self._drag_grip(win._resize_grips[Qt.Edge.LeftEdge], QPoint(120, 400), QPoint(100, 0))
                    self.assertEqual(win.x(), 220)
                    self.assertEqual(win.geometry().right(), right_before)

                    # Top edge move down (shrinks height, keeps bottom edge fixed)
                    bottom_before = win.geometry().bottom()
                    self._drag_grip(win._resize_grips[Qt.Edge.TopEdge], QPoint(500, 100), QPoint(0, 80))
                    self.assertEqual(win.y(), 180)
                    self.assertEqual(win.geometry().bottom(), bottom_before)

                    # Bottom-right corner resize clamps cleanly at minimumSize()
                    self._drag_grip(
                        win._resize_grips[Qt.Edge.RightEdge | Qt.Edge.BottomEdge],
                        QPoint(1000, 900),
                        QPoint(-900, -900),
                    )
                    self.assertEqual(win.width(), win.minimumWidth())
                    self.assertEqual(win.height(), win.minimumHeight())
            finally:
                win._dirty = False
                win.close()


if __name__ == "__main__":
    unittest.main()
