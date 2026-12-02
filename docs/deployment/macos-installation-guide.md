# Ivy — macOS Installation, Signing & Notarization Guide

## 1. Packaging & Runtime Configuration

- **Distribution Format**: Signed and notarized `.dmg` containing `Ivy.app` (`aarch64-apple-darwin` and `x86_64-apple-darwin`).
- **Minimum OS**: macOS 13.0 (Ventura) or newer.
- **Hardened Runtime & Entitlements**: Configured in [tauri.conf.json](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/tauri.conf.json) and [entitlements.plist](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/entitlements.plist) (`audio-input`, `automation.apple-events`, `network.client`, WebKit JIT).
- **TCC Usage Descriptions**: Configured in [Info.plist](file:///c:/Users/Yug%20Mittal/Desktop/IVY/apps/desktop/src-tauri/Info.plist) for Microphone, Speech Recognition, AppleEvents Automation, and Screen Recording.

---

## 2. Apple Developer Credentials Required

To produce Gatekeeper-trusted builds outside local developer machines:
1. Active **Apple Developer Program** account (`developer.apple.com`).
2. **Developer ID Application** certificate installed in Keychain (exported as `.p12` for CI).
3. **Notarytool credentials** (Apple ID + App-Specific Password + Team ID, or App Store Connect API Key).

Verification commands executed by [build_macos.sh](file:///c:/Users/Yug%20Mittal/Desktop/IVY/scripts/build/build_macos.sh):
```bash
codesign --force --sign "$APPLE_SIGNING_IDENTITY" --timestamp Ivy.dmg
xcrun notarytool submit Ivy.dmg --keychain-profile ivy-notary --wait
xcrun stapler staple Ivy.dmg
spctl --assess --type open --context context:primary-signature --verbose Ivy.dmg
```

---

## 3. Installation & Permissions Setup

1. Verify `SHA256SUMS.txt`:
   ```bash
   shasum -a 256 -c SHA256SUMS.txt
   ```
2. Open the signed `.dmg` and drag **Ivy.app** into **Applications**.
3. Launch Ivy and grant optional OS permissions in **System Settings → Privacy & Security** as needed:
   - **Microphone**: Required for push-to-talk / voice capture.
   - **Accessibility**: Required to inspect active windows and native UI elements.
   - **Screen & System Audio Recording**: Required only when screen observation is enabled.
   - **Automation**: Required to launch or coordinate allowlisted macOS apps.

---

## 4. Upgrading & Uninstalling

- **Upgrades**: Drag the newer `Ivy.app` into **Applications** and choose **Replace**, or use the in-app verified update flow. SQLite data in `~/Library/Application Support/ai.ivy.desktop/` migrates forward automatically.
- **Uninstall**:
  1. Quit Ivy cleanly from the menu/tray.
  2. Move `/Applications/Ivy.app` to Trash.
  3. Optional full cleanup: remove `~/Library/Application Support/ai.ivy.desktop/` and `~/Library/Preferences/ai.ivy.desktop.plist`, and clear saved keys in macOS Keychain Access (`ai.ivy.desktop`).
