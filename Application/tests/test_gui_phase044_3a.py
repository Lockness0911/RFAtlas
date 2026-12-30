"""Phase 044.3a acquisition settings dialog lifecycle."""

from __future__ import annotations

import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from rfatlas.surveys.acq_settings import load_acquisition_settings
from rfatlas.surveys.models import SurveyMode
from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import GuiTestCase, seed_floor_plan_fixture


class Phase0443aAcquisitionDialogTests(GuiTestCase):
    def _open_survey_tab(self):
        seed_floor_plan_fixture(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        return window, tab

    def _open_dialog(self, tab) -> None:
        tab._show_acquisition_settings()
        self.harness.pump(40)
        self.assertTrue(tab._acq_dialog.isVisible())
        self.assertTrue(tab._acq_dialog.isModal())

    def test_save_and_close_on_first_click(self):
        _window, tab = self._open_survey_tab()
        self._open_dialog(tab)
        tab.profile_combo.setCurrentIndex(tab.profile_combo.findText("Full"))
        self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=80)
        self.assertFalse(tab._acq_dialog.isVisible())

    def test_close_with_window_x(self):
        _window, tab = self._open_survey_tab()
        self._open_dialog(tab)
        tab._acq_dialog.close()
        self.harness.pump(80)
        self.assertFalse(tab._acq_dialog.isVisible())

    def test_close_with_escape(self):
        _window, tab = self._open_survey_tab()
        self._open_dialog(tab)
        QTest.keyClick(tab._acq_dialog, Qt.Key.Key_Escape)
        self.harness.pump(80)
        self.assertFalse(tab._acq_dialog.isVisible())

    def test_reopen_and_change_receiver_path(self):
        _window, tab = self._open_survey_tab()
        self._open_dialog(tab)
        tab.profile_combo.setCurrentIndex(tab.profile_combo.findText("Full"))
        tab.path_mode_combo.setCurrentIndex(tab.path_mode_combo.findData("b"))
        tab.chk_env.setChecked(True)
        self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=80)
        self.assertFalse(tab._acq_dialog.isVisible())

        self._open_dialog(tab)
        self.assertEqual(tab.profile_combo.currentText(), "Full")
        self.assertEqual(tab.path_mode_combo.currentData(), "b")
        self.assertTrue(tab.chk_env.isChecked())
        tab.path_mode_combo.setCurrentIndex(tab.path_mode_combo.findData("both"))
        self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=80)
        saved = load_acquisition_settings()
        self.assertEqual(saved.get("path_mode"), "both")
        self.assertTrue(saved.get("environment"))

    def test_open_close_twenty_times(self):
        _window, tab = self._open_survey_tab()
        dialog_id = id(tab._acq_dialog)
        for i in range(20):
            self._open_dialog(tab)
            self.assertEqual(id(tab._acq_dialog), dialog_id)
            if i % 3 == 0:
                self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=40)
            elif i % 3 == 1:
                tab._acq_dialog.close()
                self.harness.pump(40)
            else:
                QTest.keyClick(tab._acq_dialog, Qt.Key.Key_Escape)
                self.harness.pump(40)
            self.assertFalse(tab._acq_dialog.isVisible(), f"cycle {i}")

    def test_restart_persists_settings_and_capture_remains_available(self):
        window, tab = self._open_survey_tab()
        self._open_dialog(tab)
        tab.profile_combo.setCurrentIndex(tab.profile_combo.findText("Full"))
        tab.path_mode_combo.setCurrentIndex(tab.path_mode_combo.findData("a"))
        tab.chk_env.setChecked(True)
        self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=80)

        window = self.harness.restart_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        self._open_dialog(tab)
        self.assertEqual(tab.profile_combo.currentText(), "Full")
        self.assertEqual(tab.path_mode_combo.currentData(), "a")
        self.assertTrue(tab.path_mode_combo.isVisible())
        self.assertTrue(tab.chk_env.isChecked())
        self.harness.click(tab._acq_dialog.save_and_close_button(), wait_ms=80)
        self.assertFalse(tab._acq_dialog.isVisible())
        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData(SurveyMode.MANUAL.value))
        self.harness.pump()
        self.assertTrue(tab.btn_capture_manual.isEnabled())
        self.assertTrue(tab.btn_env_manual.isEnabled())
        self.assertTrue(tab.btn_capture_manual.isVisible())


if __name__ == "__main__":
    unittest.main()
