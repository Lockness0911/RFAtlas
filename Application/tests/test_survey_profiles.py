"""Survey capture profiles."""

import unittest

from rfatlas.surveys.profiles import (
    SURVEY_BAND_SCAN,
    full_profile_steps,
    quick_profile_steps,
    steps_for_profile,
)


class SurveyProfileTests(unittest.TestCase):

    def test_full_profile_uses_tri_band_scan(self):
        steps = full_profile_steps()
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].engine, SURVEY_BAND_SCAN)
        self.assertEqual(steps[0].config.get("scan_mode"), "all_bands")
        self.assertEqual(steps[0].path, 0)

    def test_full_path_b_second_scan(self):
        steps = full_profile_steps(path_b=True, include_env=False)
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[1].path, 1)

    def test_full_path_b_only(self):
        steps = full_profile_steps(path_mode="b", include_env=False)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].path, 1)

    def test_remaining_skips_successful_path_a(self):
        from rfatlas.surveys.profiles import remaining_steps_for_point

        steps = full_profile_steps(path_mode="both", include_env=True)
        remaining = remaining_steps_for_point(
            steps,
            [{"engine": "survey_band_scan", "path": 0, "status": "completed"}],
        )
        self.assertEqual([s.engine for s in remaining], ["environment", "survey_band_scan"])
        self.assertEqual(remaining[1].path, 1)

    def test_quick_includes_band_channel(self):
        steps = quick_profile_steps(band="5ghz", channel=36)
        self.assertEqual(steps[0].config, {"band": "5ghz", "channel": 36})

    def test_steps_for_profile_full(self):
        steps = steps_for_profile("full", {"path_b": True})
        self.assertTrue(any(s.path == 1 for s in steps))

    def test_steps_for_profile_path_b_only(self):
        steps = steps_for_profile("full", {"path_mode": "b", "environment": False})
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].path, 1)

    def test_legacy_path_b_flag_means_both(self):
        from rfatlas.surveys.profiles import resolve_path_mode

        self.assertEqual(resolve_path_mode({"path_b": True}), "both")
        self.assertEqual(resolve_path_mode({"path_mode": "b", "path_b": True}), "b")


if __name__ == "__main__":
    unittest.main()