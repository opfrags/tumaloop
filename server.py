# MCP server that lets an AI agent see and control the connected iPhone through WebDriverAgent.
# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
import base64, io, json, os, subprocess, sys, threading, time, xml.etree.ElementTree as ET
from pathlib import Path

import anyio
import requests
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from PIL import Image as PILImage
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image
from mcp.server.transport_security import TransportSecuritySettings

import recorder
from wda_resolve import wda_base
from screen_stream import ScreenStream

HERE = Path(__file__).parent
TOKEN = (HERE / "token.txt").read_text().strip()
PM3 = str(Path(sys.executable).parent / ("pymobiledevice3.exe" if os.name == "nt" else "pymobiledevice3"))

# Resolved WebDriverAgent base URL (over Wi-Fi or USB), cached in memory.
_wda: dict = {"base": None}


def _base() -> str:
    if not _wda["base"]:
        _wda["base"] = wda_base()
    return _wda["base"]

mcp = MCPServer(
    "iphone",
    version="2.3.0",
    instructions=(
        "Controls a real iPhone. Coordinates are in screen points (the screenshot is returned at "
        "point size, so pixel positions in it equal tap coordinates). Typical loop: screenshot or "
        "describe_screen, then act. Every action tool returns the screen after it runs, so do not call "
        "screenshot after acting. Use run_steps to chain several actions in one call. The screen is also "
        "optionally recorded in the background: if history is enabled, use screen_history to see recent activity. "
        "A continuous screen-share connection keeps the newest frame ready. You see frames only "
        "when you call tools, not continuously between turns. Use run_steps with "
        "action screen_share_status for stream health, or action watch for a short timed sequence."
    ),
)

_session: dict = {"id": None}


_io = threading.RLock()  # the recorder, live view and tools share one WDA


def _call(method: str, path: str, body: dict | None = None, timeout: float = 30):
    with _io:
        return _call_unlocked(method, path, body, timeout)


_http = requests.Session()  # keep-alive: saves a ~0.5 s TCP handshake to the phone on every call


def _call_unlocked(method: str, path: str, body: dict | None, timeout: float):
    try:
        r = _http.request(method, _base() + path, json=body, timeout=timeout)
    except requests.exceptions.ConnectionError:  # not ReadTimeout: re-sending would queue behind a busy WDA
        _wda["base"] = None  # phone IP may have changed; re-resolve once
        r = _http.request(method, _base() + path, json=body, timeout=timeout)
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise RuntimeError(f"WDA {r.status_code}: {json.dumps(data.get('value', data))[:300]}")
    return data.get("value", data)


def _sid() -> str:
    if _session["id"] and time.time() - _session.get("ok", 0) < 120:
        return _session["id"]  # used successfully recently; skip the extra round trip
    if _session["id"]:
        try:
            _call("GET", f"/session/{_session['id']}/window/size", timeout=10)
            return _session["id"]
        except Exception:
            _session["id"] = None
    r = requests.post(_base() + "/session", json={"capabilities": {"alwaysMatch": {"shouldWaitForQuiescence": False}}}, timeout=30).json()
    _session["id"] = r.get("sessionId") or r.get("value", {}).get("sessionId")
    try:  # small JPEG frames from WDA's MJPEG server (port 9100) at point size: ~10x smaller than PNG
        requests.post(f"{_base()}/session/{_session['id']}/appium/settings", timeout=10, json={"settings": {
            "mjpegScalingFactor": 50, "mjpegServerScreenshotQuality": 35, "mjpegServerFramerate": 10,
            "mjpegFixOrientation": True,  # landscape games: frame matches tap coordinates
            "waitForIdleTimeout": 0, "animationCoolOffTimeout": 0, "snapshotMaxDepth": 60,
            "snapshotMaxChildren": 40}})  # big lists (WhatsApp) took 8-12 s to read; 40 keeps all visible rows
    except Exception:
        pass
    return _session["id"]


def _s(method: str, path: str, body: dict | None = None):
    sid = _sid()
    try:
        out = _call(method, f"/session/{sid}{path}", body)
    except RuntimeError as e:
        if "session" not in str(e).lower():
            raise
        _session["id"], _session["ok"] = None, 0  # session expired: make a new one and retry once
        out = _call(method, f"/session/{_sid()}{path}", body)
    _session["ok"] = time.time()
    return out


def _paused() -> bool:
    return (HERE / "paused").exists()


def _check() -> None:
    if _paused():
        raise RuntimeError("The phone owner has paused agent control.")
    if time.time() - _stream.t < 3:  # stream delivered a frame just now: WDA is up
        return
    try:
        requests.get(_base() + "/status", timeout=5)
    except Exception:
        raise RuntimeError("The iPhone automation app is not reachable (phone unplugged or still starting).")


_size: dict = {"wh": None, "t": 0.0}


def _mjpeg_frame() -> bytes:
    """One JPEG frame from WDA's MJPEG stream (port 9100)."""
    host = _base().split("://", 1)[1].rsplit(":", 1)[0]
    with requests.get(f"http://{host}:9100", stream=True, timeout=(5, 15)) as resp:
        buf = b""
        for chunk in resp.iter_content(1024):
            buf += chunk
            s = buf.find(b"\xff\xd8")
            e = buf.find(b"\xff\xd9", s + 2) if s != -1 else -1
            if e != -1:
                return buf[s:e + 2]
            if len(buf) > 3_000_000:
                break
    raise RuntimeError("no frame from MJPEG stream")


_stream = ScreenStream(_base, _paused)


def _grab(max_age: float = 0.0, warm: bool = True) -> PILImage.Image:
    """Current screen as an RGB image at point size (pixels = tap coordinates).
    Uses the streamed frame if one is newer than `max_age` seconds before the call.
    warm=False (background recorder) never opens or extends the stream."""
    if _paused():
        raise RuntimeError("The phone owner has paused agent control.")
    if not _size["wh"] or time.time() - _size["t"] > 60:
        size = _s("GET", "/window/size")  # also makes sure the session + MJPEG settings exist
        _size["wh"], _size["t"] = (int(size["width"]), int(size["height"])), time.time()
    after = time.time() - max_age
    raw = None
    if warm:
        _stream.touch()
        raw = _stream.get(after=after, wait=6)
    elif _stream.t > after:
        raw = _stream.frame
    if raw is None:
        try:
            with _io:
                raw = _mjpeg_frame()
        except Exception:
            raw = base64.b64decode(_call("GET", "/screenshot"))  # fallback: full PNG
    if _paused():
        raise RuntimeError("The phone owner has paused agent control.")
    img = PILImage.open(io.BytesIO(raw)).convert("RGB")
    if (img.width > img.height) != (_size["wh"][0] > _size["wh"][1]):  # orientation flipped: re-read size
        size = _s("GET", "/window/size")
        _size["wh"], _size["t"] = (int(size["width"]), int(size["height"])), time.time()
    return img if img.size == _size["wh"] else img.resize(_size["wh"])


