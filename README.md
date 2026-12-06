# Tumaloop

Let your AI agent use your iPhone: see the screen, tap, type, open apps and run tasks. Includes continuous screen sharing, short watch clips and optional Windows calling with an ElevenLabs voice agent.

[Website](https://tumaloop-app.vercel.app) · [Download the unsigned IPA](https://github.com/opfrags/tumaloop/releases/latest/download/Tumaloop-unsigned.ipa) · [Setup guide](docs/SETUP.md) · [Agent setup prompt](prompts/SETUP.md) · [Phone-use prompt for your assistant](prompts/USING.md) · [License](LICENSE)

## Give this link to your coding agent

Paste the following into Claude Code, Codex or another coding agent with terminal access:

> Set up Tumaloop for my own iPhone using https://github.com/opfrags/tumaloop. Read README.md, AGENTS.md and prompts/SETUP.md first. Use the supplied source and unsigned IPA, sign it for my device, and test each stage. Ask before installing software or starting paid services. Keep my credentials private. Set up phone control and continuous screen sharing first; calls are optional.

The detailed, copyable prompt is [prompts/SETUP.md](prompts/SETUP.md). Agents should follow [AGENTS.md](AGENTS.md); they should configure these files rather than inventing a new server.

## What is included

- **iPhone runner:** a downloadable, unsigned IPA packaged from Appium WebDriverAgent 16.15.2. It needs your own Apple signing and provisioning before installation. This is a developer setup, not an App Store or TestFlight install.
- **Agent tools:** the Python MCP server provides screenshots, screen descriptions, tapping, swiping, typing, app controls and multi-step actions, including tap-by-text, wait-for-text, read-all-text and open-by-name. See [docs/TOOLS.md](docs/TOOLS.md) and give your assistant [prompts/USING.md](prompts/USING.md).
- **Continuous screen share:** one MJPEG connection stays open to the phone, with the newest frame ready for tools. The private `/live` page displays the stream; `/stream-status` reports frame rate, freshness and connection health.
- **Optional history:** opt in to periodic screenshots with configurable retention and excluded apps. It is off by default in this public distribution.
- **Optional calls:** Windows Phone Link / WhatsApp Desktop controls and an ElevenLabs voice bridge. Calling requires a powered-on, configured Windows PC. It is not included in the IPA alone.

## Requirements and limits

You need your own iPhone, USB cable, Apple signing account, Developer Mode and a computer for initial setup and runner recovery. The supplied IPA targets a physical iPhone, not a simulator. The tested setup used Windows 11 and an iPhone 11; other device and iOS combinations need validation.

The server can run locally or on your own Linux server, reaching the phone privately over Tailscale. A cloud agent needs an HTTPS MCP endpoint. The website is documentation and downloads; it does not provide a shared phone-control backend.

Screen sharing is continuous while the runner, server and network remain available. Frame rate varies. It does not guarantee every display frame or uninterrupted 24/7 operation. ChatGPT and Claude receive images when they call tools; they do not watch the stream between turns. The IPA does not remove the iOS automation indicator or make the runner survive every restart.

## Start here

1. [Download and sign the IPA](docs/IPHONE.md) for your device. Never use another person's provisioning profile.
2. Follow [SETUP.md](docs/SETUP.md) to start the runner and Python server.
3. Connect your assistant to your own private MCP URL, then test a screenshot.
4. Open your own private `/live` page and check `run_steps` with `[{"action":"screen_share_status"}]`.
5. Add [calling](docs/CALLS.md) only if you want it.

## Developer checks

With the core requirements installed, run:

```sh
python -m unittest discover -s tests -v
python -m compileall -q server.py screen_stream.py recorder.py wda_resolve.py init_config.py
```

To reproduce the unsigned IPA from a pinned, checksum-verified upstream build:

```sh
python scripts/build_ipa.py
```

The generated `dist/SHA256SUMS.txt` verifies the download. Releases contain the IPA and checksum file. [PROVENANCE.md](docs/PROVENANCE.md) explains the source, packaging changes and verification limits.

## Privacy and attribution

This repository contains configuration templates, not a working connection to the maintainer's phone. Generate fresh credentials with `init_config.py`. Do not commit token files, signing material, recordings, phone addresses or cloud credentials.

The iPhone runner is based on [Appium WebDriverAgent](https://github.com/appium/WebDriverAgent/tree/v16.15.2), originally developed by Facebook. Its BSD license is included in [third_party/WebDriverAgent-LICENSE.txt](third_party/WebDriverAgent-LICENSE.txt) and in the IPA. Tumaloop is not affiliated with Apple, Appium, Meta, OpenAI, Anthropic or ElevenLabs.

## License

Tumaloop is licensed under the [Business Source License 1.1](LICENSE) (BUSL). It is **source-available, not open source**.

- **Free:** personal, non-commercial use on devices you own.
- **Not allowed without a commercial license:** any other production use, including commercial use, use inside a business, or offering Tumaloop (or a modified version) to others as a product, app or hosted service.
- **Change Date:** on 2030-12-06 each version released before then becomes available under the Apache License 2.0.

Third-party components keep their own licenses (see `third_party/`). For a commercial license, open an issue.

Built with [Cloudroom](https://cloudroom.dev)
