"""Survey acquisition scheduling and persistence (mocked)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.store import SessionStore
from rfatlas.surveys.models import (
    CaptureRecord,
    FloorPlanSnapshot,
    PointStatus,
    SurveyDocument,
    SurveyPoint,
    SurveyStatus,
    new_survey_id,
)
from rfatlas.surveys.profiles import CaptureStep, SURVEY_BAND_SCAN
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyAcquireTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_surv_acq_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.tab = SiteSurveyTab()
        store = SessionStore()
        self.tab.bind_recording(SessionRecorder(store), [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6", True),
        ])
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="S",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={"sweep_count": 1, "band": "2.4ghz", "channel": 6},
            floor_plan=FloorPlanSnapshot(plan_id="p", revision="", title="T"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            created_at="",
            updated_at="",
            points=[
                SurveyPoint(
                    point_id="pt1",
                    floor_id="f1",
                    room_id="",
                    x_m=0,
                    y_m=0,
                    label="P1",
                    user_confirmed_position=True,
                )
            ],
            current_point_id="pt1",
        )
        self.tab._survey = self.survey
        self.tab._active_point_id = "pt1"
        self.tab._position_confirmed = True
        SurveyStore().create(self.survey)

    def test_failed_capture_does_not_complete_point(self):
        steps = [CaptureStep(engine="environment", path=0)]
        self.tab._capture_steps = steps
        self.tab._capture_step_index = 0
        self.tab.on_acquisition_result({"engine": "environment"}, error="boom")
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual(pt.status, PointStatus.FAILED.value)
        self.assertEqual(len(pt.captures), 1)
        self.assertEqual(pt.captures[0].status, "failed")

    def test_success_persists_payload(self):
        self.tab._capture_steps = [CaptureStep(engine="environment", path=0)]
        self.tab._capture_step_index = 0
        self.tab.on_acquisition_result({"engine": "environment", "raw": "ok"})
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual(pt.status, PointStatus.COMPLETED.value)
        self.assertTrue(pt.captures[0].payload_relpath.startswith("captures/"))

    def test_tri_band_incomplete_fails(self):
        self.tab._capture_steps = [
            CaptureStep(engine=SURVEY_BAND_SCAN, config={"scan_mode": "all_bands"})
        ]
        self.tab._capture_step_index = 0
        self.tab.on_acquisition_result(
            {
                "engine": SURVEY_BAND_SCAN,
                "bands": {"2.4ghz": {"segment_count": 1}},
                "incomplete": True,
            }
        )
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual(pt.status, PointStatus.FAILED.value)

    def test_supplementary_path_b_keeps_path_a(self):
        self.survey.profile = "full"
        self.survey.profile_config = {
            "path_mode": "b",
            "path_b": True,
            "environment": False,
        }
        self.tab.profile_combo.setCurrentIndex(self.tab.profile_combo.findText("Full"))
        self.tab.path_mode_combo.setCurrentIndex(self.tab.path_mode_combo.findData("b"))
        self.tab.chk_env.setChecked(False)
        path_a = CaptureRecord(
            capture_id="cap_path_a",
            engine=SURVEY_BAND_SCAN,
            path=0,
            band="",
            channel="",
            ts="2026-12-27T15:31:09+00:00",
            status="completed",
            payload_relpath="captures/cap_path_a.json",
        )
        pt = self.tab._point("pt1")
        assert pt
        pt.captures.append(path_a)
        pt.status = PointStatus.FAILED.value
        recorded: list[CaptureStep] = []

        def acquire(step: CaptureStep) -> bool:
            recorded.append(step)
            self.tab.on_acquisition_result(
                {
                    "engine": SURVEY_BAND_SCAN,
                    "scan_mode": "all_bands",
                    "path": step.path,
                    "bands": {
                        "2.4ghz": {"segment_count": 1},
                        "5ghz": {"segment_count": 1},
                        "6ghz": {"segment_count": 1},
                    },
                    "incomplete": False,
                }
            )
            return True

        self.tab.bind_acquisition(acquire, lambda: False, lambda: None)
        self.tab._capture_position()
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual([s.path for s in recorded], [1])
        self.assertEqual(pt.captures[0].capture_id, "cap_path_a")
        self.assertEqual(pt.captures[0].ts, "2026-12-27T15:31:09+00:00")
        self.assertEqual(pt.captures[-1].path, 1)
        self.assertEqual(pt.captures[-1].status, "completed")
        self.assertNotEqual(pt.captures[-1].ts, pt.captures[0].ts)
        self.assertEqual(pt.status, PointStatus.COMPLETED.value)

    def test_environment_capture_is_independent(self):
        self.survey.profile = "full"
        self.survey.profile_config = {
            "path_mode": "both",
            "path_b": True,
            "environment": True,
        }
        self.tab.profile_combo.setCurrentIndex(self.tab.profile_combo.findText("Full"))
        self.tab.path_mode_combo.setCurrentIndex(self.tab.path_mode_combo.findData("both"))
        self.tab.chk_env.setChecked(True)
        pt = self.tab._point("pt1")
        assert pt
        pt.captures.append(
            CaptureRecord(
                capture_id="cap_path_a",
                engine=SURVEY_BAND_SCAN,
                path=0,
                band="",
                channel="",
                ts="2026-12-27T15:31:09+00:00",
                status="completed",
            )
        )
        recorded: list[CaptureStep] = []

        def acquire(step: CaptureStep) -> bool:
            recorded.append(step)
            self.tab.on_acquisition_result({"engine": "environment", "noise_dbm": -90})
            return True

        self.tab.bind_acquisition(acquire, lambda: False, lambda: None)
        self.tab._capture_environment_only()
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual([s.engine for s in recorded], ["environment"])
        self.assertEqual(pt.captures[0].capture_id, "cap_path_a")
        self.assertEqual(pt.captures[-1].engine, "environment")
        self.assertEqual(pt.captures[-1].status, "completed")
        self.assertEqual(pt.status, PointStatus.PARTIAL.value)

    def test_environment_failure_continues_to_path_b(self):
        self.survey.profile = "full"
        self.survey.profile_config = {
            "path_mode": "both",
            "path_b": True,
            "environment": True,
        }
        self.tab.profile_combo.setCurrentIndex(self.tab.profile_combo.findText("Full"))
        self.tab.path_mode_combo.setCurrentIndex(self.tab.path_mode_combo.findData("both"))
        self.tab.chk_env.setChecked(True)
        recorded: list[CaptureStep] = []

        def acquire(step: CaptureStep) -> bool:
            recorded.append(step)
            if step.engine == "environment":
                self.tab.on_acquisition_result({"engine": "environment"}, error="env boom")
                return True
            self.tab.on_acquisition_result(
                {
                    "engine": SURVEY_BAND_SCAN,
                    "scan_mode": "all_bands",
                    "path": step.path,
                    "bands": {
                        "2.4ghz": {"segment_count": 1},
                        "5ghz": {"segment_count": 1},
                        "6ghz": {"segment_count": 1},
                    },
                    "incomplete": False,
                }
            )
            return True

        self.tab.bind_acquisition(acquire, lambda: False, lambda: None)
        self.tab._capture_position()
        self.assertEqual(
            [(s.engine, s.path) for s in recorded],
            [(SURVEY_BAND_SCAN, 0), ("environment", 0), (SURVEY_BAND_SCAN, 1)],
        )
        pt = self.tab._point("pt1")
        assert pt
        self.assertEqual(pt.captures[1].status, "failed")
        self.assertEqual(pt.captures[2].path, 1)
        self.assertEqual(pt.captures[2].status, "completed")


if __name__ == "__main__":
    unittest.main()