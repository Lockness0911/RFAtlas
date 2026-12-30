"""Qt interaction tests for FloorPlanEditor (replaces legacy canvas tests)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.layout_builder import create_rect_room, sync_auto_walls
from rfatlas.floorplans.models import Point2D, new_document
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.ui.floor_plan.editor import FloorPlanEditor
from rfatlas.ui.floor_plan.scene_items import OpeningItem, ResizeHandle, RoomItem


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _doc_with_room():
    doc = new_document(title="Qt Test")
    fl = doc.floors[0]
    fl.rooms.append(create_rect_room(name="Lab", width_m=4.0, height_m=3.0, floor=fl))
    sync_auto_walls(fl, snap_m=0.25)
    return doc


class FloorPlanEditorQtTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self.editor = FloorPlanEditor()
        self.editor.show()
        self.editor.resize(800, 600)
        QApplication.processEvents()

    def _room_item(self) -> RoomItem:
        for item in self.editor.scene.items():
            if isinstance(item, RoomItem):
                return item
        raise AssertionError("no room item")

    def test_room_hit_shape_contains_center(self):
        doc = _doc_with_room()
        self.editor.load(doc)
        item = self._room_item()
        x0, y0, x1, y1 = room_bounds(item.room)
        center = model_to_scene(Point2D((x0 + x1) / 2, (y0 + y1) / 2))
        self.assertIs(self.editor.item_at_scene(center), item)

    def test_select_and_delete_room_regenerates_walls(self):
        doc = _doc_with_room()
        self.editor.load(doc)
        fl = self.editor.current_floor()
        assert fl is not None
        walls_before = len(fl.walls)
        rid = fl.rooms[0].room_id
        self.editor.select_object("room", rid)
        self.editor.delete_selected()
        self.assertEqual(len(fl.rooms), 0)
        self.assertLess(len(fl.walls), walls_before)

    def test_keyboard_delete_with_focus(self):
        doc = _doc_with_room()
        self.editor.load(doc)
        rid = self.editor.current_floor().rooms[0].room_id
        self.editor.select_object("room", rid)
        self.editor.view.setFocus()
        QTest.keyClick(self.editor.view, Qt.Key.Key_Delete)
        self.assertEqual(len(self.editor.current_floor().rooms), 0)

    def test_place_and_delete_door_on_wall(self):
        doc = _doc_with_room()
        self.editor.load(doc)
        fl = self.editor.current_floor()
        wall = fl.walls[0]
        mid = Point2D(
            (wall.start.x + wall.end.x) / 2,
            (wall.start.y + wall.end.y) / 2,
        )
        self.editor.set_tool("door")
        vp = self.editor.view.mapFromScene(model_to_scene(mid))
        QTest.mouseClick(self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        self.assertEqual(len(fl.openings), 1)
        self.assertIsNotNone(fl.openings[0].wall_id)
        oid = fl.openings[0].opening_id
        self.editor.select_object("door", oid)
        self.editor.delete_selected()
        self.assertEqual(len(fl.openings), 0)

    def test_move_room_updates_model_on_finish(self):
        doc = _doc_with_room()
        self.editor.load(doc)
        fl = self.editor.current_floor()
        x0, y0, _, _ = room_bounds(fl.rooms[0])
        item = self._room_item()
        vp = self.editor.view.mapFromScene(item.scenePos())
        QTest.mousePress(self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        QTest.mouseMove(self.editor.view.viewport(), pos=vp + QPoint(40, 0))
        QTest.mouseRelease(self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=vp + QPoint(40, 0))
        x0n, _, _, _ = room_bounds(fl.rooms[0])
        self.assertGreater(abs(x0n - x0), 0.05)

    def test_resize_handle_and_opening_follow_wall(self):
        # viewport-driven corner drag (040.4b)
        doc = _doc_with_room()
        self.editor.load(doc)
        fl = self.editor.current_floor()
        wall = fl.walls[0]
        mid = Point2D(
            (wall.start.x + wall.end.x) / 2,
            (wall.start.y + wall.end.y) / 2,
        )
        self.editor.set_tool("door")
        vp = self.editor.view.mapFromScene(model_to_scene(mid))
        QTest.mouseClick(self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        opening = fl.openings[0]
        angle_before = opening.angle_deg

        rid = fl.rooms[0].room_id
        self.editor.select_object("room", rid)
        handle = next(
            i
            for i in self.editor.scene.items()
            if isinstance(i, ResizeHandle) and i.corner == "se"
        )
        _, _, x1, _ = room_bounds(fl.rooms[0])
        hp = self.editor.view.mapFromScene(handle.scenePos())
        QTest.mousePress(self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=hp)
        QTest.mouseMove(self.editor.view.viewport(), pos=hp + QPoint(35, -35))
        QTest.mouseRelease(
            self.editor.view.viewport(), Qt.MouseButton.LeftButton, pos=hp + QPoint(35, -35)
        )
        _, _, x1n, _ = room_bounds(fl.rooms[0])
        self.assertGreater(x1n - x1, 0.05)
        self.assertEqual(len(fl.openings), 1)
        self.assertIsNotNone(fl.openings[0].wall_id)

        allowed, _ = self.editor.rotation_policy()
        self.editor.select_object("door", opening.opening_id)
        allowed, hint = self.editor.rotation_policy()
        self.assertFalse(allowed)
        self.assertIn("wall", hint.lower())
        self.editor.rotate_selection(15)
        self.assertEqual(fl.openings[0].angle_deg, angle_before)

    def test_save_reopen_matches_model(self):
        root = Path(tempfile.mkdtemp(prefix="rfatlas_fp_ed_"))
        with mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(root)}):
            doc = _doc_with_room()
            store = FloorPlanStore()
            store.save(doc)
            self.editor.load(doc)
            self.editor.set_room_dimensions(doc.floors[0].rooms[0].room_id, 5.5, 3.5)
            store.save(self.editor._doc)
            again = store.load(doc.plan_id)
            w = room_bounds(again.floors[0].rooms[0])
            self.assertAlmostEqual(w[2] - w[0], 5.5, places=1)


if __name__ == "__main__":
    unittest.main()