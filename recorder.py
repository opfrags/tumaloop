# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Records the iPhone screen in the background so an agent can look back at what happened.
# Saves a frame every PHONE_RECORD_INTERVAL seconds (only when the screen changed), keeps
# PHONE_RECORD_HOURS of history, and never stores frames from apps listed in record_exclude.txt.
import io, json, os, threading, time
from datetime import datetime
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw, ImageStat

HERE = Path(__file__).parent
DIR = HERE / "recordings"
INDEX = DIR / "index.jsonl"
EXCLUDE_FILE = HERE / "record_exclude.txt"
INTERVAL = float(os.getenv("PHONE_RECORD_INTERVAL", "30"))
RETENTION_H = float(os.getenv("PHONE_RECORD_HOURS", "24"))

_lock = threading.Lock()
state = {"running": False, "last_ok": None, "last_error": None}


def _excluded() -> set[str]:
    try:
        return {l.strip() for l in EXCLUDE_FILE.read_text().splitlines() if l.strip() and not l.startswith("#")}
    except Exception:
        return set()


def _sig(img: Image.Image) -> Image.Image:
    return img.convert("L").resize((24, 48))


def _append(entry: dict) -> None:
    with _lock:
        with INDEX.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def _prune() -> None:
    cutoff = time.time() - RETENTION_H * 3600
    with _lock:
        if INDEX.exists():
            keep = []
            for line in INDEX.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if e["t"] >= cutoff:
                    keep.append(line)
                elif e.get("file"):
                    (DIR / e["file"]).unlink(missing_ok=True)
            INDEX.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    for d in DIR.iterdir():
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()


def start(grab: Callable[[], Image.Image], app: Callable[[], dict], paused: Callable[[], bool]) -> None:
    """grab() -> screen image at point size; app() -> WDA activeAppInfo; paused() -> owner paused control."""
    DIR.mkdir(exist_ok=True)

    def loop() -> None:
        last_sig, last_prune = None, 0.0
        state["running"] = True
        while True:
            t0 = time.time()
            try:
                if not paused():
                    info = app() or {}
                    bundle = info.get("bundleId", "")
                    name = info.get("name") or bundle
                    entry = {"t": t0, "app": name, "bundle": bundle}
                    if bundle in _excluded():
                        entry["hidden"] = True  # private app: log that it was open, store no image
                        last_sig = None
                    else:
                        img = grab()
                        sig = _sig(img)
                        if last_sig is None or ImageStat.Stat(ImageChops.difference(sig, last_sig)).mean[0] > 2:
                            rel = datetime.fromtimestamp(t0).strftime("%Y-%m-%d/%H%M%S.jpg")
                            (DIR / rel).parent.mkdir(exist_ok=True)
                            img.reduce(2).save(DIR / rel, format="JPEG", quality=55)
                            entry["file"] = rel
                            last_sig = sig
                    _append(entry)
                    state["last_ok"], state["last_error"] = t0, None
            except Exception as e:
                state["last_error"] = f"{datetime.now():%H:%M:%S} {e}"[:200]
            if t0 - last_prune > 3600:
                try:
                    _prune()
                except Exception:
                    pass
                last_prune = t0
            time.sleep(max(1.0, INTERVAL - (time.time() - t0)))

    threading.Thread(target=loop, name="screen-recorder", daemon=True).start()


def _entries(minutes: float) -> list[dict]:
    cutoff = time.time() - minutes * 60
    out = []
    with _lock:
        if not INDEX.exists():
            return out
        for line in INDEX.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e["t"] >= cutoff:
                out.append(e)
    return out


def timeline(minutes: float) -> str:
    """App-by-app summary of the last `minutes`."""
    es = _entries(minutes)
    if not es:
        return f"No recorded activity in the last {minutes:g} min."
    blocks: list[list] = []  # [app, start, end, hidden]
    for e in es:
        label = "Home/Lock screen" if e.get("bundle") == "com.apple.springboard" else e.get("app") or "?"
        if blocks and blocks[-1][0] == label and e["t"] - blocks[-1][2] <= INTERVAL * 3:
            blocks[-1][2] = e["t"]
        else:
            blocks.append([label, e["t"], e["t"], bool(e.get("hidden"))])
    fmt = lambda t: datetime.fromtimestamp(t).strftime("%H:%M")
    lines = [f"{fmt(s)}-{fmt(end)}  {a}" + ("  (private app, not recorded)" if h else "") for a, s, end, h in blocks]
    return "\n".join(lines)


def contact_sheet(minutes: float, frames: int) -> bytes | None:
    """Grid of up to `frames` evenly spaced screenshots from the last `minutes`, labelled with time + app."""
    shots = [e for e in _entries(minutes) if e.get("file") and (DIR / e["file"]).exists()]
    if not shots:
        return None
    frames = max(1, min(frames, 16, len(shots)))
    step = (len(shots) - 1) / (frames - 1) if frames > 1 else 0
    pick = [shots[round(i * step)] for i in range(frames)] if frames > 1 else [shots[-1]]
    tiles = [Image.open(DIR / e["file"]).convert("RGB") for e in pick]
    tw, th = tiles[0].size
    cols = min(4, frames)
    rows = (frames + cols - 1) // cols
    label_h = 18
    sheet = Image.new("RGB", (cols * tw, rows * (th + label_h)), "black")
    draw = ImageDraw.Draw(sheet)
    for i, (e, tile) in enumerate(zip(pick, tiles)):
        x, y = (i % cols) * tw, (i // cols) * (th + label_h)
        sheet.paste(tile.resize((tw, th)), (x, y + label_h))
        draw.text((x + 4, y + 3), f"{datetime.fromtimestamp(e['t']):%H:%M} {e.get('app', '')[:22]}", fill="white")
    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=70)
    return buf.getvalue()


def status() -> str:
    es = _entries(RETENTION_H * 60)
    imgs = sum(1 for e in es if e.get("file"))
    last = datetime.fromtimestamp(state["last_ok"]).strftime("%H:%M:%S") if state["last_ok"] else "never"
    s = (f"Recorder {'on' if state['running'] else 'off'}: every {INTERVAL:g}s, keeps {RETENTION_H:g}h. "
         f"{imgs} frames stored. Last capture {last}.")
    if state["last_error"]:
        s += f" Last error: {state['last_error']}"
    return s
