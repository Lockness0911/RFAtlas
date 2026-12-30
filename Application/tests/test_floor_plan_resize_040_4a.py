"""Phase 040.4a — resize / selection panel Qt validation."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import room_dimensions
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.ui.floor_plan.tab import FloorPlanTab


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class FloorPlanResize0404aTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_fp_0404a_"))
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

        shutil.rmtree(self._root, ignore_errors=True)

    def _new_plan_one_room(self) -> str:
        with mock.patch(
            "rfatlas.ui.floor_plan.tab.QInputDialog.getText",
            return_value=("Resize Test", True),
        ):
            QTest.mouseClick(self.tab.btn_new_plan, Qt.MouseButton.LeftButton)
        from PySide6.QtWidgets import QDialog

        with mock.patch(
            "rfatlas.ui.room_wizard.RoomWizard.exec",
            return_value=QDialog.DialogCode.Accepted,
        ):
            QTest.mouseClick(self.tab.btn_add_room, Qt.MouseButton.LeftButton)
        fl = self.tab.editor.current_floor()
        assert fl is not None
        self.assertEqual(len(fl.rooms), 1)
        rid = fl.rooms[0].room_id
        self.tab.editor.select_object("room", rid)
        self.tab._on_selection_changed("room", rid)
        QApplication.processEvents()
        return rid

    def test_five_width_and_length_edits_keep_selection(self):
        rid = self._new_plan_one_room()
        fl = self.tab.editor.current_floor()
        assert fl is not None
        w0, h0 = room_dimensions(fl.rooms[0])
        for i in range(1, 6):
            self.assertTrue(self.tab.spin_room_w.isEnabled())
            self.assertEqual(self.tab._selected_room_id, rid)
            self.tab.spin_room_w.setValue(w0 + i * 0.25)
            QApplication.processEvents()
            self.assertEqual(len(fl.rooms), 1)
            self.assertEqual(self.tab._selected_room_id, rid)
        for j in range(1, 6):
            self.assertTrue(self.tab.spin_room_l.isEnabled())
            self.tab.spin_room_l.setValue(h0 + j * 0.25)
            QApplication.processEvents()
            self.assertEqual(len(fl.rooms), 1)
            self.assertEqual(self.tab._selected_room_id, rid)

    def test_typed_exact_dimensions_save_reopen(self):
        rid = self._new_plan_one_room()
        plan_id = self.tab._doc.plan_id
        self.tab.spin_room_w.setValue(6.75)
        self.tab.spin_room_l.setValue(4.25)
        QApplication.processEvents()
        QTest.mouseClick(self.tab.btn_save_plan, Qt.MouseButton.LeftButton)
        again = FloorPlanStore().load(plan_id)
        w, h = room_dimensions(again.floors[0].rooms[0])
        self.assertAlmostEqual(w, 6.75, places=2)
        self.assertAlmostEqual(h, 4.25, places=2)
        self.assertEqual(len(again.floors[0].rooms), 1)


if __name__ == "__main__":
    unittest.main()