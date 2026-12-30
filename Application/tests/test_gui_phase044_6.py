"""Phase 044.6 GUI export polish on isolated Baseline 01 copies."""

from __future__ import annotations

import hashlib
import shutil
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QFileDialog, QMessageBox

from rfatlas.surveys.heatmap.export import annotated_heatmap_image
from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
ARTIFACTS = Path(__file__).resolve().parent / "artifacts" / "gui"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _content_bbox(image: QImage, *, bg: QColor, tol: int = 14):
    min_x, min_y = image.width(), image.height()
    max_x, max_y = -1, -1
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if (
                abs(c.red() - bg.red()) > tol
                or abs(c.green() - bg.green()) > tol
                or abs(c.blue() - bg.blue()) > tol
            ):
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
    if max_x < 0:
        return None
    return min_x, min_y, max_x, max_y


class Phase0446GuiTests(GuiTestCase):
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

    def test_baseline_exports_centred_labels_and_scales(self):
        if not (USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json").is_file():
            self.skipTest("Baseline 01 not present")
        self._copy_baseline()
        window = self.harness.launch_main_window()
        self.harness.select_tab("Survey Heatmap")
        tab = window.survey_heatmap_tab
        self.harness.pump(80)
        idx = tab.survey_combo.findData(SURVEY_ID)
        self.assertGreaterEqual(idx, 0)
        tab.survey_combo.setCurrentIndex(idx)
        self.harness.pump(40)
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(QMessageBox, "information"):
            for band in ("", "2.4ghz", "5ghz", "6ghz"):
                tab.band_combo.setCurrentIndex(tab.band_combo.findData(band))
                tab.scale_combo.setCurrentIndex(tab.scale_combo.findData("auto"))
                tab._render()
                self.harness.pump(20)
                self.assertIsNotNone(tab._raster_meta)
                key = "any" if not band else band.replace(".", "")
                map_image = tab.map.render_export_image()
                self.assertGreater(map_image.height(), map_image.width())
                bbox = _content_bbox(map_image, bg=QColor("#f8fafc"))
                self.assertIsNotNone(bbox)
                assert bbox is not None
                left, top, right, bottom = bbox
                self.assertLess(abs(left - (map_image.width() - 1 - right)), 12)
                self.assertLess(abs(top - (map_image.height() - 1 - bottom)), 16)
                annotated = annotated_heatmap_image(
                    map_image,
                    raster=tab._raster_meta,
                    survey_name=tab._survey.name,
                    survey_id=tab._survey.survey_id,
                    layer_label=tab._layer().label,
                    band=band or None,
                    channel=None,
                    path=None,
                )
                out = ARTIFACTS / f"0446_export_{key}_auto.png"
                self.assertTrue(annotated.save(str(out)))
                loaded = QImage(str(out))
                self.assertFalse(loaded.isNull())
                self.assertGreater(loaded.sizeInBytes() if hasattr(loaded, "sizeInBytes") else loaded.byteCount(), 1000)
            tab.scale_combo.setCurrentIndex(tab.scale_combo.findData("fixed"))
            tab.scale_min.setValue(20.0)
            tab.scale_max.setValue(22.0)
            tab.band_combo.setCurrentIndex(tab.band_combo.findData(""))
            tab._render()
            self.harness.pump(20)
            fixed = annotated_heatmap_image(
                tab.map.render_export_image(),
                raster=tab._raster_meta,
                survey_name=tab._survey.name,
                survey_id=tab._survey.survey_id,
                layer_label=tab._layer().label,
                band=None,
                channel=None,
                path=None,
            )
            self.assertTrue(fixed.save(str(ARTIFACTS / "0446_export_any_fixed.png")))
            self.assertAlmostEqual(tab._raster_meta.vmin, 20.0)
            self.assertAlmostEqual(tab._raster_meta.vmax, 22.0)
        tab.chk_labels.setChecked(False)
        self.assertTrue(all(not item._tag.isVisible() for item in tab.map._point_items.values()))
        tab.chk_labels.setChecked(True)
        tab.chk_markers.setChecked(False)
        self.assertTrue(all(not item.isVisible() for item in tab.map._point_items.values()))
        tab.chk_markers.setChecked(True)
        self.harness.screenshot("0446_heatmap_after", tab)
        export_path = ARTIFACTS / "0446_after_export.png"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(export_path), "PNG")):
            tab.band_combo.setCurrentIndex(tab.band_combo.findData(""))
            tab.scale_combo.setCurrentIndex(tab.scale_combo.findData("auto"))
            tab._render()
            tab._export()
        self.assertTrue(export_path.is_file())
        self.harness.select_tab("Site Survey")
        site = window.site_survey_tab
        sidx = site.survey_combo.findData(SURVEY_ID)
        if sidx >= 0:
            site.survey_combo.setCurrentIndex(sidx)
            self.harness.pump(40)
        self.harness.screenshot("0446_site_survey", site)
        self.harness.select_tab("Survey Compare")
        compare = window.survey_compare_tab
        self.harness.pump(40)
        bidx = compare.baseline_combo.findData(SURVEY_ID)
        if bidx >= 0:
            compare.baseline_combo.setCurrentIndex(bidx)
        with mock.patch.object(QMessageBox, "information"):
            compare.run_compare()
        self.harness.pump(40)
        self.harness.screenshot("0446_compare", compare)
