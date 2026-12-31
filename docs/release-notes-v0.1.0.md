# Muse Dot v0.1.0 — Standalone full-duplex voice

Experimental source release. The standalone deployment passed reboot tests on one Dot. The latest chime and timezone changes have been tested on the build host only.

## Overview

`v0.1.0` is the first standalone, permanent, reboot-tested release of **Muse Dot**: Meta Muse running directly on a rooted 2nd-generation Amazon Echo Dot (Biscuit, `RS03QR`) with TECHO5 firmware—without a mini PC, Home Link, or VPN.

## Features

- **Standalone on-device Muse runtime:** Runs the Meta Muse Linux SDK, voice bridge, and five local commands inside an isolated Alpine ARMv7 `chroot` (`UID 23170`, `inet` group `3003`).
- **Official “Hey Muse” wake word:** Static ARMv7 build of Meta Muse SDK’s ExecuTorch `hey_muse` runner (`hey-muse`, `UID 23171`).
- **Full-duplex conversation:** Single open Muse call per activation supporting follow-ups, speaking over replies to interrupt, and spoken goodbye (`remote_stop`).
- **Adaptive background speech filtering & echo cancellation:** TECHO5 built-in 7-mic AEC plus pre-leveler residual tap and post-leveler speech gate with 80 ms lookback.
- **Enhanced speaker output:** TECHO5 peak-limited speech compressor (+up to 8 dB) and isolated top-end curve above volume step 16 during Muse playback.
- **Local alarms, timers, and controls:** Five allowlisted commands (`dot.alarm`, `dot.timer`, `dot.list`, `dot.cancel`, `dot.volume`); shell/file commands are rejected.
- **Persistent BusyBox `init` supervision:** Foreground supervision for `link`, `voice`, and `duplex` with progressive crash backoff (`2s -> 4s -> 8s -> 16s -> 30s`), 256 KB log rotation in `/run`, and an `flock` single-instance socket guard.
- **Reproducible upgrade installer & safe rollback:** `duplex/install.sh` backs up the underlying on-flash `echod` and runtime files with SHA-256 verification and automatically rolls back on failure. `standalone/rollback.sh` restores the stable standalone `echod` without touching schedules, pairing, Wi-Fi, or Tailscale.

## Compatibility

- **Hardware:** Amazon Echo Dot 2nd Gen (Biscuit, `RS03QR`, `armv7l`).
- **Firmware:** TECHO5 Dot pinned at `7fb1631b3c5760fb09edf8d9526edd33a784d856` (Linux `3.18.19-bt`, BusyBox `init`, Alpine `v3.24` packages in chroot).
- **SDK:** `meta/muse-gadget-sdk` pinned at `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`.
- **Build tools:** Linux host with Python 3.11+, Go `1.27.3`, Zig `0.13.0`, and temporary BLE Linux host for one-time pairing.

## Known Limitations

- Background speech can still trigger unwanted interruptions; no speaker identification is implemented.
- Wake detection occasionally requires repetition and can falsely trigger on similar phrases (e.g., “Hey news”).
- Occasional unexpected disconnections, final-word clipping, variable cloud latency, and imperfect spoken-goodbye detection.
- Local controls default to `America/New_York` and are configurable via `MUSE_DOT_TIMEZONE`, line 3 of `/etc/muse-dot-controls.conf`, and `controls/define.py --timezone` (see `docs/configuration.md`).
- Phone-based approvals and mobile call notifications are controlled by Meta Muse cloud.
- A clean, single-pass fresh install on a second Echo Dot 2 has not yet been tested end-to-end.

See [known-issues.md](known-issues.md) for the full list.

## Installation & Upgrade

- **Fresh install:** Follow [installation.md](installation.md) and [pairing.md](pairing.md).
- **Upgrade from standalone Muse Dot:**
  ```sh
  MUSE_DUPLEX=1 python3 wake/build-daemon.py
  ./duplex/install.sh root@dot.local --dry-run
  ./duplex/install.sh root@dot.local
  ```
- **No Tailscale required:** Local Wi-Fi SSH works directly; Tailscale is optional.

## Rollback

- **Disable full-duplex only (fallback to `127.0.0.1:8792`):** remove `/data/rootdot/muse/duplex.enabled` and `/run/muse-duplex.enabled`, then terminate the verified PID in `/run/muse-duplex.pid`.
- **Full rollback to standalone `echod`:** run `/data/rootdot/muse/rollback.sh` on the Dot (supports `--dry-run` and `--force`).

See [rollback.md](rollback.md).
