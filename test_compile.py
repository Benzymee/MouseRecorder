import json
import math
import tempfile
import time
import unittest
from pathlib import Path
from recording import Recording
from compile_flows import load_segments, segment_to_flow, deduplicate_flows, compile_flows


def make_test_recording(folder, moves):
    """Create a recording with synthetic move events."""
    rec = Recording(folder)
    base_t = time.perf_counter()
    # Inject moves directly by patching the start time so t values are predictable
    for i, (x, y) in enumerate(moves):
        rec.add("move", x=x, y=y)
        time.sleep(0.002)
    rec.add("click", x=moves[-1][0], y=moves[-1][1], button="left", pressed=True)
    rec.close()
    return rec.path


class CompileTests(unittest.TestCase):

    def test_segment_to_flow_shape(self):
        seg = [(i * 0.016, i * 5, i * 3) for i in range(30)]
        flow = segment_to_flow(seg, 20)
        self.assertIsNotNone(flow)
        self.assertEqual(len(flow), 20)
        # Average should be ~100
        avg = sum(flow) / len(flow)
        self.assertAlmostEqual(avg, 100.0, delta=1.0)
        # All values non-negative
        self.assertTrue(all(v >= 0 for v in flow))

    def test_segment_too_short(self):
        self.assertIsNone(segment_to_flow([(0, 0, 0)], 20))

    def test_deduplicate_keeps_max(self):
        flows = [[float(i % 20)] * 20 for i in range(50)]
        result = deduplicate_flows(flows, max_flows=5)
        self.assertLessEqual(len(result), 5)

    def test_deduplicate_merges_similar(self):
        base = [100.0] * 20
        near = [100.5] * 20
        far = [1.0] * 10 + [200.0] * 10
        result = deduplicate_flows([base, near, far], max_flows=10, similarity_threshold=20.0)
        # base and near should merge into 1 cluster
        self.assertEqual(len(result), 2)

    def test_deduplicate_numpy_threshold_and_counts(self):
        from compile_flows import _HAVE_NUMPY, _deduplicate_np
        if not _HAVE_NUMPY:
            self.skipTest("NumPy not installed")
        flows = [[100.0] * 20, [100.5] * 20, [1.0] * 10 + [200.0] * 10]
        merged = _deduplicate_np(flows, 10, similarity_threshold=20.0)
        separate = _deduplicate_np(flows, 10, similarity_threshold=0.1)
        self.assertEqual(len(merged), 2)
        self.assertEqual(sorted(x["sample_count"] for x in merged), [1, 2])
        self.assertEqual(len(separate), 3)
        self.assertEqual(_deduplicate_np(flows, 0), [])
        self.assertEqual(deduplicate_flows(flows, 0), [])

    def test_full_pipeline(self):
        with tempfile.TemporaryDirectory() as folder:
            moves = [(i * 4, i * 3) for i in range(40)]
            make_test_recording(folder, moves)
            out = Path(folder) / "microbot-exports" / "my_flows.json"
            result = compile_flows(folder, out, n_buckets=20, max_flows=10, min_dist_px=5)
            self.assertIsNotNone(result)
            self.assertGreater(len(result["flows"]), 0)
            self.assertTrue(out.exists())
            loaded = json.loads(out.read_text())
            self.assertEqual(loaded["buckets"], 20)
            self.assertIn("java_snippet", loaded)
            for flow in loaded["flows"]:
                self.assertEqual(len(flow), 20)
                avg = sum(flow) / len(flow)
                self.assertAlmostEqual(avg, 100.0, delta=2.0)

    def test_no_recordings(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "my_flows.json"
            result = compile_flows(folder, out, 20, 10, 5)
            self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
