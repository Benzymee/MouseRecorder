import unittest
from preview_path import reconstruct_path


class PreviewTests(unittest.TestCase):
    def test_rotate_scale_and_preserve_overshoot(self):
        segment = {"distance_px": 100, "duration_ms": 200, "points": [[0, 0, 0], [.5, 1.1, .1], [1, 1, 0]]}
        result = reconstruct_path(segment, (10, 10), (10, 210))
        self.assertEqual(result[0], {"t_ms": 0, "x": 10, "y": 10})
        self.assertEqual(result[1], {"t_ms": 200, "x": -10, "y": 230})
        self.assertEqual(result[-1], {"t_ms": 400, "x": 10, "y": 210})

    def test_invalid_path_rejected(self):
        with self.assertRaises(ValueError):
            reconstruct_path({"distance_px": 0, "duration_ms": 100, "points": []}, (0, 0), (1, 1))
        with self.assertRaises(ValueError):
            reconstruct_path({"distance_px": 1, "duration_ms": 100, "points": [[0, 0, 0], [-1, 1, 0]]}, (0, 0), (1, 1))


if __name__ == "__main__":
    unittest.main()
