import json
import tempfile
import unittest
from pathlib import Path
from profile_install import activate_profile


class ActivateProfileTests(unittest.TestCase):
    def test_backup_and_atomic_install(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "new.json"
            dest = root / "my_flows-all.json"
            source.write_text(json.dumps({"flows": [[10, 20]], "distance_groups": {"short": [0]}, "original_flow_fraction": 0.05}))
            dest.write_text("previous user data")
            backup, count = activate_profile(source, dest)
            self.assertEqual(backup.read_text(), "previous user data")
            self.assertEqual(count, 1)
            self.assertEqual(json.loads(dest.read_text())["flows"], [[10, 20]])

    def test_invalid_never_touches_existing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, dest = root / "new.json", root / "current.json"
            source.write_text(json.dumps({"flows": [[0, 0]]}))
            dest.write_text("keep me")
            with self.assertRaises(ValueError):
                activate_profile(source, dest)
            self.assertEqual(dest.read_text(), "keep me")
            self.assertEqual(len(list(root.glob("*.backup-*.json"))), 0)


if __name__ == "__main__":
    unittest.main()
