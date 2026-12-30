"""Phase 044.4 GUI heatmap, compare, recovery and baseline reload."""

from __future__ import annotations

import hashlib
import shutil
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QMessageBox

from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import GuiTestCase, seed_floor_plan_fixture


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0444GuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig = {}
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        plan = USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"
        manifest = USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"
        if survey.is_file():
            self._orig["survey"] = _digest(survey)
            self._orig["plan"] = _digest(plan)
            self._orig["manifest"] = _digest(manifest)
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        if not self._orig:
            return
        self.assertEqual(
            self._orig["survey"],
            _digest(USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"),
        )
        self.assertEqual(
            self._orig["plan"],
            _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"),
        )
        self.assertEqual(
            self._orig["manifest"],
            _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"),
        )

    def _copy_baseline(self) -> None:
        root = self.harness.rfatlas_root
        shutil.copytree(
            USER_ROOT / "Data" / "Surveys" / SURVEY_ID,
            root / "Data" / "Surveys" / SURVEY_ID,
        )
        shutil.copytree(
            USER_ROOT / "Data" / "Sessions" / SESSION_ID,
            root / "Data" / "Sessions" / SESSION_ID,
        )
        shutil.copytree(
            USER_ROOT / "Data" / "FloorPlans" / PLAN_ID,
            root / "Data" / "FloorPlans" / PLAN_ID,
        )
        settings = USER_ROOT / "Data" / "acquisition_settings.json"
        if settings.is_file():
            dest = root / "Data"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(settings, dest / "acquisition_settings.json")

    def test_baseline_heatmap_filters_legend_and_reload(self):
        if not (USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json").is_file():
            self.skipTest("Baseline 01 not present")
        self._copy_baseline()
        window = self.harness.launch_main_window()
        status = window.statusBar().currentMessage()
        self.assertNotIn("interrupted", status.lower())
        self.harness.select_tab("Survey Heatmap")
        tab = window.survey_heatmap_tab
        self.harness.pump(80)
        idx = tab.survey_combo.findData(SURVEY_ID)
        self.assertGreaterEqual(idx, 0)
        tab.survey_combo.setCurrentIndex(idx)
        self.harness.pump(40)
        self.harness.screenshot("0444_heatmap_loaded", tab)
        with mock.patch.object(QMessageBox, "information"):
            tab._render()
            self.harness.pump(20)
            self.harness.screenshot("0444_heatmap_any_any", tab)
            for band in ("", "2.4ghz", "5ghz", "6ghz"):
                tab.band_combo.setCurrentIndex(tab.band_combo.findData(band))
                for path in ("", 0, 1):
                    tab.path_combo.setCurrentIndex(tab.path_combo.findData(path))
                    tab._render()
                    self.harness.pump(20)
                    self.assertIsNotNone(tab._raster_meta)
                    self.assertGreater(tab._raster_meta.sample_count, 0)
                    self.assertTrue(tab.legend_label.pixmap() is not None)
                    self.assertIn("relative PSD", tab.scale_label.text())
        tab.band_combo.setCurrentIndex(tab.band_combo.findData("6ghz"))
        tab.path_combo.setCurrentIndex(tab.path_combo.findData(1))
        tab._render()
        self.harness.screenshot("0444_path_b_6ghz", tab)
        self.assertIn("spread", tab.scale_label.text().lower())
        if tab.channel_combo.count() > 2:
            tab.channel_combo.setCurrentIndex(2)
            tab._render()
            self.harness.pump(20)
        tab.chk_labels.setChecked(False)
        self.assertTrue(all(not item._tag.isVisible() for item in tab.map._point_items.values()))
        self.assertTrue(all(item.isVisible() for item in tab.map._point_items.values()))
        export_path = self.harness.rfatlas_root / "heatmap_export.png"
        from rfatlas.surveys.heatmap.export import annotated_heatmap_image

        image = annotated_heatmap_image(
            tab.map.render_export_image(),
            raster=tab._raster_meta,
            survey_name=tab._survey.name,
            survey_id=tab._survey.survey_id,
            layer_label=tab._layer().label,
            band="6ghz",
            channel=None,
            path=1,
        )
        image.save(str(export_path))
        self.assertGreater(export_path.stat().st_size, 500)
        window = self.harness.restart_main_window()
        self.harness.select_tab("Survey Heatmap")
        tab = window.survey_heatmap_tab
        self.assertGreaterEqual(tab.survey_combo.findData(SURVEY_ID), 0)
        loaded = SurveyStore().load(SURVEY_ID)
        self.assertEqual(9, len(loaded.points))

    def test_compare_and_report_export(self):
        if not (USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json").is_file():
            self.skipTest("Baseline 01 not present")
        self._copy_baseline()
        window = self.harness.launch_main_window()
        self.harness.select_tab("Survey Compare")
        tab = window.survey_compare_tab
        tab.baseline_combo.setCurrentIndex(tab.baseline_combo.findData(SURVEY_ID))
        tab.comparison_combo.setCurrentIndex(0)
        with mock.patch.object(QMessageBox, "information"):
            tab.run_compare()
        self.harness.pump(40)
        self.harness.screenshot("0444_compare_single", tab)
        html = __import__("rfatlas.surveys.reports", fromlist=["build_html_report"]).build_html_report(
            SurveyStore().load(SURVEY_ID),
            baseline_floor=tab._baseline_plan.active_floor(tab._baseline.floor_id)
            if tab._baseline_plan and tab._baseline
            else None,
            baseline_plan=tab._baseline_plan,
        )
        self.assertIn(SURVEY_ID, html)
        self.assertIn("relative PSD", html)
        csv_path = self.harness.rfatlas_root / "meas.csv"
        from rfatlas.surveys.reports import export_measurements_csv

        export_measurements_csv(csv_path, [SurveyStore().load(SURVEY_ID)])
        self.assertIn("rf_relative_power", csv_path.read_text(encoding="utf-8"))

    def test_paused_survey_not_reported_interrupted(self):
        seed_floor_plan_fixture(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        status = window.statusBar().currentMessage().lower()
        self.assertNotIn("recovered", status)
        self.assertNotIn("interrupted", status)


if __name__ == "__main__":
    unittest.main()
