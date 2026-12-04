# Tumaloop agent setup prompt

Set up Tumaloop for my own iPhone from https://github.com/opfrags/tumaloop.

Read README.md, AGENTS.md, docs/SETUP.md and docs/IPHONE.md. Clone or download this repository, inspect the provided code, and reuse it. Do not write a replacement backend. Work in a new folder and preserve any existing setup.

First inspect my operating system, Python, USB/Apple device support, available signing tools and connected iPhone. Tell me what is missing. Ask before installing software, buying anything, starting billable services or changing account settings. Let me handle passwords and Apple 2FA in the provider's interface. Never ask me to paste secrets into chat, and never print my secret MCP link, API keys or signing files.

Complete these stages and verify each before continuing:

1. **Phone app:** download Tumaloop-unsigned.ipa and SHA256SUMS.txt from the latest GitHub release. Check the checksum. This is an unsigned WebDriverAgent-based developer runner; sign it for my own iPhone. The signer must handle nested frameworks and the .xctest bundle, as well as the outer app. Help me trust the developer and enable Developer Mode if needed. Keep all signing material private. Do not say it is installed successfully until the runner starts and WDA /status on port 8100 reports ready.
2. **Runner:** install the phone-side Python requirements only after authorization. Use the supplied keep_wda.py over USB to start the runner. Verify status and a screenshot, then test Wi-Fi reachability. Tell me when I will need the computer again for recovery or re-signing. Do not promise permanent signing.
3. **Network and server:** ask whether I want a local setup or my own Linux cloud server. Use Tailscale for private phone reachability. Create a Python environment and install requirements.txt. Run init_config.py with my own WDA URL to generate fresh secrets. Keep the server bound to localhost and expose only the MCP server through HTTPS if needed. Use the supplied Caddy/systemd templates after adapting paths and user names. Keep access logging from recording secret paths. Never use the maintainer's phone address or server.
4. **Plugin and screen share:** connect ChatGPT or Claude to my own private MCP URL. Verify a screenshot through the actual connector. Test run_steps with [{"action":"screen_share_status"}] and open my private /live page. Verify moving frames, measured frame rate and recovery after an interruption. Explain that the phone/server connection is continuous but my assistant sees images when it calls tools. Do not claim every-frame video. Saved screen history stays off unless I choose to enable it and review excluded apps.
5. **Calls, only if I request them:** read docs/CALLS.md and use the supplied Windows call controller, NativeCalls.cs and voice bridge. Configure my own ElevenLabs agent, authorized voice, signed URL authentication, AI introduction and dedicated call-audio devices. Keep auto-answer disabled until I explicitly enable it. Validate configuration without placing a call. Place a live test call only after I name the recipient and authorize the test.

Finish with the checks that passed, anything still unverified, the private connection details stored securely on my machine, and how to pause or recover the setup. Do not put secrets into the public repository, reports or screenshots.
