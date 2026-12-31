# Rollback & Recovery

Muse Dot provides three rollback levels depending on what you need to undo. None of them overwrite your alarms, timers, Wi-Fi config, Tailscale config, or Muse pairing files.

## 1. Temporarily Disable Full-Duplex (Fastest)

Keeps `echod-duplex` installed on flash, but routes all voice calls through the standard single-turn fallback on `127.0.0.1:8792`:

```sh
rm -f /data/rootdot/muse/duplex.enabled /run/muse-duplex.enabled
p=$(cat /run/muse-duplex.pid 2>/dev/null || true)
if [ -n "$p" ] && tr '\0' ' ' <"/proc/$p/cmdline" | grep -q '/opt/muse-duplex/duplex.py'; then
  kill -TERM "$p"
fi
```

Re-enable anytime with:

```sh
touch /data/rootdot/muse/duplex.enabled
```

## 2. Full Rollback to Stable Standalone `echod`

Run the on-device rollback script installed by `duplex/install.sh`:

```sh
# Preview and verify backup checksum first (no changes)
/data/rootdot/muse/rollback.sh --dry-run

# Perform rollback
/data/rootdot/muse/rollback.sh
```

Pass `--force` only if you need to roll back while an alarm/timer appears active or unreachable.

What `rollback.sh` does:
1. Verifies `/data/rootdot/muse-rollback/echod-standalone` matches its recorded SHA-256 in `SHA256SUMS` (aborts if missing or corrupt).
2. Removes `/data/rootdot/muse/duplex.enabled` and `/run/muse-duplex.enabled`.
3. Removes only the `::respawn:/data/rootdot/muse/run duplex` line from `/etc/inittab` and sends `HUP` to PID 1.
4. Stops any verified `duplex.py` PID.
5. Holds and stops `echod`, unwinds any bind mounts on `/usr/local/bin/echod`, and atomically restores `echod-standalone` (verifying its SHA-256 on flash).
6. Restores backed-up `run.before`, `site-dot_audio.py.before`, `duplex-dot_audio.py.before`, and `duplex.py.before` if present.
7. Clears `/run/techo5/hold`, reloads BusyBox `init`, and verifies `/proc/<pid>/exe` matches the restored standalone hash.
8. Leaves `state.json`, pairing files, Wi-Fi, and Tailscale untouched.

## 3. Automatic Rollback on Failed Upgrade

`duplex/install.sh` installs `rollback.sh` immediately after verifying the backup and registers an `EXIT` trap. If any post-backup step or verification check fails (for example, `echod` fails to restart, checksum mismatch, or `muse_name`/`dot.list` fails), the installer automatically runs `/data/rootdot/muse/rollback.sh --force /data/rootdot/muse-rollback`.

## 4. Failed First-Time Standalone Installation

If a fresh standalone installation fails before reaching a working state:

1. Use your recovery shell to remove only the `muse/run` lines from `/etc/inittab` and send `kill -HUP 1`.
2. Terminate verified `link` and `voice` PIDs from `/run/muse-*.pid`.
3. Hold and stop `echod`: `touch /run/techo5/hold && killall -TERM echod`.
4. Restore `/data/rootdot/backup/echod` to `/usr/local/bin/echod` (`chmod 755`).
5. Move `/data/rootdot/device.json` aside and remove `/usr/local/bin/hey-muse`.
6. Restore `/data/rootdot/backup/state.json` **only if no schedules or settings changed**; otherwise restore only the original `brain` and `wake` fields into the latest stopped `state.json`.
7. Remove `/run/techo5/hold`, run `sync && kill -HUP 1`, and verify audio, NTP, and schedules.
8. Keep the newest pairing files privately if you plan to retry pairing/installation.
