"""Application startup and shutdown smoke tests."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from rfatlas.hardware.radio import plan_from_key
from rfatlas.ui.floor_plan_tab import FloorPlanTab
from rfatlas.ui.main_window import MainWindow


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class MainWindowStartupTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_startup_"))
        self._env = mock.patch.dict(
            os.environ,
            {"RFATLAS_ROOT": str(self._root), "RFATLAS_CONNECTION_PLATFORM": "mock"},
        )
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        import shutil

        if self._root.is_dir():
            shutil.rmtree(self._root, ignore_errors=True)

    def test_floor_plan_tab_constructs(self):
        tab = FloorPlanTab()
        self.assertIsNotNone(tab.editor)
        tab.btn_del_obj.clicked.emit()

    def test_main_window_construct_and_shutdown(self):
        catalog = [plan_from_key("5ghz", 36)]
        ctrl = mock.MagicMock()
        ctrl.transport.interface = "wlan0"
        ctrl.verified_channel = catalog[0]
        with (
            mock.patch(
                "rfatlas.ui.main_window.discover_channels",
                return_value=catalog,
            ),
            mock.patch(
                "rfatlas.ui.main_window.AcquisitionController",
                return_value=ctrl,
            ),
            mock.patch("rfatlas.ui.main_window.AcquisitionWorker"),
        ):
            window = MainWindow()
            self.assertIsNotNone(window.floor_plan_tab)
            self.assertIsNotNone(window.site_survey_tab)
            self.assertIsNotNone(window.acq_thread)
            self.assertTrue(window.acq_thread.isRunning())
            QCoreApplication.processEvents()
            window.close()
            self.assertTrue(window.shutdown_acquisition(force=True))

    def test_main_window_import_entry_smoke(self):
        """Same construction path as rfatlas.__main__ without exec()."""
        catalog = [plan_from_key("5ghz", 36)]
        ctrl = mock.MagicMock()
        ctrl.transport.interface = "wlan0"
        ctrl.verified_channel = catalog[0]
        with (
            mock.patch(
                "rfatlas.ui.main_window.discover_channels",
                return_value=catalog,
            ),
            mock.patch(
                "rfatlas.ui.main_window.AcquisitionController",
                return_value=ctrl,
            ),
            mock.patch("rfatlas.ui.main_window.AcquisitionWorker"),
        ):
            window = MainWindow()
            window.show()
            QCoreApplication.processEvents()
            window.shutdown_acquisition(force=True)
            window.close()


if __name__ == "__main__":
    unittest.main()