# AudioBeam

Stream your Steam Deck's audio (Game Mode included) to a Mac over the LAN.

- **`decky-plugin/`** — a [Decky Loader](https://decky.xyz) plugin for SteamOS. Adds an "AudioBeam" panel to the Quick Access Menu that streams system audio over RTP to a paired Mac.
- **`macos-app/`** — a native macOS menu bar app that discovers the Deck via Bonjour, pairs with it, and plays the incoming audio with low latency.

## How it works

1. Enabling the plugin on the Deck starts an mDNS advertisement (`_audiobeam._tcp.local`) and a small local HTTP control server, and shows a 6-digit pairing PIN in the Quick Access Menu.
2. The Mac app discovers the Deck via Bonjour, and the user enters the PIN once to pair. A session token is cached afterwards so future reconnects don't need the PIN again.
3. The Mac app opens a UDP port and tells the Deck (over the HTTP control channel) where to send audio.
4. The Deck's plugin builds a `pactl` chain — a null sink captured for RTP, optionally combined with the Deck's existing default sink so local speakers/headphones keep working — and streams raw PCM audio via `module-rtp-send` to the Mac.
5. The Mac app parses incoming RTP packets, reorders/bounds-out gaps with a small jitter buffer, and renders audio through `AVAudioEngine` with minimal added latency.

See `decky-plugin/backend/audio_pipeline.py` and `macos-app/Sources/AudioBeamCore/Network/RTPReceiver.swift` for the core of each side.

## Known limitations (by design, for this first version)

- PCM only, no compressed codec (Opus) — simplest and adds no codec latency; fine on a LAN.
- Uses the Mac's default system output device only (no picker).
- No auto-reconnect beyond a basic retry — if the Deck's plugin restarts, pairing tokens are invalidated and the Mac needs to re-pair with a fresh PIN.
- No level meters / rich telemetry.
- The `pactl` null-sink + combine-sink + module-rtp-send chain is a well-documented community-proven approach, but PipeWire's pulse-compatibility layer has had rough edges historically — if streaming fails to start, check `journalctl` for `pactl`/pipewire errors first.

## Building the Decky plugin

Requires [pnpm](https://pnpm.io) (v9+) — this could not be verified in the environment this was built in (no Node/pnpm available), so double-check the build once you have a toolchain:

```bash
cd decky-plugin
pnpm install
pnpm run build
```

This produces `dist/index.js`, the bundled frontend. To install on a Deck, copy the whole `decky-plugin/` directory (including `main.py`, `backend/`, `plugin.json`, and the built `dist/`) into `~/homebrew/plugins/AudioBeam/` on the Deck, then restart Decky Loader (or use its "Developer Mode" install-from-folder option).

Backend Python has no external dependencies (stdlib only, deliberately — SteamOS's root filesystem is read-only, and Decky doesn't run a `pip install` step on-device).

### Backend tests

```bash
cd decky-plugin
python3 -m pip install --user pytest   # if not already installed
python3 -m pytest -q
```

18 tests cover pairing/PIN logic, the mDNS wire-format encode/decode, and the `pactl` orchestration (module load/unload sequencing, argument correctness, rollback on failure) against a faked `pactl` — verified passing in this environment.

## Building the macOS app

```bash
cd macos-app
swift test           # 16 unit tests: RTP parsing, jitter buffer, ring buffer
./Scripts/build-app.sh   # builds AudioBeam.app (ad-hoc signed) in macos-app/
open AudioBeam.app
```

Both `swift build` and `swift test` were verified passing, and `build-app.sh` was verified to produce a correctly signed, launchable `.app` bundle with the right `Info.plist` entries in this environment.

The app is a menu-bar-only utility (no Dock icon). On first launch it will prompt for local network permission — required for both Bonjour discovery and receiving the UDP audio stream.

**First-launch Gatekeeper warning:** the app is only ad-hoc signed (`codesign --sign -`), not signed with a paid Apple Developer ID or notarized, so a plain double-click or `open AudioBeam.app` will be blocked by Gatekeeper (`spctl -a` reports it as `rejected`) with a "cannot be opened" / "is damaged" message — this is expected for any locally-built, unsigned app, not a sign of a broken build. To run it: right-click `AudioBeam.app` in Finder → **Open** → **Open**, or if that dialog doesn't offer it, go to **System Settings → Privacy & Security** and click **Open Anyway** next to the blocked-app notice. You only need to do this once per build.

## Manual end-to-end test checklist (needs real hardware — not verifiable in this environment)

1. Install the plugin on a Steam Deck with Decky Loader, launch a game, and open the Quick Access Menu → AudioBeam.
2. Toggle "Stream audio to Mac" on. Confirm a 6-digit PIN appears.
3. Launch `AudioBeam.app` on a Mac on the same LAN/Wi-Fi. Confirm the Deck shows up in the menu bar dropdown within a few seconds.
4. Click the Deck, enter the PIN, click Connect. Confirm status changes to "Streaming from <deck>".
5. Play audio on the Deck (e.g. a game or video) and confirm it's audible on the Mac with low, game-following latency.
6. If "Also play on Deck speakers" is on, confirm audio is still audible on the Deck itself at the same time.
7. Click Disconnect on the Mac (or toggle off on the Deck). Confirm the Deck's original default audio sink is restored (no leftover virtual sinks) and audio keeps working normally on the Deck.
8. Quit and relaunch the Mac app, reconnect to the same Deck — confirm it does *not* ask for the PIN again (cached token).
9. Restart the Decky plugin (toggle off/on, or reload Decky) and confirm the Mac app is now asked for the PIN again on next connect (token invalidated).
