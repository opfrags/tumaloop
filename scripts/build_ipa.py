# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""Reproducibly package a verified upstream WDA release; no Apple account or signing keys."""
import argparse
import hashlib
import io
from pathlib import Path
import plistlib
import urllib.request
import zipfile

VERSION = "16.15.2"
URL = f"https://github.com/appium/WebDriverAgent/releases/download/v{VERSION}/WebDriverAgentRunner-Runner.zip"
SHA256 = "eac77cfbe497168e7c079fb7ceb6ae3f5887df2f2fd078e2b41ee4ff4463c100"
ROOT = "WebDriverAgentRunner-Runner.app/"


def build(destination):
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError("Upstream archive checksum mismatch")
    license_path = Path(__file__).resolve().parents[1] / "third_party/WebDriverAgent-LICENSE.txt"
    destination.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as target:
        paths = []
        for original in sorted(source.infolist(), key=lambda item: item.filename):
            name = original.filename
            if not name.startswith(ROOT) or original.is_dir():
                continue
            if any(part == "_CodeSignature" or part.endswith(".dSYM") for part in Path(name).parts) or name.endswith("embedded.mobileprovision"):
                continue
            if ".." in Path(name).parts:
                raise RuntimeError("Unsafe upstream archive path")
            payload = source.read(original)
            if name == ROOT + "Info.plist":
                info = plistlib.loads(payload)
                info["CFBundleDisplayName"] = "Tumaloop"
                payload = plistlib.dumps(info, fmt=plistlib.FMT_XML)
            entry = zipfile.ZipInfo("Payload/" + name, date_time=(2026, 12, 4, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = original.external_attr
            target.writestr(entry, payload)
            paths.append(entry.filename)
        if "Payload/" + ROOT + "Info.plist" not in paths:
            raise RuntimeError("Missing iPhone app bundle")
        entry = zipfile.ZipInfo("LICENSE-WebDriverAgent.txt", date_time=(2026, 12, 4, 0, 0, 0))
        target.writestr(entry, license_path.read_bytes())
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_name("SHA256SUMS.txt").write_text(f"{digest}  {destination.name}\n", encoding="utf-8")
    print(f"Built {destination.name}: {destination.stat().st_size} bytes, sha256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("dist/Tumaloop-unsigned.ipa"))
    build(parser.parse_args().output)
