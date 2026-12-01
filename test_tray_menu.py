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
