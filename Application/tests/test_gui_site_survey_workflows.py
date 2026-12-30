"""End-to-end GUI workflows: MainWindow + Site Survey + Heatmap (offscreen QTest)."""

from __future__ import annotations

import unittest
from unittest import mock

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from rfatlas.surveys.models import SurveyMode
from rfatlas.surveys.paths import survey_dir
from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import (
    GuiTestCase,
    seed_floor_plan_fixture,
    seed_site_survey_fixture,
)
from rfatlas.ui.acquisition_runtime import snapshot_from_main
from rfatlas.ui.floor_plan.scene_items import RoomItem, WallItem
from rfatlas.ui.site_survey.fit_bounds import floor_rooms_scene_rect


class SiteSurveyGuiWorkflowTests(GuiTestCase):

    def test_main_window_survey_combo_and_map(self):
        seed_site_survey_fixture(self.harness.rfatlas_root, survey_name="Workflow A")
        window = self.harness.launch_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        idx = tab.survey_combo.findText("Workflow A")
        self.assertGreaterEqual(idx, 0)
        tab.survey_combo.setCurrentIndex(idx)
        self.harness.pump(80)
        self.assertIsNotNone(tab._survey)
        self.assertIn("Workflow A", tab.status.text())
        self.assertTrue(self.harness.widget_enabled(tab.btn_walk_start))
        self.harness.screenshot("site_survey_loaded", tab)
        rooms_rect = floor_rooms_scene_rect(tab.map._floor)
        self.assertIsNotNone(rooms_rect)
        view = tab.map.editor.view
        scene_rect = view.mapToScene(view.viewport().rect()).boundingRect()
        inter = scene_rect.intersected(rooms_rect)
        self.assertGreater(inter.width(), rooms_rect.width() * 0.3)
        ratio = self.harness.canvas_height_ratio(tab, tab.map)
        self.assertGreaterEqual(ratio, 0.45)
        rooms = [i for i in tab.map.editor.scene.items() if isinstance(i, RoomItem)]
        self.assertEqual(1, len(rooms))
        self.assertTrue(rooms[0]._paint_fill)
        joined = " ".join(self.harness.status_messages()).lower()
        for bad in ("traceback", "fatal", "segmentation"):
            self.assertNotIn(bad, joined)

    def test_walk_start_stop_clicks(self):
        seed_site_survey_fixture(self.harness.rfatlas_root, survey_name="Walk GUI")
        window = self.harness.launch_main_window()
        self.harness.stub_rf_live_acquire()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        tab.survey_combo.setCurrentIndex(tab.survey_combo.findText("Walk GUI"))
        self.harness.pump()
        self.harness.click(tab.btn_walk_start)
        self.assertTrue(tab._walk_active)
        self.assertTrue(self.harness.widget_enabled(tab.btn_walk_stop))
        self.assertFalse(self.harness.widget_enabled(tab.btn_walk_start))
        self.harness.screenshot("walk_active", tab)
        self.harness.click(tab.btn_walk_stop)
        self.harness.pump(100)
        self.assertFalse(tab._walk_active)
        self.assertTrue(self.harness.widget_enabled(tab.btn_walk_start))
        self.assertFalse(self.harness.widget_enabled(tab.btn_walk_stop))

    def test_delete_survey_button(self):
        _, sid = seed_site_survey_fixture(
            self.harness.rfatlas_root, survey_name="Delete me"
        )
        window = self.harness.launch_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        tab.survey_combo.setCurrentIndex(tab.survey_combo.findText("Delete me"))
        self.harness.pump()
        tab.apply_acquisition_runtime(snapshot_from_main(window))

        with (
            mock.patch(
                "rfatlas.ui.site_survey.tab.QMessageBox.warning",
                return_value=QMessageBox.StandardButton.Yes,
            ),
            mock.patch("rfatlas.ui.site_survey.tab.QMessageBox.information"),
        ):
            self.harness.click(tab.btn_delete_survey, wait_ms=120)

        self.assertFalse(survey_dir(sid).exists())
        self.assertIsNone(tab._survey)
        self.assertEqual(tab.survey_combo.count(), 0)
        self.assertEqual(window.survey_heatmap_tab.survey_combo.count(), 0)

    def _assert_map_geometry(self, map_widget, *, room_name: str, min_markers: int):
        rooms = [i for i in map_widget.editor.scene.items() if isinstance(i, RoomItem)]
        walls = [i for i in map_widget.editor.scene.items() if isinstance(i, WallItem)]
        self.assertEqual(1, len(rooms))
        self.assertTrue(rooms[0]._paint_fill)
        self.assertGreaterEqual(len(walls), 4)
        self.assertTrue(all(w.isVisible() for w in walls))
        self.assertGreaterEqual(len(map_widget._room_labels), 1)
        self.assertIn(room_name, map_widget._room_labels[0]._label.text())
        self.assertGreaterEqual(len(map_widget._point_items), min_markers)
        self.assertTrue(map_widget.editor.geometry_read_only)
        view = map_widget.editor.view
        wall_ids_before = [w.wall.wall_id for w in walls]
        for wall in walls:
            vp = view.mapFromScene(wall.boundingRect().center())
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
            self.harness.pump(20)
        walls_after = [i for i in map_widget.editor.scene.items() if isinstance(i, WallItem)]
        self.assertEqual(len(walls_after), len(walls))
        self.assertTrue(all(w.isVisible() for w in walls_after))
        self.assertEqual([w.wall.wall_id for w in walls_after], wall_ids_before)
        rooms_after = [i for i in map_widget.editor.scene.items() if isinstance(i, RoomItem)]
        self.assertTrue(rooms_after[0]._paint_fill)

    def test_create_walk_save_heatmap_restart(self):
        """Create survey through GUI, persist walk data, render heatmap, restart."""
        seed_floor_plan_fixture(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        self.harness.stub_rf_live_acquire()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        self.harness.pump(80)
        mode_idx = tab.mode_combo.findData(SurveyMode.CONTINUOUS_WALK.value)
        tab.mode_combo.setCurrentIndex(mode_idx)
        self.harness.pump()

        with mock.patch(
            "PySide6.QtWidgets.QInputDialog.getText",
            return_value=("Walk Persist", True),
        ):
            new_btn = next(
                b
                for b in tab.findChildren(type(tab.btn_delete_survey))
                if b.text() == "New…"
            )
            self.harness.click(new_btn)

        self.assertIsNotNone(tab._survey)
        self.assertEqual(tab._survey.name, "Walk Persist")
        sid = tab._survey.survey_id
        self.assertGreaterEqual(window.survey_heatmap_tab.survey_combo.findData(sid), 0)

        view = tab.map.editor.view
        self.harness.click_model(view, 1.5, 1.5)
        self.harness.click(tab.btn_walk_mark)
        self.harness.click(tab.btn_walk_start)
        self.assertTrue(tab._walk_active)
        self.harness.inject_walk_measurement(power=[1.0, 2.0, 3.0])

        for x, y in ((3.0, 2.0), (5.0, 3.5), (6.5, 4.5)):
            self.harness.click_model(view, x, y)
            self.harness.click(tab.btn_walk_mark)
            self.harness.inject_walk_measurement(power=[1.2, 3.0, 5.0, 2.0])

        self.harness.click(tab.btn_walk_stop)
        self.harness.pump(120)
        self.assertFalse(tab._walk_active)

        saved = SurveyStore().load(sid)
        n_caps = sum(len(p.captures) for p in saved.points)
        n_marks = sum(1 for p in saved.points if p.point_kind != "walk_stream")
        self.assertGreaterEqual(n_caps, 3)
        self.assertGreaterEqual(n_marks, 3)
        self.harness.screenshot("0421_after_walk_save", tab)
        self._assert_map_geometry(tab.map, room_name="Lounge", min_markers=3)

        hm = window.survey_heatmap_tab
        self.harness.select_tab("Survey Heatmap")
        self.harness.pump(80)
        idx = hm.survey_combo.findData(sid)
        self.assertGreaterEqual(idx, 0, "Newly saved survey missing from Heatmap combo")
        hm.survey_combo.setCurrentIndex(idx)
        self.harness.pump(80)
        self.assertFalse(hm.map.btn_add.isVisible())
        self.assertFalse(hm.map.btn_delete.isVisible())
        self.assertFalse(hm.map.btn_undo.isVisible())
        with mock.patch.object(QMessageBox, "information"):
            self.harness.click(hm.btn_render, wait_ms=150)
        self.assertIn("Colour scale:", hm.scale_label.text())
        self.assertNotEqual(hm.scale_label.text().strip(), "Colour scale: —")
        self.assertTrue(hm.map._heatmap_alive())
        self.harness.screenshot("0421_heatmap_rendered", hm)
        self._assert_map_geometry(hm.map, room_name="Lounge", min_markers=3)

        window = self.harness.restart_main_window()
        hm = window.survey_heatmap_tab
        self.harness.select_tab("Survey Heatmap")
        self.harness.pump(80)
        idx = hm.survey_combo.findData(sid)
        self.assertGreaterEqual(idx, 0)
        hm.survey_combo.setCurrentIndex(idx)
        self.harness.pump(80)
        with mock.patch.object(QMessageBox, "information"):
            self.harness.click(hm.btn_render, wait_ms=150)
        self.assertIn("samples", hm.scale_label.text())
        self.harness.screenshot("0421_heatmap_after_restart", hm)
        self._assert_map_geometry(hm.map, room_name="Lounge", min_markers=3)


if __name__ == "__main__":
    unittest.main()
