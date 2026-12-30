"""Phase 040.4b — corner resize QTest via QGraphicsView viewport."""

from __future__ import annotations

import os
import sys
import unittest
from typing import Callable

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds, room_dimensions
from rfatlas.floorplans.layout_builder import create_rect_room, sync_auto_walls
from rfatlas.floorplans.models import Point2D, new_document
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.ui.floor_plan.editor import FloorPlanEditor
from rfatlas.ui.floor_plan.scene_items import ResizeHandle, RoomItem


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _corner_point(bounds: tuple[float, float, float, float], corner: str) -> Point2D:
    x0, y0, x1, y1 = bounds
    table = {
        "nw": Point2D(x0, y1),
        "ne": Point2D(x1, y1),
        "sw": Point2D(x0, y0),
        "se": Point2D(x1, y0),
    }
    return table[corner]


def _opposite(corner: str) -> str:
    return {"se": "nw", "nw": "se", "ne": "sw", "sw": "ne"}[corner]


class FloorPlanCornerResize0404bTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self.editor = FloorPlanEditor()
        self.editor.resize(900, 700)
        self.editor.show()
        doc = new_document(title="Corner resize")
        fl = doc.floors[0]
        fl.rooms.append(create_rect_room(name="R", width_m=4.0, height_m=3.0, floor=fl))
        sync_auto_walls(fl, snap_m=0.25)
        self.editor.load(doc)
        self.rid = fl.rooms[0].room_id
        self.view = self.editor.view
        QApplication.processEvents()

    def _handle(self, corner: str) -> ResizeHandle:
        self.editor.select_object("room", self.rid)
        QApplication.processEvents()
        for item in self.editor.scene.items():
            if isinstance(item, ResizeHandle) and item.corner == corner:
                return item
        raise AssertionError(f"no handle {corner}")

    def _drag_handle(self, corner: str, scene_delta: QPoint) -> None:
        handle = self._handle(corner)
        start = self.view.mapFromScene(handle.scenePos())
        end = start + scene_delta
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(self.view.viewport(), pos=end)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=end)
        QApplication.processEvents()

    def _assert_anchor_fixed(self, before: tuple, after: tuple, corner: str) -> None:
        opp = _opposite(corner)
        b = _corner_point(before, opp)
        a = _corner_point(after, opp)
        self.assertAlmostEqual(b.x, a.x, places=2)
        self.assertAlmostEqual(b.y, a.y, places=2)

    def _reload_default_room(self) -> None:
        doc = new_document(title="Corner resize")
        fl = doc.floors[0]
        fl.rooms.append(create_rect_room(name="R", width_m=4.0, height_m=3.0, floor=fl))
        sync_auto_walls(fl, snap_m=0.25)
        self.editor.load(doc)
        self.rid = fl.rooms[0].room_id

    def test_all_four_corners_resize_via_viewport(self):
        deltas = {
            "se": QPoint(50, 30),
            "nw": QPoint(-40, -35),
            "ne": QPoint(45, -30),
            "sw": QPoint(-50, 35),
        }
        for corner, delta in deltas.items():
            with self.subTest(corner=corner):
                self._reload_default_room()
                fl = self.editor.current_floor()
                assert fl is not None
                before = room_bounds(fl.rooms[0])
                w0, h0 = room_dimensions(fl.rooms[0])
                self._drag_handle(corner, delta)
                after = room_bounds(fl.rooms[0])
                self.assertEqual(len(fl.rooms), 1)
                w1, h1 = room_dimensions(fl.rooms[0])
                self.assertTrue(abs(w1 - w0) > 0.05 or abs(h1 - h0) > 0.05)
                self._assert_anchor_fixed(before, after, corner)
                moved = _corner_point(after, corner)
                self.assertTrue(
                    abs(moved.x - _corner_point(before, corner).x) > 0.04
                    or abs(moved.y - _corner_point(before, corner).y) > 0.04
                )

    def test_resize_at_multiple_zoom_levels(self):
        for scale in (0.6, 1.0, 1.8):
            with self.subTest(scale=scale):
                self.editor.view.resetTransform()
                self.editor.view.scale(scale, scale)
                fl = self.editor.current_floor()
                before = room_bounds(fl.rooms[0])
                self._drag_handle("se", QPoint(35, 25))
                after = room_bounds(fl.rooms[0])
                self._assert_anchor_fixed(before, after, "se")

    def test_interior_drag_moves_without_resize(self):
        fl = self.editor.current_floor()
        x0, y0, x1, y1 = room_bounds(fl.rooms[0])
        w0, h0 = x1 - x0, y1 - y0
        center = model_to_scene(Point2D((x0 + x1) / 2, (y0 + y1) / 2))
        vp = self.view.mapFromScene(center)
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        QTest.mouseMove(self.view.viewport(), pos=vp + QPoint(55, 0))
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=vp + QPoint(55, 0))
        QApplication.processEvents()
        x0n, y0n, x1n, y1n = room_bounds(fl.rooms[0])
        self.assertGreater(abs(x0n - x0), 0.08)
        self.assertAlmostEqual((x1n - x0n), w0, delta=0.15)
        self.assertAlmostEqual((y1n - y0n), h0, delta=0.15)

    def test_undo_save_after_corner_resize(self):
        fl = self.editor.current_floor()
        before = room_bounds(fl.rooms[0])
        self._drag_handle("se", QPoint(25, 18))
        after = room_bounds(fl.rooms[0])
        self.assertNotEqual(before, after)
        self.assertTrue(self.editor.can_undo())
        self.editor.undo()
        QApplication.processEvents()
        undone = room_bounds(self.editor.current_floor().rooms[0])
        self.assertEqual(undone, before)
        self.editor.redo()
        QApplication.processEvents()
        redone = room_bounds(self.editor.current_floor().rooms[0])
        self.assertEqual(redone, after)