def _jpeg(img: PILImage.Image, quality: int = 70) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


@mcp.tool()
def screenshot() -> Image:
    """Take a screenshot of the iPhone screen. Image pixels = tap coordinates (points)."""
    _check()
    return Image(data=_jpeg(_grab(), 60), format="jpeg")


@mcp.tool()
def watch(seconds: float = 10, every: float = 1.0):
    """Watch the screen live for a few seconds (max 30) and get the clip back as a timed grid of frames
    (max 16), oldest first. Use this to follow something moving or changing (a video, loading, a game,
    the user doing something) instead of a single screenshot."""
    _check()
    return _watch(seconds, every)


def _watch(seconds: float, every: float):
    seconds, every = min(max(seconds, 1), 30), max(every, 0.5)
    frames, t0 = [], time.time()
    while time.time() - t0 < seconds and len(frames) < 16:
        ts = time.time()
        frames.append((ts - t0, _grab()))
        time.sleep(max(0.0, every - (time.time() - ts)))
    tw, th = frames[0][1].width // 2, frames[0][1].height // 2
    cols = min(4, len(frames))
    rows = (len(frames) + cols - 1) // cols
    sheet = PILImage.new("RGB", (cols * tw, rows * (th + 16)), "black")
    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)
    for i, (dt, img) in enumerate(frames):
        x, y = (i % cols) * tw, (i // cols) * (th + 16)
        sheet.paste(img.resize((tw, th)), (x, y + 16))
        draw.text((x + 4, y + 2), f"+{dt:.1f}s", fill="white")
    span = frames[-1][0]
    note = (f"{len(frames)} frames over {span:.1f}s, read left-to-right, top-to-bottom. "
            f"Grid tiles are half size: multiply tile pixel positions by 2 for tap coordinates.")
    return [note, Image(data=_jpeg(sheet, 60), format="jpeg")]


@mcp.tool()
def screen_history(minutes: int = 60, frames: int = 9):
    """See what happened on the phone recently. Returns an app-by-app timeline of the last `minutes`
    plus a grid of up to `frames` (max 16) screenshots from that period, labelled with time and app.
    If enabled, history records a frame per ~30s when it changes, with 24h kept by default."""
    out = [f"{recorder.status()}\n\nTimeline (last {minutes} min):\n{recorder.timeline(minutes)}"]
    sheet = recorder.contact_sheet(minutes, frames)
    if sheet:
        out.append(Image(data=sheet, format="jpeg"))
    else:
        out.append("No saved screenshots in that period.")
    return out


_FAST_SRC = ("/source?format=xml&excluded_attributes="
             "visible,enabled,accessible,index,hittable,traits,placeholderValue,selected,focused")


def _elements() -> list[tuple[str, str, dict]]:
    """(kind, text, rect) for labelled on-screen elements, from one fast page-source call (~0.6 s).
    Skips WDA's slow 'visible' check (~15 s on busy apps); uses the frame instead."""
    w, h = _size["wh"] or (414, 896)
    xml = _call("GET", _FAST_SRC, timeout=25)  # no retry: a second request would queue behind a stuck one
    out = []
    for el in ET.fromstring(xml).iter():
        a = el.attrib
        text = (a.get("label") or a.get("name") or a.get("value") or "").strip(chr(0x200e) + chr(0x200f) + " ")
        if not text:
            continue
        x, y, ew, eh = (float(a.get(k, 0)) for k in ("x", "y", "width", "height"))
        cx, cy = x + ew / 2, y + eh / 2
        if ew <= 0 or eh <= 0 or not (0 <= cx < w and 0 <= cy < h):
            continue  # off-screen
        kind = el.tag.replace("XCUIElementType", "")
        if (kind in ("Key", "Keyboard", "Application", "Window", "Toolbar", "ScrollBar")
                or text.startswith(("_", "UIKeyboard", "com.apple.")) or "scroll bar" in text
                or (kind == "Image" and "/" in text)):
            continue  # keyboard keys, containers, scroll bars and icon asset names are noise
        alts = {(a.get(k) or "").strip(chr(0x200e) + chr(0x200f) + " ").lower() for k in ("label", "name", "value")} - {""}
        if kind == "Switch":  # say whether toggles are on, e.g. "Low Power Mode [switch: OFF]"
            text = f"{a.get('label') or a.get('name') or 'switch'} [switch: {'ON' if a.get('value') in ('1', 'true') else 'OFF'}]"
        out.append((kind, text, {"x": x, "y": y, "width": ew, "height": eh, "alts": alts}))
    return out


@mcp.tool()
def describe_screen(max_items: int = 150) -> str:
    """List visible on-screen elements (buttons, text, fields) with their tap coordinates."""
    _check()
    out, seen = [], set()
    for kind, text, r in _elements():
        if (text in seen and kind in ("Other", "StaticText")) or (kind, text) in seen:
            continue  # same text already listed via its button/field
        if kind == "Other" and " " not in text and any(c in text for c in "._") :
            continue  # internal view names (still usable with wait_for/tap_text)
        seen.add(text)
        seen.add((kind, text))
        line = f"{kind} '{text[:80]}' tap=({int(r['x'] + r['width'] / 2)},{int(r['y'] + r['height'] / 2)})"
        out.append(line)
        if len(out) >= max_items:
            break
    return "\n".join(out) or "No labelled elements visible (games usually need screenshot instead)."


@mcp.tool()
def location() -> Image:
    """Show the phone's current location: opens Apple Maps on the user's position and returns a screenshot."""
    _check()
    import time
    _s("POST", "/wda/apps/launch", {"bundleId": "com.apple.Maps"})
    time.sleep(3)
    return screenshot()


def _changed(a: PILImage.Image, b: PILImage.Image) -> float:
    from PIL import ImageChops, ImageStat
    if a.size != b.size:
        return 255.0
    small = (max(1, a.width // 8), max(1, a.height // 8))
    d = ImageChops.difference(a.convert("L").resize(small), b.convert("L").resize(small))
    return ImageStat.Stat(d).mean[0]


def _stable(limit: float = 1.2) -> PILImage.Image:
    """Newest frame once the screen stops changing (or after `limit` s for videos/animations)."""
    img = _grab()
    end = time.time() + limit
    while time.time() < end:
        nxt = _grab()
        if _changed(img, nxt) < 1.0:
            return nxt
        img = nxt
    return img


_marks: dict = {"rects": [], "t": 0.0, "draw": False}
_TAPPABLE = ("Button", "Cell", "Link", "TextField", "SecureTextField", "SearchField", "TextView", "Switch",
             "Slider", "Image", "Icon", "Tab", "SegmentedControl", "Key", "PickerWheel")


def _make_marks(limit: int = 40) -> str:
    """Number the tappable on-screen elements; the next screenshot shows the numbers in boxes."""
    rects, seen = [], set()
    for kind, text, r in _elements():
        if kind not in _TAPPABLE and not (kind == "Other" and " " in text):
            continue
        c = (round(r["x"] + r["width"] / 2), round(r["y"] + r["height"] / 2))
        if c in seen or r["width"] * r["height"] > 0.5 * 414 * 896:  # duplicates and full-screen containers
            continue
        seen.add(c)
        rects.append((kind, text, r, c))
        if len(rects) >= limit:
            break
    _marks.update(rects=rects, t=time.time(), draw=True)
    if not rects:
        return ("marks: no labelled elements here (game or custom UI). The screenshot has a coordinate grid: "
                "lines every 50 points, numbered every 100. Read the target's position off the grid and tap x,y.")
    lines = [f"[{i}] {k} '{t[:60]}' at {c}" for i, (k, t, _, c) in enumerate(rects, 1)]
    grid = "" if len(rects) >= 3 else ("\nFew labels here (game or custom UI): the screenshot also has a coordinate grid, "
                                       "lines every 50 points, numbered every 100. Read a target's position off it and tap x,y.")
    return "marks (tap one with {\"action\":\"tap_mark\",\"n\":N}):\n" + "\n".join(lines) + grid


def _draw_marks(img: PILImage.Image) -> PILImage.Image:
    from PIL import ImageDraw, ImageFont
    img = img.copy()
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=13)
    except Exception:
        font = ImageFont.load_default()
    if len(_marks["rects"]) < 3:  # games/custom UIs: few labels, so also draw a coordinate grid every 50 points
        w, h = img.size
        for x in range(0, w, 50):
            d.line([(x, 0), (x, h)], fill=(255, 0, 140) if x % 100 == 0 else (120, 120, 120), width=1)
            if x % 100 == 0:
                d.text((x + 2, 2), str(x), fill=(255, 255, 0), font=font)
        for y in range(0, h, 50):
            d.line([(0, y), (w, y)], fill=(255, 0, 140) if y % 100 == 0 else (120, 120, 120), width=1)
            if y % 100 == 0:
                d.text((2, y + 2), str(y), fill=(255, 255, 0), font=font)
    for i, (_, _, r, _) in enumerate(_marks["rects"], 1):
        box = [r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"]]
        d.rectangle(box, outline=(255, 0, 140), width=2)
        tx, ty = max(0, r["x"]), max(0, r["y"])
        d.rectangle([tx, ty, tx + 8 + 7 * len(str(i)), ty + 15], fill=(255, 0, 140))
        d.text((tx + 3, ty + 1), str(i), fill=(255, 255, 255), font=font)
    return img


_timing = {"screen": 0.0}


def _screen(note: str, settle: float = 0.6):
    """Wait for the screen to settle, then return [note, current screen] so the agent needs no extra screenshot call."""
    t0 = time.time()
    time.sleep(min(settle, 0.3))
    img = _stable()
    _timing["screen"] = time.time() - t0
    if _marks["draw"]:
        _marks["draw"] = False
        img = _draw_marks(img)
    age = time.time() - _stream.t if _stream.t else -1
    return [note + f"\n(screen captured after the last step; frame age {age:.1f}s)", Image(data=_jpeg(img, 60), format="jpeg")]


def _health() -> str:
    """Fast connection check that never queues behind a busy WDA command."""
    parts = []
    try:
        ok = requests.get(_base() + "/status", timeout=4).ok
        parts.append("phone reachable: " + ("yes" if ok else "no"))
    except Exception:
        return "phone reachable: NO (offline, asleep, or the automation app stopped)"
    try:
        info = requests.get(_base() + "/wda/activeAppInfo", timeout=4).json().get("value", {})
        parts.append("automation responsive: yes")
        parts.append("foreground app: " + str(info.get("bundleId")))
    except Exception:
        parts.append("automation responsive: NO (busy with a slow command; wait a few seconds, then run status again)")
    age = time.time() - _stream.t if _stream.t else None
    parts.append("screen share: " + (f"live, newest frame {age:.1f}s old" if age is not None and age < 5 else "stale"))
    return "; ".join(parts)


_VOICE_ACTIONS = {"voice_status", "voice_start", "voice_stop", "call_status",
                  "call_auto_answer", "call_dial", "call_end"}


def _voice_do(step: dict) -> str:
    action = step.get("action")
    if action not in _VOICE_ACTIONS:
        raise ValueError("Unknown voice action")
    disabling_auto = action == "call_auto_answer" and step.get("enabled") is False
    if _paused() and action not in ("voice_stop", "call_end", "call_status") and not disabling_auto:
        raise RuntimeError("The phone owner has paused agent control.")
    token_path = HERE / "voice_control_token.txt"
    if not token_path.exists():
        raise RuntimeError("PC voice controls have not been configured.")
    headers = {"Authorization": "Bearer " + token_path.read_text().strip()}
    base = os.environ.get("PHONE_VOICE_CONTROL_URL", "http://127.0.0.1:18767")
    route = {"voice_status": "/status", "voice_start": "/start", "voice_stop": "/stop",
             "call_status": "/calls/status", "call_auto_answer": "/calls/auto",
             "call_dial": "/calls/dial", "call_end": "/calls/end"}[action]
    try:
        if action in ("voice_status", "call_status"):
            response = requests.get(base + route, headers=headers, timeout=5)
        else:
            response = requests.post(base + route, headers=headers,
                                     json={k: v for k, v in step.items() if k != "action"}, timeout=8)
        if response.status_code != 200:
            raise RuntimeError("PC voice control rejected the request. Confirm call_connected and call details.")
        return json.dumps(response.json())
    except requests.RequestException:
        raise RuntimeError("PC voice controller is unavailable. The PC and its voice controls must be running.") from None



def _find(text: str, exact: bool = False) -> list[dict]:
    """On-screen elements whose label/name/value matches text (exact matches first, then contains),
    smallest first. One page-source call, no per-element round trips."""
    t = str(text).strip().lower()
    els = _elements()
    hits = [r for _, _, r in els if t in r["alts"]]  # label, accessibility id or value
    if not hits and not exact:
        hits = [r for _, _, r in els if any(t in x for x in r["alts"])]
    hits.sort(key=lambda r: r["width"] * r["height"])
    return hits


_ROUTINES = HERE / "routines.json"
_ROUTINE_ADMIN = ("help", "apps", "save_routine", "routines", "delete_routine")


def _load_routines() -> dict:
    try:
        return json.loads(_ROUTINES.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _routine_admin(step: dict) -> str:
    """save_routine / routines / delete_routine: named step lists the agent can replay in one step."""
    r = _load_routines()
    a = step["action"]
    if a == "save_routine":
        name, body = str(step["name"]).strip(), step["steps"]
        if not name or not isinstance(body, list) or not body or len(body) > 30:
            raise ValueError("save_routine needs a name and 1-30 steps")
        if any(s.get("action") in ("run_routine",) + _ROUTINE_ADMIN for s in body):
            raise ValueError("routines cannot contain routine or admin actions")
        r[name] = {"steps": body, "note": str(step.get("note", ""))[:200]}
        _ROUTINES.write_text(json.dumps(r, indent=1), encoding="utf-8")
        return f"saved routine '{name}' ({len(body)} steps). Run it: {{\"action\":\"run_routine\",\"name\":\"{name}\",\"vars\":{{...}}}}"
    if a == "delete_routine":
        r.pop(str(step["name"]), None)
        _ROUTINES.write_text(json.dumps(r, indent=1), encoding="utf-8")
        return f"deleted routine '{step['name']}'"
    if not r:
        return "no saved routines yet"
    return "saved routines (use {{var}} placeholders, filled by vars):\n" + "\n".join(
        f"- {n}: {v['note'] or ''} {json.dumps(v['steps'])[:400]}" for n, v in r.items())


def _expand(steps: list[dict]) -> list[dict]:
    """Replace run_routine steps with the saved steps, filling {{var}} placeholders."""
    out = []
    for step in steps:
        if step.get("action") != "run_routine":
            out.append(step)
            continue
        saved = _load_routines().get(str(step.get("name")))
        if not saved:
            raise ValueError(f"no routine named {step.get('name')!r}; list them with {{\"action\":\"routines\"}}")
        body = json.dumps(saved["steps"])
        for k, v in (step.get("vars") or {}).items():
            body = body.replace("{{" + str(k) + "}}", json.dumps(str(v))[1:-1])
        out.extend(json.loads(body))
    return out[:30]


def _tap(x: float, y: float) -> None:
    """W3C pointer tap: about twice as fast as /wda/tap (no XCUICoordinate resolution)."""
    try:
        _s("POST", "/actions", {"actions": [{"type": "pointer", "id": "finger", "parameters": {"pointerType": "touch"},
            "actions": [{"type": "pointerMove", "duration": 0, "x": x, "y": y}, {"type": "pointerDown"},
                        {"type": "pause", "duration": 30}, {"type": "pointerUp"}]}]})
    except RuntimeError:
        _s("POST", "/wda/tap", {"x": x, "y": y})


def _drag(fx: float, fy: float, tx: float, ty: float, ms: int = 250) -> None:
    """W3C pointer drag that holds still before lifting, so lists move exactly the dragged distance (no fling)."""
    try:
        _s("POST", "/actions", {"actions": [{"type": "pointer", "id": "finger", "parameters": {"pointerType": "touch"},
            "actions": [{"type": "pointerMove", "duration": 0, "x": fx, "y": fy}, {"type": "pointerDown"},
                        {"type": "pointerMove", "duration": ms, "x": tx, "y": ty},
                        {"type": "pause", "duration": 150}, {"type": "pointerUp"}]}]})
    except RuntimeError:
        _s("POST", "/wda/dragfromtoforduration", {"fromX": fx, "fromY": fy, "toX": tx, "toY": ty, "duration": ms / 1000})


_APPS: dict = {}


def _bundle(name: str) -> str:
    if "." in name and " " not in name:
        return name
    if not _APPS:
        for line in list_apps().splitlines():
            n, _, b = line.rpartition(": ")
            if not n or not b:
                continue
            _APPS[n.replace("\u200e", "").strip().lower()] = b.strip()
    key = name.strip().lower()
    if key in _APPS:
        return _APPS[key]
    hits = [b for n, b in _APPS.items() if key in n]
    if hits:
        return hits[0]
    raise ValueError(f"no installed app named {name!r}; run_steps [{{'action':'apps'}}] lists them")


PLAYBOOK = """TUMALOOP FAST PLAYBOOK
1. ONE call per task: each tool call costs ~5 s of relay time no matter what is inside it; a step inside run_steps costs ~0.3-1 s. Put the whole known path in one run_steps call (up to 30 steps) and end with open_app ChatGPT so you land back in the chat. The timing line at the end of each reply shows the server's share.
2. Don't guess coordinates for labelled things: {"action":"tap_text","text":"Send"} finds and taps it (case-insensitive, exact match first, then contains; "nth":1 for the 2nd match).
3. Don't use fixed waits for loading: {"action":"wait_for","text":"Inbox","seconds":8} returns as soon as it appears ("gone":true waits for it to disappear).
4. Open apps by name: {"action":"open_app","name":"WhatsApp"}. List names: {"action":"apps"}.
5. Jump straight to screens with links: {"action":"open_url","url":"instagram://direct-inbox"} (Instagram DMs), "linkedin://messaging" (LinkedIn DMs), "spotify:search:drake", "maps://?q=coffee", "mailto:x@y.com", any https:// page (opens Safari). If WhatsApp Business is installed, whatsapp:// links may open it instead of WhatsApp: use open_app name "WhatsApp" to be sure. tiktok:// and twitter:// only open the app.
6. Reading messages/inboxes/articles? {"action":"read"} returns all on-screen text in full, top to bottom (faster and more exact than reading the screenshot).
7. Need coordinates AND the picture? Add {"action":"describe"} as the last step: you get the element list with tap points plus the screenshot in one call.
8. Find something off-screen: {"action":"scroll_to","text":"Settings","direction":"down","max":6}.
9. Type and send in one go: {"action":"type","text":"hello\\n"} (\\n presses return), or type then tap_text "Send".
10. Every action returns the screen; never call screenshot right after an action. Use show:false on single taps in the middle of a sequence.
11. Apps reopen on the screen they were last on. To start from the app's home screen add "fresh":true: {"action":"open_app","name":"Settings","fresh":true} (restarts it; ~1 s). Otherwise wait_for something you expect before tapping.
12. Unsure if the phone is OK? {"action":"status"} answers in ~1 s without a screenshot: reachable, responsive, foreground app, stream age.
13. If a step fails, the reply says which step and shows the screen at that point: fix only that step, don't restart.
14. Save sequences that worked so next time is one step: {"action":"save_routine","name":"wa_reply","note":"reply on WhatsApp","steps":[...use {{to}} and {{text}} placeholders...]} then {"action":"run_routine","name":"wa_reply","vars":{"to":"Alex","text":"On my way"}}. {"action":"routines"} lists saved ones; check it at the start of a task.
15. Only need text (read, describe, status)? Add {"action":"text_only"} anywhere in the batch: no screenshot comes back, so you get the answer faster. Failures still include the screen.
16. Steps that may not apply (a popup, being inside a sub-screen) take "optional":true: if they fail, they're skipped, e.g. {"action":"tap_text","text":"Back","exact":true,"optional":true}.
17. Can see it but unsure where to tap? End a batch with {"action":"marks"}: the screenshot comes back with numbered boxes and a numbered list; then {"action":"tap_mark","n":3}. In games (no labels) marks draws a coordinate grid instead; {"action":"grid"} forces the grid.
18. Several independent parts in one call (check WhatsApp, then Gmail, then Instagram)? Start each part with {"action":"section","name":"WhatsApp"}: if a step fails, only that section stops, the next section still runs, and the reply lists which sections failed so you retry only those. Routines work inside sections.
Example (reply on WhatsApp): [{"action":"open_app","name":"WhatsApp"},{"action":"tap_text","text":"Chats"},{"action":"tap_text","text":"Alex"},{"action":"wait_for","text":"Message"},{"action":"tap_text","text":"Message"},{"action":"type","text":"On my way\\n"}]"""

def _do(step: dict) -> tuple[str, float]:
    """Run one action. Returns (description, settle seconds)."""
    a = step.get("action", "")
    if a in _VOICE_ACTIONS:
        return _voice_do(step), 0
    if a == "tap_text":
        rects = _find(step["text"], bool(step.get("exact")))
        n = int(step.get("nth", 0))
        if len(rects) <= n:
            raise RuntimeError(f"no visible element matching {step['text']!r}")
        r = rects[n]
        x, y = round(r["x"] + r["width"] / 2), round(r["y"] + r["height"] / 2)
        _tap(x, y)
        return f"tapped '{step['text']}' at ({x},{y})", 0.6
    if a == "wait_for":
        end = time.time() + min(float(step.get("seconds", 8)), 30)
        gone = bool(step.get("gone"))
        while True:
            found = bool(_find(step["text"], bool(step.get("exact"))))
            if found != gone:
                return f"{'gone' if gone else 'found'} '{step['text']}'", 0.2
            if time.time() > end:
                raise RuntimeError(f"timed out waiting for {step['text']!r} to {'disappear' if gone else 'appear'}")
            time.sleep(0.4)
    if a == "open_url":
        _s("POST", "/url", {"url": str(step["url"]).strip().replace(" ", "%20")})
        return f"opened {step['url']}", 1.5
    if a == "scroll_to":
        d = step.get("direction", "down")
        for i in range(int(step.get("max", 6)) + 1):
            if _find(step["text"], bool(step.get("exact"))):
                return f"'{step['text']}' visible after {i} scrolls", 0.2
            w, h = _size["wh"] or (414, 896)
            fy, ty = (h * 0.72, h * 0.30) if d == "down" else (h * 0.30, h * 0.72)
            _drag(w / 2, fy, w / 2, ty)
            time.sleep(0.15)
        raise RuntimeError(f"{step['text']!r} not found after scrolling {d}")
    if a == "read":  # all on-screen text, top to bottom, full length
        rows, seen = [], set()
        for kind, text, r in _elements():
            if " " not in text and (text.endswith(("Specifier", "Identifier")) or (text.isupper() and "_" in text)):
                continue  # internal ids like SpinnerSpecifier, CHARGING_MODULE_IDENTIFIER
            if (kind in ("StaticText", "TextView", "TextField", "Cell", "Link", "Switch") or len(text) > 80) and text not in seen:
                seen.add(text)
                rows.append((round(r["y"]), round(r["x"]), text[:3000]))
        flat = [" ".join(t.split()) for _, _, t in rows]
        rows = [row for row, f in zip(rows, flat)  # drop truncated copies of a longer text
                if not any(o != f and (o.startswith(f[:200]) and len(o) > len(f)
                                       or o.endswith(", " + f)) for o in flat)]  # "iOS Version, 27.0" covers "27.0"
        rows.sort()
        return "screen text (top to bottom):\n" + "\n".join(f"- {t}" for _, _, t in rows), 0
    if a == "marks":
        return _make_marks(int(step.get("max_items", 40))), 0
    if a == "grid":
        _marks.update(rects=[], draw=True)
        return "coordinate grid drawn on the screenshot (lines every 50 points, numbered every 100)", 0
    if a == "tap_mark":
        n = int(step["n"])
        if not 1 <= n <= len(_marks["rects"]):
            raise RuntimeError(f"no mark {n}; run {{\"action\":\"marks\"}} first")
        if time.time() - _marks["t"] > 300:
            raise RuntimeError("marks are over 5 minutes old; run marks again")
        kind, text, _, (x, y) = _marks["rects"][n - 1]
        _tap(x, y)
        return f"tapped mark {n} ({kind} '{text[:40]}') at ({x},{y})", 0.6
    if a == "describe":
        return "screen elements:\n" + describe_screen(int(step.get("max_items", 80))), 0
    if a == "apps":
        return "installed apps (name: bundle_id):\n" + list_apps(), 0
    if a in ("save_routine", "routines", "delete_routine"):
        return _routine_admin(step), 0
    if a == "status":
        return _health(), 0
    if a == "help":
        return PLAYBOOK, 0
    if a == "tap":
        x, y = step["x"], step["y"]
        _tap(x, y)
        return f"tapped ({x},{y})", 0.6
    if a == "double_tap":
        _s("POST", "/wda/doubleTap", {"x": step["x"], "y": step["y"]})
        return "double-tapped", 0.6
    if a == "long_press":
        sec = step.get("seconds", 1.0)
        _s("POST", "/wda/touchAndHold", {"x": step["x"], "y": step["y"], "duration": sec})
        return f"long-pressed {sec}s", 0.6
    if a == "swipe":
        _s("POST", "/wda/dragfromtoforduration",
           {"fromX": step["from_x"], "fromY": step["from_y"], "toX": step["to_x"], "toY": step["to_y"],
            "duration": step.get("seconds", 0.3)})
        return "swiped", 0.8
    if a == "type":
        _s("POST", "/wda/keys", {"value": list(step["text"])})
        return f"typed {len(step['text'])} chars", 0.4
    if a == "button":
        b = step["name"]
        if b == "lock":
            _call("POST", "/wda/lock")
        elif b == "unlock":
            _call("POST", "/wda/unlock")
        elif b == "home":
            _call("POST", "/wda/homescreen")
        else:
            _s("POST", "/wda/pressButton", {"name": b})
        return f"pressed {b}", 0.8
    if a == "open_app":
        bid = _bundle(step.get("bundle_id") or step["name"])
        # fresh: restart the app so it opens on its home screen instead of wherever it was left.
        # Never restart the assistant's own chat app (it would cut off the running reply).
        fresh = step.get("fresh") and bid != "com.openai.chat"
        if fresh:
            _s("POST", "/wda/apps/terminate", {"bundleId": bid})
        _s("POST", "/wda/apps/launch", {"bundleId": bid})
        return f"opened {bid}" + (" fresh (home screen)" if fresh else " (it may resume on its last screen)"), 1.0
    if a == "close_app":
        bid = _bundle(step.get("bundle_id") or step["name"])
        _s("POST", "/wda/apps/terminate", {"bundleId": bid})
        return f"closed {bid}", 0.6
    if a == "wait":
        sec = min(float(step.get("seconds", 1)), 30)
        time.sleep(sec)
        return f"waited {sec}s", 0
    raise ValueError(f"unknown action {a!r}")


def _act(step: dict, show: bool):
    _check()
    note, settle = _do(step)
    return _screen(note, settle) if show else note


@mcp.tool()
def tap(x: float, y: float, show: bool = True):
    """Tap at (x, y) in points. Returns the screen after the tap (set show=false to skip it)."""
    return _act({"action": "tap", "x": x, "y": y}, show)


@mcp.tool()
def double_tap(x: float, y: float, show: bool = True):
    """Double-tap at (x, y). Returns the screen afterwards."""
    return _act({"action": "double_tap", "x": x, "y": y}, show)


@mcp.tool()
def long_press(x: float, y: float, seconds: float = 1.0, show: bool = True):
    """Press and hold at (x, y). Returns the screen afterwards."""
    return _act({"action": "long_press", "x": x, "y": y, "seconds": seconds}, show)


@mcp.tool()
def swipe(from_x: float, from_y: float, to_x: float, to_y: float, seconds: float = 0.3, show: bool = True):
    """Swipe/drag between two points (scroll, or swipe up from the bottom edge to go home). Returns the screen afterwards."""
    return _act({"action": "swipe", "from_x": from_x, "from_y": from_y, "to_x": to_x, "to_y": to_y,
                 "seconds": seconds}, show)


@mcp.tool()
def type_text(text: str, show: bool = True):
    """Type into the focused field (tap the field first). Use '\n' for return. Returns the screen afterwards."""
    return _act({"action": "type", "text": text}, show)


@mcp.tool()
def press_button(button: str, show: bool = True):
    """Press a hardware button: home, volumeUp, volumeDown, lock, unlock. Returns the screen afterwards."""
    return _act({"action": "button", "name": button}, show)


@mcp.tool()
def open_app(bundle_id: str, show: bool = True):
    """Open an app by bundle id (e.g. com.apple.mobilesafari, com.apple.Preferences). Returns the screen afterwards."""
    return _act({"action": "open_app", "bundle_id": bundle_id}, show)


@mcp.tool()
def close_app(bundle_id: str):
    """Force-close an app by bundle id."""
    return _act({"action": "close_app", "bundle_id": bundle_id}, False)


def _run_steps(steps: list[dict]):
    """Do several actions in one call, then return only the final screen. Fastest way to run a known sequence.
    Each step is one of:
      {"action":"tap","x":..,"y":..}  {"action":"double_tap","x":..,"y":..}
      {"action":"long_press","x":..,"y":..,"seconds":1}
      {"action":"swipe","from_x":..,"from_y":..,"to_x":..,"to_y":..}
      {"action":"type","text":".."}  {"action":"button","name":"home|lock|unlock|volumeUp|volumeDown"}
      {"action":"open_app","bundle_id":".."}  {"action":"close_app","bundle_id":".."}
      {"action":"wait","seconds":1}
      FAST (prefer these): {"action":"help"} = speed playbook, read it first.
      {"action":"tap_text","text":"Send"}  {"action":"wait_for","text":"Inbox","seconds":8}
      {"action":"open_app","name":"WhatsApp","fresh":true} (fresh = restart on its home screen)  {"action":"open_url","url":"instagram://direct-inbox"}
      {"action":"scroll_to","text":"..","direction":"down"}  {"action":"describe"}  {"action":"read"}  {"action":"apps"}
      {"action":"marks"} then {"action":"tap_mark","n":3}  {"action":"grid"}  {"action":"text_only"} (no screenshot in the reply)  {"action":"section","name":".."} (a failure skips only to the next section)  {"action":"status"}  {"action":"routines"}  {"action":"save_routine","name":"..","steps":[..]}  {"action":"run_routine","name":"..","vars":{..}}
      {"action":"screen_share_status"}  (continuous stream health; returns no screenshot)
      {"action":"voice_status"}  {"action":"voice_stop"}
      {"action":"voice_start","call_connected":true,"direction":"incoming|outgoing",
       "other_person":"recipient","goal":"authorized call purpose","max_seconds":120}
      {"action":"call_status"}
      {"action":"call_auto_answer","enabled":true,"phone":true,"whatsapp":true,"answer_delay_seconds":5}
      {"action":"call_dial","provider":"phone|whatsapp","number":"+countrycodeNumber",
       "other_person":"recipient","goal":"user-authorized purpose"}
      {"action":"call_end"}
    Voice controls require the paired PC nearby and powered on. Start voice only after a cellular
    call is connected. call_dial places a REAL call only to an explicitly requested recipient.
    A queued dial is not a completed call: check call_status for last_command_status.
    Automatic answering is handled by the PC's native call monitor after the configured delay.
    call_end ends the current agent-managed call. voice_stop only stops the voice bridge.
    The agent identifies itself as the phone owner's AI calling assistant.
      {"action":"watch","seconds":10}  (live clip at ~1 frame/s, max 30s; must be the last step)
    Stops at the first failing step and reports it with the screen at that point."""
    if steps and all(step.get("action") in _ROUTINE_ADMIN for step in steps[:30]):
        return "\n\n".join(_routine_admin(step) if step["action"] in ("save_routine", "routines", "delete_routine")
                           else _do(step)[0] for step in steps[:30])
    try:
        steps = _expand(steps)
    except ValueError as e:
        return f"FAILED: {e}"
    if steps and all(step.get("action") == "status" for step in steps[:30]):
        return _health()
    if steps and all(step.get("action") == "screen_share_status" for step in steps[:30]):
        return json.dumps(_stream.status())
    if steps and all(step.get("action") in _VOICE_ACTIONS for step in steps[:30]):
        # Audio controls work even when the phone's screenshot service is unavailable.
        return "\n".join(_voice_do(step) for step in steps[:30])
    _check()
    text_only = any(step.get("action") == "text_only" for step in steps[:30])
    steps = [step for step in steps if step.get("action") != "text_only"]
    log = []
    sec = {"name": None, "skip": False, "ok": [], "failed": []}
    for i, step in enumerate(steps[:30], 1):
        if step.get("action") == "section":  # independent part: a failure inside skips only to the next section
            if sec["name"] and not sec["skip"]:
                sec["ok"].append(sec["name"])
            sec.update(name=str(step.get("name") or f"part {i}"), skip=False)
            log.append(f"== {sec['name']} ==")
            continue
        if sec["skip"]:
            continue
        if step.get("action") == "watch":  # live clip; ends the run
            clip = _watch(float(step.get("seconds", 10)), float(step.get("every", 1.0)))
            return ["\n".join(log + [f"{i}. watched"]) + "\n" + clip[0], clip[1]]
        try:
            t0 = time.time()
            note, settle = _do(step)
            log.append(f"{i}. {note} [{time.time() - t0:.1f}s]")
            time.sleep(settle * 0.6)  # shorter pauses between steps; full settle before the final screen
        except Exception as e:
            if step.get("optional"):  # e.g. "tap Back if we're inside a message": skip and keep going
                log.append(f"{i}. skipped (optional): {e}"[:200])
                continue
            log.append(f"{i}. FAILED {step}: {e}"[:300])
            if sec["name"]:  # keep what earlier sections found; carry on with the next section
                sec["skip"] = True
                sec["failed"].append(sec["name"])
                log.append(f"(section '{sec['name']}' stopped here; continuing with the next section)")
                continue
            log.append(f"Last confirmed step: {i - 1}. Status now: {_health()}")
            log.append("Check the screen below before retrying; a timed-out tap may or may not have landed.")
            try:
                return _screen("\n".join(log), 0.3)
            except Exception as e2:
                return "\n".join(log) + f"\n(no screenshot: {e2})"
    if sec["name"]:
        if not sec["skip"]:
            sec["ok"].append(sec["name"])
        log.append(f"Sections done: {', '.join(sec['ok']) or 'none'}. Failed: {', '.join(sec['failed']) or 'none'}"
                   + (" (retry only those)" if sec["failed"] else ""))
    if text_only:  # caller only needs text (read/describe/status): skip the image, the model answers faster
        return "\n".join(log)
    return _screen("\n".join(log), 0.5)


_CALLS = HERE / "calls.log"


def run_steps(steps: list[dict]):
    t0 = time.time()
    _timing["screen"] = 0.0
    out = _run_steps(steps)
    took = time.time() - t0
    kb = len(out[1].data) / 1024 if isinstance(out, list) and len(out) > 1 and hasattr(out[1], "data") else 0
    tail = (f"\n[timing: server {took:.1f}s total"
            + (f", of which waiting for the screen to settle {_timing['screen']:.1f}s" if _timing["screen"] else "")
            + (f"; image {kb:.0f} KB" if kb else "; no image")
            + ". Any extra time you measured is the ChatGPT relay + network, not the phone.]")
    try:
        with open(_CALLS, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S', time.localtime(t0))} {took:.1f}s {kb:.0f}KB "
                    + " ".join(str(s.get("action")) for s in steps[:30]) + "\n")
    except Exception:
        pass
    if isinstance(out, str):
        return out + tail
    out[0] += tail
    return out


run_steps.__doc__ = _run_steps.__doc__
mcp.tool()(run_steps)


@mcp.tool()
def current_app() -> str:
    """Show which app is in the foreground."""
    _check()
    return json.dumps(_call("GET", "/wda/activeAppInfo"))


@mcp.tool()
def list_apps() -> str:
    """List installed apps as 'Name: bundle_id' (user apps plus common Apple apps)."""
    cache = HERE / "apps_cache.txt"
    try:  # live list needs the phone on USB (PC only); otherwise fall back to the last saved list
        r = subprocess.run([PM3, "apps", "list", "--type", "Any"], capture_output=True, text=True, timeout=120)
        apps = json.loads(r.stdout)
        lines = sorted(f"{v.get('CFBundleDisplayName') or v.get('CFBundleName')}: {k}"
                       for k, v in apps.items() if not v.get("SBAppTags") or "hidden" not in v.get("SBAppTags"))
        cache.write_text("\n".join(lines), encoding="utf-8")
        return "\n".join(lines)
    except Exception:
        if cache.exists():
            return "(saved list, may be slightly out of date)\n" + cache.read_text(encoding="utf-8")
        return "App list unavailable right now. Common ids: com.apple.mobilesafari, com.apple.Preferences, com.apple.Maps"


LIVE_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<title>Tumaloop screen share</title>
<style>body{margin:0;background:#0b0b0c;color:#e0e0e5;font:14px system-ui;display:flex;flex-direction:column;
align-items:center;min-height:100vh}header{padding:14px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;justify-content:center}
.dot{width:9px;height:9px;border-radius:50%;background:#46d790}.off{background:#888}
img{max-height:calc(100dvh - 130px);max-width:100%;border-radius:18px;box-shadow:0 0 0 1px #333}
img.stale{opacity:.25}p{max-width:42rem;padding:0 16px;color:#a9a9b3;text-align:center;line-height:1.5}
button{background:#222;color:inherit;border:1px solid #555;border-radius:8px;padding:7px 12px;cursor:pointer}
[hidden]{display:none!important}</style></head>
<body><header><strong>Tumaloop</strong><span id=d class="dot off"></span><span id=s role="status">Connecting...</span>
<button id=toggle>Hide preview</button></header><img id=i class=stale alt="Live iPhone screen">
<p>Continuous screen share. Your agent gets the latest screen when it uses a tool. Frame rate depends on the phone and connection.</p>
<script>
const i=document.getElementById('i'),s=document.getElementById('s'),d=document.getElementById('d'),button=document.getElementById('toggle');
let visible=true,connected=false,lastFrame=-1,lastAdvance=Date.now();
function connect(){if(visible&&!document.hidden&&!connected){i.src='stream.mjpeg?t='+Date.now();connected=true;}}
function disconnect(){i.removeAttribute('src');connected=false;}
button.onclick=()=>{visible=!visible;i.hidden=!visible;button.textContent=visible?'Hide preview':'Show preview';visible?connect():disconnect();};
document.addEventListener('visibilitychange',()=>document.hidden?disconnect():connect());
i.onerror=()=>{connected=false;i.className='stale';};
async function tick(){
 try{const r=await fetch('stream-status',{cache:'no-store',signal:AbortSignal.timeout(5000)});if(!r.ok)throw Error();
 const v=await r.json();if(v.frames_received!==lastFrame){lastFrame=v.frames_received;lastAdvance=Date.now();}
 const live=v.state==='live'&&Date.now()-lastAdvance<4000;
 d.className=live?'dot':'dot off';i.className=live?'':'stale';
 s.textContent=live?'LIVE · '+v.fps.toFixed(1)+' fps · received '+v.frame_age_ms+' ms ago':v.state==='paused'?'Paused by phone owner':'Reconnecting to iPhone...';
 if(v.state==='paused'){disconnect();i.hidden=true;}else{i.hidden=!visible;connect();}
 }catch(e){d.className='dot off';i.className='stale';s.textContent='Screen share unavailable';disconnect();}
 setTimeout(tick,1000);}
connect();tick();
</script></body></html>"""


@mcp.custom_route(f"/{TOKEN}/live", methods=["GET"], include_in_schema=False)
async def live_page(request: Request) -> Response:
    return HTMLResponse(LIVE_HTML, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@mcp.custom_route(f"/{TOKEN}/stream-status", methods=["GET"], include_in_schema=False)
async def stream_status(request: Request) -> Response:
    return JSONResponse(_stream.status(), headers={"Cache-Control": "no-store"})


@mcp.custom_route(f"/{TOKEN}/stream.mjpeg", methods=["GET"], include_in_schema=False)
async def live_stream(request: Request) -> Response:
    if _paused():
        return Response("Paused by the phone owner", status_code=423)
    _stream.touch()

    async def frames():
        sequence = -1
        while not _paused() and not await request.is_disconnected():
            item = await anyio.to_thread.run_sync(lambda: _stream.next(sequence))
            if item is None:
                continue
            sequence, timestamp, raw = item
            if _paused():
                break
            headers = (f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(raw)}\r\n"
                       f"X-Frame-Sequence: {sequence}\r\nX-Frame-Received: {timestamp:.3f}\r\n\r\n").encode()
            yield headers + raw + b"\r\n"

    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store, no-cache", "X-Accel-Buffering": "no"})


_app_name = {"v": "", "t": 0.0}


@mcp.custom_route(f"/{TOKEN}/frame.jpg", methods=["GET"], include_in_schema=False)
async def live_frame(request: Request) -> Response:
    if _paused():
        return Response("Paused by the phone owner", status_code=423)

    def work():
        img = _grab(max_age=1.5)
        if time.time() - _app_name["t"] > 10:  # app name is slow to fetch remotely; refresh every 10s
            try:
                _app_name["v"] = (_call("GET", "/wda/activeAppInfo", timeout=5) or {}).get("name", "")
            except Exception:
                _app_name["v"] = ""
            _app_name["t"] = time.time()
        return _jpeg(img, 65), _app_name["v"]

    try:
        data, app = await anyio.to_thread.run_sync(work)
    except Exception as e:
        return Response(f"Phone not reachable: {e}"[:200], status_code=503)
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "x-app": app.encode("ascii", "ignore").decode()})


class _RedactToken(__import__("logging").Filter):
    # The URL token is the only credential: never write it to access logs.
    def filter(self, record):
        if record.args:
            record.args = tuple(str(x).replace(TOKEN, "<token>") if isinstance(x, str) else x for x in record.args)
        return True


if __name__ == "__main__":
    __import__("logging").getLogger("uvicorn.access").addFilter(_RedactToken())
    _stream.touch()
    if os.getenv("PHONE_RECORD_ENABLED", "0") == "1":
        recorder.start(grab=lambda: _grab(max_age=5, warm=False), app=lambda: _call("GET", "/wda/activeAppInfo", timeout=10), paused=_paused)
    port = int(os.getenv("PHONE_MCP_PORT", "8765"))
    mcp.run(
        "streamable-http",
        host="127.0.0.1",
        port=port,
        streamable_http_path=f"/{TOKEN}/mcp",
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
