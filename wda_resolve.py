# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Finds the iPhone's WebDriverAgent over Wi-Fi (no USB cable needed).
# Tries a cached IP, then the USB-forwarded port, then scans the hotspot subnet.
import ipaddress, os, socket
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

HERE = Path(__file__).parent
CACHE = HERE / "wda_ip.txt"
PORT = int(os.getenv("PHONE_WDA_PORT", "8100"))
# Subnets to search: PHONE_SUBNET if set, else every private /24 this PC is on.
SUBNET = os.getenv("PHONE_SUBNET", "")


def _subnets() -> list[str]:
    if SUBNET:
        return [SUBNET]
    nets = set()
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private and not ip.is_loopback and not ip.is_link_local and not str(ip).startswith("100."):
                nets.add(str(ipaddress.ip_network(f"{ip}/24", strict=False)))
    except Exception:
        pass
    nets.add("192.168.137.0/24")  # Windows Mobile Hotspot
    return sorted(nets)
_ENV_URL = os.getenv("PHONE_WDA_URL", "").rstrip("/")


def _ready(base: str, timeout: float = 2.0) -> bool:
    try:
        r = requests.get(base + "/status", timeout=timeout)
        return r.ok and bool(r.json().get("value", {}).get("ready"))
    except Exception:
        return False


def _cached() -> str | None:
    try:
        ip = CACHE.read_text().strip()
        return f"http://{ip}:{PORT}" if ip else None
    except Exception:
        return None


def _save(base: str) -> None:
    try:
        host = base.split("://", 1)[1].split(":", 1)[0]
        CACHE.write_text(host)
    except Exception:
        pass


def _scan() -> str | None:
    hosts = [str(h) for net in _subnets() for h in ipaddress.ip_network(net, strict=False).hosts()]

    def check(ip: str) -> str | None:
        # quick TCP knock before the HTTP probe, to skip dead hosts fast
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        try:
            if s.connect_ex((ip, PORT)) != 0:
                return None
        finally:
            s.close()
        base = f"http://{ip}:{PORT}"
        return base if _ready(base, timeout=2.0) else None

    with ThreadPoolExecutor(max_workers=64) as ex:
        for result in ex.map(check, hosts):
            if result:
                return result
    return None


def wda_base() -> str:
    """Return a reachable WDA base URL, or raise if the phone can't be found."""
    candidates = [c for c in (_ENV_URL, _cached(), f"http://127.0.0.1:{PORT}") if c]
    seen = set()
    for base in candidates:
        if base in seen:
            continue
        seen.add(base)
        if _ready(base):
            _save(base)
            return base
    if _ENV_URL:  # fixed address (e.g. the phone's Tailscale IP on the AWS relay): don't scan
        raise RuntimeError(f"iPhone WebDriverAgent not reachable at {_ENV_URL}. Is the phone on, "
                           "Tailscale connected on it, and WDA running?")
    found = _scan()
    if found:
        _save(found)
        return found
    raise RuntimeError(
        "iPhone WebDriverAgent not reachable over Wi-Fi or USB "
        f"(checked {', '.join(_subnets())} on port {PORT}). Is the phone on the same Wi-Fi and WDA running?"
    )
