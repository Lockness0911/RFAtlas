"""Survey grid generation."""

import unittest

from rfatlas.floorplans.layout_builder import create_rect_room
from rfatlas.floorplans.models import Floor
from rfatlas.surveys.grid import generate_grid_points, point_in_room


class SurveyGridTests(unittest.TestCase):

    def test_points_inside_room(self):
        floor = Floor("f1", "G", 0)
        room = create_rect_room(name="R", width_m=4, height_m=3, floor=floor)
        floor.rooms.append(room)
        pts = generate_grid_points(floor, room_ids=[room.room_id], spacing_m=1.0)
        self.assertGreater(len(pts), 0)
        from rfatlas.floorplans.models import Point2D

        for pt in pts:
            self.assertTrue(point_in_room(room, Point2D(pt.x_m, pt.y_m)))


if __name__ == "__main__":
    unittest.main()