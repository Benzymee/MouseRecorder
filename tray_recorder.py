"""Visible, opt-in Windows tray recorder. Captures mouse input only."""
import ctypes
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

from PIL import Image, ImageDraw
from pynput import mouse
import pystray

from recording import Recording
from export_microbot import export_microbot, parse_canvas
from compile_flows import compile_flows, RECORDINGS, OUTPUT, BUCKETS, MAX_FLOWS, MIN_DIST_PX
from generate_java import generate as generate_java, OUTPUT_JAVA
from analyze_recordings import analyze, write_outputs
from profile_install import activate_profile, ensure_current_analysis, set_apply_shape
from import_microbot import import_microbot

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "recordings"
MICROBOT_EXPORTS = ROOT / "microbot-exports"
SETTINGS = ROOT / "recorder-settings.json"
SESSION_TAGS = (("Inventory", "inventory"), ("Bank", "bank"),
                ("Grand Exchange", "grand_exchange"), ("Walking", "walking"),
                ("Combat", "combat"))

# Create both folders immediately so they're visible from the start.
DATA.mkdir(parents=True, exist_ok=True)
MICROBOT_EXPORTS.mkdir(parents=True, exist_ok=True)


def load_area(path=SETTINGS):
    """Return a validated capture rectangle or None. Never stores window titles."""
    try:
        area = json.loads(Path(path).read_text(encoding="utf-8")).get("capture_area")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(area, list) or len(area) != 4:
        return None
    if any(type(v) is not int for v in area) or area[2] <= 0 or area[3] <= 0:
        return None
    return tuple(area)


def save_area(area, path=SETTINGS):
    if area is not None:
        if len(area) != 4 or any(type(v) is not int for v in area) or area[2] <= 0 or area[3] <= 0:
            raise ValueError("Capture area needs whole numbers and positive width/height")
    path = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp = out.name
            json.dump({"capture_area": list(area) if area else None}, out)
        os.replace(temp, path)
        temp = None
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
    return tuple(area) if area else None


def clip_point(area, x, y):
    """Translate into capture-relative pixels, or None when outside the rectangle."""
    x, y = int(x), int(y)
    if area is None:
        return x, y
    left, top, width, height = area
    if not (left <= x < left + width and top <= y < top + height):
        return None
    return x - left, y - top


def desktop_metadata():
    user32 = ctypes.windll.user32
    return {"desktop": {
        "x": user32.GetSystemMetrics(76), "y": user32.GetSystemMetrics(77),
        "width": user32.GetSystemMetrics(78), "height": user32.GetSystemMetrics(79),
    }, "platform": "Windows", "capture": ["move", "click", "scroll"],
        "sampling": "all mouse callbacks delivered by pynput; no artificial resampling"}


def tray_image(active):
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 5, 52, 59), radius=18,
                           fill="#dc4545" if active else "#718096",
                           outline="white", width=3)
    draw.line((32, 7, 32, 27), fill="white", width=3)
    draw.line((14, 28, 50, 28), fill="white", width=3)
    return image


