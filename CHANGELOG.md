# Changelog

All notable changes to Muse Dot are documented here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Unified fresh-install workflow: `./install.sh` builds the pinned artifacts, provisions the Alpine chroot, installs standalone Muse Dot with verified backups, and hands off to `duplex/install.sh` for permanent continuous-call operation (half-duplex by default; experimental full-duplex opt-in), with transaction-scoped cleanup and automatic stock-TECHO5 rollback on failure.
- `standalone/rollback-stock.sh` restores the pre-install `echod`, `/etc/inittab`, and `state.json` saved in `/data/rootdot/backup/`, with maintenance hold ownership checks and recovery instructions.
- Physical second-device acceptance checklist (`docs/fresh-device-testing.md`).
- End-to-end simulated installer and stock-rollback test coverage (`test_install.py`, `standalone/test_rollback_stock.py`), with CI syntax and ShellCheck coverage for the new scripts.

### Fixed
- Check TECHO5 timer finish times, snoozes and local alarm schedules twice before stopping the stock daemon.
- Publish the verified stock snapshot and its checksums together. Reject competing maintenance holds and ignore stale wake readiness messages.

## [0.2.0] - 2026-12-31

- Default to half-duplex for continuous calls. The SDK discards mic frames during audible playback and a short echo tail. Full-duplex remains available through [conversation settings](docs/configuration.md#conversation-mode).
- Compare possible interruptions against recent speaker audio to reduce echo leakage.

## [0.1.1] - 2026-12-31

### Security
- Removed `device.token` from `python3` command-line arguments in `duplex/install.sh` and `standalone/rollback.sh`; tokens are now passed over `stdin` (`fd 0`) with ownership and permission checks (`0:0`, no group/other bits).
- Hardened `duplex/install.sh` preflight to verify ownership, mode, regularity, and non-symlink status for `/data/rootdot`, `device.token`, `/data/rootdot/muse`, `var/lib/musegadget` and pairing files, `voice.key`, `muse-ca.pem`, `muse-dot-controls.conf`, `run/musegadget`, and `state.json`.
- Hardened `standalone/rollback.sh` to strictly verify the backup directory and every `SHA256SUMS` entry (format, digest, duplicates, allowlisted safe filenames, unverified extras, symlinks, owner `0:0`, non-writable permissions) before touching any file or service, including in `--dry-run`, including ownership checks for legacy backups.
- Added repeatable `--ssh-opt` handling (preserving backward-compatible `--ssh-opts`), `--` option termination before the target host, strict flag validation, and symlink checks on staging/backup paths in `duplex/install.sh` and `standalone/rollback.sh`.
- Updated `standalone/provision.sh` to preserve customized chroot `etc/passwd` and `etc/group` entries (only adding `muse` `23170` if missing, failing on UID/GID conflicts), validate `device.token` permissions, validate `MUSE_DOT_TIMEZONE`, and atomically replace `etc/muse-dot-controls.conf`.
- Added `standalone/refresh-ca.sh` to validate CA bundles (UTF-8 PEM parsing, `CERT_REQUIRED` context, minimum cert count, optional live TLS handshake), transfer and verify SHA-256, validate inside the Dot's chroot, atomically replace `muse-ca.pem`, and automatically restore the previous bundle if checks fail.

### Added
- `--runtime-only` upgrade mode in `duplex/install.sh` and `--runtime` rollback mode in `standalone/rollback.sh`, maintaining an independent `/data/rootdot/muse-runtime-rollback/` snapshot (~30 KB) without modifying `/data/rootdot/muse-rollback/`, `echod`, `hey-muse`, or `/etc/inittab`.
- Race-free upgrade hold (`enabled` → `.enabled.upgrade-hold`) with verified PID stop/restart and post-upgrade verification of new PIDs, `MUSE_LOG_MAX_BYTES=262144` in `/proc/<pid>/environ`, `127.0.0.1:8792`, `duplex.sock`, `muse_name`, and `dot.list`.
- In-process `BoundedLogWriter` in `standalone/dot_runtime.py` (wired into `link`, `voice`, and `duplex` via `MUSE_LOG_MAX_BYTES=262144` in `standalone/run`) that truncates in place while retaining the most recent tail, preventing runaway logs from filling `/run` tmpfs with zero extra processes.
- Pinned GitHub Actions CI workflow (`.github/workflows/ci.yml`) with minimal permissions covering Python unit tests, reproducible tone check, CA validator check, per-file shell syntax + ShellCheck, internal docs link/YAML checks, and Gitleaks secret scanning (`GITLEAKS_ENABLE_COMMENTS: "false"`, `GITLEAKS_ENABLE_UPLOAD_ARTIFACT: "false"`).
- Security and rollback regression tests in `standalone/test_security.py` and `standalone/test_rollback.py`.

### Fixed
- Fixed ShellCheck `0.12.0` warnings in `duplex/install.sh` (`SC2337`) and `wake/build-arm.sh` (`SC2155`) without suppressions.
- Fixed CI syntax checks to validate every shell script individually with its matching interpreter.
- Fixed `BoundedLogWriter` to seek to `0` after `ftruncate(0)` for non-`O_APPEND` descriptors.
- `duplex/install.sh` now also stages and atomically installs `standalone/dot_runtime.py` (and `standalone/rollback.sh` restores `dot_runtime.py.before` if present).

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
