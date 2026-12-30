"""BUG-014 environmental parsing, triggering and missing-value handling."""

from __future__ import annotations

import unittest
from unittest import mock

from rfatlas.acquisition.environment import (
    RESULT_COMMAND,
    TRIGGER_COMMAND,
    EnvironmentMonitor,
    parse_environment_report,
    parse_noise_dbm,
)
from rfatlas.hardware.errors import HardwareError


SAMPLE_REPORT = """
[CLM/IFS_CLM/EDCCA_CLM rpt]ccx_rpt_stamp = 122
{Tx, CCA_sec, EDCCA_p20, EDCCA_exclu_CCA} = {1, 0, 0, 0} %
FA{CCK, OFDM}={2, 3} %, CCA_exclu_FA{CCK, OFDM}={0, 0} %
[IFS] Time(us):[his, ifs_avg(us), cca_avg(us)], total cnt=44
[NHM]{Tx, Idle, CCA_p20} = {1, 99, 0} %, nhm_ratio = 12 %
[NHM]  (pwr:17.0)[00  00  00  00  00  00  00  00  00  00  00]
fahm_rpt_stamp = 9
[FAHM]  (pwr:16.5)[00]
{FA, CRC_err} = {4, 1} %
"""


class EnvironmentIntegrityTests(unittest.TestCase):
    def test_parser_keeps_reported_zeros_and_missing_as_none(self):
        parsed = parse_environment_report(SAMPLE_REPORT)
        self.assertEqual(122, parsed["ccx_rpt_stamp"])
        self.assertEqual(0, parsed["cca_secondary"])
        self.assertEqual(0, parsed["edcca_primary"])
        self.assertEqual(99, parsed["idle_percent"])
        self.assertEqual(0, parsed["cca_primary"])
        self.assertEqual(17.0, parsed["nhm_pwr"])
        self.assertEqual(44, parsed["ifs_total_count"])
        missing = parse_environment_report("no measurements here")
        self.assertIsNone(missing["idle_percent"])
        self.assertIsNone(missing["cca_primary"])
        self.assertIsNone(missing["nhm_pwr"])
        self.assertIsNone(parse_noise_dbm("noise missing"))

    def test_capture_triggers_fresh_report(self):
        transport = mock.Mock()
        transport.command.side_effect = [
            "Set Result=0x0",
            SAMPLE_REPORT,
        ]
        transport.noise.return_value = "noise=-93(dBm)\n"
        monitor = EnvironmentMonitor(transport)
        with mock.patch("rfatlas.acquisition.environment.time.sleep"):
            result = monitor.capture()
        self.assertEqual(TRIGGER_COMMAND, transport.command.call_args_list[0].args[0])
        self.assertEqual(RESULT_COMMAND, transport.command.call_args_list[1].args[0])
        self.assertEqual("triggered", result["measurement_mode"])
        self.assertEqual(-93, result["noise_dbm"])
        self.assertFalse(result["noise_calibrated"])
        self.assertEqual(SAMPLE_REPORT, result["raw"])
        self.assertEqual("Set Result=0x0", result["trigger_raw"])
        self.assertIn("nhm_pwr - 110", result["noise_note"])

    def test_missing_report_does_not_become_zero(self):
        transport = mock.Mock()
        transport.command.side_effect = ["Set Result=0x0", "Get CCX_rpt all Fail\nGet NHM_rpt Fail\n"]
        transport.noise.return_value = ""
        monitor = EnvironmentMonitor(transport)
        with mock.patch("rfatlas.acquisition.environment.time.sleep"):
            with self.assertRaises(HardwareError):
                monitor.capture()


if __name__ == "__main__":
    unittest.main()
