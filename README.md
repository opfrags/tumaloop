<p align="center">
  <a href="https://tumaloop-app.vercel.app"><img src="docs/assets/banner.png" alt="Tumaloop: the iPhone plugin for AI agents" width="100%"></a>
</p>

<p align="center">
  <b>Let ChatGPT or Claude use your iPhone.</b><br>
  It sees the screen, taps, types, opens any app and runs whole tasks in one call. It can even place and answer your calls.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: BUSL-1.1" src="https://img.shields.io/badge/license-BUSL--1.1-1a4be0"></a>
  <img alt="Platform: iPhone" src="https://img.shields.io/badge/platform-iPhone-111?logo=apple">
  <img alt="Model Context Protocol" src="https://img.shields.io/badge/MCP-server-5ab0ff">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white">
  <img alt="Works with ChatGPT and Claude" src="https://img.shields.io/badge/works%20with-ChatGPT%20%C2%B7%20Claude-444">
</p>

<p align="center">
  <a href="https://tumaloop-app.vercel.app"><b>Website</b></a> ·
  <a href="https://github.com/opfrags/tumaloop/releases/latest/download/Tumaloop-unsigned.ipa"><b>Download the IPA</b></a> ·
  <a href="docs/SETUP.md">Setup guide</a> ·
  <a href="prompts/SETUP.md">Agent setup prompt</a> ·
  <a href="prompts/USING.md">Phone-use prompt</a> ·
  <a href="docs/TOOLS.md">Tools</a>
</p>

---

## What it does

- **Sees and controls your iPhone.** Screenshots, tap, swipe, type, buttons and app launching from any MCP client.
- **Finishes whole tasks in one call.** `run_steps` chains up to 30 actions: tap by label, wait for text, scroll to an item, read the screen. The assistant gets one result at the end.
- **Reads screens exactly.** `read` returns all on-screen text in order, including switch states, so answers come from the phone, not from guessing at a picture.
- **Handles icons without labels.** `marks` numbers every tappable element on the screenshot; games get a coordinate grid.
- **Learns your routines.** Save a working sequence once and replay it in one step, with `{{placeholders}}` for names and messages.
- **Live screen share.** One continuous stream with the newest frame always ready. A private `/live` page shows it in your browser.
- **Calls, optional.** Place and answer phone and WhatsApp calls from a Windows PC, with an ElevenLabs voice agent that introduces itself as an AI assistant.

## How it works

```mermaid
flowchart LR
  A["ChatGPT / Claude"] -- "HTTPS (MCP)" --> S["Tumaloop server<br/>your PC or your cloud server"]
  S -- "Tailscale (private)" --> P["iPhone runner<br/>WebDriverAgent"]
  S -. optional .-> C["Windows call controller<br/>Phone Link · WhatsApp Desktop"]
  C -. voice .-> V["ElevenLabs voice agent"]
```

You host everything yourself. The website is documentation and downloads only; there is no shared backend, and nobody else can reach your phone.

## Built for speed

Each assistant tool call costs a few seconds of relay time, so Tumaloop does the work on the server and returns once.

| Measured on an iPhone 11 | Before | Now |
| --- | --- | --- |
| Read the screen's elements | 17.5 s | 0.4 s |
| Read a busy chat list | 10 s | about 1 s |
| Tap | WDA tap | W3C pointer tap, about 2x faster |
| Check the iOS version (8 steps) | 4+ calls | **1 call** |

Every reply ends with a timing line, so you can see the server's share of each call. Read more in [docs/TOOLS.md](docs/TOOLS.md).

## Quick start

**Easiest: give this to your coding agent** (Claude Code, Codex or similar):

> Set up Tumaloop for my own iPhone using https://github.com/opfrags/tumaloop. Read README.md, AGENTS.md and prompts/SETUP.md first. Use the supplied source and unsigned IPA, sign it for my device, and test each stage. Ask before installing software or starting paid services. Keep my credentials private. Set up phone control and continuous screen sharing first; calls are optional.

The full prompt is in [prompts/SETUP.md](prompts/SETUP.md). Agents follow [AGENTS.md](AGENTS.md).

**By hand:**

