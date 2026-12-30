"""BUG-036: RF Atlas starts without RTL8852CU hardware."""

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

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.connection.models import MODE_CONNECTION, MODE_RF
from rfatlas.hardware.errors import HardwareError
from rfatlas.hardware.radio import plan_from_key
from rfatlas.hardware.transport import UnavailableTransport
from rfatlas.ui.connection_tab import ConnectionDiagnosticsTab
from rfatlas.ui.main_window import MainWindow


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class Bug036OptionalHardwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug036_"))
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

    def test_startup_without_rf_hardware(self):
        with mock.patch(
            "rfatlas.acquisition.controller.RealtekTransport",
            side_effect=HardwareError("RTL8852CU driver not loaded"),
        ):
            controller = AcquisitionController()
            self.assertFalse(controller.hardware_available)
            self.assertEqual(controller.hardware_error, "RTL8852CU driver not loaded")
            self.assertIsInstance(controller.transport, UnavailableTransport)
            window = MainWindow()
            try:
                QCoreApplication.processEvents()
                self.assertFalse(window.controller.hardware_available)
                self.assertIn("RF hardware unavailable", window.connection.text())
                self.assertIn("RTL8852CU driver not loaded", window.connection.text())
                self.assertFalse(window._btn_rf_capture.isEnabled())
                self.assertFalse(window._btn_rf_live.isEnabled())
                self.assertFalse(window._btn_bb_capture.isEnabled())
                self.assertFalse(window._btn_env_capture.isEnabled())
                self.assertTrue(window._btn_recover.isEnabled())
                self.assertIsNotNone(window.sessions_tab)
                self.assertIsNotNone(window.floor_plan_tab)
                self.assertIsNotNone(window.site_survey_tab)
                self.assertIsNotNone(window.survey_heatmap_tab)
                self.assertEqual(
                    window.connection_tab.mode_combo.currentData(),
                    MODE_CONNECTION,
                )
                self.assertTrue(window.connection_tab.btn_start.isEnabled())
            finally:
                window.shutdown_acquisition(force=True)
                window.close()

    def test_connection_only_available_without_rf_hardware(self):
        tab = ConnectionDiagnosticsTab(rf_acquire=None, env_acquire=None, channel_catalog=[])
        try:
            tab.set_rf_hardware_available(False)
            self.assertEqual(tab.mode_combo.currentData(), MODE_CONNECTION)
            rf_item = tab.mode_combo.model().item(tab.mode_combo.findData(MODE_RF))
            self.assertIsNotNone(rf_item)
            self.assertFalse(rf_item.isEnabled())
            tab.duration_spin.setValue(1)
            tab.chk_record.setChecked(False)
            tab.start_monitoring()
            self.assertTrue(tab.monitor.running)
            self.assertEqual(tab.monitor.config.mode, MODE_CONNECTION)
            self.assertFalse(tab.monitor.config.rf_recording)
            tab.stop_monitoring()
        finally:
            tab.monitor.stop()
            tab.close()

    def test_normal_hardware_initialization(self):
        catalog = [plan_from_key("5ghz", 36)]
        transport = mock.MagicMock()
        transport.interface = "wlan0"
        transport.available = True
        with (
            mock.patch(
                "rfatlas.acquisition.controller.RealtekTransport",
                return_value=transport,
            ),
            mock.patch(
                "rfatlas.acquisition.controller.discover_channels",
                return_value=catalog,
            ),
            mock.patch(
                "rfatlas.acquisition.controller.read_hardware_channel",
                side_effect=HardwareError("skip"),
            ),
        ):
            controller = AcquisitionController()
        self.assertTrue(controller.hardware_available)
        self.assertEqual(controller.hardware_error, "")
        self.assertEqual(controller.transport.interface, "wlan0")
        self.assertEqual(controller.channel_catalog, catalog)