class FloorPlanCornerResizeTabTests(unittest.TestCase):
    """Numeric editing still works alongside corners."""

    @classmethod
    def setUpClass(cls):
        _app()

    def test_numeric_after_corner_resize(self):
        from unittest import mock
        import tempfile
        from pathlib import Path

        from rfatlas.ui.floor_plan.tab import FloorPlanTab

        root = Path(tempfile.mkdtemp(prefix="rfatlas_0404b_"))
        with mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(root)}):
            tab = FloorPlanTab()
            tab.show()
            with mock.patch(
                "rfatlas.ui.floor_plan.tab.QInputDialog.getText",
                return_value=("T", True),
            ):
                QTest.mouseClick(tab.btn_new_plan, Qt.MouseButton.LeftButton)
            from PySide6.QtWidgets import QDialog

            with mock.patch(
                "rfatlas.ui.room_wizard.RoomWizard.exec",
                return_value=QDialog.DialogCode.Accepted,
            ):
                QTest.mouseClick(tab.btn_add_room, Qt.MouseButton.LeftButton)
            rid = tab.editor.current_floor().rooms[0].room_id
            tab.editor.select_object("room", rid)
            tab._on_selection_changed("room", rid)
            handle = next(
                i
                for i in tab.editor.scene.items()
                if isinstance(i, ResizeHandle) and i.corner == "se"
            )
            hp = tab.editor.view.mapFromScene(handle.scenePos())
            QTest.mousePress(tab.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=hp)
            QTest.mouseMove(tab.editor.view.viewport(), pos=hp + QPoint(30, 20))
            QTest.mouseRelease(
                tab.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=hp + QPoint(30, 20)
            )
            tab._last_props_commit = None
            tab._on_selection_changed("room", rid)
            tab.spin_room_w.setValue(7.0)
            QApplication.processEvents()
            w, _ = room_dimensions(tab.editor.current_floor().rooms[0])
            self.assertAlmostEqual(w, 7.0, places=1)
            self.assertEqual(tab._selected_room_id, rid)


if __name__ == "__main__":
    unittest.main()