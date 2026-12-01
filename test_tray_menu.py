"""Windows tray menu construction regression checks (no listener is started)."""
import os
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.name == "nt", "Windows-only tray backend")
class TrayMenuTests(unittest.TestCase):
    def test_constructs_all_menu_callbacks(self):
        from tray_recorder import App
        app = App()
        labels = [str(item.text) for item in app.icon.menu.items if item is not None]
        self.assertIn("Start recording", labels)
        self.assertIn("Analyze recordings and open report", labels)
        self.assertIn("Export last session with canvas bounds…", labels)
        self.assertIn("Use analyzed flows in Ben scripts…", labels)
        self.assertIn("Import Microbot game recording…", labels)

    def test_recording_round_trip_through_app(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from tray_recorder import App
        app = App()
        app.area = None
        with tempfile.TemporaryDirectory() as folder:
            with patch("tray_recorder.DATA", Path(folder)):
                app.start(tag="bank")
                app.on_move(10, 20)
                app.on_click(10, 20, type("B", (), {"name": "left"})(), True)
                app.on_scroll(10, 20, 0, -1)
                app.pause()
            rows = [json.loads(line) for line in app.last_path.read_text().splitlines()]
        self.assertEqual(rows[0]["session_tag"], "bank")
        self.assertEqual(rows[0]["activity"], "osrs")
        self.assertEqual([r["type"] for r in rows][1:], ["move", "click", "scroll", "end"])
        self.assertIsNone(app.recording)

    def test_recording_does_not_start_during_analysis(self):
        from tray_recorder import App
        app = App()
        app._analysis_busy = True
        with patch("tray_recorder.Recording") as recording:
            app.start()
        recording.assert_not_called()
        self.assertIsNone(app.recording)

    def test_capture_area_clips_and_translates(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from tray_recorder import App
        app = App()
        app.area = (100, 200, 300, 150)
        with tempfile.TemporaryDirectory() as folder:
            with patch("tray_recorder.DATA", Path(folder)):
                app.start()
                app.on_move(150, 250)          # inside -> 50,50
                app.on_move(50, 50)            # outside
                app.on_click(400, 350, type("B", (), {"name": "left"})(), True)   # edge, outside
                app.on_scroll(120, 220, 0, -1)  # inside -> 20,20
                app.pause()
            rows = [json.loads(line) for line in app.last_path.read_text().splitlines()]
        self.assertEqual(rows[0]["capture_area"]["coordinateSpace"], "canvas")
        self.assertEqual(rows[0]["capture_area"]["width"], 300)
        body = rows[1:-1]
        self.assertEqual([(r["type"], r["x"], r["y"]) for r in body],
                         [("move", 50, 50), ("scroll", 20, 20)])
        self.assertEqual(app._skipped, 2)

    def test_area_persistence_and_validation(self):
        import json
        import tempfile
        from pathlib import Path
        from tray_recorder import load_area, save_area
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            self.assertIsNone(load_area(path))
            self.assertEqual(save_area((10, 20, 300, 200), path), (10, 20, 300, 200))
            self.assertEqual(load_area(path), (10, 20, 300, 200))
            self.assertEqual(json.loads(path.read_text())["capture_area"], [10, 20, 300, 200])
            self.assertIsNone(save_area(None, path))
            self.assertIsNone(load_area(path))
            for bad in ((0, 0, 0, 10), (0, 0, 10.5, 10), (1, 2, 3), ("1", 2, 3, 4)):
                with self.assertRaises(ValueError):
                    save_area(bad, path)

    def test_area_survives_malformed_settings(self):
        import tempfile
        from pathlib import Path
        from tray_recorder import load_area
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text("not json")
            self.assertIsNone(load_area(path))
            path.write_text('{"capture_area": [0, 0, -5, 10]}')
            self.assertIsNone(load_area(path))


if __name__ == "__main__":
    unittest.main()
