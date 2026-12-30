"""LA session log tests."""

import tempfile
import unittest
from pathlib import Path
from rfatlas.acquisition import la_diagnostic_log as log_mod


class LaDiagnosticLogTests(unittest.TestCase):

    def test_writes_session_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with log_mod.LaSessionLog(log_root=Path(tmp)) as session:
                session.log_line("probe")
                path = session.path
            self.assertTrue(path.is_file())
            body = path.read_text(encoding="utf-8")
            self.assertIn("probe", body)
            self.assertIn("session_end", body)


if __name__ == "__main__":
    unittest.main()