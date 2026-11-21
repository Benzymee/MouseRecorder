import json
import tempfile
import unittest
from recording import Recording


class RecordingTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            rec = Recording(folder, {"platform": "test"})
            rec.add("move", x=-20, y=40)
            rec.add("click", x=-20, y=40, button="left", pressed=True)
            rec.add("scroll", x=0, y=0, dx=0, dy=-1)
            rec.close()
            rec.close()
            self.assertFalse(rec.add("move", x=1, y=2))
            rows = [json.loads(line) for line in rec.path.read_text().splitlines()]
            self.assertEqual([r["type"] for r in rows],
                             ["meta", "move", "click", "scroll", "end"])
            self.assertEqual(rows[1]["x"], -20)
            self.assertEqual(rows[-1]["events"], 3)
            self.assertEqual(rows[-1]["dropped"], 0)
            self.assertEqual(sorted(r["t"] for r in rows[1:]),
                             [r["t"] for r in rows[1:]])
            self.assertIsNone(rec.error)

    def test_unique_sessions(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Recording(folder), Recording(folder)
            first.close()
            second.close()
            self.assertNotEqual(first.path, second.path)


if __name__ == "__main__":
    unittest.main()
