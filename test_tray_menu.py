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


if __name__ == "__main__":
    unittest.main()
