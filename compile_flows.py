"""Compile all JSONL recordings into a single my_flows.json for MicroBot.

How MicroBot uses Flow:
  - A Flow is an array of N speed-bucket values covering 100% of a movement.
  - DefaultSpeedManager holds a list of Flows; each move picks one at random.
  - The values are relative: [10,50,100,50,10] means slow-fast-slow (bell curve).

What this script does:
  1. Reads every *.jsonl file in recordings/.
  2. Extracts every MOVE segment (run of consecutive move events between clicks).
  3. Converts each segment into a 20-bucket speed profile.
  4. Clusters similar profiles together and de-duplicates near-identical ones.
  5. Writes microbot-exports/my_flows.json with:
       - "flows"       : list of 20-element bucket arrays (paste into Java)
       - "stats"       : human-readable summary
       - "java_snippet": ready-to-paste Java code for FactoryTemplates

Usage:
    python compile_flows.py                   # process all recordings
    python compile_flows.py --buckets 20      # change resolution (default 20)
    python compile_flows.py --max-flows 30    # keep at most N flows (default 20)
    python compile_flows.py --min-dist 5      # ignore segments shorter than N px
"""

import argparse
import json
import math
import os
from pathlib import Path

try:
    import numpy as np
    _HAVE_NUMPY = True
except ImportError:
    _HAVE_NUMPY = False

ROOT = Path(__file__).resolve().parent
RECORDINGS = ROOT / "recordings"
EXPORTS = ROOT / "microbot-exports"
OUTPUT = EXPORTS / "my_flows.json"

BUCKETS = 20        # resolution of each Flow array
MAX_FLOWS = 20      # max number of flows in the output
MIN_DIST_PX = 5     # ignore micro-jitter segments shorter than this
MAX_SEGMENTS = 2000 # cap before deduplication to keep runtime under ~10s


# ---------------------------------------------------------------------------
# Step 1: load all move segments from recordings
# ---------------------------------------------------------------------------

def load_segments(recordings_dir, min_dist_px):
    """Return a list of segments. Each segment is a list of (t, x, y) tuples."""
    segments = []
    files = sorted(Path(recordings_dir).glob("*.jsonl"))
    if not files:
        return segments, 0

    total_events = 0
    for path in files:
        try:
            seg = []
            with path.open(encoding="utf-8") as f:
                for line in f:
                    row = json.loads(line)
                    kind = row.get("type")
                    if kind == "move":
                        seg.append((row["t"], row["x"], row["y"]))
                        total_events += 1
                    elif kind in ("click", "scroll", "end") and seg:
                        # Flush current segment on any non-move event
                        if _segment_distance(seg) >= min_dist_px:
                            segments.append(seg)
                        seg = []
            if seg and _segment_distance(seg) >= min_dist_px:
                segments.append(seg)
        except Exception as e:
            print(f"  Warning: could not read {path.name}: {e}")

    return segments, total_events


def _segment_distance(seg):
    if len(seg) < 2:
        return 0.0
    dx = seg[-1][1] - seg[0][1]
    dy = seg[-1][2] - seg[0][2]
    return math.hypot(dx, dy)


# ---------------------------------------------------------------------------
# Step 2: convert a segment into a speed-bucket Flow array
# ---------------------------------------------------------------------------

def segment_to_flow(seg, n_buckets):
    """Convert a list of (t, x, y) points into a normalised n_buckets Flow array.

    Bins by distance-completion (not time) so even 2-point segments produce a
    full bucket array.  Gaps left by sparse sampling are filled by linear
    interpolation between neighbours, then the whole array is normalised to an
    average of 100 (MicroBot's convention).
    """
    if len(seg) < 2:
        return None

    if _HAVE_NUMPY:
        return _segment_to_flow_np(seg, n_buckets)
    return _segment_to_flow_py(seg, n_buckets)


def _segment_to_flow_np(seg, n_buckets):
    """Numpy-accelerated version of segment_to_flow."""
    arr = np.array([(t, x, y) for t, x, y in seg], dtype=np.float64)
    t_arr = arr[:, 0]
    x_arr = arr[:, 1]
    y_arr = arr[:, 2]

    dx = np.diff(x_arr)
    dy = np.diff(y_arr)
    dt = np.diff(t_arr)
    step_dist = np.hypot(dx, dy)

    total_dist = step_dist.sum()
    total_t    = t_arr[-1] - t_arr[0]
    if total_dist == 0 or total_t <= 0:
        return None

    cum_dist = np.concatenate([[0.0], np.cumsum(step_dist)])
    # Speed at midpoint of each step
    with np.errstate(divide='ignore', invalid='ignore'):
        speeds = np.where(dt > 0, step_dist / dt, 0.0)
    fracs  = (cum_dist[:-1] + cum_dist[1:]) / (2.0 * total_dist)

    # Bin by distance fraction
    idxs = np.clip((fracs * n_buckets).astype(int), 0, n_buckets - 1)
    sums   = np.bincount(idxs, weights=speeds, minlength=n_buckets)
    counts = np.bincount(idxs, minlength=n_buckets)

    buckets = np.divide(sums, counts, out=np.zeros_like(sums), where=counts > 0)

    # Interpolate over empty buckets
    filled_idx = np.where(counts > 0)[0]
    if len(filled_idx) == 0:
        return None
    if len(filled_idx) == 1:
        buckets[:] = buckets[filled_idx[0]]
    else:
        all_idx = np.arange(n_buckets)
        buckets = np.interp(all_idx, filled_idx, buckets[filled_idx])

    total = buckets.sum()
    if total == 0:
        return None
    buckets = buckets * (100.0 * n_buckets / total)
    return buckets.tolist()


