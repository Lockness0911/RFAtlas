"""Session data path isolation (RFATLAS_ROOT must apply at runtime)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class SessionPathsTests(unittest.TestCase):

    def test_sessions_root_follows_rfatlas_root(self):
        import rfatlas.sessions.paths as paths

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"RFATLAS_ROOT": tmp}):
                root = paths.sessions_root()
                self.assertEqual(root, Path(tmp) / "Data" / "Sessions")
                paths.ensure_sessions_root()
                self.assertTrue(root.is_dir())


if __name__ == "__main__":
    unittest.main()