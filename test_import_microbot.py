import json
import tempfile
import unittest
from pathlib import Path

from import_microbot import import_microbot
from analyze_recordings import analyze


class MicrobotImportTests(unittest.TestCase):
    def test_context_opt_in_and_analysis(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "native.jsonl"
            rows = [{"recordType": "start", "startedAtEpochMs": 1, "canvasWidth": 765, "canvasHeight": 503}]
            rows += [{"recordType": "event", "event": {"type": "MOVE", "offsetMs": i * 20, "x": i * 10, "y": 0, "modifiers": {"shift": True}}} for i in range(5)]
            rows.append({"recordType": "event", "event": {"type": "UP", "offsetMs": 100, "x": 40, "y": 0, "button": "LEFT", "menuEntry": {"option": "Use"}}})
            source.write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            path, count = import_microbot(source, root / "out", include_context=True, tag="bank")
            converted = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(count, 6)
            self.assertEqual(converted[0]["coordinates"], "Microbot canvas pixels")
            self.assertEqual(converted[-2]["type"], "menu")
            self.assertEqual(converted[1]["modifiers"]["shift"], True)
            self.assertEqual(analyze(root / "out", tag="bank")[0]["summary"]["counts"]["accepted_segments"], 1)
            clean, _ = import_microbot(source, root / "clean")
            self.assertNotIn("menuEntry", clean.read_text())
            self.assertNotIn("modifiers", clean.read_text())

    def test_desktop_export_and_invalid_times_rejected_without_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.jsonl"
            source.write_text(json.dumps({"recordType": "start", "coordinateSpace": "desktop"}))
            with self.assertRaises(ValueError):
                import_microbot(source, root / "out")
            self.assertEqual(list((root / "out").iterdir()), [])
            rows = [{"recordType": "start"}, {"recordType": "event", "event": {"type": "MOVE", "offsetMs": -1, "x": 0, "y": 0}}]
            source.write_text("\n".join(json.dumps(x) for x in rows))
            with self.assertRaises(ValueError):
                import_microbot(source, root / "out")
            self.assertEqual(list((root / "out").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
