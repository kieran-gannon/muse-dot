# Configuration

All runtime configuration lives on the Echo Dot. Never commit `state.json`, keys, tokens, or pairing files to Git.

## Key Paths on the Dot

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/echod` | Active TECHO5 daemon (on-flash, no bind mounts) |
| `/usr/local/bin/hey-muse` | Static ARMv7 official wake-word runner |
| `/etc/inittab` | BusyBox `init` respawn entries |
| `/data/misc/echolocal/state.json` | TECHO5 state (brain endpoint/key, wake word, mic/speaker, alarms, timers) |
| `/data/rootdot/device.json`, `device.token` | Loopback scheduler API config (`127.0.0.1:8765`) |
| `/data/rootdot/muse/run` | Foreground supervisor for `link`, `voice`, `duplex`, and `check` |
| `/data/rootdot/muse/rollback.sh` | Safe rollback script |
| `/data/rootdot/muse/enabled` | Persistent master enable flag for `link`, `voice`, and `duplex` |
| `/data/rootdot/muse/duplex.enabled` | Persistent enable flag for continuous-call mode |
| `/data/rootdot/muse-rollback/` | Verified backups of baseline `echod-standalone` and runtime files (`0700`) |
| `/data/rootdot/muse/root/etc/voice.key` | Shared bearer key matching `state.json` `brain.key` (`0600`, `23170:23170`) |
| `/data/rootdot/muse/root/etc/muse-dot-controls.conf` | Loopback address (`127.0.0.1`) + `device.token` (`0600`, `23170:23170`) |
| `/data/rootdot/muse/root/etc/muse-ca.pem` | CA bundle for TLS verification |
| `/data/rootdot/muse/root/var/lib/musegadget/` | `identity.json`, `pairing.json`, `sdk_token` (`0600`, `23170:23170`) |
| `/run/muse-duplex.enabled` | Runtime flag checked by `echod-duplex` (synced automatically by `muse/run duplex`) |
| `/run/muse-{link,voice,duplex}.{pid,log,backoff}` | Runtime PIDs, logs (rotated at 256 KB to `.1`), and backoff state |

## BusyBox `init` Entries

```text
::respawn:/data/rootdot/muse/run link
::respawn:/data/rootdot/muse/run voice
::respawn:/data/rootdot/muse/run duplex
```

Each entry runs strictly in the foreground (`exec`), without `setsid`, matching BusyBox `init` semantics. Existing TECHO5 entries (`techo5-run`, `techo5-console`, `techo5-logs`) remain unmodified. If you use Tailscale optionally for remote SSH, its `::respawn:/data/rootdot/tailscale/run` line also remains untouched.

## TECHO5 `state.json` Settings

Relevant non-secret settings written by [standalone/configure.py](../standalone/configure.py) and required by continuous-call mode:

```json
{
  "brain": {
    "mode": "hermes",
    "llm": "http://127.0.0.1:8792",
    "key": "<64-char random hex matching etc/voice.key>"
  },
  "wake": {
    "words": [
      {
        "id": "hey_muse",
        "buffer": 650,
        "delivery": "whole",
        "follow_up": 0,
        "max_listen": 15,
        "max_think": 90,
        "playing_threshold": 0.75,
        "recordings": 0,
        "threshold": 0.60,
        "tone": "home_assistant",
        "effect": "Pulse"
      }
    ]
  },
  "microphone": {
    "cancel": true,
    "cancel_engine": "builtin",
    "asp": "builtin",
    "leveling": true,
    "mixing": "all"
  },
  "speaker": {
    "asp": true,
    "resampling": "sinc",
    "volume": 30
  }
}
```

- Always hold and stop `echod` (`touch /run/techo5/hold; killall -TERM echod`) before editing `state.json`, otherwise TECHO5 may overwrite your edits.
- **`microphone.cancel` must be `true`:** Continuous-call mode refuses to activate when echo cancellation is disabled and falls back to `127.0.0.1:8792`.
- **Wake sensitivity:** The official `hey-muse` binary uses the SDK’s internal threshold and smoothing; TECHO5’s `threshold` slider does not tune `hey-muse` binary detections.
- **Speaker volume:** Setting volume above step 16 engages the isolated Muse playback top curve (up to +8 dB into the vendor limiter at step 30). Alarm ring volume is configured separately in TECHO5.

## Changing the Timezone

The five local control commands default to `America/New_York` for backwards compatibility, and support any valid IANA timezone (for example, `Europe/London` or `America/Los_Angeles`) without editing Python source:

1. **Runtime timezone (`controls/dot.py`):** resolved in order from:
   - The `MUSE_DOT_TIMEZONE` environment variable, or
   - An optional 3rd line in `/etc/muse-dot-controls.conf` (line 1: `127.0.0.1`, line 2: `device.token`, line 3: IANA timezone name). Fresh installs can pass `MUSE_DOT_TIMEZONE=<zone>` when running `standalone/provision.sh`, or
   - Default `America/New_York` when neither is set.
2. **Regenerate command schemas (`controls/commands/*.json`)** so Muse advertises the right zone:
   ```sh
   python3 controls/define.py --timezone Europe/London
   ```
   (`MUSE_DOT_TIMEZONE=Europe/London python3 controls/define.py` also works.)
3. Copy the updated `controls/commands/*.json` to `/data/rootdot/muse/root/etc/musegadget/commands.d/` (and set line 3 of `etc/muse-dot-controls.conf` if not using `MUSE_DOT_TIMEZONE`).
4. Set the same timezone on TECHO5 itself and verify with a short timer and test alarm.

## Local Control Commands

| Command | Behavior |
| --- | --- |
| `dot.alarm` | One-time alarm in the configured local timezone; rejects DST ambiguous/nonexistent times |
| `dot.timer` | Countdown from 1 second to 24 hours |
| `dot.list` | Current local time, clock validity, ringing status, and active schedules (excludes disabled alarms) |
| `dot.cancel` | Cancel one pending or paused schedule by `id` and `revision` (use Action button to silence ringing) |
| `dot.volume` | Absolute speaker volume (`0–100`), rounded to a hardware step |

## Conversation Mode

Half-duplex is the default. Say “Hey Muse” once, then wait about half a second after each reply before speaking. The ring stays lit throughout the call. Say “goodbye” during a listening gap or press Action to end it.

To experiment with spoken interruptions, run the first command as root on the Dot. To return to half-duplex, run the second. Each change takes effect on the next call and survives reboot.

```sh
# Opt in to experimental full-duplex
touch /data/rootdot/muse/root/etc/muse-full-duplex.enabled

# Return to half-duplex
rm -f /data/rootdot/muse/root/etc/muse-full-duplex.enabled
```

Both modes use the same `echod-duplex` binary and `duplex.enabled` service flag. Full-duplex allows nearby speech and speaker echo to interrupt replies.

## Toggling Continuous Calls

- **Temporarily disable** (keep `echod-duplex` installed; fall back to `127.0.0.1:8792`):
  ```sh
  rm -f /data/rootdot/muse/duplex.enabled /run/muse-duplex.enabled
  # Stop the verified duplex PID in /run/muse-duplex.pid
  ```
- **Re-enable:**
  ```sh
  touch /data/rootdot/muse/duplex.enabled
  ```
  BusyBox’s `muse/run duplex` loop detects the marker within 3 seconds, restores `/run/muse-duplex.enabled`, and starts `duplex.py`.
