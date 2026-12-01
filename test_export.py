import json
import tempfile
import unittest
from pathlib import Path
from recording import Recording
from export_microbot import export_microbot, parse_canvas


class ExportTests(unittest.TestCase):
    def test_parse_canvas(self):
        self.assertEqual(parse_canvas("-100, 200, 800, 600"), (-100, 200, 800, 600))
        self.assertEqual(parse_canvas("0 0 765 503"), (0, 0, 765, 503))
        for value in ("1 2 3", "0 0 0 1", "a b c d"):
            with self.assertRaises(ValueError):
                parse_canvas(value)
    def make_recording(self, folder):
        rec = Recording(folder, {"desktop": {"width": 1920, "height": 1080}})
        rec.add("click", x=110, y=220, button="left", pressed=True)
        rec.add("move", x=120, y=230)
        rec.add("click", x=120, y=230, button="left", pressed=False)
        rec.add("scroll", x=120, y=230, dx=0, dy=1)
        rec.add("move", x=-50, y=-10)
        rec.close()
        return rec.path

    def test_desktop_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make_recording(folder)
            export_folder = Path(folder) / "microbot-exports"
            export_folder.mkdir()
            dest, count = export_microbot(source, destination=export_folder / (source.stem + ".microbot.jsonl"))
            rows = [json.loads(line) for line in dest.read_text().splitlines()]
            self.assertEqual(count, 5)
            self.assertEqual(rows[0]["coordinateSpace"], "desktop")
            self.assertIsNone(rows[0]["canvasWidth"])
            events = [r["event"] for r in rows[1:]]
            self.assertEqual([e["type"] for e in events], ["DOWN", "MOVE", "UP", "SCROLL", "MOVE"])
            self.assertEqual(events[1]["button"], "LEFT")
            self.assertIsNone(events[-1]["button"])
            self.assertIsNone(events[0]["modifiers"])
            self.assertEqual(events[3]["scrollDeltaY"], -1)
            self.assertEqual(events[-1]["x"], -50)
            self.assertIsInstance(events[0]["offsetMs"], int)
            with self.assertRaises(FileExistsError):
                export_microbot(source, destination=export_folder / (source.stem + ".microbot.jsonl"))

    def test_canvas_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self.make_recording(folder)
            export_folder = Path(folder) / "microbot-exports"
            export_folder.mkdir()
            dest, count = export_microbot(source,
                                          destination=export_folder / (source.stem + ".microbot.jsonl"),
                                          canvas=(100, 200, 800, 600))
            rows = [json.loads(line) for line in dest.read_text().splitlines()]
            self.assertEqual(count, 4)
            self.assertEqual(rows[0]["coordinateSpace"], "canvas")
            self.assertEqual(rows[1]["event"]["x"], 10)
            self.assertEqual(rows[1]["event"]["y"], 20)
            with self.assertRaises(ValueError):
                export_microbot(source, destination=export_folder / "bad.jsonl", canvas=(0, 0, 0, 10))

    def test_capture_area_recording_rejects_second_canvas(self):
        with tempfile.TemporaryDirectory() as folder:
            rec = Recording(folder, {"capture_area": {"origin": [0, 0], "width": 765,
                                                      "height": 503, "coordinateSpace": "canvas"}})
            rec.add("move", x=10, y=10)
            rec.close()
            with self.assertRaises(ValueError):
                export_microbot(rec.path, destination=Path(folder) / "out.jsonl",
                                canvas=(0, 0, 765, 503))
            dest, count = export_microbot(rec.path, destination=Path(folder) / "plain.jsonl")
            self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
