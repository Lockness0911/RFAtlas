"""GUI workflows for survey comparison and report export."""

from __future__ import annotations

import csv
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.models import (
    CaptureRecord,
    FloorPlanSnapshot,
    PointKind,
    PointStatus,
    SurveyDocument,
    SurveyPoint,
    SurveyStatus,
)
from rfatlas.surveys.persistence import save_capture_payload
from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import GuiTestCase


def _seed_compare_pair(root: Path) -> tuple[str, str]:
    plan = FloorPlanDocument(
        format_version=1,
        plan_id="plan_gui",
        title="GUI Home",
        description="",
        created_at="t",
        updated_at="t",
        coordinate_unit="m",
        coordinate_axes="N/E",
        snap_m=0.1,
        floors=[
            Floor(
                floor_id="f1",
                name="Ground",
                level_index=0,
                rooms=[
                    Room(
                        room_id="r1",
                        name="Lounge",
                        shape="rect",
                        vertices=rect_vertices(0, 0, 8, 6),
                    )
                ],
            )
        ],
    )
    FloorPlanStore().save(plan)

    def make(sid: str, name: str, powers: list[list[float]]) -> str:
        survey = SurveyDocument(
            format_version=1,
            survey_id=sid,
            name=name,
            status=SurveyStatus.PAUSED.value,
            profile="quick",
            profile_config={"band": "2.4ghz", "channel": 6, "path": 0},
            floor_plan=FloorPlanSnapshot(plan_id=plan.plan_id, revision="t", title=plan.title),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            survey_mode="manual",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-02T00:00:00+00:00",
            points=[],
        )
        SurveyStore().create(survey)
        coords = ((2.0, 2.0), (5.0, 3.0), (6.5, 4.5))
        for i, ((x, y), power) in enumerate(zip(coords, powers), start=1):
            cap_id = f"{sid}_cap{i}"
            rel = save_capture_payload(
                sid,
                cap_id,
                {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": power},
            )
            survey.points.append(
                SurveyPoint(
                    point_id=f"{sid}_p{i}",
                    floor_id="f1",
                    room_id="r1",
                    x_m=x,
                    y_m=y,
                    label=f"P{i}",
                    status=PointStatus.COMPLETED.value,
                    point_kind=PointKind.MANUAL.value,
                    user_confirmed_position=True,
                    captures=[
                        CaptureRecord(
                            capture_id=cap_id,
                            engine="rf_psd",
                            path=0,
                            band="2.4ghz",
                            channel="6",
                            ts="t",
                            status="completed",
                            payload_relpath=rel,
                        )
                    ],
                )
            )
        SurveyStore().save(survey)
        return sid

    a = make("survey_base043", "Morning", [[1.0, 2.0, 3.0], [1.5, 2.0, 2.5], [2.0, 2.0, 2.0]])
    b = make("survey_cmp043", "Evening", [[3.0, 5.0, 7.0], [2.5, 4.0, 5.0], [4.0, 4.0, 4.0]])
    return a, b


class SurveyCompareGuiTests(GuiTestCase):

    def test_compare_export_restart(self):
        base_id, cmp_id = _seed_compare_pair(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        tab = window.survey_compare_tab
        self.harness.select_tab("Survey Compare")
        self.harness.pump(80)
        self.assertGreaterEqual(tab.baseline_combo.findData(base_id), 0)
        self.assertGreaterEqual(tab.comparison_combo.findData(cmp_id), 0)
        tab.baseline_combo.setCurrentIndex(tab.baseline_combo.findData(base_id))
        tab.comparison_combo.setCurrentIndex(tab.comparison_combo.findData(cmp_id))
        self.harness.pump()
        self.harness.click(tab.btn_compare, wait_ms=200)
        self.assertIsNotNone(tab._result)
        self.assertTrue(tab.baseline_map._heatmap_alive())
        self.assertTrue(tab.comparison_map._heatmap_alive())
        self.assertTrue(tab.difference_map._heatmap_alive())
        info = tab.info_panel.toPlainText()
        self.assertIn("Shared colour scale", info)
        self.assertIn("not recorded", info.lower())
        self.assertIn("Morning", info)
        self.assertIn("Evening", info)
        self.assertEqual(tab.baseline_map._room_labels[0]._label.text(), "Lounge")
        self.harness.screenshot("043_compare", tab)

        export_dir = Path(self.harness.rfatlas_root) / "exports"
        export_dir.mkdir()
        html_path = export_dir / "report.html"
        csv_path = export_dir / "meas.csv"
        with mock.patch(
            "rfatlas.ui.site_survey.compare_tab.QFileDialog.getSaveFileName",
            side_effect=[
                (str(html_path), "HTML (*.html)"),
                (str(csv_path), "CSV (*.csv)"),
            ],
        ):
            self.harness.click(tab.btn_export_html)
            self.harness.click(tab.btn_export_csv)
        with mock.patch(
            "rfatlas.ui.site_survey.compare_tab.QFileDialog.getExistingDirectory",
            return_value=str(export_dir),
        ):
            self.harness.click(tab.btn_export_png)

        html = html_path.read_text(encoding="utf-8")
        self.assertIn("Morning", html)
        self.assertIn("Evening", html)
        self.assertIn("Difference heatmap", html)
        self.assertIn("not calibrated", html.lower())
        for name in ("survey_baseline.png", "survey_comparison.png", "survey_difference.png"):
            path = export_dir / name
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 500)
        with csv_path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(6, len(rows))
        self.assertTrue(all(r["rf_relative_power"] != "" for r in rows))
        self.assertTrue(all(r["env_noise"] == "" for r in rows))

        window = self.harness.restart_main_window()
        tab = window.survey_compare_tab
        self.harness.select_tab("Survey Compare")
        self.harness.pump(80)
        self.assertGreaterEqual(tab.baseline_combo.findData(base_id), 0)
        tab.baseline_combo.setCurrentIndex(tab.baseline_combo.findData(base_id))
        tab.comparison_combo.setCurrentIndex(tab.comparison_combo.findData(cmp_id))
        self.harness.click(tab.btn_compare, wait_ms=200)
        self.assertTrue(tab.difference_map._heatmap_alive())
        self.harness.screenshot("043_compare_after_restart", tab)
        loaded = SurveyStore().load(base_id)
        self.assertEqual("Morning", loaded.name)
        self.assertEqual(3, len(loaded.points))


if __name__ == "__main__":
    unittest.main()
