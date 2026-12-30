"""Continuous walk positioning logic."""

import unittest

from rfatlas.surveys.walk import (
    POSITION_ESTIMATED,
    POSITION_UNLOCATED,
    PositionMarker,
    assign_position,
)


class SurveyWalkTests(unittest.TestCase):

    def test_unlocated_without_markers(self):
        out = assign_position([], "2025-01-01T12:00:00+00:00")
        self.assertEqual(out["position_quality"], POSITION_UNLOCATED)

    def test_estimated_between_markers(self):
        markers = [
            PositionMarker("a", 0.0, 0.0, "2025-01-01T12:00:00+00:00"),
            PositionMarker("b", 10.0, 0.0, "2025-01-01T12:01:00+00:00"),
        ]
        out = assign_position(markers, "2025-01-01T12:00:30+00:00")
        self.assertEqual(out["position_quality"], POSITION_ESTIMATED)
        self.assertAlmostEqual(out["position_x_m"], 5.0, places=1)


if __name__ == "__main__":
    unittest.main()