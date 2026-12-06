# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""One continuous phone connection; consumers receive the newest frame, never a queue."""
from collections import deque
import os
import threading
import time

import requests


class JPEGFrames:
    def __init__(self):
        self.buf = b""

    def feed(self, chunk):
        self.buf += chunk
        frames = []
        while True:
            start = self.buf.find(b"\xff\xd8")
            if start < 0:
                self.buf = self.buf[-1:]
                break
            end = self.buf.find(b"\xff\xd9", start + 2)
            if end < 0:
                self.buf = self.buf[start:]
                if len(self.buf) > 3_000_000:
                    raise ValueError("Oversize screen frame")
                break
            frames.append(self.buf[start:end + 2])
            self.buf = self.buf[end + 2:]
        return frames


class ScreenStream:
    WARM_S = 120

    def __init__(self, base, paused, connect=None):
        self.base, self.paused = base, paused
        self.connect = connect or requests.get
        self.continuous = os.getenv("PHONE_SCREEN_SHARE", "1") != "0"
        self.frame, self.t, self.until = None, 0.0, 0.0
        self.seq, self.reconnects = 0, 0
        self.received = deque(maxlen=300)
        self.cv = threading.Condition()
        self.thread = None

    def touch(self):
        with self.cv:
            self.until = time.time() + self.WARM_S
            if not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, name="mjpeg", daemon=True)
                self.thread.start()

    def _publish(self, raw):
        with self.cv:
            if self.paused():
                self.frame, self.t = None, 0.0
                self.cv.notify_all()
                return
            self.frame, self.t = raw, time.time()
            self.seq += 1
            self.received.append(self.t)
            self.cv.notify_all()

    def _run(self):
        while self.continuous or time.time() < self.until:
            if self.paused():
                with self.cv:
                    self.frame, self.t = None, 0.0
                    self.cv.notify_all()
                time.sleep(0.25)
                continue
            try:
                host = self.base().split("://", 1)[1].rsplit(":", 1)[0]
                with self.connect(f"http://{host}:9100", stream=True, timeout=(5, 8)) as resp:
                    resp.raise_for_status()
                    parser = JPEGFrames()
                    # Small reads avoid waiting for a 16KB buffer to fill before showing a frame.
                    for chunk in resp.iter_content(1024):
                        if self.paused():
                            with self.cv:
                                self.frame, self.t = None, 0.0
                                self.cv.notify_all()
                            break
                        frames = parser.feed(chunk)
                        if frames:
                            self._publish(frames[-1])
                        if not self.continuous and time.time() > self.until:
                            return
            except Exception:
                with self.cv:
                    self.reconnects += 1
                time.sleep(1)

    def get(self, after, wait):
        with self.cv:
            self.cv.wait_for(lambda: self.t > after or self.paused(), timeout=wait)
            return self.frame if self.t > after and not self.paused() else None

    def next(self, sequence, wait=0.5):
        with self.cv:
            self.cv.wait_for(lambda: (self.seq > sequence and self.frame is not None
                                     and time.time() - self.t <= 3) or self.paused(), timeout=wait)
            if self.paused() or self.seq <= sequence or time.time() - self.t > 3:
                return None
            return self.seq, self.t, self.frame

    def status(self):
        now = time.time()
        with self.cv:
            paused = self.paused()
            age = now - self.t if self.t and not paused else None
            stamps = [t for t in self.received if t >= now - 15]
            span = stamps[-1] - stamps[0] if len(stamps) > 1 else 0
            return {
                "state": "paused" if paused else "live" if age is not None and age < 3 else "reconnecting",
                "continuous": self.continuous,
                "fps": round((len(stamps) - 1) / span, 2) if span and age is not None and age < 3 else 0,
                "frame_age_ms": round(age * 1000) if age is not None else None,
                "frames_received": self.seq,
                "reconnects": self.reconnects,
                "frame_bytes": len(self.frame) if self.frame and not paused else 0,
            }