1. [Download and sign the IPA](docs/IPHONE.md) for your device. Never use another person's provisioning profile.
2. Follow [docs/SETUP.md](docs/SETUP.md) to start the runner and the Python server.
3. Connect your assistant to your own private MCP URL, then test a screenshot.
4. Give your assistant [prompts/USING.md](prompts/USING.md) so it uses the fast tools.
5. Add [calling](docs/CALLS.md) only if you want it.

## Example

One call that replies on WhatsApp:

```json
{"steps":[
  {"action":"open_app","name":"WhatsApp"},
  {"action":"tap_text","text":"Chats"},
  {"action":"tap_text","text":"Alex"},
  {"action":"wait_for","text":"Message"},
  {"action":"tap_text","text":"Message"},
  {"action":"type","text":"On my way\n"}
]}
```

## Run it on your PC or in the cloud

Run the server on your PC for speed (about 30 ms to the phone) or on a small Linux server so it is always on. The hybrid setup keeps one public link and switches between the two, falling back to the cloud automatically if the PC goes offline. See [docs/HYBRID.md](docs/HYBRID.md).

## Docs

| Guide | What's inside |
| --- | --- |
| [docs/IPHONE.md](docs/IPHONE.md) | Signing and installing the runner |
| [docs/SETUP.md](docs/SETUP.md) | Server, Tailscale and MCP connection |
| [docs/TOOLS.md](docs/TOOLS.md) | Every tool and `run_steps` action |
| [docs/HYBRID.md](docs/HYBRID.md) | PC and cloud switching |
| [docs/CALLS.md](docs/CALLS.md) | Phone and WhatsApp calls with a voice agent |
| [docs/PROVENANCE.md](docs/PROVENANCE.md) | How the IPA is built and verified |

## Requirements and limits

- Your own iPhone, a USB cable, an Apple signing account, Developer Mode and a computer for setup and runner recovery. The IPA targets a physical iPhone, not a simulator.
- Tested on Windows 11 with an iPhone 11. Other devices and iOS versions need validation.
- A cloud assistant needs an HTTPS MCP endpoint that you host.
- ChatGPT and Claude see images when they call a tool; they do not watch the stream between turns.
- The IPA does not hide the iOS automation indicator or survive every restart. It is a developer install, not an App Store app.
- Calling needs a Windows PC that is on, with Phone Link and, for WhatsApp calls, WhatsApp Desktop open.

## Security and privacy

- Your phone is reached only over your own private Tailscale network.
- The MCP URL carries a secret token. Generate your own with `init_config.py`; it is never written to access logs.
- Calls need an explicit recipient and purpose, are rate-limited (6 per 10 minutes, 30 per day), and the voice agent always says it is an AI assistant.
- Screen history is off by default.
- Never commit token files, signing material, recordings, phone addresses or cloud credentials.

## Developer checks

```sh
python -m unittest discover -s tests -v
python -m compileall -q server.py screen_stream.py recorder.py wda_resolve.py init_config.py
python scripts/build_ipa.py   # rebuild the unsigned IPA from a pinned, checksum-verified upstream
```

`dist/SHA256SUMS.txt` verifies the download. Releases contain the IPA and checksum file.

## License

Tumaloop is licensed under the [Business Source License 1.1](LICENSE) (BUSL). It is **source-available, not open source**.

- **Free:** personal, non-commercial use on devices you own.
- **Not allowed without a commercial license:** any other production use, including commercial use, use inside a business, or offering Tumaloop (or a modified version) to others as a product, app or hosted service.
- **Change Date:** on 2030-12-06 each version released before then becomes available under the Apache License 2.0.

Third-party components keep their own licenses (see `third_party/`). For a commercial license, [open an issue](https://github.com/opfrags/tumaloop/issues).

## Attribution

The iPhone runner is based on [Appium WebDriverAgent](https://github.com/appium/WebDriverAgent/tree/v16.15.2), originally developed by Facebook. Its BSD license is in [third_party/WebDriverAgent-LICENSE.txt](third_party/WebDriverAgent-LICENSE.txt) and in the IPA. Tumaloop is not affiliated with Apple, Appium, Meta, OpenAI, Anthropic or ElevenLabs.

Built with [Cloudroom](https://cloudroom.dev)
