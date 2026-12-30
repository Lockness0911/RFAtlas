"""Phase 044.3 acquisition lifecycle GUI checks."""

from __future__ import annotations

import unittest

from rfatlas.testing.gui_harness import GuiTestCase, seed_floor_plan_fixture
from rfatlas.ui.acquisition_runtime import AcquisitionRuntimeState


class Phase0443GuiLifecycleTests(GuiTestCase):
    def test_close_acquisition_settings_on_first_click(self):
        seed_floor_plan_fixture(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        tab._show_acquisition_settings()
        self.harness.pump(40)
        self.assertTrue(tab._acq_dialog.isVisible())
        tab.profile_combo.setCurrentIndex(tab.profile_combo.findText("Full"))
        close_btn = tab._acq_dialog.save_and_close_button()
        self.assertIsNotNone(close_btn)
        self.harness.click(close_btn, wait_ms=80)
        self.assertFalse(tab._acq_dialog.isVisible())

    def test_survey_buttons_restore_after_band_scan_pending_clears(self):
        seed_floor_plan_fixture(self.harness.rfatlas_root)
        window = self.harness.launch_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        tab.apply_acquisition_runtime(
            AcquisitionRuntimeState(
                worker_busy=False,
                band_scan_active=False,
                survey_band_scan_pending=True,
            )
        )
        self.assertFalse(tab.btn_capture_manual.isEnabled())
        self.assertFalse(tab.btn_env_manual.isEnabled())
        self.assertTrue(tab.btn_cancel_cap_manual.isEnabled())
        tab.apply_acquisition_runtime(AcquisitionRuntimeState())
        self.assertTrue(tab.btn_capture_manual.isEnabled())
        self.assertTrue(tab.btn_env_manual.isEnabled())
        self.assertFalse(tab.btn_cancel_cap_manual.isEnabled())


if __name__ == "__main__":
    unittest.main()