def _segment_to_flow_py(seg, n_buckets):
    """Pure-Python fallback version."""
    cum_dist = [0.0]
    for i in range(1, len(seg)):
        dx = seg[i][1] - seg[i - 1][1]
        dy = seg[i][2] - seg[i - 1][2]
        cum_dist.append(cum_dist[-1] + math.hypot(dx, dy))

    total_dist = cum_dist[-1]
    total_t = seg[-1][0] - seg[0][0]
    if total_dist == 0 or total_t <= 0:
        return None

    step_speeds, step_fracs = [], []
    for i in range(1, len(seg)):
        dt = seg[i][0] - seg[i - 1][0]
        step_d = cum_dist[i] - cum_dist[i - 1]
        speed = step_d / dt if dt > 0 else 0.0
        frac  = (cum_dist[i - 1] + cum_dist[i]) / (2.0 * total_dist)
        step_speeds.append(speed)
        step_fracs.append(frac)

    if not step_speeds:
        return None

    buckets = [0.0] * n_buckets
    counts  = [0]   * n_buckets
    for frac, speed in zip(step_fracs, step_speeds):
        idx = min(int(frac * n_buckets), n_buckets - 1)
        buckets[idx] += speed
        counts[idx]  += 1
    for i in range(n_buckets):
        if counts[i] > 0:
            buckets[i] /= counts[i]

    filled = [i for i, c in enumerate(counts) if c > 0]
    if not filled:
        return None
    if len(filled) == 1:
        v = buckets[filled[0]]
        buckets = [v] * n_buckets
    else:
        for i in range(n_buckets):
            if counts[i] > 0:
                continue
            left  = max((j for j in filled if j < i), default=None)
            right = min((j for j in filled if j > i), default=None)
            if left is None:
                buckets[i] = buckets[right]
            elif right is None:
                buckets[i] = buckets[left]
            else:
                t = (i - left) / (right - left)
                buckets[i] = buckets[left] * (1 - t) + buckets[right] * t

    total = sum(buckets)
    if total == 0:
        return None
    scale = (100.0 * n_buckets) / total
    return [b * scale for b in buckets]


# ---------------------------------------------------------------------------
# Step 3: cluster / deduplicate flows
# ---------------------------------------------------------------------------

def _flow_distance(a, b):
    """Root-mean-square difference between two same-length flow arrays."""
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / len(a))


def deduplicate_flows(flows, max_flows, similarity_threshold=15.0):
    """
    Keep at most max_flows representative flows using fast numpy k-means
    when available, greedy clustering otherwise.
    """
    if not flows or max_flows <= 0:
        return []

    if _HAVE_NUMPY:
        return _deduplicate_np(flows, max_flows, similarity_threshold)
    return _deduplicate_greedy(flows, max_flows, similarity_threshold)


def _deduplicate_np(flows, max_flows, similarity_threshold=15.0):
    """Fast path: pick diverse representatives via greedy farthest-point sampling."""
    import numpy as np
    mat = np.array(flows, dtype=np.float64)   # (N, buckets)
    N = len(mat)
    if max_flows <= 0:
        return []
    # Add a representative only while a sufficiently different flow remains.
    chosen = [0]
    min_dists = np.full(N, np.inf)
    for _ in range(min(max_flows, N) - 1):
        diff = mat - mat[chosen[-1]]
        d = np.sqrt((diff ** 2).mean(axis=1))
        min_dists = np.minimum(min_dists, d)
        min_dists[chosen] = -1
        candidate = int(np.argmax(min_dists))
        if min_dists[candidate] < similarity_threshold or min_dists[candidate] <= 0:
            break
        chosen.append(candidate)
    reps = chosen

    # Assign every flow to its nearest rep
    rep_mat = mat[reps]                        # (max_flows, buckets)
    diffs   = mat[:, None, :] - rep_mat[None, :, :]   # (N, max_flows, buckets)
    dists   = np.sqrt((diffs ** 2).mean(axis=2))       # (N, max_flows)
    assignments = np.argmin(dists, axis=1)             # (N,)

    result = []
    for local_i, global_i in enumerate(reps):
        members = np.where(assignments == local_i)[0]
        cluster_mean = mat[members].mean(axis=0)
        total = cluster_mean.sum()
        if total == 0:
            continue
        scale = (100.0 * len(cluster_mean)) / total
        rounded = [round(v * scale, 2) for v in cluster_mean.tolist()]
        result.append({"flow": rounded, "sample_count": int(len(members))})

    result.sort(key=lambda x: x["sample_count"], reverse=True)
    return result


