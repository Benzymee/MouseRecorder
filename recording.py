"""Local, mouse-only JSONL recording. No desktop/input dependencies."""
import json
import queue
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


class Recording:
    def __init__(self, directory, metadata=None):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = directory / f"mouse-{stamp}-{uuid.uuid4().hex[:8]}.jsonl"
        self._file = self.path.open("x", encoding="utf-8")
        self._start = time.perf_counter()
        self._lock = threading.Lock()
        self._queue = queue.Queue(maxsize=100000)
        self._closed = False
        self.error = None
        self.dropped = 0
        self.events = 0
        try:
            self._write({
                "type": "meta", "version": 1,
                "sessionId": uuid.uuid4().hex,
                "startedAtEpochMs": int(time.time() * 1000),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "clock": "monotonic seconds since session start",
                "coordinates": "absolute desktop pixels; may be negative",
                **(metadata or {}),
            })
            self._file.flush()
        except Exception:
            self._file.close()
            raise
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _write(self, event):
        self._file.write(json.dumps(event, separators=(",", ":")) + "\n")

    def add(self, kind, **fields):
        with self._lock:
            if self._closed or self.error:
                return False
            event = {"t": round(time.perf_counter() - self._start, 6),
                     "type": kind, **fields}
            try:
                self._queue.put_nowait(event)
                self.events += 1
                return True
            except queue.Full:
                self.dropped += 1
                return False

    def _run(self):
        last_flush = time.monotonic()
        try:
            while True:
                try:
                    event = self._queue.get(timeout=0.5)
                except queue.Empty:
                    event = None
                if event is False:
                    break
                if event is not None:
                    self._write(event)
                if time.monotonic() - last_flush >= 0.5:
                    self._file.flush()
                    last_flush = time.monotonic()
            self._write({"type": "end", "t": round(time.perf_counter() - self._start, 6),
                         "events": self.events, "dropped": self.dropped})
        except Exception as exc:
            self.error = str(exc)
        finally:
            try:
                self._file.close()
            except Exception as exc:
                self.error = str(exc)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        # Do not block forever on a full queue if the writer has failed.
        while self._thread.is_alive():
            try:
                self._queue.put(False, timeout=0.2)
                break
            except queue.Full:
                pass
        self._thread.join()
