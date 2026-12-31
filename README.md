# Muse Dot

Run Meta Muse directly on a rooted **2nd-generation Amazon Echo Dot (Biscuit, RS03QR)** with [TECHO5](https://github.com/HuskerMinion/techo5-dot) firmware.

Say **“Hey Muse”**, wait for the tone, and ask your question. You can ask follow-ups or interrupt a reply without repeating the wake word. The Dot handles timers, alarms, and speaker volume locally.

## Tips for the Best Experience

* **Say “goodbye” when you’re done**, especially if other people are talking. Muse can pick up nearby conversations and keep answering after you’ve walked away. If the light ring stays on, press the **Action** button to end the call.
* **Wait for the tone only at the start.** Once the call is open, just keep talking. For example, ask “What’s the weather tomorrow?” and then “How about Saturday?”
* **Keep the Dot close to where you talk** and away from TVs or other speakers. Muse can’t tell your voice apart from someone else’s. If you need to interrupt a reply, speak clearly from nearby.
* **Choose a plan that fits your usage.** I recommend **Muse Power** for frequent conversations. A free account should work too if it has voice and SDK access, though I haven’t tested that setup.
* **Check the Muse app for approvals.** If a request like sending an email seems stuck, Muse may be waiting for you to approve it on your phone.

> **Unofficial project disclaimer:** Muse Dot is an independent, community-built project. It is not affiliated with, endorsed by, or supported by Meta Platforms, Inc., Amazon.com, Inc., or the TECHO5 maintainers.

## Status

| Attribute | Value |
| --- | --- |
| Maturity | Experimental release (`v0.1.0`) |
| Deployment | Permanent on-flash installation, BusyBox init supervision, reboot-tested |
| Verified hardware | Amazon Echo Dot 2nd Gen (Biscuit, `RS03QR`, ARMv7 `armv7l`) |
| Verified firmware | TECHO5 Dot (`7fb1631b3c5760fb09edf8d9526edd33a784d856`), Linux `3.18.19-bt`, Alpine v3.24 |
| Pinned SDK | [meta/muse-gadget-sdk](https://github.com/meta/muse-gadget-sdk) (`04ecfc85d6fa0ace66248d7dc781fc690ac39f21`) |
| License | [Apache-2.0](LICENSE) · [Third-party notices](docs/licensing.md) |

A consolidated fresh-install walkthrough exists, but the current working device was built in stages and upgraded in place; a clean second-device install has not yet been tested end-to-end.

## Features

* **Standalone on-device operation:** Runs the Meta Muse Linux SDK, voice bridge, wake detector, and local control commands directly on the Echo Dot 2 inside an isolated Alpine ARMv7 root (`chroot`), dropped to an unprivileged account (`UID 23170`, `GID 23170`, `inet` group `3003`).
* **Official “Hey Muse” wake word:** Runs the Muse SDK’s native ExecuTorch runner (`hey-muse`) locally on ARMv7 as an unprivileged child process (`UID 23171`).
* **Full-duplex conversation:** Keeps one Muse voice call open after activation—supporting follow-up questions, speaking over replies to interrupt, and spoken goodbye hangup (`remote_stop`).
* **Adaptive background speech filtering & echo cancellation:** Pairs TECHO5’s built-in acoustic echo canceller (7-microphone mix + hardware speaker reference) with a pre-leveler residual tap and post-leveler speech gate to reduce self-triggering and low-level background interruptions.
* **Enhanced speaker output:** Uses TECHO5’s peak-limited speech compressor (+up to 8 dB lift) and an isolated top-end speaker curve during Muse playback above volume step 16 without altering alarms or other audio.
* **Local alarms, timers, and controls:** Exposes five allowlisted commands (`dot.alarm`, `dot.timer`, `dot.list`, `dot.cancel`, `dot.volume`) to Muse while rejecting shell and file execution commands.
* **Persistent supervision & recovery:** BusyBox `init` supervises `echod`, `link`, `voice`, and `duplex` with progressive crash backoff (`2s -> 4s -> 8s -> 16s -> 30s`), 256 KB log rotation in `/run`, and an `flock` single-instance socket guard.
* **Safe rollback:** Reproducible installer backs up the underlying on-flash `echod` and runtime files with SHA-256 verification and automatically rolls back if deployment or post-cutover checks fail.

## What You Need

* A rooted **Echo Dot 2 (Biscuit, RS03QR)** running TECHO5 Dot firmware. Stock Alexa firmware is not supported.
* Power and Wi-Fi with internet access (Muse cloud processing still requires the internet).
* A Muse account with voice and SDK access, plus the Muse mobile app.
* A Linux build machine (Bash, SSH, Git, `tar`, `curl`, `unzip`, Python 3.11+, Go 1.27.3, Zig 0.13.0) and temporary access to a Linux host with Bluetooth LE for one-time pairing (can be the same machine).

See [docs/hardware.md](docs/hardware.md) and [docs/getting-started.md](docs/getting-started.md) for details.

## Architecture

```mermaid
flowchart LR
    subgraph DOT["Echo Dot 2 (Biscuit, ARMv7, TECHO5)"]
        MIC["7-Mic Array + Hardware Ref"] --> AEC["TECHO5 AEC + Background Filter"]
        AEC --> WW["hey-muse (UID 23171)"]
        WW --> ECHOD["echod (TECHO5 + Native Adapter)"]
        ECHOD --> SPK["Speaker (Compressor + Top Curve)"]
        ECHOD <-->|"127.0.0.1:8765"| CTRL["Local Scheduler & Volume"]

        subgraph CHROOT["Alpine ARMv7 chroot (UID 23170)"]
            DUPLEX["duplex.py (Unix socket)"]
            VOICE["dot_runtime voice (:8792 fallback)"]
            LINK["dot_runtime link (5 Dot commands)"]
        end

        ECHOD <-->|"duplex.sock (16 kHz / 24 kHz)"| DUPLEX
        ECHOD <-->|"HTTP PCM (fallback)"| VOICE
        LINK -->|"127.0.0.1:8765"| CTRL
    end

    DUPLEX <-->|"TLS / Noise over Wi-Fi"| MUSE["Meta Muse Cloud"]
    VOICE <-->|"TLS / Noise over Wi-Fi"| MUSE
    LINK <-->|"TLS / Noise over Wi-Fi"| MUSE
```

BusyBox `init` supervises `echod`, `link`, `voice`, and `duplex` directly in the foreground. See [docs/architecture.md](docs/architecture.md) for data flows, privilege boundaries, and memory footprint.

## Quick Start

1. **Install TECHO5 Dot** on a compatible Echo Dot 2 following the upstream [TECHO5 Dot guide](https://github.com/HuskerMinion/techo5-dot). Keep a recovery backup.
2. **Build and install standalone Muse Dot** following [docs/installation.md](docs/installation.md).
3. **Pair once** on a dedicated, clean Bluetooth LE Linux host using [docs/pairing.md](docs/pairing.md), then transfer pairing state to the Dot over SSH.
4. **Upgrade to permanent full-duplex** with the reproducible installer:
   ```sh
   MUSE_DUPLEX=1 python3 wake/build-daemon.py
   ./duplex/install.sh root@dot.local --dry-run
   ./duplex/install.sh root@dot.local
   ```
5. **Verify** wake detection, full-duplex interruption, timers, alarms, and a controlled reboot.

## Documentation

| Guide | Purpose |
| --- | --- |
| [Getting Started](docs/getting-started.md) | End-to-end overview and prerequisites |
| [Hardware](docs/hardware.md) | Supported device, firmware, and build machine specs |
| [Architecture](docs/architecture.md) | Process layout, audio pipeline, IPC, and resource usage |
| [Installation](docs/installation.md) | Step-by-step standalone and permanent full-duplex install |
| [Pairing](docs/pairing.md) | One-time BLE pairing and credential migration |
| [Configuration](docs/configuration.md) | Timezone, wake/audio settings, persistent flags, init entries |
| [Troubleshooting](docs/troubleshooting.md) | Diagnostics for wake, voice, controls, boot, and logs |
| [Known Issues](docs/known-issues.md) | Confirmed bugs, mitigations, and upstream limitations |
| [Privacy & Security](docs/privacy-and-security.md) | Threat model, data flow, sandboxing, and secret hygiene |
| [Development](docs/development.md) | Local tests, builds, and temporary dev workflows |
| [Upgrading](docs/upgrading.md) | Standalone-to-duplex upgrades and pinned dependency updates |
| [Rollback](docs/rollback.md) | Disabling duplex, full rollback, and failed-install recovery |
| [Roadmap](docs/roadmap.md) | Planned improvements |
| [Licensing & Attribution](docs/licensing.md) | Upstream licenses, asset provenance and credits |
| [Release Notes (v0.1.0)](docs/release-notes-v0.1.0.md) | Features, limitations and upgrade instructions |

For implementation details, see the [wake word](wake/README.md), [standalone runtime](standalone/README.md), and [full-duplex](duplex/README.md) guides.

## Privacy & Security Highlights

* Audio is streamed to Meta Muse in the cloud once activated; no raw room audio or transcripts are written by Muse Dot’s bridges.
* In full-duplex mode, the LED ring stays in the listening state and nearby room speech or residual echo may reach Muse until the call ends (6 s initial speech timeout, 20 s idle timeout, 30 min max).
* The Muse executor is locked to five local Dot commands and rejects shell/file execution. Anyone who can speak to the Dot or access the paired Muse account can invoke those controls.
* Never commit credentials, pairing state, `state.json`, keys, logs, or audio recordings. See [docs/privacy-and-security.md](docs/privacy-and-security.md) and [SECURITY.md](SECURITY.md).

## Known Limitations

**Muse replies can still sound too quiet at maximum volume.** Speaker tuning is ongoing.

Other limitations include background conversations causing unwanted interruptions, no speaker identification, occasional wake misses or false triggers (e.g., “Hey news”), occasional final-word clipping or call drops, variable cloud latency, occasional speaker echo, phone-based action approvals, and dependence on Muse cloud availability and pinned SDK/TECHO5 revisions.

See [docs/known-issues.md](docs/known-issues.md) for the full categorized list with symptoms, current understanding, and workarounds.

## Quick Troubleshooting

| Symptom | First Check |
| --- | --- |
| No wake tone | Verify `pidof hey-muse`, mute switch, and `wake word ready.*id=hey_muse` in `/data/techo5-linux/echod.log` |
| Tone, then immediate silence or error | Check `/run/techo5/ntp-set`, `/run/muse-duplex.log`, `/run/muse-voice.log`, DNS, and `muse_name` registration |
| Controls fail (`dot.alarm`, `dot.timer`, etc.) | Run `/data/rootdot/muse/run check` and check port `8765` and `device.token` permissions |
| Services wait after reboot | Confirm `/data/rootdot/muse/enabled`, `/data/rootdot/muse/duplex.enabled`, and Wi-Fi/NTP sync |

Full guide: [docs/troubleshooting.md](docs/troubleshooting.md).

## Roadmap

* Test a fresh, zero-to-duplex install on a second Echo Dot 2.
* Unified fresh + duplex installer consolidating standalone setup and full-duplex upgrade.
* Better interruption discrimination and tuned AEC thresholds across rooms/volumes.
* Automated CI for Python/Go unit tests and documentation/secret checks.

See [docs/roadmap.md](docs/roadmap.md).

## Credits & Acknowledgments

* [TECHO5](https://github.com/HuskerMinion/techo5) / [TECHO5 Dot](https://github.com/HuskerMinion/techo5-dot) — open-source Linux firmware and `echod` daemon for Echo devices (MIT).
* [EchoLocal](https://github.com/ygelfand/echolocal) — upstream foundation for `echod` (MIT).
* [Meta Muse Gadget SDK](https://github.com/meta/muse-gadget-sdk) — Muse device protocol, voice client, and `hey_muse` wake-word engine (Apache-2.0).
* [openWakeWord](https://github.com/dscripka/openWakeWord), [microWakeWord](https://github.com/kahrendt/microWakeWord), and [Piper](https://github.com/rhasspy/piper) — used in upstream/legacy wake-word tooling.

Full third-party notices are preserved in [native/NOTICE](native/NOTICE) and [native/LICENSE](native/LICENSE). See [docs/licensing.md](docs/licensing.md) for details.
