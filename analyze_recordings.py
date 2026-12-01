"""Analyze raw mouse recordings locally; never sends or replays input."""
import argparse
import html
import json
import math
import random
import os
import tempfile
import statistics
from collections import Counter
from pathlib import Path

from compile_flows import segment_to_flow


def distance(a, b):
    return math.hypot(b[1] - a[1], b[2] - a[2])


def analyze_segment(points):
    if len(points) < 4:
        return None, "too few points"
    if not all(math.isfinite(value) for point in points for value in point):
        return None, "invalid numeric value"
    duration = points[-1][0] - points[0][0]
    displacement = distance(points[0], points[-1])
    length = sum(distance(a, b) for a, b in zip(points, points[1:]))
    if duration <= 0 or any(b[0] <= a[0] for a, b in zip(points, points[1:])):
        return None, "invalid timestamps"
    if displacement < 5 or length == 0:
        return None, "short jitter"
    if length / duration > 10000:
        return None, "implausible speed"
    if duration > 10:
        return None, "long duration"
    x0, y0 = points[0][1:]
    dx, dy = points[-1][1] - x0, points[-1][2] - y0
    d2 = displacement ** 2
    normalized = []
    for t, x, y in points:
        px, py = x - x0, y - y0
        normalized.append([round((t - points[0][0]) / duration, 4),
                           round((px * dx + py * dy) / d2, 4),
                           round((py * dx - px * dy) / d2, 4)])
    # A bounded, evenly sampled path keeps reports manageable.
    if len(normalized) > 60:
        normalized = [normalized[round(i * (len(normalized) - 1) / 59)] for i in range(60)]
    flow = segment_to_flow(points, 20)
    if flow is None:
        return None, "invalid flow"
    intervals = [b[0] - a[0] for a, b in zip(points, points[1:])]
    # A data-completeness indicator, not a measure of human likeness.
    quality = min(100, round(50 + min(30, len(points) * 2)
                             + (10 if max(intervals) < 0.1 else 0)
                             + (10 if displacement / length >= 0.4 else 0)))
    correction = any(b[1] < a[1] - 0.02 for a, b in zip(normalized, normalized[1:]))
    return {"distance_px": round(displacement, 2), "duration_ms": round(duration * 1000, 2),
            "straightness": round(displacement / length, 4),
            "overshoot": any(p[1] > 1.02 for p in normalized),
            "correction": correction, "quality_score": quality, "points": normalized,
            "flow": [round(float(x), 2) for x in flow]}, None


def analyze(folder, gap=0.25, max_per_group=2000, tag=None, min_quality=0):
    if gap <= 0 or max_per_group < 1 or not 0 <= min_quality <= 100:
        raise ValueError("gap and max_per_group must be positive; quality must be 0–100")
    groups = {"short": [], "medium": [], "long": []}
    group_counts = Counter()
    rng = random.Random(7)
    rejected = Counter()
    counts = Counter()
    samples = []
    for path in sorted(Path(folder).glob("*.jsonl")):
        if path.name.endswith(".microbot.jsonl"):
            continue
        counts["files"] += 1
        segment = []
        held = set()
        dropped = 0
        ended = False
        metadata = None
        # Check the header and footer only, then stream the body once. The end
        # record is the last line, so a full pre-pass would double the I/O.
        try:
            with path.open(encoding="utf-8") as stream:
                first = stream.readline()
                metadata = json.loads(first)
                if metadata.get("type") != "meta":
                    metadata = None
            with path.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                size = stream.tell()
                stream.seek(max(0, size - 4096))
                tail = stream.read().decode("utf-8", errors="replace").splitlines()
            for line in reversed(tail):
                if not line.startswith("{"):
                    continue
                row = json.loads(line)
                if row.get("type") == "end":
                    dropped = int(row.get("dropped", 0))
                    ended = True
                    break
        except (OSError, ValueError, TypeError, AttributeError):
            counts["file_errors"] += 1
            rejected["unreadable files"] += 1
            continue
        if metadata is None:
            counts["invalid_files"] += 1
            rejected["missing session metadata"] += 1
            continue
        if metadata.get("captureLoss"):
            counts["files_with_unknown_source_loss"] += 1
        if tag is not None and metadata.get("session_tag") != tag:
            counts["filtered_files"] += 1
            continue
        counts["dropped_events"] += dropped
        if not ended or dropped:
            rejected["incomplete or dropped session"] += 1
            counts["incomplete_files" if not ended else "dropped_files"] += 1
            continue

        def finish():
            nonlocal segment
            if segment:
                result, reason = analyze_segment(segment)
                if result and result["quality_score"] < min_quality:
                    result, reason = None, "below minimum quality"
                if result:
                    key = "short" if result["distance_px"] < 100 else "medium" if result["distance_px"] < 400 else "long"
                    group_counts[key] += 1
                    group = groups[key]
                    if len(group) < max_per_group:
                        group.append(result)
                    else:
                        index = rng.randrange(group_counts[key])
                        if index < max_per_group:
                            group[index] = result
                else:
                    rejected[reason] += 1
            segment = []

        try:
            with path.open(encoding="utf-8") as stream:
                for line in stream:
                    row = json.loads(line)
                    kind = row.get("type")
                    if kind == "move":
                        counts["move_events"] += 1
                        p = (float(row["t"]), float(row["x"]), float(row["y"]))
                        if segment and (p[0] < segment[-1][0] or p[0] - segment[-1][0] >= gap):
                            finish()
                        if not held:
                            if segment and p[0] == segment[-1][0]:
                                # Millisecond-resolution client exports can contain
                                # several samples at the same timestamp. Keep the last.
                                segment[-1] = p
                            else:
                                segment.append(p)
                            if len(segment) >= 10000:
                                finish()
                    elif kind == "click":
                        finish()
                        button = row.get("button")
                        if row.get("pressed"):
                            held.add(button)
                        else:
                            held.discard(button)
                    elif kind in ("scroll", "end"):
                        finish()
                        if kind == "end":
                            dropped = int(row.get("dropped", 0))
                            ended = True
            finish()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            rejected["unreadable files"] += 1
            counts["file_errors"] += 1
            continue
    all_items = [item for group in groups.values() for item in group]
    samples = all_items[:12]
    counts["accepted_segments"] = sum(group_counts.values())
    counts["sampled_segments"] = len(all_items)
    summary = {"counts": dict(counts), "rejected": dict(rejected),
               "filter": {"tag": tag, "minimum_quality": min_quality},
               "distance_groups": {k: group_counts[k] for k in groups},
               "median_duration_ms": round(statistics.median(x["duration_ms"] for x in all_items), 2) if all_items else None,
               "median_speed_px_s": round(statistics.median(x["distance_px"] / x["duration_ms"] * 1000 for x in all_items), 2) if all_items else None,
               "median_straightness": round(statistics.median(x["straightness"] for x in all_items), 4) if all_items else None,
               "overshoot_fraction": round(sum(x["overshoot"] for x in all_items) / len(all_items), 4) if all_items else None,
               "correction_fraction": round(sum(x["correction"] for x in all_items) / len(all_items), 4) if all_items else None}
    return {"version": 1, "summary": summary, "groups": groups}, samples


