# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
"""Create local secrets without showing them; never replace existing configuration."""
import argparse
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent


def create(path, content):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wda-url", default="http://127.0.0.1:8100")
    args = parser.parse_args()
    url = urlsplit(args.wda_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or any(c in args.wda_url for c in "\r\n\"' "):
        parser.error("Use an HTTP(S) URL without credentials or whitespace")
    create(HERE / "token.txt", secrets.token_urlsafe(32) + "\n")
    create(HERE / "voice_control_token.txt", secrets.token_urlsafe(32) + "\n")
    (HERE / "logs").mkdir(mode=0o700, exist_ok=True)
    create(HERE / "env", f"PHONE_WDA_URL={args.wda_url.rstrip('/')}\nPHONE_MCP_PORT=8765\nPHONE_SCREEN_SHARE=1\nPHONE_RECORD_ENABLED=0\nPHONE_RECORD_INTERVAL=30\nPHONE_RECORD_HOURS=24\n")
    print("Configuration ready. Existing files were preserved. Credentials were not displayed.")
    if os.name == "nt":
        print("Restrict token files to your Windows account before exposing the service remotely.")


if __name__ == "__main__":
    main()
