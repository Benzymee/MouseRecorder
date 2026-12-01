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