def write_report(report, samples, path):
    rows = []
    for item in samples:
        points = " ".join(f'{20 + p[1] * 360:.1f},{100 - p[2] * 150:.1f}' for p in item["points"])
        flow = item["flow"]
        peak = max(flow) or 1
        speed_points = " ".join(f'{20 + i * 360 / (len(flow) - 1):.1f},{180 - v * 160 / peak:.1f}' for i, v in enumerate(flow))
        rows.append(f'<div><h3>{item["distance_px"]} px / {item["duration_ms"]} ms</h3><p>Normalized path</p><svg viewBox="0 0 400 200" width="400" height="200" role="img" aria-label="Normalized path"><line x1="20" y1="100" x2="380" y2="100" stroke="#aaa"/><polyline points="{points}" fill="none" stroke="#1766b3" stroke-width="2"/></svg><p>Relative speed by distance</p><svg viewBox="0 0 400 200" width="400" height="200" role="img" aria-label="Relative speed curve"><polyline points="{speed_points}" fill="none" stroke="#a45115" stroke-width="2"/></svg></div>')
    Path(path).write_text('<!doctype html><meta charset="utf-8"><title>Mouse recording report</title><style>body{font:16px system-ui;max-width:900px;margin:2em auto;padding:0 1em}svg{max-width:100%;background:#f3f6fa}pre{white-space:pre-wrap}</style><h1>Mouse recording report</h1><p>Local analysis only. Paths are normalized; no input is replayed.</p><pre>' + html.escape(json.dumps(report["summary"], indent=2)) + '</pre><h2>Example normalized paths</h2>' + ''.join(rows), encoding="utf-8")


def shape_curve(items, bins=11):
    """Average sideways offset by progress along the straight line (0..1)."""
    sums = [0.0] * bins
    counts = [0] * bins
    for item in items:
        for _t, u, v in item["points"]:
            # Progress can exceed 1 on an overshoot; fold it into the last bin.
            index = min(bins - 1, max(0, int(round(min(max(u, 0.0), 1.0) * (bins - 1)))))
            sums[index] += v
            counts[index] += 1
    if not any(counts):
        return []
    last = 0.0
    curve = []
    for index in range(bins):
        if counts[index]:
            last = sums[index] / counts[index]
        curve.append([round(index / (bins - 1), 3), round(last, 5)])
    return curve


def write_outputs(report, samples, output):
    """Write bounded analysis and a backwards-compatible opt-in flow export."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    flows, bins, shapes = [], {}, {}
    for name, items in report["groups"].items():
        bins[name] = []
        for item in items:
            bins[name].append(len(flows))
            flows.append(item["flow"])
        curve = shape_curve(items)
        if curve:
            shapes[name] = curve
    everything = [item for items in report["groups"].values() for item in items]
    overall = shape_curve(everything)
    if overall:
        shapes["all"] = overall
    if flows:
        payload = {"version": 2, "source": "MouseRecorder sampled analysis",
                   "flows": flows, "distance_groups": bins,
                   "original_flow_fraction": 0.05,
                   "apply_shape": False,
                   "shape_curves": shapes,
                   "stats": report["summary"]}
        # Never expose a partially written dataset to a running client.
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output, delete=False) as out:
                temp = out.name
                json.dump(payload, out, separators=(",", ":"), allow_nan=False)
            os.replace(temp, output / "my_flows-distance.json")
            temp = None
        finally:
            if temp and os.path.exists(temp):
                os.unlink(temp)
    (output / "mouse-paths.json").write_text(json.dumps(report, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    write_report(report, samples, output / "mouse-report.html")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recordings", type=Path, default=Path(__file__).resolve().parent / "recordings")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "microbot-exports")
    parser.add_argument("--tag", choices=("inventory", "bank", "grand_exchange", "walking", "combat"),
                        help="Only use sessions explicitly labelled with this activity")
    parser.add_argument("--min-quality", type=int, default=0, help="Minimum heuristic data-quality score (0–100)")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report, samples = analyze(args.recordings, tag=args.tag, min_quality=args.min_quality)
    write_outputs(report, samples, args.output)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
