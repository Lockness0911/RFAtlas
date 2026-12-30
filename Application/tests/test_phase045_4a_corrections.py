"""Focused Phase 045.4a corrections for BUG-050 through BUG-053."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import MODE_CONNECTION, ConnectionConfig
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.hardware.errors import HardwareError
from rfatlas.ui.floor_plan.tab import FloorPlanTab
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class Bug050HardwarePresenceTests(unittest.TestCase):
    def _controller(self) -> AcquisitionController:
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
                return_value=[],
            ),
            mock.patch(
                "rfatlas.acquisition.controller.read_hardware_channel",
                side_effect=HardwareError("skip"),
            ),
        ):
            return AcquisitionController()

    def test_intentional_reload_does_not_report_removal(self):
        controller = self._controller()
        controller._driver_recovery_in_progress = True
        with mock.patch(
            "rfatlas.acquisition.controller.interface_ready", return_value=False
        ):
            changed = controller.refresh_hardware_presence()
        self.assertFalse(changed)
        self.assertTrue(controller.hardware_available)
        self.assertNotEqual(controller.hardware_error, "RTL8852CU adapter was removed")

    def test_renamed_interface_is_rebound(self):
        controller = self._controller()
        rebound = mock.MagicMock()
        rebound.interface = "wlan1"
        rebound.available = True
        with (
            mock.patch(
                "rfatlas.acquisition.controller.interface_ready", return_value=False
            ),
            mock.patch(
                "rfatlas.acquisition.controller.list_interfaces", return_value=["wlan1"]
            ),
            mock.patch(
                "rfatlas.acquisition.controller.RealtekTransport", return_value=rebound
            ),
        ):
            changed = controller.refresh_hardware_presence()
        self.assertFalse(changed)
        self.assertTrue(controller.hardware_available)
        self.assertEqual(controller.transport.interface, "wlan1")

    def test_transient_unreadiness_waits_before_removal(self):
        controller = self._controller()
        with (
            mock.patch(
                "rfatlas.acquisition.controller.interface_ready", return_value=False
            ),
            mock.patch(
                "rfatlas.acquisition.controller.list_interfaces", return_value=[]
            ),
        ):
            first = controller.refresh_hardware_presence()
            self.assertFalse(first)
            self.assertTrue(controller.hardware_available)
            second = controller.refresh_hardware_presence()
        self.assertTrue(second)
        self.assertFalse(controller.hardware_available)
        self.assertEqual(controller.hardware_error, "RTL8852CU adapter was removed")

    def test_removed_banner_clears_when_hardware_returns(self):
        controller = self._controller()
        controller.invalidate_hardware("RTL8852CU adapter was removed")
        with (
            mock.patch(
                "rfatlas.acquisition.controller.hardware_present", return_value=True
            ),
            mock.patch.object(controller, "initialize_hardware", return_value=True),
        ):
            changed = controller.refresh_hardware_presence()
        self.assertTrue(changed)


class Bug051SamplingTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug051_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_one_second_interval_is_not_bound_by_slow_helper_design(self):
        helper = Path(__file__).resolve().parents[1] / "rfatlas" / "connection" / "windows_wlan.ps1"
        text = helper.read_text(encoding="utf-8")
        self.assertIn("function Get-NicTable", text)
        self.assertNotIn(
            "Get-NetAdapter | Where-Object { $_.InterfaceDescription -eq $description }",
            text,
        )

    def test_connection_only_records_near_configured_interval(self):
        monitor = ConnectionMonitor(MockConnectionBackend())
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=5.0,
            dns_interval_s=10.0,
            duration_s=1.0,
            record=False,
        )
        started = time.monotonic()
        monitor.start(config)
        deadline = time.monotonic() + 2.5
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        elapsed = time.monotonic() - started
        samples = monitor.stats.get("samples", 0)
        self.assertGreaterEqual(samples, 4)
        self.assertLess(elapsed, 2.5)

    def test_linux_backend_skips_missing_nmcli_quickly(self):
        from rfatlas.connection import linux as linux_backend

        linux_backend._NMCLI_AVAILABLE = None
        started = time.monotonic()
        text = linux_backend._nmcli(["device"])
        elapsed = time.monotonic() - started
        self.assertEqual(text, "")
        self.assertLess(elapsed, 0.5)


class Bug052FloorPlanImportTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug052_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))
        self.store = FloorPlanStore()

    def test_export_then_import_round_trip(self):
        doc = self.store.create(title="Imported property")
        archive = self._root / "plan.zip"
        self.store.export_archive(doc.plan_id, archive)
        imported = self.store.import_archive(archive)
        self.assertEqual(imported.title, "Imported property")
        self.assertNotEqual(imported.plan_id, doc.plan_id)
        titles = {item.title for item in self.store.list_plans()}
        self.assertIn("Imported property", titles)

    def test_zip_slip_is_rejected(self):
        archive = self._root / "slip.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../escape/plan.json", "{}")
        with self.assertRaises(ValueError):
            self.store.import_archive(archive)
        self.assertFalse((self._root / "escape").exists())

    def test_invalid_json_is_rejected(self):
        archive = self._root / "bad.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("floorplan_bad/plan.json", "{not-json")
        with self.assertRaises(ValueError):
            self.store.import_archive(archive)

    def test_floor_plan_tab_exposes_archive_import(self):
        _app()
        tab = FloorPlanTab()
        try:
            self.assertTrue(hasattr(tab, "btn_import_archive"))
            self.assertEqual(tab.btn_import_archive.text(), "Import archive…")
        finally:
            tab.close()


class Bug053SiteSurveyPropertyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug053_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_property_created_after_startup_appears_on_refresh(self):
        tab = SiteSurveyTab()
        try:
            self.assertEqual(tab.plan_combo.count(), 0)
            FloorPlanStore().create(title="Ground Floor")
            self.assertEqual(tab.plan_combo.count(), 0)
            tab.refresh_plans()
            self.assertEqual(tab.plan_combo.count(), 1)
            self.assertEqual(tab.plan_combo.currentText(), "Ground Floor")
            self.assertIsNotNone(tab._plan_doc)
            self.assertEqual(tab._plan_doc.title, "Ground Floor")
        finally:
            tab.close()

    def test_show_event_rediscovers_saved_property(self):
        FloorPlanStore().create(title="Ground Floor")
        tab = SiteSurveyTab()
        try:
            tab.plan_combo.clear()
            tab._plan_doc = None
            tab.show()
            QApplication.processEvents()
            self.assertGreaterEqual(tab.plan_combo.count(), 1)
            self.assertEqual(tab.plan_combo.currentText(), "Ground Floor")
            self.assertIsNotNone(tab._plan_doc)
        finally:
            tab.close()


if __name__ == "__main__":
    unittest.main()
