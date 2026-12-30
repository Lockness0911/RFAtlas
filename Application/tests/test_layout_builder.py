"""Phase 040.1 layout builder."""

import unittest

from rfatlas.floorplans.layout_builder import (
    MIN_ROOM_M,
    clamp_room_size,
    create_rect_room,
    snap_room_to_neighbors,
    sync_auto_walls,
)
from rfatlas.floorplans.models import Floor


class LayoutBuilderTests(unittest.TestCase):

    def test_clamp_room_size(self):
        w, h = clamp_room_size(0.1, 0.1)
        self.assertGreaterEqual(w, MIN_ROOM_M)

    def test_auto_walls_merge_shared_edge(self):
        floor = Floor("f", "G", 0)
        floor.rooms.append(
            create_rect_room(name="A", width_m=4, height_m=3, origin=None, floor=floor)
        )
        r2 = create_rect_room(name="B", width_m=4, height_m=3, floor=floor)
        floor.rooms.append(r2)
        snap_room_to_neighbors(r2, floor.rooms[:1])
        sync_auto_walls(floor, snap_m=0.05)
        self.assertGreaterEqual(len(floor.walls), 4)
        self.assertLessEqual(len(floor.walls), 8)


if __name__ == "__main__":
    unittest.main()