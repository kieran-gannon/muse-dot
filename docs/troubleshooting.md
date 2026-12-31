# Troubleshooting

Start with a quick health check over SSH on your local network (no Tailscale required):

```sh
pidof echod hey-muse
cat /run/muse-link.pid /run/muse-voice.pid /run/muse-duplex.pid
ls -la /run/techo5/ntp-set /data/rootdot/muse/enabled /data/rootdot/muse/duplex.enabled /run/muse-duplex.enabled
ls -la /data/rootdot/muse/root/run/musegadget/
grep -E 'wake word ready|duplex ' /data/techo5-linux/echod.log | tail -n 20
tail -n 20 /run/muse-duplex.log /run/muse-voice.log /run/muse-link.log
```

## Common Symptoms

| Symptom | Likely Cause | Check & Fix |
| --- | --- | --- |
| No wake tone when saying “Hey Muse” | `hey-muse` not running, mic muted, or wake slot misconfigured | Check `pidof hey-muse`, physical mute switch, permissions (`0755`) on `/usr/local/bin/hey-muse`, and `wake word ready.*id=hey_muse` in `/data/techo5-linux/echod.log`. Try the Action button to isolate wake detection from voice calls. |
| Tone plays, then silence or immediate end | `duplex.py` unavailable, NTP unsynced, TLS/DNS failure, or pairing rejected | Check `/run/techo5/ntp-set`, `/run/muse-duplex.log`, `/run/muse-voice.log`, and `musegadget/error_report.json` or `rejected.json`. Verify `muse_name` registration (below). |
| Falls back to single-turn instead of continuous calls | `/run/muse-duplex.enabled` absent, `microphone.cancel` disabled, or `duplex.sock` unreachable | Confirm `/data/rootdot/muse/duplex.enabled` and `/run/muse-duplex.enabled` exist, `state.json` has `microphone.cancel: true`, `brain.llm` is `http://127.0.0.1:8792`, and `duplex.sock` is accepting connections. |
| Local controls fail (`dot.alarm`, `dot.timer`, etc.) | Scheduler down, wrong `device.token`, or stale clock | Run `/data/rootdot/muse/run check`. Verify `127.0.0.1:8765` is listening, `/data/rootdot/muse/root/etc/muse-dot-controls.conf` is readable by UID `23170`, and `dot.list` returns `clock_valid: true`. |
| Services stay paused after reboot | Waiting on Wi-Fi / NTP sync | Verify saved Wi-Fi credentials in `/data/techo5-linux/wpa_supplicant.conf` and check `/run/techo5/ntp-set`. `link`, `voice`, and `duplex` intentionally wait for NTP before opening TLS connections. |
| `duplex.py` exits with `duplex already running` | Another instance already holds `/run/musegadget/duplex.lock` | Check `ps w | grep duplex.py` and `/run/muse-duplex.pid`. Do not force-unlink an active socket; BusyBox `init` manages the single instance. |
| Calls stop unexpectedly or repeat backoff | Crash-loop backoff (`2s→30s`) or cloud disconnect | Inspect `/run/muse-duplex.log` and `.1` (rotated at 256 KB) and `/run/muse-duplex.backoff`. Check Wi-Fi stability and Muse cloud status. |
| High `/run` tmpfs usage | Leftover experimental binaries under `/run/muse-*` | Run `df -h /run` and `grep ' /usr/local/bin/echod ' /proc/mounts`. A permanent install has `0` bind mounts and < 1 MB used in `/run`. |

## Verify Muse Registration

```sh
chroot /data/rootdot/muse/root /usr/bin/python3 -IB - <<'PY'
import json, socket
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect("/run/musegadget/musegadget.sock")
s.sendall(json.dumps(dict(op="muse_name")).encode() + b"\n")
print(json.loads(s.makefile().readline()))
PY
```

## Verify Local Controls (No Cloud Call)

```sh
/data/rootdot/muse/run check
```

Expected output: `SDK imports, TLS, DNS, scheduler and restricted commands OK True`.

## Verify Active Binary & Backups

```sh
sha256sum /usr/local/bin/echod /proc/$(pidof echod)/exe
(cd /data/rootdot/muse-rollback && sha256sum -c SHA256SUMS)
```

Both `echod` hashes must match, and `grep -c ' /usr/local/bin/echod ' /proc/mounts` should return `0`.

## Reading Logs Safely

- `/run/muse-duplex.log` logs lifecycle events (`duplex ready`, `duplex opened`, `duplex response N`, `duplex playback flush N`, `duplex ended <reason> <count>`)—no audio or transcripts.
- `/data/techo5-linux/echod.log` logs wake readiness and aggregate duplex capture counts (`frames`, `far`, `overlap`, `drops`, `openings`, `short`, `peak_rms`).
- Before sharing logs in an issue, review them and strip any private hostnames, IP addresses, or error payloads. See [SECURITY.md](../SECURITY.md).
