"""Stress corner resize interactions (offscreen)."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.layout_builder import create_rect_room, sync_auto_walls
from rfatlas.floorplans.models import new_document
from rfatlas.ui.floor_plan.editor import FloorPlanEditor
from rfatlas.ui.floor_plan.scene_items import ResizeHandle


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class CornerResizeStressTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def test_repeated_corner_resize_cycles(self):
        editor = FloorPlanEditor()
        editor.show()
        doc = new_document(title="Stress")
        fl = doc.floors[0]
        fl.rooms.append(create_rect_room(name="R", width_m=5, height_m=4, floor=fl))
        sync_auto_walls(fl, snap_m=0.25)
        editor.load(doc)
        rid = fl.rooms[0].room_id
        view = editor.view
        for _ in range(12):
            editor.select_object("room", rid)
            QApplication.processEvents()
            handle = next(
                i
                for i in editor.scene.items()
                if isinstance(i, ResizeHandle) and i.corner == "se"
            )
            hp = view.mapFromScene(handle.scenePos())
            QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=hp)
            QTest.mouseMove(view.viewport(), pos=hp + QPoint(8, -8))
            QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=hp + QPoint(8, -8))
            QApplication.processEvents()
        self.assertEqual(len(fl.rooms), 1)
        x0, y0, x1, y1 = room_bounds(fl.rooms[0])
        self.assertGreater(x1 - x0, 4.5)