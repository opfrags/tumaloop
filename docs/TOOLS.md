# Agent tools

The MCP server's tool schemas are authoritative. Every action returning an image already shows its result; avoid an unnecessary second screenshot.

- `screenshot`: current screen at point size.
- `describe_screen`: visible accessibility elements and coordinates.
- `current_app`, `list_apps`: foreground app and installed-app information. A full app list requires USB tooling or a private saved cache.
- `tap`, `double_tap`, `long_press`, `swipe`, `type_text`, `press_button`: device interaction.
- `open_app`, `close_app`: bundle-ID controls.
- `run_steps`: several actions and one final screen; also optional call controls and stream status.
- `watch`: a bounded timed grid, up to 30 seconds / 16 frames, returned after capture.
- `screen_history`: timeline and periodic saved frames if history was enabled.

Examples for `run_steps`:

```json
{"steps":[{"action":"screen_share_status"}]}
```

```json
{"steps":[{"action":"open_app","bundle_id":"com.apple.Preferences"}]}
```

```json
{"steps":[{"action":"watch","seconds":10,"every":1}]}
```

Keep `watch` last. Stream status is a standalone status-only request. The assistant does not receive unsolicited frames between calls. Screen-share health and latest-frame delivery are separate from the model's observation cadence.
