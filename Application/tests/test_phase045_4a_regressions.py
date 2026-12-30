"""Focused BUG-054, BUG-056 and BUG-057 regression tests."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu

from rfatlas.archives import read_archive_kind
from rfatlas.connection.mock import MockConnectionBackend


class DelayedMockBackend(MockConnectionBackend):
    def list_adapters(self):
        time.sleep(0.35)
        return super().list_adapters()
from rfatlas.connection.models import MODE_CONNECTION, ConnectionConfig, ConnectionSample
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.store import ConnectionStore
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.store import SessionStore
from rfatlas.ui.connection_tab import ConnectionDiagnosticsTab
from rfatlas.ui.popup_guard import close_combo_popups, prepare_menu
from rfatlas.ui.sessions_tab import SessionsTab, _connection_index


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


class Bug054StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug054_"))
        self._env = mock.patch.dict(
            os.environ,
            {"RFATLAS_ROOT": str(self._root), "RFATLAS_CONNECTION_PLATFORM": "mock"},
        )
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_start_shows_initialization_before_elapsed_time(self):
        tab = ConnectionDiagnosticsTab()
        try:
            with mock.patch("rfatlas.ui.connection_tab.create_backend", return_value=DelayedMockBackend()):
                started = time.monotonic()
                tab.start_monitoring()
                self.assertLess(time.monotonic() - started, 0.5)
                self.assertTrue(tab.monitor.running)
                self.assertIn("Initializing", tab.status_label.text())
                snap = tab.monitor.snapshot()
                self.assertTrue(snap["initializing"])
                self.assertEqual(snap["elapsed_s"], 0.0)
                deadline = time.monotonic() + 2.0
                while tab.monitor.stats.get("samples", 0) < 1 and time.monotonic() < deadline:
                    QApplication.processEvents()
                    time.sleep(0.02)
                QApplication.processEvents()
            self.assertGreaterEqual(tab.monitor.stats.get("samples", 0), 1)
            snap = tab.monitor.snapshot()
            self.assertFalse(snap["initializing"])
            self.assertIsNotNone(snap["started_monotonic"])
            self.assertGreaterEqual(tab._last_plotted_samples, 1)
            self.assertLess(snap["elapsed_s"], 1.0)
            tab.stop_monitoring()
            stop_deadline = time.monotonic() + 3.0
            while tab._stopping and time.monotonic() < stop_deadline:
                QApplication.processEvents()
                time.sleep(0.02)
            self.assertTrue(tab.btn_start.isEnabled())
        finally:
            tab.shutdown()
            tab.close()

    def test_elapsed_starts_with_first_sample(self):
        monitor = ConnectionMonitor(DelayedMockBackend())
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=5.0,
            dns_interval_s=10.0,
            record=False,
        )
        started = time.monotonic()
        monitor.start(config)
        self.assertIsNone(monitor.snapshot()["started_monotonic"])
        self.assertTrue(monitor.snapshot()["initializing"])
        deadline = time.monotonic() + 2.0
        while monitor.stats.get("samples", 0) < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        first = monitor.snapshot()
        self.assertGreaterEqual(first["stats"]["samples"], 1)
        self.assertIsNotNone(first["started_monotonic"])
        self.assertGreater(time.monotonic() - started, 0.3)
        self.assertLess(first["elapsed_s"], 0.2)
        time.sleep(0.25)
        later = monitor.snapshot()
        self.assertGreater(later["elapsed_s"], 0.2)
        monitor.stop()


class Bug056ImportTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bug056_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def _record(self) -> tuple[ConnectionStore, dict, Path]:
        store = ConnectionStore()
        manifest = store.create(
            ConnectionConfig(mode=MODE_CONNECTION, record=True),
            title="Imported connection",
        )
        for index in range(3):
            store.append_sample(
                manifest["session_id"],
                ConnectionSample(
                    utc=_utc(),
                    monotonic_s=float(index),
                    state="connected",
                    ssid="LabNet",
                    signal_quality_pct=80.0,
                ),
            )
        store.finish(manifest["session_id"])
        archive = self._root / "connection.zip"
        store.export_archive(manifest["session_id"], archive)
        return store, manifest, archive

    def test_export_delete_import_restores_samples_and_linked_session(self):
        store, manifest, archive = self._record()
        conn_id = manifest["session_id"]
        linked = manifest["linked_session_id"]
        self.assertEqual(read_archive_kind(archive), "connection")
        store.delete_session(conn_id)
        self.assertFalse(store.folder(conn_id).exists())
        self.assertEqual(SessionStore().list_sessions(), [])
        imported = store.import_archive(archive)
        self.assertEqual(imported["session_id"], conn_id)
        self.assertEqual(imported["linked_session_id"], linked)
        samples = store.load_samples(conn_id)
        self.assertEqual(len(samples), 3)
        self.assertEqual(samples[0].ssid, "LabNet")
        sessions = SessionStore().list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].session_id, linked)
        index = _connection_index()
        self.assertIn(linked, index)
        self.assertEqual(index[linked]["session_id"], conn_id)
        self.assertEqual(len(store.load_samples(index[linked]["session_id"])), 3)

    def test_reimport_remaps_ids_without_duplicate_links(self):
        store, manifest, archive = self._record()
        imported = store.import_archive(archive)
        self.assertNotEqual(imported["session_id"], manifest["session_id"])
        self.assertNotEqual(imported["linked_session_id"], manifest["linked_session_id"])
        sessions = SessionStore().list_sessions()
        self.assertEqual(len(sessions), 2)
        index = _connection_index()
        self.assertEqual(len(index), 2)
        for session in sessions:
            self.assertIn(session.session_id, index)
            self.assertEqual(len(store.load_samples(index[session.session_id]["session_id"])), 3)

    def test_sessions_export_and_import_keep_connection_samples(self):
        _app()
        store, manifest, _archive = self._record()
        tab = SessionsTab(SessionRecorder(), playback_callback=lambda *a, **k: None)
        opened: list[str] = []
        tab.connection_review_callback = opened.append
        try:
            tab.refresh_sessions()
            linked = manifest["linked_session_id"]
            archive = self._root / "from_sessions.zip"
            ConnectionStore().export_archive(manifest["session_id"], archive)
            store.delete_session(manifest["session_id"])
            imported = ConnectionStore().import_archive(archive)
            tab.refresh_sessions()
            self.assertEqual(len(store.load_samples(imported["session_id"])), 3)
            self.assertEqual(len(SessionStore().list_sessions()), 1)
            tab._open_session(str(imported["linked_session_id"]))
            self.assertEqual(opened, [imported["session_id"]])
            self.assertIn("3 connection samples", tab.open_status.text())
            item_text = ""
            for row in range(tab.session_list.count()):
                item_text += tab.session_list.item(row).text()
            self.assertIn("3 connection samples", item_text)
            self.assertNotIn("0 meas", item_text)
        finally:
            tab.close()

    def test_session_only_connection_archive_is_detected_as_missing_data(self):
        _app()
        store, manifest, _archive = self._record()
        linked = manifest["linked_session_id"]
        session_zip = self._root / "session_only.zip"
        SessionStore().export_session_zip(linked, session_zip)
        store.delete_session(manifest["session_id"])
        restored = SessionStore().import_archive(session_zip)
        self.assertEqual(restored.measurement_count, 0)
        self.assertIsNone(_connection_index().get(restored.session_id))
        tab = SessionsTab(SessionRecorder(), playback_callback=lambda *a, **k: None)
        try:
            tab.refresh_sessions()
            text = tab.session_list.item(0).text()
            self.assertIn("connection data missing", text)
        finally:
            tab.close()


class Bug057MenuPopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def test_menu_hide_and_close_popups_dismiss_export_menu(self):
        menu = prepare_menu(QMenu())
        menu.addAction("Export archive…")
        menu.popup(menu.pos())
        QApplication.processEvents()
        self.assertTrue(menu.isVisible())
        menu.hide()
        QApplication.processEvents()
        close_combo_popups()
        QApplication.processEvents()
        self.assertFalse(menu.isVisible())
        handle = menu.windowHandle()
        if handle is not None:
            self.assertFalse(handle.isVisible())
        menu.popup(menu.pos())
        QApplication.processEvents()
        close_combo_popups()
        QApplication.processEvents()
        self.assertFalse(menu.isVisible())
        menu.close()


if __name__ == "__main__":
    unittest.main()
