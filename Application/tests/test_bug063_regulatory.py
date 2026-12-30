"""Focused BUG-063 regulatory restore coverage."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from rfatlas.hardware.errors import HardwareError
from rfatlas.hardware.radio import ensure_regulatory_au, verify_regulatory_au


ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "Application" / "launcher" / "rfatlas_hw_helper.py"
PREPARE = ROOT / "Application" / "launcher" / "wsl_prepare.sh"
PROVISION = ROOT / "Application" / "installer" / "provision_wsl.sh"
INSTALLER = ROOT / "Application" / "launcher" / "install_hw_permissions.sh"


class Bug063RegulatoryTests(unittest.TestCase):
    def test_helper_restores_australian_regulatory_domain(self):
        text = HELPER.read_text(encoding="utf-8")
        self.assertIn('cmd == "regulatory-au"', text)
        self.assertIn("force_sysfs_fallback", text)
        self.assertIn("regulatory.db.p7s", text)
        self.assertIn('["/usr/sbin/iw", "reg", "set", "AU"]', text)
        self.assertNotIn('iw", "reg", "set", args', text)

    def test_prepare_and_provision_require_wireless_regdb(self):
        prepare = PREPARE.read_text(encoding="utf-8")
        provision = PROVISION.read_text(encoding="utf-8")
        installer = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("regulatory-au", prepare)
        self.assertIn("regulatory.db", prepare)
        self.assertIn("wireless-regdb", provision)
        self.assertIn("regulatory.db.p7s", provision)
        self.assertIn("rfatlas_firmware_end", installer)

    def test_ensure_regulatory_au_keeps_enforcement(self):
        with mock.patch("rfatlas.hardware.radio._run_iw", return_value="country AU: DFS-ETSI"):
            verify_regulatory_au()
            ensure_regulatory_au()

        with mock.patch("rfatlas.hardware.radio._run_iw", return_value="country 00: DFS-UNSET"):
            with self.assertRaises(HardwareError):
                verify_regulatory_au()

        calls = {"n": 0}

        def fake_iw(*_args):
            calls["n"] += 1
            if calls["n"] == 1:
                return "country 00: DFS-UNSET"
            return "country AU: DFS-ETSI"

        completed = mock.Mock(returncode=0, stdout="regulatory=AU\n", stderr="")
        with mock.patch("rfatlas.hardware.radio._run_iw", side_effect=fake_iw):
            with mock.patch("rfatlas.hardware.privilege.privileged_argv", return_value=["sudo", "-n", "helper", "regulatory-au"]):
                with mock.patch("rfatlas.hardware.radio.run_subprocess", return_value=completed):
                    ensure_regulatory_au()


if __name__ == "__main__":
    unittest.main()
