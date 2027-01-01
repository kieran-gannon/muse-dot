# Fresh Device Acceptance Testing

This guide is a chronological checklist for taking a **completely stock, unrooted 2nd-generation Amazon Echo Dot (Biscuit, `RS03QR`)** to a verified, permanent Muse Dot installation.

> **Status:** Not yet executed on a second physical device. Every item below starts unchecked (`[ ]`) and must be verified on real hardware before claiming clean-install coverage.

## Automated vs. Manual Steps

| Step | Owner | Notes |
| --- | --- | --- |
| Hardware model confirmation & USB setup | Manual | Check label / bootloader before touching flash |
| Rooting & TECHO5 Dot firmware flashing | Manual | Follow upstream [TECHO5 Dot](https://github.com/HuskerMinion/techo5-dot) |
| Wi-Fi, audio, NTP, and root SSH checks | Manual | Confirm stable LAN access before installing |
| Creating a **separate** Muse identity & BLE pairing | Manual | Follow [pairing.md](pairing.md); never reuse another Dot's keys |
| Build, staging, Alpine chroot, backup, cutover, supervision, continuous-call handoff, and verification | **Automated** | `./install.sh root@dot.local --pair-dir ./muse-pair` |
| Live audio, alarms, reboot, outage, and rollback checks | Manual | Record observations in the table at the end |

## Test Metadata (fill in during run)

- Date: `________`
- Test device label / serial (redact before sharing publicly): `________`
- Hardware model confirmed (`RS03QR`): `________`
- TECHO5 commit / image version: `________`
- Muse Dot commit / tag: `________`
- Meta Muse Gadget SDK commit: `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`
- Build host OS / arch: `________`
- Timezone configured: `________`
- Conversation mode: `half-duplex` (default) / `full-duplex` (opt-in)
- Total `./install.sh` duration: `________`

---

## 1. Hardware Compatibility & Equipment

- [ ] Confirm the device is an **Amazon Echo Dot 2nd Generation (Biscuit, model `RS03QR`)** on the underside label. Other Echo Dot generations are **not** supported.
- [ ] Confirm required cables and hardware:
  - [ ] Echo Dot 2 power adapter (5 V micro-USB)
  - [ ] Data-capable micro-USB cable (not charge-only)
  - [ ] Linux host with USB port for upstream rooting/recovery
  - [ ] Linux build machine with Bash, SSH, Git, `tar`, `curl`, `unzip`, `sha256sum`, Python 3.11+, Go `1.27.3`, and Zig `0.13.0`
  - [ ] Temporary Linux host with Bluetooth LE and `sudo` access for one-time pairing (may be the build machine)
  - [ ] Stable 2.4 GHz or 5 GHz Wi-Fi network with internet access

See [hardware.md](hardware.md) for full specs.

## 2. Stock Preparation & Upstream TECHO5 Firmware (Separate from Muse Dot)

Muse Dot does **not** root the device or flash TECHO5. Complete the upstream procedure first using the official documentation:

- Upstream TECHO5 Dot repository & install guide: <https://github.com/HuskerMinion/techo5-dot>
- Upstream TECHO5 main repository & recovery notes: <https://github.com/HuskerMinion/techo5>

Checklist:

- [ ] Follow upstream backup instructions and save a stock recovery backup off the device (keep offline and private; never commit to Git).
- [ ] Confirm you can reach USB recovery per upstream TECHO5 documentation before flashing.
- [ ] Install TECHO5 Dot firmware.
- [ ] Connect the Dot to Wi-Fi (a router DHCP reservation is recommended for a stable address, though optional).
- [ ] Enable root SSH access over your local network. No Tailscale or VPN is required.

## 3. Verify Base TECHO5 Health

From your build machine (replace `root@dot.local` with the second Dot's hostname or LAN IP):

```sh
DOT=root@dot.local
ssh "$DOT" 'set -e
uname -m
date
df -h /store /data /run
test -x /usr/local/bin/echod
test -s /data/misc/echolocal/state.json
test -e /run/techo5/ntp-set
test ! -e /run/techo5/hold
test ! -e /data/rootdot
test ! -e /usr/local/bin/hey-muse
command -v apk
grep techo5-run /etc/inittab
'
```

- [ ] `uname -m` outputs `armv7l`.
- [ ] `date` shows the current time and `/run/techo5/ntp-set` exists.
- [ ] Free space is at least **100 MB** on `/store` and **250 MB** on `/data`.
- [ ] Stock TECHO5 audio plays cleanly (test speaker output and volume buttons).
- [ ] Mute button toggles microphone LED cleanly (leave unmuted after testing).
- [ ] Record baseline memory usage:
  ```sh
  ssh "$DOT" 'free -m; df -h /store /data /run'
  ```
  - Baseline `MemAvailable`: `________`
  - Baseline `/run` used: `________`
  - Baseline `/data` free: `________`
  - Baseline `/store` free: `________`

## 4. Muse Account & Separate Pairing Identity

> **Do not copy credentials from another Echo Dot.** Reusing `identity.json`, `pairing.json`, `sdk_token`, `device.json`, `device.token`, or `voice.key` causes conflicting Muse device identities and broken routing.

- [ ] Confirm you have an active Meta Muse account with voice and SDK access and the Muse mobile app signed in.
- [ ] Follow [pairing.md](pairing.md) on a dedicated, clean BLE Linux host to create a **new** identity for this second Dot.
- [ ] Export the fresh pairing directory (`./muse-pair-dot2`) containing:
  - `identity.json` (valid non-empty JSON object)
  - `pairing.json` (valid non-empty JSON object)
  - `sdk_token` (single-line non-empty token)
  - `muse-ca.pem` (or `ca-certificates.crt`, or pass `--ca-bundle FILE`)
- [ ] Confirm no `rejected.json` exists in `./muse-pair-dot2`.
- [ ] Disable and stop the pairing service on the BLE host after exporting (do not power it off until final verification if you want quick re-pairing; power it off before the standalone acceptance tests).
- [ ] Restrict local permissions on the exported directory (`chmod 700 ./muse-pair-dot2 && chmod 600 ./muse-pair-dot2/*`).

## 5. Run Unified Installer Dry Run

From a clean checkout of `muse-dot` on the build machine:

```sh
./install.sh "$DOT" --pair-dir ./muse-pair-dot2 --dry-run
```

If using a non-default timezone (default is `America/New_York`), pass `--timezone <IANA-Zone>`. If using a dedicated SSH key, pass repeatable `--ssh-opt` flags:

```sh
./install.sh "$DOT" --pair-dir ./muse-pair-dot2 \
  --ssh-opt -i --ssh-opt /path/to/id_ed25519 \
  --dry-run
```

- [ ] `[1/7] Local preflight` reports valid pairing files, CA bundle certificate count, and expected Go/Zig/SDK versions (or notes what will be cloned/built).
- [ ] `[2/7] Remote preflight` passes architecture, storage, NTP, clean-device, and stock `state.json` schedule checks.
- [ ] Output ends with `DRY RUN complete. No changes were made to ...`.
- [ ] Confirm `/data/rootdot` still does not exist on the Dot.

## 6. Run Unified Installer

Start a timer, confirm no alarms/timers are due within 2 minutes, and run:

```sh
./install.sh "$DOT" --pair-dir ./muse-pair-dot2
```

- [ ] `[3/7]` clones pinned SDK (if needed) and builds `hey-muse`, standalone `echod`, and continuous-call `echod-duplex`; record checksums shown.
- [ ] `[4/7]` claims `/data/rootdot` with `.muse-install-tx`, transfers payload and pairing files, normalizes ownership, and verifies SHA-256 checksums.
- [ ] `[5/7]` installs Alpine v3.24 chroot packages and Python runtime files.
- [ ] `[6/7]` takes verified initial backup, stops `echod` under hold, captures **final post-stop** `state.json`, verifies unrelated keys/alarms/timers preserved, switches daemon, passes `run check`, and enables `link` + `voice` supervision.
- [ ] `[7/7]` installs continuous-call mode via `./duplex/install.sh`, passes full verification (`echod`, `hey-muse`, `0` bind mounts, `wake word ready.*id=hey_muse`, half-duplex default, `8792`, `8765`, `duplex.sock`, `/run/muse-duplex.enabled`, `muse_name`, `dot.list`, `clock_valid=true`), and removes staging directories and `.muse-install-tx`.
- [ ] Record total duration and final output checksums.

## 7. Post-Installation Health Checks

```sh
ssh "$DOT" 'set -e
pidof echod hey-muse
grep -c " /usr/local/bin/echod " /proc/mounts || true
test ! -e /data/rootdot/muse/root/etc/muse-full-duplex.enabled && echo "mode=half-duplex"
test -e /run/muse-duplex.enabled && echo "duplex_marker=ok"
test -S /data/rootdot/muse/root/run/musegadget/duplex.sock && echo "duplex_sock=ok"
grep "wake word ready.*id=hey_muse" /data/techo5-linux/echod.log | tail -n 1
ls -la /data/rootdot/device.json /data/rootdot/device.token \
       /data/rootdot/muse/root/etc/voice.key \
       /data/rootdot/muse/root/var/lib/musegadget/
/data/rootdot/muse/run check
free -m
df -h /store /data /run
ls -lh /run/muse-*.log
'
```

- [ ] Verify ownership/permissions:
  - `device.json`, `device.token`: `root:root` (`0600`)
  - `voice.key`, `identity.json`, `pairing.json`, `sdk_token`: `23170:23170` (`0600`)
  - `muse-ca.pem`: `root:root` (`0644`)
- [ ] Verify `0` bind mounts on `/usr/local/bin/echod`.
- [ ] Verify half-duplex is the default (`/data/rootdot/muse/root/etc/muse-full-duplex.enabled` does **not** exist).
- [ ] Verify `/data/rootdot/backup/SHA256SUMS` and `/data/rootdot/muse-rollback/SHA256SUMS` both exist and pass `sha256sum -c`.
- [ ] Power off (or disconnect Bluetooth on) the pairing host before voice testing so you confirm standalone operation.

## 8. Functional Voice & Control Tests

- [ ] **Wake word:** Say “Hey Muse” from normal room distance (repeat 5 times across quiet room; note hit rate and latency).
- [ ] **Continuous half-duplex conversation:** Ask a question, wait ~0.5 s after Muse finishes, and ask a follow-up without repeating the wake word.
- [ ] **No mid-reply self-interruption:** Speak briefly while Muse is replying; confirm playback continues uninterrupted in default half-duplex mode.
- [ ] **Background audio:** Play low-to-moderate TV/music nearby and observe false triggers or unintended follow-up replies.
- [ ] **Spoken goodbye:** Say “goodbye” and confirm the call closes cleanly (light ring turns off; `remote_stop` appears in `/run/muse-duplex.log`).
- [ ] **Action button:** Start a call and press Action once to confirm immediate cancellation.
- [ ] **Mute button:** Press hardware mute, say “Hey Muse”, and confirm it does not trigger while muted. Unmute and confirm recovery.
- [ ] **Volume:** Test hardware volume buttons and voice command (“set volume to 50%”). Confirm speaker level changes and replies remain audible.
- [ ] **Local timer:** Say “set a 1 minute timer”. Confirm it appears in `dot.list`, rings locally at 0:00, and stops with Action button.
- [ ] **Local alarm:** Set an alarm 3 minutes ahead. Confirm it rings locally in the configured timezone and stops with Action button.
- [ ] **Optional full-duplex check (only if testing opt-in):** Touch `/data/rootdot/muse/root/etc/muse-full-duplex.enabled`, test barge-in, then remove the flag to return to half-duplex default.

## 9. Controlled Reboot & Persistence Test

Confirm no alarm/timer is active, then reboot:

```sh
ssh "$DOT" 'reboot'
```

Wait 60–90 seconds, then verify:

- [ ] SSH comes back cleanly without manual intervention.
- [ ] `/run/techo5/ntp-set` exists.
- [ ] `echod`, `hey-muse`, `link`, `voice`, and `duplex` are all running.
- [ ] `0` bind mounts on `/usr/local/bin/echod`.
- [ ] `/data/rootdot/muse/run check` passes.
- [ ] Wake word, follow-up question, and a 1-minute timer all work after reboot.
- [ ] Record post-reboot resource usage:
  - Post-reboot `MemAvailable`: `________`
  - Post-reboot `/run` used: `________`
  - Log sizes (`/run/muse-*.log`): `________`

## 10. Simulated Internet Outage & Recovery

- [ ] Temporarily block internet access (or disconnect router uplink / WAN rule for the Dot) for ~60 seconds while keeping LAN SSH up.
- [ ] Confirm local SSH still works and logs stay bounded (no runaway growth in `/run/muse-*.log`).
- [ ] Confirm an already-set local timer still rings without internet.
- [ ] Restore internet access.
- [ ] Confirm Muse reconnects automatically within 60–90 seconds without requiring a reboot, and “Hey Muse” works again.

## 11. Rollback Verification

Test **dry-run verification** of both rollback scripts first (non-destructive):

```sh
ssh "$DOT" 'sh /data/rootdot/muse/rollback.sh --dry-run'
ssh "$DOT" 'sh /data/rootdot/backup/rollback-stock.sh --dry-run'
```

- [ ] `rollback.sh --dry-run` verifies all manifest entries and reports zero errors.
- [ ] `rollback-stock.sh --dry-run` verifies `echod`, `inittab`, and `state.json` against `SHA256SUMS` and reports zero errors.
- [ ] Optional destructive rollback drill (only when ready to re-install afterward):
  - [ ] Run `sh /data/rootdot/muse/rollback.sh` and verify standalone Muse Dot returns cleanly.
  - [ ] Run `sh /data/rootdot/backup/rollback-stock.sh --keep-state` and verify stock TECHO5 returns cleanly with no stale `/run/techo5/hold` and schedules preserved.
  - [ ] Confirm `/data/rootdot` remains available for inspection or cleanup.

## 12. Pass / Fail Summary Table

| Area | Status (PASS / FAIL / N/A) | Observations / Measurements |
| --- | --- | --- |
| Hardware compatibility (`RS03QR`) | | |
| Upstream TECHO5 & USB recovery backup | | |
| Base TECHO5 health (Wi-Fi, SSH, audio, NTP) | | |
| Separate Muse identity & BLE pairing | | |
| `./install.sh --dry-run` | | |
| `./install.sh` (duration: `____`) | | |
| File ownership & permissions | | |
| Half-duplex default confirmed | | |
| Wake word (“Hey Muse”) hit rate / latency | | |
| Continuous follow-up & no self-interruption | | |
| Background audio handling | | |
| Spoken goodbye & Action button cancel | | |
| Hardware mute button | | |
| Volume control & speaker loudness | | |
| Local timer & local alarm (configured TZ) | | |
| Controlled reboot persistence | | |
| Internet outage & auto-recovery | | |
| Rollback `--dry-run` (Muse & stock) | | |
| Rollback live test (if performed) | | |
| Post-reboot memory & `/run` usage | | |

## Known Limitations to Watch During Testing

- Stock TECHO5 does not expose a live ringing API before Muse Dot is installed, so `./install.sh`'s pre-cutover schedule check reads `state.json` best-effort only.
- Speaker loudness, wake-word misses, and occasional call drops are known limitations — see [known-issues.md](known-issues.md).
- Rolling back via `rollback-stock.sh` without `--keep-state` restores the `state.json` snapshot captured immediately after `echod` stopped during installation; pass `--keep-state` to preserve schedules created afterward.
