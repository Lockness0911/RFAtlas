"""Mandatory Qt GUI validation for Floor Plan editor (offscreen)."""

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
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds, room_dimensions
from rfatlas.floorplans.models import Point2D
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.ui.floor_plan.scene_items import ResizeHandle, RoomItem
from rfatlas.ui.floor_plan.tab import FloorPlanTab


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class FloorPlanGuiValidationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()
        cls._artifacts = Path(__file__).resolve().parent / "artifacts"
        cls._artifacts.mkdir(exist_ok=True)

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_fp_gui_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup)
        self.tab = FloorPlanTab()
        self.tab.resize(1280, 720)
        self.tab.show()
        QApplication.processEvents()

    def _cleanup(self):
        import shutil

        if self._root.is_dir():
            shutil.rmtree(self._root, ignore_errors=True)

    def test_full_workflow_with_real_clicks(self):
        with mock.patch(
            "rfatlas.ui.floor_plan.tab.QInputDialog.getText",
            return_value=("GUI Test House", True),
        ):
            QTest.mouseClick(self.tab.btn_new_plan, Qt.MouseButton.LeftButton)

        self.assertIsNotNone(self.tab._doc)
        plan_id = self.tab._doc.plan_id

        with mock.patch(
            "rfatlas.ui.room_wizard.RoomWizard.exec",
            return_value=QDialog.DialogCode.Accepted,
        ):
            QTest.mouseClick(self.tab.btn_add_room, Qt.MouseButton.LeftButton)

        fl = self.tab.editor.current_floor()
        assert fl is not None
        self.assertEqual(len(fl.rooms), 1)
        self.assertGreater(len(fl.walls), 0)

        shot = self._artifacts / "floor_plan_after_room.png"
        self.tab.editor.grab_screenshot(str(shot))
        self.assertTrue(shot.is_file())

        room = fl.rooms[0]
        x0, y0, x1, y1 = room_bounds(room)
        center = model_to_scene(Point2D((x0 + x1) / 2, (y0 + y1) / 2))
        view = self.tab.editor.view
        vp = view.mapFromScene(center)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        selected = [
            i for i in self.tab.editor.scene.selectedItems() if isinstance(i, RoomItem)
        ]
        self.assertEqual(len(selected), 1)

        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        QTest.mouseMove(view.viewport(), pos=vp + QPoint(50, 0))
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=vp + QPoint(50, 0))
        x0n, *_ = room_bounds(fl.rooms[0])
        self.assertGreater(abs(x0n - x0), 0.05)

        self.tab.editor.select_object("room", room.room_id)
        QApplication.processEvents()
        _, _, x1, _ = room_bounds(fl.rooms[0])
        se_handle = next(
            i
            for i in self.tab.editor.scene.items()
            if isinstance(i, ResizeHandle) and i.corner == "se"
        )
        se_vp = view.mapFromScene(se_handle.scenePos())
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=se_vp)
        QTest.mouseMove(view.viewport(), pos=se_vp + QPoint(40, -40))
        QTest.mouseRelease(
            view.viewport(), Qt.MouseButton.LeftButton, pos=se_vp + QPoint(40, -40)
        )
        fl = self.tab.editor.current_floor()
        assert fl is not None
        _, _, x1n, _ = room_bounds(fl.rooms[0])
        self.assertGreater(x1n - x1, 0.05)

        w_before, _ = room_dimensions(fl.rooms[0])
        self.tab._on_selection_changed("room", room.room_id)
        self.tab.spin_room_w.setValue(w_before + 0.5)
        QApplication.processEvents()
        fl = self.tab.editor.current_floor()
        assert fl is not None
        w_after, _ = room_dimensions(fl.rooms[0])
        self.assertGreater(w_after, w_before)

        QTest.mouseClick(self.tab.btn_door, Qt.MouseButton.LeftButton)
        mid = Point2D(
            (fl.walls[0].start.x + fl.walls[0].end.x) / 2,
            (fl.walls[0].start.y + fl.walls[0].end.y) / 2,
        )
        door_vp = view.mapFromScene(model_to_scene(mid))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=door_vp)
        self.assertEqual(len(fl.openings), 1)

        self.tab.editor.select_object("room", room.room_id)
        QTest.mouseClick(self.tab.btn_del_obj, Qt.MouseButton.LeftButton)
        self.assertEqual(len(fl.rooms), 0)

        QTest.mouseClick(self.tab.btn_undo, Qt.MouseButton.LeftButton)
        fl = self.tab.editor.current_floor()
        assert fl is not None
        self.assertEqual(len(fl.rooms), 1)

        QTest.mouseClick(self.tab.btn_save_plan, Qt.MouseButton.LeftButton)
        again = FloorPlanStore().load(plan_id)
        self.assertEqual(len(again.floors[0].rooms), 1)

        self.tab.plan_list.setCurrentRow(0)
        with mock.patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            QTest.mouseClick(self.tab.btn_delete_plan, Qt.MouseButton.LeftButton)
        self.assertFalse((self._root / "Data" / "FloorPlans" / plan_id).exists())


if __name__ == "__main__":
    unittest.main()