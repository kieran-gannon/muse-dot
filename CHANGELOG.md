# Changelog

All notable changes to Muse Dot are documented here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - 2026-12-31

### Added
- Comprehensive public documentation under `docs/` covering getting started, hardware, architecture, installation, pairing, configuration, troubleshooting, known issues, privacy/security, development, upgrading, rollback, roadmap, licensing, and `v0.1.0` release notes.
- GitHub community files (`CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue templates, PR template).
- Reproducible stdlib synthesizer (`native/overlay/echod/internal/feature/voice/assets/generate_tone.py`) for the local voice-unavailable notification tone.
- Configurable IANA timezone in `controls/dot.py` (`MUSE_DOT_TIMEZONE` env var or optional 3rd line in `/etc/muse-dot-controls.conf`), `controls/define.py --timezone`, and `standalone/provision.sh`, keeping `America/New_York` as default.
- Hardened `.gitignore` patterns for SSH keys, backups, audio formats, and scratch files.

### Removed
- Obsolete single-word wake model `muse.tflite` and `muse.json` from the default branch (superseded by the official `hey_muse` runner built from `meta/muse-gadget-sdk`).

### Changed
- Replaced the undocumented pre-rendered `voice-unavailable.pcm` speech clip with a deterministic, original two-tone descending chime (24 KB, 0.50 s @ 24 kHz).
- Rewrote `README.md` with architecture diagram, clear status/maturity table, standalone requirements (no mini PC, Home Link, or Tailscale), and links to consolidated docs.
- Consolidated `INSTALL.md`, `duplex/README.md`, `standalone/README.md`, and `wake/README.md` to eliminate conflicting instructions and align SDK checkout paths.

### Device features
- Standalone on-device Meta Muse runtime for Echo Dot 2 (Biscuit, `RS03QR`) running TECHO5 inside an unprivileged Alpine ARMv7 `chroot`.
- Official “Hey Muse” wake-word detector built from pinned `meta/muse-gadget-sdk` ExecuTorch runner (`hey-muse`, `UID 23171`).
- Full-duplex voice bridge (`duplex/duplex.py`, `duplex/mic.go`, `duplex/voice.go`) with continuous calls, mid-reply interruptions, and spoken goodbye (`remote_stop`).
- Adaptive pre-leveler AEC residual tap and post-leveler speech gate with 80 ms lookback.
- Isolated speaker speech compressor (+up to 8 dB) and louder top-end curve above volume step 16 during Muse playback.
- Five allowlisted local Dot control commands (`dot.alarm`, `dot.timer`, `dot.list`, `dot.cancel`, `dot.volume`) rejecting shell and file execution.
- Permanent on-flash installation via `duplex/install.sh` with verified SHA-256 backups of the underlying on-flash `echod` and runtime files, plus automatic rollback on failure.
- BusyBox `init` foreground supervision (`standalone/run`) for `link`, `voice`, and `duplex` with progressive crash backoff (`2s -> 30s`), 256 KB log rotation, and `flock` single-instance socket guard.
- Safe on-device rollback script (`standalone/rollback.sh`) preserving schedules, pairing, Wi-Fi, and Tailscale.
- Documented local Wi-Fi SSH administration without requiring Tailscale.
