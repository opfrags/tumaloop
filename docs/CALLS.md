# Optional calls on Windows

The IPA and cloud server provide phone control. Calls additionally require Windows Phone Link and/or WhatsApp Desktop, Bluetooth where applicable, a virtual audio cable, an ElevenLabs account and a dedicated call speaker endpoint. The PC must remain powered on for calling. This is desktop automation; it is not a WhatsApp Business integration.

## Configure only after phone control works

1. With the owner's approval, install `requirements-calls.txt`, pair Phone Link and sign into WhatsApp Desktop as needed. Install/configure the virtual audio cable only after approval. Use a dedicated audio output for calls so music and other apps are not captured.
2. Set the calling app's microphone to `CABLE Output` and speaker to the dedicated output. The voice bridge plays replies into `CABLE Input` and captures the selected speaker through WASAPI loopback.
3. Create your own ElevenLabs agent with a voice you are authorized to use. Require signed URL authentication and PCM16 at 16 kHz for both directions. The default first message must exactly match `Hi, this is an AI calling assistant for the phone owner.` or your locally set `TUMALOOP_AI_INTRO`. Keep an explicit AI disclosure.
4. Save your key in `elevenlabs_key.txt` and agent ID in `elevenlabs_agent_id.txt`, restricted to your account. Do not commit either. Set `TUMALOOP_CALLER_SPEAKER` to your own dedicated speaker endpoint; it has no machine-specific default.
5. Build `NativeCalls.exe` with Windows PowerShell using `./build-native-calls.ps1`. It uses the built-in .NET compiler and Windows metadata. The portable repository contains source, not a prebuilt monitor executable.
6. Run `python voice_bridge.py --preflight`. This checks routing, provider access, formats and introduction without starting a conversation. It does not prove an actual call is audible.
7. Run `python voice_control.py` locally. It binds to loopback port 8767 and uses the separate `voice_control_token.txt` generated during setup. Do not expose it publicly. Auto-answer starts disabled when no settings file exists; do not enable it without authorization.
8. For a cloud MCP server, use your own authenticated SSH reverse tunnel from the PC's loopback 8767 to cloud loopback 18767. Configure the matching voice-control token on both ends securely. Do not reuse the MCP token. If both services run on the PC, set `PHONE_VOICE_CONTROL_URL=http://127.0.0.1:8767`.

The controller launches the native monitor when started. Verify `call_status` before enabling providers. Windows may not let the native API dial WhatsApp; the supplied monitor uses the visible WhatsApp Desktop call button as a fallback, whose position can change with app updates and localization. A queued command is not proof of a connected call.

## Existing `run_steps` actions

`voice_status`, `voice_start`, `voice_stop`, `call_status`, `call_auto_answer`, `call_dial`, `call_end`.

Call tools place real calls. A dial requires an explicitly authorized recipient, international phone number and purpose. Dial limits are 6 per 10 minutes and 30 per day. Keep automatic answering disabled until requested. Start the voice bridge only for a connected call. It identifies itself as an AI assistant; stopping voice does not itself hang up the phone call.

Live tests require the owner to name and authorize the recipient. Validate incoming/outgoing audio, answer timing, routing, AI disclosure and hang-up on the actual device. Do not advertise successful real calling for a new installation based only on local configuration checks. Provider transcripts/recordings depend on that account's settings; the local bridge does not guarantee a recording of every call.
