import json
import tempfile
import unittest
from pathlib import Path
from generate_java import generate, SLOT_ORDER, FALLBACKS


def make_flows_json(folder, n_flows, buckets=20):
    """Write a minimal my_flows.json with n_flows synthetic recorded flows."""
    flows = [[round(100.0 + i * 0.5, 2)] * buckets for i in range(n_flows)]
    data = {
        "version": 1, "buckets": buckets, "flows": flows,
        "stats": {"total_move_events": 1234, "recording_files": 2,
                  "representative_flows": n_flows},
        "java_snippet": "",
    }
    p = Path(folder) / "my_flows.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


class GenerateJavaTests(unittest.TestCase):

    def _generate(self, n_flows, buckets=20):
        with tempfile.TemporaryDirectory() as folder:
            flows_json = make_flows_json(folder, n_flows, buckets)
            out = Path(folder) / "FlowTemplates.java"
            path, n_rec, n_fb = generate(flows_json, out)
            java = out.read_text(encoding="utf-8")
        return java, n_rec, n_fb

    def test_package_declaration(self):
        java, _, _ = self._generate(9)
        self.assertIn(
            "package net.runelite.client.plugins.microbot.util.mouse.naturalmouse.util;",
            java)

    def test_all_method_names_present(self):
        java, _, _ = self._generate(9)
        for name in SLOT_ORDER:
            self.assertIn(f"public static double[] {name}()", java,
                          f"Missing method: {name}")
        self.assertIn("public static double[] constantSpeed()", java)

    def test_recorded_flows_used(self):
        java, n_rec, n_fb = self._generate(9)
        self.assertEqual(n_rec, 9)
        self.assertEqual(n_fb, 0)
        self.assertIn("Recorded from 1234 mouse events", java)

    def test_fallback_used_when_fewer_flows(self):
        java, n_rec, n_fb = self._generate(3)
        self.assertEqual(n_rec, 3)
        self.assertEqual(n_fb, 6)
        self.assertIn("Upstream fallback", java)

    def test_zero_recorded_flows(self):
        java, n_rec, n_fb = self._generate(0)
        self.assertEqual(n_rec, 0)
        # All 9 slots fall back
        self.assertEqual(n_fb, 9)
        self.assertNotIn("Recorded from", java)

    def test_compiles_valid_java_array_syntax(self):
        java, _, _ = self._generate(9)
        # Every method must open and close a double[] return
        import re
        methods = re.findall(r'public static double\[\] \w+\(\)', java)
        self.assertEqual(len(methods), len(SLOT_ORDER) + 1)  # +1 for constantSpeed
        # No trailing commas before closing brace
        self.assertNotIn(",\n        };", java)

    def test_missing_flows_json_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                generate(Path(folder) / "nonexistent.json",
                         Path(folder) / "out.java")

    def test_file_comment_contains_stats(self):
        java, _, _ = self._generate(5)
        self.assertIn("1234", java)   # total_move_events
        self.assertIn("2 session", java)  # recording_files

    def test_non_standard_bucket_count(self):
        """Flows with any bucket count should produce valid Java."""
        java, _, _ = self._generate(2, buckets=50)
        self.assertIn("public static double[] slowStartupFlow()", java)


if __name__ == "__main__":
    unittest.main()
