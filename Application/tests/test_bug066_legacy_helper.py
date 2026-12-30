"""Focused BUG-066 legacy helper integrity coverage."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.hardware import privilege, trusted_modules


ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "Application" / "launcher" / "RFAtlasLauncher.cs"
PREPARE = ROOT / "Application" / "launcher" / "wsl_prepare.sh"
HELPER = ROOT / "Application" / "launcher" / "rfatlas_hw_helper.py"
LEGACY_HELPER_SHA256 = "7139190fc9442c428ba9b916b4f748799e8382b4d2c71d7eb59a98cd795c7065"
RFATLAS_HELPER_SHA256 = "3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"
PHASE037_SHA256 = "2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"


class Bug066LegacyHelperTests(unittest.TestCase):
    def test_launcher_pins_legacy_helper_hash_and_blocks_installed_fallback(self):
        text = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn(LEGACY_HELPER_SHA256, text)
        self.assertIn(RFATLAS_HELPER_SHA256, text)
        self.assertIn("if (InstalledMode)", text)
        self.assertIn("!InstalledMode && LegacyTrustedInstallValid", text)
        self.assertIn("stat -c '%u:%g'", text)
        self.assertIn(PHASE037_SHA256, text)

    def test_prepare_script_requires_hashes_and_installed_guard(self):
        text = PREPARE.read_text(encoding="utf-8")
        self.assertIn(LEGACY_HELPER_SHA256, text)
        self.assertIn(RFATLAS_HELPER_SHA256, text)
        self.assertIn("INSTALLED_MODE", text)
        self.assertIn("rfatlas_install.json", text)
        self.assertIn("root_owned_helper", text)
        self.assertIn("root_owned_module", text)
        self.assertIn("hardware_paths=rfatlas", text)

    def test_development_live_helper_is_current_rfatlas_helper(self):
        live = Path("/usr/local/lib/rfatlas/rfatlas-hw-helper")
        self.assertTrue(live.is_file())
        self.assertTrue(privilege.helper_trusted(live, RFATLAS_HELPER_SHA256))
        self.assertEqual(privilege.helper_path(), live)
        source_hash = privilege._file_sha256(HELPER)
        self.assertEqual(source_hash, RFATLAS_HELPER_SHA256)

    def test_installed_mode_never_selects_legacy_helper(self):
        with mock.patch("rfatlas.hardware.privilege.helper_trusted", return_value=False), mock.patch(
            "rfatlas.hardware.privilege.installed_rf_atlas", return_value=True
        ):
            self.assertEqual(privilege.helper_path(), privilege.HELPER)

    def test_development_legacy_fallback_requires_pinned_hash(self):
        def trusted(path, expected):
            return path == privilege.LEGACY_HELPER and expected == LEGACY_HELPER_SHA256

        with mock.patch("rfatlas.hardware.privilege.helper_trusted", side_effect=trusted), mock.patch(
            "rfatlas.hardware.privilege.installed_rf_atlas", return_value=False
        ):
            self.assertEqual(privilege.helper_path(), privilege.LEGACY_HELPER)

        with mock.patch("rfatlas.hardware.privilege.helper_trusted", return_value=False), mock.patch(
            "rfatlas.hardware.privilege.installed_rf_atlas", return_value=False
        ):
            self.assertEqual(privilege.helper_path(), privilege.HELPER)

    def test_helper_trusted_rejects_wrong_hash_and_untrusted_mode(self):
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(b"not-the-helper")
            path = Path(handle.name)
        try:
            os.chmod(path, 0o755)
            self.assertFalse(privilege.helper_trusted(path, RFATLAS_HELPER_SHA256))
            info = path.lstat()
            if info.st_uid != 0:
                self.assertFalse(privilege.helper_trusted(path, privilege._file_sha256(path)))
        finally:
            path.unlink(missing_ok=True)

    def test_installed_mode_blocks_legacy_module_fallback(self):
        with mock.patch("rfatlas.hardware.trusted_modules.TRUSTED_MODULE_ROOT", Path("/tmp/rfatlas-missing-modules")), mock.patch(
            "rfatlas.hardware.trusted_modules.installed_rf_atlas", return_value=True
        ):
            selected = trusted_modules.trusted_module_path("Phase037")
            self.assertEqual(selected, Path("/tmp/rfatlas-missing-modules/Phase037/8852cu.ko"))
            self.assertNotIn("wrdt", str(selected))


class Bug066PreservationTests(unittest.TestCase):
    def test_phase037_regulatory_and_la_trigger_are_unchanged(self):
        helper = (ROOT / "Application" / "launcher" / "rfatlas_hw_helper.py").read_text(encoding="utf-8")
        prepare = PREPARE.read_text(encoding="utf-8")
        la = (ROOT / "Application" / "rfatlas" / "acquisition" / "la_capture_engine.py").read_text(encoding="utf-8")
        recovery = (ROOT / "Application" / "rfatlas" / "hardware" / "recovery.py").read_text(encoding="utf-8")
        self.assertIn('cmd == "regulatory-au"', helper)
        self.assertIn("regulatory-au", prepare)
        self.assertIn('LA_BB_TRIGGER_CMD = "bb lamode 1 0 0 1 400 0 0 0 7 0"', la)
        self.assertIn("ensure_regulatory_au()", recovery)
        self.assertEqual(
            privilege._file_sha256(ROOT / "Builds" / "Phase037" / "8852cu.ko"),
            PHASE037_SHA256,
        )
        self.assertTrue((ROOT / "Application" / "backup" / "phase045_4d_2_known_good" / "CHECKPOINT.txt").is_file())
