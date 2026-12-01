import json
import tempfile
import unittest
from pathlib import Path

from analyze_recordings import analyze, analyze_segment, write_report, write_outputs


class AnalysisTests(unittest.TestCase):
    def test_nonfinite_and_incomplete_are_rejected(self):
        result, reason = analyze_segment([(0, 0, 0), (.1, 10, 0), (.2, float("nan"), 0), (.3, 30, 0)])
        self.assertIsNone(result)
        self.assertEqual(reason, "invalid numeric value")
        with tempfile.TemporaryDirectory() as folder:
            rows = [{"type": "meta"}] + [{"type": "move", "t": i / 10, "x": i * 10, "y": 0} for i in range(4)]
            (Path(folder) / "raw.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            report, _ = analyze(folder)
            self.assertEqual(report["summary"]["counts"]["incomplete_files"], 1)
            self.assertEqual(report["summary"]["counts"]["accepted_segments"], 0)

    def test_normalized_path(self):
        result, error = analyze_segment([(0, 10, 10), (.1, 20, 15), (.2, 35, 10), (.3, 40, 10)])
        self.assertIsNone(error)
        self.assertEqual(result["points"][0], [0, 0, 0])
        self.assertEqual(result["points"][-1], [1, 1, 0])
        self.assertEqual(len(result["flow"]), 20)
        self.assertGreaterEqual(result["quality_score"], 0)
        self.assertLessEqual(result["quality_score"], 100)

    def test_correction_indicator(self):
        result, _ = analyze_segment([(0, 0, 0), (.1, 20, 0), (.2, 40, 0), (.3, 35, 0)])
        self.assertTrue(result["overshoot"])
        self.assertTrue(result["correction"])

    def test_dropped_session_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "raw.jsonl"
            rows = [{"type": "meta"}] + [{"type": "move", "t": t, "x": x, "y": 0} for t, x in [(0, 0), (.1, 10), (.2, 20), (.3, 30)]]
            rows.append({"type": "end", "dropped": 1})
            path.write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            report, samples = analyze(folder)
            self.assertEqual(report["summary"]["counts"]["accepted_segments"], 0)
            self.assertEqual(report["summary"]["counts"]["dropped_events"], 1)
            self.assertFalse(samples)
            write_report(report, samples, Path(folder) / "report.html")
            self.assertTrue((Path(folder) / "report.html").exists())

    def test_idle_gap_and_drag(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "raw.jsonl"
            rows = [{"type": "meta"}] + [{"type": "move", "t": t, "x": x, "y": 0} for t, x in [(0, 0), (.1, 10), (.2, 20), (.3, 30), (1, 40), (1.1, 50), (1.2, 60), (1.3, 70)]]
            rows.extend([{"type": "click", "pressed": True, "button": "left"}, {"type": "move", "t": 1.4, "x": 90, "y": 0}, {"type": "end", "dropped": 0}])
            path.write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            report, _ = analyze(folder)
            self.assertEqual(report["summary"]["counts"]["accepted_segments"], 2)

    def test_bounded_samples_and_distance_export(self):
        with tempfile.TemporaryDirectory() as folder:
            rows = [{"type": "meta"}]
            for n in range(5):
                rows.extend({"type": "move", "t": n + i * .05, "x": i * 10, "y": 0} for i in range(4))
            rows.append({"type": "end", "dropped": 0})
            (Path(folder) / "raw.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            report, samples = analyze(folder, max_per_group=2)
            self.assertEqual(report["summary"]["counts"]["accepted_segments"], 5)
            self.assertEqual(report["summary"]["counts"]["sampled_segments"], 2)
            write_outputs(report, samples, Path(folder) / "out")
            output = json.loads((Path(folder) / "out" / "my_flows-distance.json").read_text())
            self.assertEqual(output["distance_groups"]["short"], [0, 1])
            self.assertEqual(len(output["flows"]), 2)
            self.assertEqual(output["original_flow_fraction"], 0.05)
            self.assertFalse(output["apply_shape"])
            self.assertEqual(len(output["shape_curves"]["short"]), 11)
            self.assertIn("all", output["shape_curves"])

    def test_shape_curve_averages_sideways_offset(self):
        from analyze_recordings import shape_curve
        items = [{"points": [[0, 0, 0.0], [1, 1, 0.2]]},
                 {"points": [[0, 0, 0.0], [1, 1, 0.4]]}]
        curve = shape_curve(items)
        self.assertEqual(curve[0], [0.0, 0.0])
        self.assertEqual(curve[-1], [1.0, 0.3])
        self.assertEqual(len(curve), 11)
        self.assertEqual(shape_curve([]), [])

    def test_tag_and_quality_filters(self):
        with tempfile.TemporaryDirectory() as folder:
            rows = [{"type": "meta", "session_tag": "bank"}]
            rows += [{"type": "move", "t": i * .05, "x": i * 10, "y": 0} for i in range(4)]
            rows.append({"type": "end", "dropped": 0})
            (Path(folder) / "raw.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            self.assertEqual(analyze(folder, tag="bank")[0]["summary"]["counts"]["accepted_segments"], 1)
            self.assertEqual(analyze(folder, tag="combat")[0]["summary"]["counts"]["accepted_segments"], 0)
            self.assertEqual(analyze(folder, tag="bank", min_quality=100)[0]["summary"]["counts"]["accepted_segments"], 0)

    def test_equal_timestamps_keep_last_point(self):
        with tempfile.TemporaryDirectory() as folder:
            rows = [{"type": "meta"}]
            rows += [{"type": "move", "t": t, "x": x, "y": 0} for t, x in [(0, 0), (.1, 8), (.1, 10), (.2, 20), (.3, 30)]]
            rows.append({"type": "end", "dropped": 0})
            (Path(folder) / "raw.jsonl").write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
            report, _ = analyze(folder)
            self.assertEqual(report["summary"]["counts"]["accepted_segments"], 1)


if __name__ == "__main__":
    unittest.main()
