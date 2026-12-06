# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""Check the unsigned distribution without installing or touching an iPhone."""
import argparse
import hashlib
from pathlib import Path
import plistlib
import zipfile


def verify(path):
    root = "Payload/WebDriverAgentRunner-Runner.app/"
    with zipfile.ZipFile(path) as archive:
        if archive.testzip():
            raise RuntimeError("IPA ZIP integrity check failed")
        names = archive.namelist()
        if any(".." in Path(name).parts or name.startswith("/") for name in names):
            raise RuntimeError("Unsafe archive path")
        if any(name.endswith("embedded.mobileprovision") or "_CodeSignature/" in name or name.endswith((".p12", ".pem", ".key")) for name in names):
            raise RuntimeError("Signing material found in unsigned distribution")
        for bundle in (root, root + "PlugIns/WebDriverAgentRunner.xctest/", root + "PlugIns/WebDriverAgentRunner.xctest/Frameworks/WebDriverAgentLib.framework/"):
            info = plistlib.loads(archive.read(bundle + "Info.plist"))
            executable = archive.read(bundle + info["CFBundleExecutable"])
            if executable[:4] not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                raise RuntimeError("Missing Mach-O executable: " + bundle)
        info = plistlib.loads(archive.read(root + "Info.plist"))
        if info["CFBundleDisplayName"] != "Tumaloop":
            raise RuntimeError("Wrong display name")
        if "Redistribution and use in source and binary forms" not in archive.read("LICENSE-WebDriverAgent.txt").decode():
            raise RuntimeError("Required upstream license missing")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = path.with_name("SHA256SUMS.txt").read_text().split()[0]
    if digest != expected:
        raise RuntimeError("IPA checksum mismatch")
    print(f"PASS unsigned IPA: ZIP integrity, nested executables, display name, license, no provisioning material; sha256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ipa", type=Path)
    verify(parser.parse_args().ipa)
