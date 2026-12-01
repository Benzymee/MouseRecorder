"""Adapt a normalized path to two points for offline inspection; never sends input."""
import argparse
import json
import math
from pathlib import Path


def reconstruct_path(segment, start, end):
    x0, y0 = map(float, start)
    x1, y1 = map(float, end)
    dx, dy = x1 - x0, y1 - y0
    distance = math.hypot(dx, dy)
    original_distance = float(segment["distance_px"])
    original_duration = float(segment["duration_ms"])
    if not all(map(math.isfinite, (x0, y0, x1, y1, original_distance, original_duration))) or distance <= 0 or original_distance <= 0 or original_duration <= 0:
        raise ValueError("Both distances and duration must be finite and positive")
    duration = max(60, min(3000, original_duration * distance / original_distance))
    out = []
    last_time = -1.0
    for point in segment["points"]:
        if len(point) != 3:
            raise ValueError("Each normalized point must contain time, along and sideways values")
        t, along, side = map(float, point)
        if not all(map(math.isfinite, (t, along, side))) or not 0 <= t <= 1 or t < last_time:
            raise ValueError("Invalid normalized point or timestamp")
        last_time = t
        out.append({"t_ms": round(t * duration, 3),
                    "x": round(x0 + along * dx - side * dy, 3),
                    "y": round(y0 + along * dy + side * dx, 3)})
    if len(out) < 2:
        raise ValueError("A path needs at least two points")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="mouse-paths.json from analysis")
    parser.add_argument("--group", choices=("short", "medium", "long"), default="medium")
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--start", type=float, nargs=2, required=True, metavar=("X", "Y"))
    parser.add_argument("--end", type=float, nargs=2, required=True, metavar=("X", "Y"))
    parser.add_argument("--output", type=Path, help="Output JSON; omitted prints to console")
    args = parser.parse_args()
    if args.index < 0:
        parser.error("index must be nonnegative")
    data = json.loads(args.input.read_text(encoding="utf-8"))
    points = reconstruct_path(data["groups"][args.group][args.index], args.start, args.end)
    text = json.dumps({"note": "offline preview only; no input sent", "points": points}, indent=2)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
