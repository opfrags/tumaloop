# Instructions for agents setting up Tumaloop

Read README.md, prompts/SETUP.md, docs/SETUP.md and docs/IPHONE.md before changing the user's machine. Read docs/CALLS.md only if calls are requested.

- Use the source in this repository. The IPA is an unsigned WebDriverAgent-based runner, not the complete backend. It must be signed for the user's own device; never reuse the maintainer's or another person's signing credentials.
- Discover the user's OS, existing tools, device connectivity and server preference first. Inspect existing installations before creating another one. Explain what is missing and ask before installing software, purchasing anything or starting paid services. Existing session authorization takes precedence.
- Keep passwords and Apple 2FA under the user's control. Never request secrets in chat. Use a secure credential form or the provider's own sign-in flow. Do not print token files, signed MCP URLs, voice keys or signing material.
- Generate fresh local credentials with init_config.py. The MCP token path is a password even though a connector may label authentication as None. Bind the server to localhost; use HTTPS for public access and a private network for the phone. Do not expose WDA ports 8100/9100 publicly.
- Ensure the signer signs nested frameworks and the .xctest bundle, then the outer app. An installed icon is not proof of working automation. Require a real /status response and a working screenshot.
- Test in order: trusted USB device; signed runner; WDA status; private network reachability; local MCP screenshot; public HTTPS MCP screenshot; continuous-stream status and browser feed. Verify returned images are fresh. Do not claim every-frame video or continuous model observation between tool calls.
- Screen recording is off by default in this distribution. Ask whether the user wants saved history and which apps to exclude before enabling PHONE_RECORD_ENABLED. These exclusions affect saved history, not authorized live screenshots.
- Respect the paused file. Do not remove it silently. Stop, hang-up and status actions remain available for managing an already-active call.
- Calls are an optional Windows integration. Do not enable automatic answering or dial a number without explicit user authorization. Use a dedicated call-audio output, check routing, disclose the AI identity, and use only a voice the user is authorized to use. Keep provider authentication enabled.
- Preserve existing user files. Do not overwrite existing secrets, network configuration or provisioning profiles. Work in an isolated setup folder. Do not upload private state to GitHub or to the public website.
- Report exactly what was tested and what still needs a user step. Keep separate: unsigned packaging checks, successful signing/install, runner reachability and end-to-end device control.

For development, run the core tests before committing. A real call is never an automated test. Rebuild the IPA only from the pinned upstream URL and checksum in scripts/build_ipa.py. Include its license and provenance with redistribution.
