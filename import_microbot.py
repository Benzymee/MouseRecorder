"""Import a finished Microbot Mouse Macro Recorder JSONL as a local analysis session.

No input is replayed. Optional menu/modifier fields may contain sensitive data.
"""
import argparse
import json
import math
import uuid
from pathlib import Path


def import_microbot(source, directory, include_context=False, tag=None):
    source, directory = Path(source), Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    before = source.stat()
    destination = directory / ("microbot-import-" + uuid.uuid4().hex + ".jsonl")
    created = False
    count = 0
    last_t = -1.0
    try:
        with source.open(encoding="utf-8") as inp, destination.open("x", encoding="utf-8") as out:
            created = True
            header = json.loads(next(inp))
            if header.get("recordType") != "start":
                raise ValueError("Expected a Microbot Mouse Macro Recorder start record")
            if header.get("coordinateSpace") == "desktop":
                raise ValueError("This is a desktop-coordinate export, not a Microbot canvas recording")
            metadata = {"type": "meta", "version": 1, "sessionId": uuid.uuid4().hex,
                        "startedAtEpochMs": header.get("startedAtEpochMs"),
                        "coordinates": "Microbot canvas pixels", "source": "Microbot Mouse Macro Recorder",
                        "canvas": {"width": header.get("canvasWidth"), "height": header.get("canvasHeight"),
                                   "clientScale": header.get("clientScale")},
                        "captureLoss": "unknown; source provides no loss counter",
                        "contextIncluded": bool(include_context)}
            if tag:
                metadata.update(activity="osrs", session_tag=tag)
            out.write(json.dumps(metadata, separators=(",", ":")) + "\n")
            for line in inp:
                row = json.loads(line)
                if row.get("recordType") != "event":
                    continue
                event = row.get("event") or {}
                kind = event.get("type")
                if kind not in ("MOVE", "DOWN", "UP", "SCROLL"):
                    continue
                t = float(event["offsetMs"]) / 1000
                if not math.isfinite(t) or t < 0 or t < last_t:
                    raise ValueError("Source event times are invalid or out of order")
                last_t = t
                x, y = int(event["x"]), int(event["y"])
                menu = event.get("menuEntry")
                # Microbot writes an extra synthetic UP for MenuOptionClicked;
                # retain it as context rather than inventing another button release.
                if menu is not None:
                    if not include_context:
                        continue
                    converted = {"t": t, "type": "menu", "x": x, "y": y, "menuEntry": menu}
                elif kind == "MOVE":
                    converted = {"t": t, "type": "move", "x": x, "y": y}
                elif kind in ("DOWN", "UP"):
                    button = str(event.get("button") or "").lower()
                    if button not in ("left", "middle", "right"):
                        continue
                    converted = {"t": t, "type": "click", "x": x, "y": y,
                                 "button": button, "pressed": kind == "DOWN"}
                else:
                    # Raw recorder uses up-positive dy; Java wheel uses down-positive.
                    converted = {"t": t, "type": "scroll", "x": x, "y": y,
                                 "dx": event.get("scrollDeltaX") or 0,
                                 "dy": -(event.get("scrollDeltaY") or 0)}
                if include_context and event.get("modifiers") is not None:
                    converted["modifiers"] = event["modifiers"]
                out.write(json.dumps(converted, separators=(",", ":"), allow_nan=False) + "\n")
                count += 1
            after = source.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError("Source changed during import; stop recording and try again")
            out.write(json.dumps({"type": "end", "t": max(last_t, 0), "events": count,
                                  "dropped": 0, "sourceDropped": None}, separators=(",", ":")) + "\n")
        return destination, count
    except Exception:
        if created:
            try:
                destination.unlink()
            except OSError:
                pass
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--recordings", type=Path, default=Path(__file__).resolve().parent / "recordings")
    parser.add_argument("--include-context", action="store_true", help="Include potentially sensitive menu and modifier data")
    parser.add_argument("--tag", choices=("inventory", "bank", "grand_exchange", "walking", "combat"))
    args = parser.parse_args()
    path, count = import_microbot(args.source, args.recordings, args.include_context, args.tag)
    print(f"Imported {count} events to {path}")


if __name__ == "__main__":
    main()