def _deduplicate_greedy(flows, max_flows, similarity_threshold):
    """Pure-Python greedy clustering fallback."""
    clusters = []
    for flow in flows:
        placed = False
        for cluster in clusters:
            if _flow_distance(cluster[0], flow) < similarity_threshold:
                cluster[1].append(flow)
                n = len(cluster[1])
                cluster[0] = [(cluster[0][i] * (n-1) + flow[i]) / n
                              for i in range(len(flow))]
                placed = True
                break
        if not placed:
            clusters.append([list(flow), [flow]])
    clusters.sort(key=lambda c: len(c[1]), reverse=True)
    result = []
    for rep, members in clusters[:max_flows]:
        total = sum(rep)
        if total == 0:
            continue
        scale = (100.0 * len(rep)) / total
        result.append({"flow": [round(v * scale, 2) for v in rep],
                       "sample_count": len(members)})
    return result


# ---------------------------------------------------------------------------
# Step 4: write output
# ---------------------------------------------------------------------------

def flows_to_java(flows):
    lines = ["// Paste inside FactoryTemplates.java or your custom factory",
             "List<Flow> flows = new ArrayList<>(Arrays.asList("]
    for i, entry in enumerate(flows):
        values = ", ".join(str(v) for v in entry["flow"])
        comma = "," if i < len(flows) - 1 else ""
        lines.append(f"    new Flow(new double[]{{{values}}}){comma}  // {entry['sample_count']} samples")
    lines.append("));")
    return "\n".join(lines)


def compile_flows(recordings_dir, output_path, n_buckets, max_flows, min_dist_px,
                  max_segments=MAX_SEGMENTS):
    print(f"Scanning {recordings_dir} ...")
    segments, total_events = load_segments(recordings_dir, min_dist_px)
    print(f"  {total_events} move events -> {len(segments)} movement segments")

    if not segments:
        print("No segments found. Record some mouse activity first.")
        return

    # Subsample evenly so we get coverage across all recordings.
    if len(segments) > max_segments:
        step = len(segments) / max_segments
        segments = [segments[int(i * step)] for i in range(max_segments)]
        print(f"  Subsampled to {len(segments)} segments for speed")

    print(f"Converting segments to {n_buckets}-bucket flows ...")
    raw_flows = []
    for seg in segments:
        flow = segment_to_flow(seg, n_buckets)
        if flow:
            raw_flows.append(flow)
    print(f"  {len(raw_flows)} valid flows extracted")

    print(f"Deduplicating -> keeping up to {max_flows} representative flows ...")
    representative = deduplicate_flows(raw_flows, max_flows)
    print(f"  {len(representative)} flows after deduplication")

    java_snippet = flows_to_java(representative)

    output = {
        "version": 1,
        "source": "MouseRecorder desktop capture -> compile_flows.py",
        "buckets": n_buckets,
        "flows": [e["flow"] for e in representative],
        "stats": {
            "recording_files": len(list(Path(recordings_dir).glob("*.jsonl"))),
            "total_move_events": total_events,
            "total_segments": len(segments),
            "valid_flows": len(raw_flows),
            "representative_flows": len(representative),
            "sample_counts": [e["sample_count"] for e in representative],
        },
        "java_snippet": java_snippet,
        "usage": (
            "Copy the java_snippet into your MicroBot factory, e.g. inside "
            "FactoryTemplates.createAverageComputerUserMotionFactory(), replacing "
            "or adding to the existing flows list. Each flow is a double[] of "
            f"{n_buckets} relative speed values covering 100% of a movement."
        ),
    }

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(f"\nDone. Output: {output_path}")
    print(f"  {len(representative)} flows from {total_events} mouse events")
    print(f"\n--- Java snippet preview ---")
    print("\n".join(java_snippet.splitlines()[:6]) + "\n  ...")
    return output


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--recordings", type=Path, default=RECORDINGS,
                        help=f"Folder with .jsonl recordings (default: {RECORDINGS})")
    parser.add_argument("--output", type=Path, default=OUTPUT,
                        help=f"Output JSON file (default: {OUTPUT})")
    parser.add_argument("--buckets", type=int, default=BUCKETS,
                        help=f"Flow resolution (default: {BUCKETS})")
    parser.add_argument("--max-flows", type=int, default=MAX_FLOWS,
                        help=f"Max flows to keep (default: {MAX_FLOWS})")
    parser.add_argument("--min-dist", type=float, default=MIN_DIST_PX,
                        help=f"Minimum segment length in pixels (default: {MIN_DIST_PX})")
    parser.add_argument("--max-segments", type=int, default=MAX_SEGMENTS,
                        help=f"Max segments to process (default: {MAX_SEGMENTS})")
    args = parser.parse_args()
    compile_flows(args.recordings, args.output, args.buckets, args.max_flows,
                  args.min_dist, args.max_segments)
