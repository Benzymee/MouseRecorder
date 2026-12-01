"""Validate and opt in to a generated flow export, preserving any existing file."""
import json
import math
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def ensure_current_analysis(source, report_path):
    """Do not activate a stale export after a newer empty or failed analysis."""
    profile = json.loads(Path(source).read_text(encoding="utf-8"))
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    summary = report.get("summary", {})
    if not summary.get("counts", {}).get("sampled_segments"):
        raise ValueError("Latest analysis has no usable segments; no profile was activated")
    if profile.get("stats") != summary:
        raise ValueError("Profile does not match the latest report; run analysis again")


def set_apply_shape(path, enabled):
    """Flip the opt-in recorded-shape flag in an installed profile without touching flows."""
    path = Path(path)
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile.get("shape_curves"), dict) or not profile["shape_curves"]:
        raise ValueError("This profile has no recorded shape curves; run analysis again")
    for name, curve in profile["shape_curves"].items():
        if not isinstance(curve, list) or not 2 <= len(curve) <= 64:
            raise ValueError("Invalid shape curve " + name)
        last = -1.0
        for point in curve:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("Invalid shape point")
            u, v = point
            if any(isinstance(v2, bool) or not isinstance(v2, (int, float)) or not math.isfinite(v2) for v2 in (u, v)):
                raise ValueError("Invalid shape number")
            if not 0 <= u <= 1 or u < last or abs(v) > 0.5:
                raise ValueError("Shape curve is out of range")
            last = u
    profile["apply_shape"] = bool(enabled)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp = out.name
            json.dump(profile, out, separators=(",", ":"), allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
        temp = None
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
    return bool(enabled)


def activate_profile(source, destination):
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("Source and destination must be different")
    data = source.read_bytes()
    if len(data) > 16_000_000:
        raise ValueError("Profile exceeds the Microbot bridge's 16 MB limit")
    profile = json.loads(data)
    flows = profile.get("flows")
    if not isinstance(flows, list) or not 1 <= len(flows) <= 20000:
        raise ValueError("Profile must have 1–20,000 flows")
    for curve in flows:
        if not isinstance(curve, list) or not 2 <= len(curve) <= 4096:
            raise ValueError("Invalid flow length")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in curve) or not any(curve):
            raise ValueError("A flow contains invalid speed values")
    groups = profile.get("distance_groups", {})
    if not isinstance(groups, dict):
        raise ValueError("Invalid distance groups")
    for values in groups.values():
        if not isinstance(values, list) or any(type(i) is not int or i < 0 or i >= len(flows) for i in values):
            raise ValueError("Invalid distance-group index")
    mix = profile.get("original_flow_fraction", 0)
    if isinstance(mix, bool) or not isinstance(mix, (int, float)) or not math.isfinite(mix) or not 0 <= mix <= .5:
        raise ValueError("Original-flow fraction must be between 0 and 0.5")
    if "apply_shape" in profile and not isinstance(profile["apply_shape"], bool):
        raise ValueError("apply_shape must be true or false")
    shapes = profile.get("shape_curves")
    if shapes is not None:
        if not isinstance(shapes, dict):
            raise ValueError("Invalid shape curves")
        for name, curve in shapes.items():
            if not isinstance(curve, list) or not 2 <= len(curve) <= 64:
                raise ValueError("Invalid shape curve " + str(name))
            last = -1.0
            for point in curve:
                if not isinstance(point, list) or len(point) != 2:
                    raise ValueError("Invalid shape point")
                u, v = point
                if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in (u, v)):
                    raise ValueError("Invalid shape number")
                if not 0 <= u <= 1 or u < last or abs(v) > 0.5:
                    raise ValueError("Shape curve is out of range")
                last = u

    destination.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if destination.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = destination.with_name(destination.stem + ".backup-" + stamp + destination.suffix)
        # Exclusive creation protects an existing backup even on a clock collision.
        with destination.open("rb") as old, backup.open("xb") as copy:
            shutil.copyfileobj(old, copy)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as out:
            temp = out.name
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, destination)
        temp = None
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
    return backup, len(flows)
