"""Survey positioning guidance from floor-plan geometry."""

import unittest

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Point2D, Room
from rfatlas.surveys.positioning import (
    build_point_guidance,
    compass_bearing,
    guide_segments_rect,
    wall_distances_rect,
)


class SurveyPositioningTests(unittest.TestCase):

    def _room(self) -> Room:
        return Room(
            room_id="r1",
            name="Office",
            shape="rect",
            vertices=rect_vertices(0.0, 0.0, 4.0, 6.0),
        )

    def test_wall_distances(self):
        room = self._room()
        walls = wall_distances_rect(room, 1.0, 2.0)
        assert walls
        self.assertAlmostEqual(walls.south_m, 2.0)
        self.assertAlmostEqual(walls.north_m, 4.0)
        self.assertAlmostEqual(walls.west_m, 1.0)
        self.assertAlmostEqual(walls.east_m, 3.0)

    def test_compass_bearing_north(self):
        self.assertEqual(
            compass_bearing(Point2D(0, 0), Point2D(0, 5)),
            "north",
        )

    def test_guide_segments_count(self):
        room = self._room()
        segs = guide_segments_rect(room, 2.0, 3.0)
        self.assertEqual(len(segs), 4)

    def test_guidance_includes_room(self):
        room = self._room()
        g = build_point_guidance(
            room=room,
            room_name="Office",
            point_label="P1",
            x_m=2.0,
            y_m=3.0,
            reference=Point2D(0.0, 0.0),
        )
        text = "\n".join(g.instruction_lines())
        self.assertIn("Office", text)
        self.assertIn("P1", text)
        self.assertIn("office", text.lower())
        self.assertIn("capture", text.lower())


if __name__ == "__main__":
    unittest.main()