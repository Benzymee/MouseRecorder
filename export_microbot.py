"""Streaming export to upstream MicroBot MouseMacroRecorder JSONL schema.

Desktop exports are datasets, NOT canvas-ready macros. Pass --canvas to map a
known, fixed canvas rectangle. Never invent game menu metadata or key state.
"""
import argparse
import json
from pathlib import Path


def parse_canvas(text):
    """Parse a user-supplied desktop rectangle; no canvas location is guessed."""
    parts = text.replace(",", " ").split()
    if len(parts) != 4:
        raise ValueError("Enter four numbers: left, top, width, height")
    try:
        canvas = tuple(int(value) for value in parts)
    except ValueError as exc:
        raise ValueError("Canvas coordinates must be whole numbers") from exc
    if canvas[2] <= 0 or canvas[3] <= 0:
        raise ValueError("Canvas width and height must be positive")
    return canvas


def export_microbot(source, destination=None, canvas=None, client_scale=None):
    source = Path(source)
    destination = Path(destination) if destination else source.with_suffix(".microbot.jsonl")
    if source.resolve() == destination.resolve():
        raise ValueError("Input and output must differ")
    if canvas is not None and (len(canvas) != 4 or canvas[2] <= 0 or canvas[3] <= 0):
        raise ValueError("Canvas requires X Y WIDTH HEIGHT with positive dimensions")
    count = 0
    held = set()
    buttons = {"left": "LEFT", "middle": "MIDDLE", "right": "RIGHT"}
    with source.open(encoding="utf-8") as inp:
        meta = json.loads(next(inp))
        if meta.get("type") != "meta":
            raise ValueError("Missing recording metadata")
        desktop = meta.get("desktop", {})
        capture = meta.get("capture_area") or {}
        if canvas is not None and capture.get("coordinateSpace") == "canvas":
            raise ValueError("This recording already uses capture-relative coordinates; "
                             "do not pass --canvas again")
        session = meta.get("sessionId", source.stem)
        started = meta["startedAtEpochMs"]
        # Exclusive creation: never overwrite an earlier export.
        with destination.open("x", encoding="utf-8") as out:
            def write(record):
                out.write(json.dumps(record, separators=(",", ":")) + "\n")

            write({"recordType": "start", "recordVersion": 1,
                   "sessionId": session, "startedAtEpochMs": started,
                   "screenWidth": desktop.get("width"),
                   "screenHeight": desktop.get("height"),
                   "canvasWidth": canvas[2] if canvas else None,
                   "canvasHeight": canvas[3] if canvas else None,
                   "clientScale": client_scale,
                   "coordinateSpace": "canvas" if canvas else "desktop",
                   "canvasOrigin": list(canvas[:2]) if canvas else None,
                   "modifiersCaptured": False, "menuEntriesCaptured": False,
                   "scrollUnits": "wheel notches; positive Y is down",
                   "source": "MouseRecorder desktop capture"})
            for line in inp:
                row = json.loads(line)
                kind = row.get("type")
                if kind not in ("move", "click", "scroll"):
                    continue
                button = buttons.get(row.get("button"))
                if kind == "click":
                    if row["pressed"]:
                        held.add(button)
                    else:
                        held.discard(button)
                x, y = row["x"], row["y"]
                if canvas:
                    x, y = x - canvas[0], y - canvas[1]
                    if not (0 <= x < canvas[2] and 0 <= y < canvas[3]):
                        continue
                event_type = {"move": "MOVE", "scroll": "SCROLL"}.get(kind)
                if kind == "click":
                    event_type = "DOWN" if row["pressed"] else "UP"
                if kind == "move":
                    button = next((b for b in ("LEFT", "MIDDLE", "RIGHT") if b in held), None)
                write({"recordType": "event", "sessionId": session,
                       "startedAtEpochMs": started, "event": {
                           "type": event_type, "offsetMs": int(row["t"] * 1000),
                           "x": x, "y": y, "button": button,
                           # Unknown is not the same as "all modifiers false".
                           "modifiers": None, "menuEntry": None,
                           "scrollDeltaX": row["dx"] if kind == "scroll" else None,
                           "scrollDeltaY": -row["dy"] if kind == "scroll" else None,
                       }})
                count += 1
    return destination, count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--canvas", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    parser.add_argument("--client-scale", type=int, help="Actual MicroBot client scale, if known")
    args = parser.parse_args()
    path, count = export_microbot(args.source, args.output, args.canvas, args.client_scale)
    print(f"Exported {count} events to {path}")
