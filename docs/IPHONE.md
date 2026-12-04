# Download, sign and install the iPhone app

[Download Tumaloop-unsigned.ipa](https://github.com/opfrags/tumaloop/releases/latest/download/Tumaloop-unsigned.ipa) and [SHA256SUMS.txt](https://github.com/opfrags/tumaloop/releases/latest/download/SHA256SUMS.txt).

The IPA is the physical-device WebDriverAgent runner, labeled Tumaloop, packaged from Appium WebDriverAgent 16.15.2. It does not contain your Apple ID, device provisioning profile, private server link or voice credentials. It is not a pre-signed consumer app; downloading it in Safari will not install it by itself.

## Verify the file

On Windows, compare the result of:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Tumaloop-unsigned.ipa
```

On macOS/Linux use `shasum -a 256 Tumaloop-unsigned.ipa` or `sha256sum`. Compare with the checksum file from the same release.

## Signing requirements

Use your own Apple development identity and a provisioning profile covering your device. The signer must sign nested code, including `WebDriverAgentLib.framework` and `WebDriverAgentRunner.xctest`, before signing the outer runner app. An outer-only signature can install an icon but fail to launch automation.

On macOS, Xcode can build and sign the upstream WebDriverAgentRunner scheme for a connected iPhone using your selected development team. The upstream [WebDriverAgent project](https://github.com/appium/WebDriverAgent/tree/v16.15.2) is the native source. Build/test the runner with the device selected.

On Windows, use a sideloading/signing workflow that supports nested XCUITest bundles. The existing prototype required an additional nested-bundle signing step after Impactor signed only the outer app. Do not assume a successful sideload means all nested code was signed. If your chosen signer does not handle `.xctest`, stop and use a recursive signing workflow or a Mac/Xcode build. `rcodesign` can be part of such a workflow, using your locally held certificate/key and provisioning profile. This repository does not provide or extract those secrets.

An agent should inspect your existing tools, explain the signing plan, obtain approval before installing tools, and let you handle Apple sign-in and 2FA in their own interface. Never put your Apple password, certificate, key, profile or signed IPA into an issue or public repository.

## Install and prove it works

1. Connect the iPhone over USB, unlock it and trust the computer.
2. Enable Developer Mode if required by iOS, following its confirmation/restart prompts.
3. Install the IPA after signing it for your device. Trust the development identity in the phone's device-management settings if requested.
4. Use the supplied `keep_wda.py` helper or Xcode's test runner to start the automation service.
5. Require a successful WDA `/status` response with `ready: true` and a current screenshot. Opening the app icon alone is insufficient.

The native executable is upstream WebDriverAgent, not a custom ReplayKit broadcast extension. Continuous screen sharing is provided by its existing MJPEG server together with Tumaloop's Python server. The iOS automation indicator remains visible. Re-signing and recovery requirements still apply.

Read [SETUP.md](SETUP.md) next for the MCP server, private networking and assistant connector.
