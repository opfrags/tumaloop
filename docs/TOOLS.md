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

Fast `run_steps` actions (no plugin re-add needed; they live inside `run_steps`):

- `{"action":"help"}`: the speed playbook. Agents should read it once per session.
- `{"action":"tap_text","text":"Send","nth":0,"exact":false}`: find a labelled element and tap it.
- `{"action":"wait_for","text":"Inbox","seconds":8,"gone":false}`: poll until text appears (or disappears).
- `{"action":"open_app","name":"WhatsApp","fresh":true}`: open by app name (bundle_id still works). Apps resume on their last screen; `"fresh":true` restarts the app so it opens on its home screen.
- `{"action":"open_url","url":"instagram://direct-inbox"}`: deep links and web pages.
- `{"action":"scroll_to","text":"Privacy","direction":"down","max":6}`: scroll until text is visible.
- `{"action":"read"}`: all on-screen text, full length, top to bottom. Toggles read as `Low Power Mode [switch: OFF]`.
- `{"action":"describe"}`: element list with tap points, plus the final screenshot.
- `{"action":"apps"}`: installed apps as `name: bundle_id`.
- `{"action":"text_only"}`: anywhere in a batch; the reply has no screenshot (faster for text-only steps).
- `{"action":"marks"}`: last in a batch; the screenshot comes back with numbered boxes on every tappable element. Then `{"action":"tap_mark","n":3}` taps box 3 (marks stay valid for about 2 minutes). On screens with almost no labels (games) it draws a coordinate grid instead.
- `{"action":"grid"}`: force the coordinate grid (lines every 50 points, labels every 100).
- `{"action":"status"}`: about 1 s health check (reachable, responsive, foreground app, stream age), no screenshot.

When a step fails, the reply names the last confirmed step and the phone's status, so the agent can check the screen instead of repeating a tap blindly. The screenshot after a batch waits (up to about 1.2 s) until the screen stops changing. Landscape apps return landscape frames that match tap coordinates.

- `{"action":"save_routine","name":"wa_reply","note":"..","steps":[...]}`: save a working sequence; use `{{var}}` placeholders.
- `{"action":"run_routine","name":"wa_reply","vars":{"to":"Alex"}}`: replay it in one step. `{"action":"routines"}` lists them; `delete_routine` removes one. Saved in `routines.json` next to the server.

Any step can take `"optional":true`: if it fails it is skipped (useful for "tap Back if inside a sub-screen" or dismissing a popup that may not be there). `tap_text`/`wait_for` match an element's label, accessibility id or value.

Each step in the run log shows its duration, e.g. `2. found 'Inbox' [0.8s]`. Each reply ends with a timing line (server time, time spent waiting for the screen to settle, image size), and each screenshot notes its frame age. Anything above the server time that the agent measures is its own platform's relay and network.

Speed notes: the server disables WebDriverAgent's idle wait (video apps never go idle, so every action used to stall up to 10 s), skips WDA's slow `visible` computation when reading the screen (about 15 s down to under 1 s), caps page-source breadth at 40 children (WhatsApp's chat list took 8-12 s, now about 1 s), uses W3C pointer taps (about 2x faster than /wda/tap), never re-sends a timed-out request (it would queue behind the busy one), and reuses one keep-alive connection to the phone. Put the server close to the phone's network route: every WDA call costs one round trip.

Want the speed of your PC with a cloud fallback? See docs/HYBRID.md.

See prompts/USING.md for a prompt that teaches an assistant to use these.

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
