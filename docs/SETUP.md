# Setup

This is a developer setup for your own phone. The IPA alone does not install or host the MCP server. Follow [IPHONE.md](IPHONE.md) for signing and installation first.

## 1. Get the project

```sh
git clone https://github.com/opfrags/tumaloop.git
cd tumaloop
python -m venv .venv
```

Use Python 3.12 or a version supported by the pinned packages. On Windows, the environment's Python is `.venv\Scripts\python.exe`; on Linux/macOS it is `.venv/bin/python`. The examples below use `python` after activating the environment.

After approving the dependencies:

```sh
python -m pip install -r requirements.txt
```

The computer starting the iPhone runner also needs `requirements-phone.txt`, trusted USB pairing and Apple device drivers/support. A Linux cloud backend needs only the core requirements. Calls use a separate optional requirements file.

## 2. Start the signed iPhone runner

Connect the unlocked phone over USB and trust the computer. With the environment active:

```sh
python -m pip install -r requirements-phone.txt
python keep_wda.py
```

The helper discovers the installed XCUITest runner and tries to keep it running. If several test runners are installed, remove ambiguity before starting one. Developer images / pairing support depend on the iOS and pymobiledevice3 versions; inspect the tool's current diagnostics rather than treating a retry loop as success.

On the same trusted network, check `http://YOUR_PHONE_IP:8100/status`. Require `value.ready` to be true. Check port 9100 for the MJPEG stream. Use a separate terminal for the server. A USB forward on 8100 alone does not forward 9100; Wi-Fi/Tailscale is preferred for screen sharing, or forward both ports when using USB.

The runner may need USB recovery after a reboot or crash. Signing expires according to the account and provisioning profile used; free development provisioning commonly needs weekly renewal. Never publish your signed IPA or profile.

## 3. Configure your own server

For remote operation, install and authorize Tailscale on your phone and server. Test the phone's private WDA address from the machine running the backend. Never open 8100 or 9100 to the public internet.

```sh
python init_config.py --wda-url http://YOUR_PHONE_PRIVATE_IP:8100
```

This creates fresh `token.txt`, `voice_control_token.txt` and an `env` file without displaying credentials. It preserves existing files. Keep these files private and out of source control. On Windows, restrict their ACLs to the owner, SYSTEM and administrators, retaining access for the intended account.

For Windows, run `./run-server.ps1` in PowerShell. On Linux, load `env` into the process environment, then run `python server.py`, or use the systemd template below. The Python process does not automatically load dotenv files.

Configuration:

- `PHONE_WDA_URL`: your phone's WDA base URL.
- `PHONE_MCP_PORT=8765`: backend loopback port.
- `PHONE_SCREEN_SHARE=1`: keep the video connection open; `0` makes it warm only while used.
- `PHONE_RECORD_ENABLED=0`: saved screen history is off by default.
- `PHONE_RECORD_INTERVAL=30`, `PHONE_RECORD_HOURS=24`: interval and retention if history is enabled.
- `PHONE_VOICE_CONTROL_URL`: optional private PC controller URL; defaults to loopback port 18767 for an SSH tunnel.

To enable saved history, review `record_exclude.txt` with the phone owner, then set `PHONE_RECORD_ENABLED=1` and restart. Exclusions apply to saved history, not live tools. The recorder skips unchanged screens and prunes old captures periodically.

## 4. HTTPS for cloud assistants

Adapt `deploy/tumaloop.service` to your service user, checkout directory and Python path. That user must own its config and writable recordings directory. Copy the unit into systemd and enable it only after a local check passes. The template assumes `/opt/tumaloop` and user `tumaloop`; create these deliberately rather than overwriting a live installation.

Adapt `deploy/Caddyfile.example` to a hostname you control and the configured loopback port. Use HTTPS, keep streaming unbuffered and do not enable access logs containing token paths. If another reverse proxy is already in use, preserve it and adapt its routing. Do not paste the real token into a public Caddyfile or the website.

The private URLs are:

```text
https://YOUR_HOST/YOUR_PRIVATE_TOKEN/mcp
https://YOUR_HOST/YOUR_PRIVATE_TOKEN/live
https://YOUR_HOST/YOUR_PRIVATE_TOKEN/stream-status
https://YOUR_HOST/YOUR_PRIVATE_TOKEN/stream.mjpeg
```

The token is read from the local file. Assemble and store the real links privately. The public project, website and releases must never contain them.

## 5. Connect and verify

Add your HTTPS MCP URL to a client that supports remote Streamable HTTP MCP servers. In a connector form with an Authentication choice, select None for this prototype's secret-path scheme. That does not mean the link is safe to share: possession of it grants access.

1. Request `screenshot` through the actual client and verify the image is current.
2. Call `run_steps` with `[{"action":"screen_share_status"}]`. It should report `continuous: true`, `state: live`, a recent `frame_age_ms` and advancing `frames_received`.
3. Open your private `/live` page. Check moving frames. The displayed age is time since AWS/the backend received the last frame, not end-to-end capture latency.
4. Use a harmless, user-approved action and check the returned screen. Coordinates are in points; returned screenshot pixels match tap coordinates.

See [TOOLS.md](TOOLS.md) for the tool list. A timed watch result is a grid returned after capture, not an ongoing video stream into a language model.

## Pause and recovery

Create `paused` in the directory of the running server to pause phone control and screen delivery. Remove it only when the owner authorizes resuming. Pausing a local copy does not pause a separate cloud installation. Existing call stop/hang-up/status controls remain available so an active call can be managed.

For failures, use [the troubleshooting prompt](../prompts/TROUBLESHOOT.md). Check runner reachability before restarting unrelated services. The server reconnects after a network break, but it cannot re-sign an expired runner or restart the phone's automation service after every crash without a computer.
