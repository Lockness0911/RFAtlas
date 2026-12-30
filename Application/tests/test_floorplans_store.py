"""Phase 040 floor plan storage."""

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.geometry import rect_vertices, room_dimensions, snap_point
from rfatlas.floorplans.models import Room, new_id
from rfatlas.floorplans.paths import plan_json_path
from rfatlas.floorplans.store import FloorPlanStore


class FloorPlanStoreTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_test_fp_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup)
        self.store = FloorPlanStore()

    def _cleanup(self):
        import shutil

        if self._root.is_dir():
            shutil.rmtree(self._root, ignore_errors=True)

    def test_create_save_reload(self):
        doc = self.store.create(title="Test house")
        fl = doc.floors[0]
        fl.rooms.append(
            Room(
                room_id=new_id("room"),
                name="Lounge",
                shape="rect",
                vertices=rect_vertices(0, 0, 5, 4),
            )
        )
        self.store.save(doc)
        again = self.store.load(doc.plan_id)
        self.assertEqual(again.title, "Test house")
        self.assertEqual(len(again.floors[0].rooms), 1)
        w, h = room_dimensions(again.floors[0].rooms[0])
        self.assertAlmostEqual(w, 5.0)
        self.assertAlmostEqual(h, 4.0)

    def test_duplicate_new_ids(self):
        doc = self.store.create(title="Original")
        copy = self.store.duplicate(doc.plan_id)
        self.assertNotEqual(copy.plan_id, doc.plan_id)
        self.assertTrue(plan_json_path(copy.plan_id).is_file())

    def test_export_archive(self):
        doc = self.store.create(title="Zip me")
        zpath = self._root / "out.zip"
        self.store.export_archive(doc.plan_id, zpath)
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
        self.assertTrue(any(n.endswith("plan.json") for n in names))

    def test_snap_point(self):
        p = snap_point(1.13, 2.37, 0.25)
        self.assertAlmostEqual(p.x, 1.25)
        self.assertAlmostEqual(p.y, 2.25)


if __name__ == "__main__":
    unittest.main()