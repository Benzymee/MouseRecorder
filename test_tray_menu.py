"""Windows tray menu construction regression checks (no listener is started)."""
import os
import unittest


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


if __name__ == "__main__":
    unittest.main()
