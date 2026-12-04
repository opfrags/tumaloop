# IPA provenance

The download is a **Tumaloop-labeled, unsigned Appium WebDriverAgent runner**, not a new independently built native screen-sharing application.

- Upstream source: https://github.com/appium/WebDriverAgent/tree/v16.15.2
- Upstream asset: https://github.com/appium/WebDriverAgent/releases/download/v16.15.2/WebDriverAgentRunner-Runner.zip
- Upstream archive SHA-256: `eac77cfbe497168e7c079fb7ceb6ae3f5887df2f2fd078e2b41ee4ff4463c100`
- License: [WebDriverAgent BSD license](../third_party/WebDriverAgent-LICENSE.txt), also included in the IPA.
- Packaging recipe: [scripts/build_ipa.py](../scripts/build_ipa.py).

The recipe verifies the upstream archive, puts the physical-device app in `Payload/`, omits debug-symbol bundles, provisioning profiles and signature-resource directories, sets the outer app's display name to Tumaloop, and adds the required license notice. Executable code and bundle identifiers are retained from upstream. File ordering and ZIP timestamps are fixed. Your own signing workflow must replace any upstream/ad-hoc embedded code signatures and provision it for your device.

Validation checks the archive layout, executable entries, upstream checksum, inclusion of the license, absence of personal provisioning profiles and reproducibility of the package. The existing prototype used this WDA version for real control. The freshly packaged public IPA still needs signing and a fresh installation test on each user's device; no personal signing identity or profile is distributed.
