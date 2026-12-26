# Zeno Connect 1.0.1

## Pair an Android phone

1. Select **Connect my phone** at first launch, or choose **Maybe later** and open **Zeno Connect** in the sidebar anytime. Sharing starts only on request.
2. On the same trusted Wi-Fi, select the laptop Wi-Fi address and click **Show download QR**. Scan with your regular camera. The local HTTP link serves only the Android test APK for five minutes. Verify SHA-256 against the PC before installing, then click **Stop sharing**. Android requires the same signing key for in-place updates. Already installed? Skip this step.
3. Click **Show pairing QR**. Keep this separate code private. It expires in three minutes.
4. In Zeno Connect tap Scan pairing QR or paste the entire secure link. The first QR pins this PC's certificate. A code alone cannot establish that identity.
5. Check the device on your PC. Select Allow reviews & calls only for your own phone. A paired chat device cannot read pending approvals. Only one device at a time receives private reviews. Revoke access in the same panel.
6. On the same network, use Reconnect after restarting the PC gateway. Grant review access again. Re-pair if the address or certificate changes.

For access away from home, both devices need a working private VPN with an IPv4 address in the private or 100.64.0.0/10 ranges. Pair using that adapter. Do not forward a public port. Allow TCP 8767 only from your trusted network or VPN. Wi-Fi discovery uses zeroconf and multicast. Discovery is optional. The desktop app generates its own TLS identity with the bundled cryptography library.

## Use the connection

- Tap Call Zeno on Android or Call phone on the PC. Tap the notification and answer on Android. This is an in-app conversation. Speech is recognized on the phone, then the laptop uses local Ollama with qwen3.5:0.8b. The phone speaks replies using an installed offline English voice. Android 12 or later and on-device recognition are required for hands-free turns. You can type in the active call when speech is unavailable. End call or leave the app to stop capture. Regular chat uses your existing router and may use providers you configured.
- With Connect running and the phone authorized, due reminders and pending approvals are checked every eight seconds. Delivery requires a live connection and Android notifications. Android battery limits and the data sync service timeout can interrupt delivery. Reopen the app to reconnect. This build has no public relay or cloud push service.
- Tap Review request. Read the details, select Approve or Deny, then authenticate with the Android screen lock. A changed request or expired ticket needs fresh review. Voice alone never grants approval. The desktop Inbox holds the final result.
- For phone controls choose Device controls or Advanced controls. Check the parameters in the desktop prompt. File access stays within the app folder. UI actions require manually enabling Android Accessibility for Zeno Connect. Screen capture requires Android 11+. Use Android's own lock screen to unlock the phone. The app does not store or enter your PIN.
- Keep Android notification access off unless you want this phone's notifications sent to Zeno memory. The app only needs permission to show its own alerts for the review workflow.

## Local checks

Build Android before packaging Windows using JDK 17 and Android SDK 35. The Windows spec includes that exact debug APK. Keep signing keys private and use a stable release key before distribution.

Run python -m unittest tests.test_connect_download tests.test_connect_gateway tests.test_phone_pa tests.test_phone_companion and python scripts/check_os_ui.py (Playwright and Chrome required). In android run gradlew.bat --offline :app:assembleDebug :app:testDebugUnitTest. The separate androidTest runner is for a disposable emulator and temporary pairing credentials only.
