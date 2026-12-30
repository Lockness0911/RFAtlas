"""Site survey storage."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.surveys.models import (
    FloorPlanSnapshot,
    SurveyDocument,
    SurveyPoint,
    SurveyStatus,
    new_survey_id,
)
from rfatlas.surveys.store import SurveyStore


class SurveyStoreTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_srv_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        import shutil

        shutil.rmtree(self._root, ignore_errors=True)

    def test_create_load_save(self):
        doc = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="Living test",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={"sweep_count": 2},
            floor_plan=FloorPlanSnapshot("plan1", "rev1", "Home"),
            floor_id="floor1",
            room_ids=["room1"],
            grid_spacing_m=1.5,
            created_at="",
            updated_at="",
            points=[
                SurveyPoint("sp1", "floor1", "room1", 1.0, 2.0, label="A"),
            ],
        )
        store = SurveyStore()
        store.create(doc)
        again = store.load(doc.survey_id)
        self.assertEqual(again.name, "Living test")
        self.assertEqual(len(again.points), 1)
        again.status = SurveyStatus.IN_PROGRESS.value
        store.save(again)
        self.assertEqual(store.load(doc.survey_id).status, SurveyStatus.IN_PROGRESS.value)


if __name__ == "__main__":
    unittest.main()