class App:
    def __init__(self):
        self._lock = threading.RLock()
        self.recording = None
        self.last_path = None
        self._analysis_busy = False
        self.area = load_area()
        self._skipped = 0
        self.listener = mouse.Listener(on_move=self.on_move,
                                       on_click=self.on_click,
                                       on_scroll=self.on_scroll)
        self.icon = pystray.Icon("MouseRecorder", tray_image(False),
                                 "Mouse Recorder — PAUSED", menu=pystray.Menu(
            pystray.MenuItem("Start recording", lambda icon, item: self.start(icon, item),
                             enabled=lambda item: self.recording is None and not self._analysis_busy, default=True),
            pystray.MenuItem("Start tagged session", pystray.Menu(
                *[pystray.MenuItem(label, self.tagged_start(tag),
                                   enabled=lambda item: self.recording is None and not self._analysis_busy)
                  for label, tag in SESSION_TAGS])),
            pystray.MenuItem("Pause / save recording", self.pause,
                             enabled=lambda item: self.recording is not None),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Set capture area (game canvas)…", self.set_area_dialog,
                             enabled=lambda item: self.recording is None and not self._analysis_busy),
            pystray.MenuItem("Clear capture area", self.clear_area,
                             enabled=lambda item: self.area is not None and self.recording is None
                             and not self._analysis_busy),
            pystray.MenuItem("Open recordings folder", self.open_folder),
            pystray.MenuItem("Export last session for MicroBot", self.export_last,
                             enabled=lambda item: self.last_path is not None and self.recording is None),
            pystray.MenuItem("Export last session with canvas bounds…", self.export_canvas,
                             enabled=lambda item: self.last_path is not None and self.recording is None),
            pystray.MenuItem("Import Microbot game recording…", self.import_game_recording,
                             enabled=lambda item: self.recording is None and not self._analysis_busy),
            pystray.MenuItem("Open MicroBot exports folder", self.open_microbot_folder),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Compile all recordings → my_flows.json", self.compile_flows,
                             enabled=lambda item: self.recording is None),
            pystray.MenuItem("Analyze recordings and open report", lambda icon, item: self.analyze_recordings(icon, item),
                             enabled=lambda item: self.recording is None and not self._analysis_busy),
            pystray.MenuItem("Analyze one activity", pystray.Menu(
                *[pystray.MenuItem(label, self.tagged_analysis(tag),
                                   enabled=lambda item: self.recording is None and not self._analysis_busy)
                  for label, tag in SESSION_TAGS])),
            pystray.MenuItem("Use analyzed flows in Ben scripts…", self.activate_flows,
                             enabled=lambda item: self.recording is None and not self._analysis_busy),
            pystray.MenuItem("Apply recorded movement shape", self.toggle_shape,
                             enabled=lambda item: self.recording is None and not self._analysis_busy),
            pystray.MenuItem("Exit", self.exit),
        ))

    def update(self):
        active = self.recording is not None
        self.icon.icon = tray_image(active)
        self.icon.title = "Mouse Recorder — " + ("RECORDING" if active else "ANALYZING" if self._analysis_busy else "PAUSED")
        self.icon.update_menu()

    def tagged_start(self, tag):
        def start_tagged(icon=None, item=None):
            self.start(icon, item, tag=tag)
        return start_tagged

    def start(self, icon=None, item=None, tag=None):
        with self._lock:
            if self.recording or self._analysis_busy:
                return
            try:
                metadata = desktop_metadata()
                if self.area:
                    metadata["capture_area"] = {"origin": [self.area[0], self.area[1]],
                                                "width": self.area[2], "height": self.area[3],
                                                "coordinateSpace": "canvas"}
                else:
                    metadata["capture_area"] = None
                if tag:
                    metadata["activity"] = "osrs"
                    metadata["session_tag"] = tag
                self._skipped = 0
                self.recording = Recording(DATA, metadata)
                self.last_path = self.recording.path
            except Exception as exc:
                logging.exception("Cannot start recording")
                self.icon.notify(str(exc), "Mouse Recorder: cannot start")
        self.update()

    def pause(self, icon=None, item=None):
        with self._lock:
            recording, self.recording = self.recording, None
        if recording:
            recording.close()
            if recording.error:
                logging.error("Recording failed: %s", recording.error)
                self.icon.notify("Recording stopped: " + recording.error,
                                 "Mouse Recorder: save error")
            elif recording.dropped:
                self.icon.notify(f"Saved, but {recording.dropped} events were dropped.",
                                 "Mouse Recorder")
            elif self.area and self._skipped:
                self.icon.notify(f"Saved. {self._skipped} events outside the capture area were ignored.",
                                 "Mouse Recorder")
        self.update()

    def emit(self, kind, **fields):
        with self._lock:
            if not self.recording:
                return
            point = clip_point(self.area, fields.get("x", 0), fields.get("y", 0))
            if point is None:
                self._skipped += 1
                return
            fields["x"], fields["y"] = point
            self.recording.add(kind, **fields)

    def on_move(self, x, y):
        self.emit("move", x=int(x), y=int(y))

    def on_click(self, x, y, button, pressed):
        self.emit("click", x=int(x), y=int(y), button=button.name, pressed=pressed)

    def on_scroll(self, x, y, dx, dy):
        self.emit("scroll", x=int(x), y=int(y), dx=dx, dy=dy)

    def set_area_dialog(self, icon=None, item=None):
        def body(root, messagebox, filedialog, simpledialog):
            text = simpledialog.askstring(
                "Capture area",
                "Enter the fixed game canvas rectangle in desktop pixels:\n"
                "left, top, width, height\n\n"
                "Only events inside it are recorded, stored relative to its corner. "
                "Window titles are never read. Move or resize the game and you must "
                "set the area again.", parent=root)
            if text is None:
                return
            area = parse_canvas(text)
            self.area = save_area(area)
            messagebox.showinfo("Capture area", "Saved " + str(self.area)
                                + ".\n\nIt applies to the next recording.", parent=root)

        self._run_dialog("Capture area", body)

    def clear_area(self, icon=None, item=None):
        try:
            self.area = save_area(None)
            self.icon.notify("Full desktop will be recorded.", "Mouse Recorder")
        except Exception as exc:
            logging.exception("Cannot clear capture area")
            self.icon.notify(str(exc), "Mouse Recorder: capture area")

    def open_folder(self, icon=None, item=None):
        DATA.mkdir(parents=True, exist_ok=True)
        os.startfile(str(DATA))

    def export_last(self, icon=None, item=None):
        try:
            MICROBOT_EXPORTS.mkdir(parents=True, exist_ok=True)
            dest = MICROBOT_EXPORTS / (self.last_path.stem + ".microbot.jsonl")
            path, count = export_microbot(self.last_path, destination=dest)
            self.icon.notify(f"Exported {count} events → microbot-exports/{path.name}",
                             "Mouse Recorder")
        except FileExistsError:
            self.icon.notify("Already exported. See microbot-exports folder.",
                             "Mouse Recorder")
        except Exception as exc:
            logging.exception("Export failed")
            self.icon.notify(str(exc), "Mouse Recorder: export failed")

    def open_microbot_folder(self, icon=None, item=None):
        MICROBOT_EXPORTS.mkdir(parents=True, exist_ok=True)
        os.startfile(str(MICROBOT_EXPORTS))

    def _run_dialog(self, title, body):
        """Run a Tk dialog on its own thread; a missing/broken Tk must not crash the app."""
        def run():
            root = None
            try:
                import tkinter as tk
                from tkinter import filedialog, messagebox, simpledialog
                root = tk.Tk()
                root.withdraw()
                body(root, messagebox, filedialog, simpledialog)
            except Exception as exc:
                logging.exception("%s failed", title)
                try:
                    self.icon.notify(str(exc), title + " failed")
                except Exception:
                    logging.exception("Cannot notify failure")
            finally:
                if root is not None:
                    try:
                        root.destroy()
                    except Exception:
                        logging.exception("Cannot close dialog")
        threading.Thread(target=run, daemon=True).start()

    def export_canvas(self, icon=None, item=None):
        # A separate Tk thread keeps this optional dialog away from the tray loop.
        source = self.last_path

        def body(root, messagebox, filedialog, simpledialog):
            text = simpledialog.askstring(
                "Canvas export",
                "Enter the fixed game canvas rectangle in desktop pixels:\n"
                "left, top, width, height\n\n"
                "Only use bounds measured for this entire recording. "
                "Moving, resizing or DPI scaling can invalidate them. "
                "This export is not a validated replay macro.", parent=root)
            if text is None:
                return
            canvas = parse_canvas(text)
            MICROBOT_EXPORTS.mkdir(parents=True, exist_ok=True)
            dest = MICROBOT_EXPORTS / (source.stem + ".canvas.microbot.jsonl")
            path, count = export_microbot(source, destination=dest, canvas=canvas)
            messagebox.showinfo("Canvas export", f"Exported {count} events to {path.name}.", parent=root)

        self._run_dialog("Canvas export", body)

    def import_game_recording(self, icon=None, item=None):
        def body(root, messagebox, filedialog, simpledialog):
            messagebox.showinfo("Import Microbot recording",
                "First stop Microbot's Mouse Macro Recorder. Select its finished JSONL file. "
                "The import copies data locally and does not replay input.", parent=root)
            source = filedialog.askopenfilename(parent=root, title="Select a Microbot JSONL recording",
                initialdir=str(Path.home() / ".runelite" / "mouse-macro-recordings"),
                filetypes=[("JSONL recordings", "*.jsonl"), ("All files", "*.*")])
            if not source:
                return
            include = messagebox.askyesno("Include game context?",
                "Include recorded menu entries and modifier keys? These may contain sensitive "
                "game information. Choose No for movement and button events only.", parent=root)
            path, count = import_microbot(source, DATA, include_context=include)
            messagebox.showinfo("Import complete", f"Imported {count} events to {path.name}.\n\n"
                "Run Analyze recordings to include it. Microbot's source has no dropped-event counter.", parent=root)

        self._run_dialog("Microbot import", body)

    def compile_flows(self, icon=None, item=None):
        def _run():
            try:
                result = compile_flows(RECORDINGS, OUTPUT, BUCKETS, MAX_FLOWS, MIN_DIST_PX)
                if not result:
                    self.icon.notify("No recordings found. Record some mouse activity first.",
                                     "Mouse Recorder")
                    return
                n = result["stats"]["representative_flows"]
                events = result["stats"]["total_move_events"]
                # Also generate the Java file
                java_path, n_rec, n_fb = generate_java()
                self.icon.notify(
                    f"{n} flows from {events} events -> my_flows.json + FlowTemplates.java",
                    "Mouse Recorder")
            except Exception as exc:
                logging.exception("Compile flows failed")
                self.icon.notify(str(exc), "Mouse Recorder: compile failed")
        threading.Thread(target=_run, daemon=True).start()

    def exit(self, icon=None, item=None):
        self.pause()
        self.listener.stop()
        self.icon.stop()

    def tagged_analysis(self, tag):
        def analyze_tag(icon=None, item=None):
            self.analyze_recordings(icon, item, tag=tag)
        return analyze_tag

    def activate_flows(self, icon=None, item=None):
        def body(root, messagebox, filedialog, simpledialog):
            source = MICROBOT_EXPORTS / "my_flows-distance.json"
            destination = MICROBOT_EXPORTS / "my_flows-all.json"
            if not source.is_file():
                messagebox.showerror("No analyzed flows", "First choose Analyze recordings and open report.", parent=root)
                return
            ensure_current_analysis(source, MICROBOT_EXPORTS / "mouse-paths.json")
            if not messagebox.askyesno(
                    "Use analyzed flows?",
                    "Replace my_flows-all.json with your analyzed profile? "
                    "A backup of the existing file will be kept.\n\n"
                    "This affects compatible Ben scripts configured for that file. "
                    "Older plugins use the flows but ignore distance groups.", parent=root):
                return
            backup, count = activate_profile(source, destination)
            messagebox.showinfo("Profile activated", f"Installed {count} flows.\nBackup: {backup.name if backup else 'none (first install)'}\n\nRestart or reload your script if needed.", parent=root)

        self._run_dialog("Profile activation", body)

    def toggle_shape(self, icon=None, item=None):
        def body(root, messagebox, filedialog, simpledialog):
            target = MICROBOT_EXPORTS / "my_flows-all.json"
            if not target.is_file():
                messagebox.showerror("No profile", "Activate an analyzed profile first.", parent=root)
                return
            current = False
            try:
                current = bool(json.loads(target.read_text(encoding="utf-8")).get("apply_shape"))
            except (OSError, ValueError):
                pass
            if not messagebox.askyesno(
                    "Recorded movement shape",
                    ("Turn OFF" if current else "Turn ON") + " recorded curve shape for movements?\n\n"
                    "This changes only how far a movement bows away from the straight line, "
                    "using your recorded average. It does not replay positions or clicks. "
                    "It is an opt-in extra and has not been verified in game; turn it off "
                    "if movement looks wrong.", parent=root):
                return
            state = set_apply_shape(target, not current)
            messagebox.showinfo("Movement shape", ("Enabled." if state else "Disabled.")
                                + "\n\nReload the script or restart Microbot to apply.", parent=root)

        self._run_dialog("Movement shape", body)

    def analyze_recordings(self, icon=None, item=None, tag=None):
        with self._lock:
            if self.recording or self._analysis_busy:
                return
            self._analysis_busy = True
        self.update()
        def run():
            try:
                report, samples = analyze(DATA, tag=tag)
                output = MICROBOT_EXPORTS / "activities" / tag if tag else MICROBOT_EXPORTS
                write_outputs(report, samples, output)
                path = output / "mouse-report.html"
                os.startfile(str(path))
                self.icon.notify("Analysis complete. Report opened.", "Mouse Recorder")
            except Exception as exc:
                logging.exception("Analysis failed")
                self.icon.notify(str(exc), "Mouse Recorder: analysis failed")
            finally:
                with self._lock:
                    self._analysis_busy = False
                self.update()
        threading.Thread(target=run, daemon=True).start()

    def watch_health(self):
        while not self._done.wait(1):
            with self._lock:
                failed = self.recording and self.recording.error
            if failed:
                self.pause()
            if not self.listener.is_alive():
                logging.error("Mouse input listener stopped unexpectedly")
                self.icon.notify("Mouse input stopped. Please restart the recorder.",
                                 "Mouse Recorder")
                self.exit()
                return

    def run(self):
        self._done = threading.Event()
        self.listener.start()
        threading.Thread(target=self.watch_health, daemon=True).start()
        try:
            self.icon.run()
        finally:
            self._done.set()
            self.pause()
            self.listener.stop()


def main():
    # Keep callback coordinates consistent across mixed-DPI monitors.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()
    # A named mutex prevents accidental duplicate recorder instances.
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, "Local\\MouseRecorderTray")
    if not handle:
        raise ctypes.WinError()
    if kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Mouse Recorder is already in the system tray.",
                                        "Mouse Recorder", 0x40)
        return
    logging.basicConfig(filename=ROOT / "recorder.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        App().run()
    except Exception:
        logging.exception("Recorder stopped")
        ctypes.windll.user32.MessageBoxW(None, "Recorder stopped. See recorder.log for details.",
                                        "Mouse Recorder", 0x10)
    finally:
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle(handle)


if __name__ == "__main__":
    main()
