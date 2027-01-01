# Rollback & Recovery

Muse Dot provides three rollback levels depending on what you need to undo (plus a pre-install stock TECHO5 restore for fresh installs, in section 6). Stock restore replaces scheduled alarms and timers with the pre-install snapshot unless you use `--keep-state`.

## 1. Temporarily Disable Continuous Calls (Fastest)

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

## Independent Recovery Backups

Muse Dot maintains **two separate recovery directories** on `/data` (never touching alarms, timers, Wi-Fi, Tailscale, or Muse pairing):

| Path | Mode | Contents | Purpose |
| --- | --- | --- | --- |
| `/data/rootdot/muse-rollback/` | `--standalone` *(default)* | Original on-flash `echod-standalone`, `hey-muse.before`, `inittab.before`, runtime files, `SHA256SUMS` | Roll back permanently to the stable standalone Hey Muse build. **Never overwritten during routine runtime upgrades.** |
| `/data/rootdot/muse-runtime-rollback/` | `--runtime` | Previous working continuous-call runtime files (`run.before`, `rollback.sh.before`, `site-dot_audio.py.before`, `dot_runtime.py.before`, `voice.py.before`, `duplex-dot_audio.py.before`, `duplex.py.before`, `SHA256SUMS`) | Restore the previous working continuous-call runtime without downgrading `echod` to standalone (~30 KB total; single snapshot). |

Before stopping any service or modifying any file, `rollback.sh` strictly verifies the backup directory owner (`0:0`) and permissions (no group/other access), `SHA256SUMS` syntax, absence of duplicate/unsafe/unexpected/unlisted entries, symlink refusal, file ownership (`0:0`), non-writable permissions (`& 0022 == 0`), required files for the selected mode, and SHA-256 digests of **every** listed file. `--dry-run` performs this full verification.

## 2. Roll Back Continuous Call Runtime Only (Keep `echod-duplex`)

```sh
# Preview and verify complete runtime manifest (no changes)
/data/rootdot/muse/rollback.sh --runtime --dry-run

# Restore previous working continuous-call runtime
/data/rootdot/muse/rollback.sh --runtime
```

Pass `--force` only if you need to roll back while an alarm/timer appears active or unreachable. This mode pauses `enabled` → `.enabled.upgrade-hold`, stops verified `link`/`voice`/`duplex` PIDs, atomically restores the verified runtime files, leaves `echod`, `hey-muse`, `/etc/inittab`, and `/data/rootdot/muse-rollback/` untouched, releases `enabled`, and verifies `link`/`voice`/`duplex`, `127.0.0.1:8792`, `duplex.sock`, `muse_name`, and `dot.list`.

## 3. Full Rollback to Stable Standalone `echod`

Run the on-device rollback script installed by `duplex/install.sh`:

```sh
# Preview and verify complete standalone manifest (no changes)
/data/rootdot/muse/rollback.sh --standalone --dry-run

# Perform rollback to standalone echod
/data/rootdot/muse/rollback.sh --standalone
```

(`--standalone` is the default when omitted.)

What standalone rollback does:
1. Fully verifies `/data/rootdot/muse-rollback/SHA256SUMS` and every listed file before changing anything (compatible with `v0.1.0` backups).
2. Removes `/data/rootdot/muse/duplex.enabled` and `/run/muse-duplex.enabled`, and pauses `enabled` → `.enabled.upgrade-hold`.
3. Removes only the `::respawn:/data/rootdot/muse/run duplex` line from `/etc/inittab` and sends `HUP` to PID 1.
4. Stops verified `duplex`, `voice`, and `link` PIDs.
5. Holds and stops `echod`, unwinds any bind mounts on `/usr/local/bin/echod`, and atomically restores `echod-standalone` (verifying its SHA-256 on flash).
6. Restores only verified runtime `.before` files listed in `SHA256SUMS`.
7. Clears `/run/techo5/hold`, releases `enabled`, reloads BusyBox `init`, and verifies `/proc/<pid>/exe` matches the restored standalone hash.
8. Leaves `state.json`, pairing files, Wi-Fi, and Tailscale untouched.

## 4. Automatic Rollback on Failed Upgrade

`duplex/install.sh` registers an `EXIT` trap and installs the latest `rollback.sh` only after verifying backups:
- In **`--runtime-only`** mode (or before `echod` is modified), any failure automatically runs `/data/rootdot/muse/rollback.sh --runtime --force /data/rootdot/muse-runtime-rollback`.
- In **full** mode after `echod` is modified, any failure automatically runs `/data/rootdot/muse/rollback.sh --standalone --force /data/rootdot/muse-rollback`.

## 5. Failed First-Time Standalone Installation

If a fresh standalone installation fails before reaching a working state:

1. Use your recovery shell to remove only the `muse/run` lines from `/etc/inittab` and send `kill -HUP 1`.
2. Terminate verified `link` and `voice` PIDs from `/run/muse-*.pid`.
3. Hold and stop `echod`: `touch /run/techo5/hold && killall -TERM echod`.
4. Restore `/data/rootdot/backup/echod` to `/usr/local/bin/echod` (`chmod 755`).
5. Move `/data/rootdot/device.json` aside and remove `/usr/local/bin/hey-muse`.
6. Restore `/data/rootdot/backup/state.json` **only if no schedules or settings changed**; otherwise restore only the original `brain` and `wake` fields into the latest stopped `state.json`.
7. Remove `/run/techo5/hold`, run `sync && kill -HUP 1`, and verify audio, NTP, and schedules.
8. Keep the newest pairing files privately if you plan to retry pairing/installation.

## 6. Restoring Pre-Install Stock TECHO5 (Fresh Installs)

`./install.sh` saves the stock `/usr/local/bin/echod`, `/etc/inittab`, and `/data/misc/echolocal/state.json` in `/data/rootdot/backup/` and copies `rollback-stock.sh` there. If a step fails after cutover, the installer runs it automatically and archives `/data/rootdot` as `/data/rootdot.aborted.<timestamp>`.

An existing maintenance hold blocks manual rollback. If an installation loses power or SSH, inspect `/run/techo5/hold`, `/data/rootdot/.muse-install-tx` and the backup directory before retrying. Never clear a hold owned by another operation. If the final backup was never published, the stock binaries and live state have not been replaced. The installer uses `backup.initial` and `backup.next` only for staging.

To return to stock TECHO5 manually, run the dry run first and then choose **one** restore command.

```sh
ssh root@dot.local sh /data/rootdot/backup/rollback-stock.sh --dry-run
ssh root@dot.local sh /data/rootdot/backup/rollback-stock.sh --keep-state   # preserve current schedules/settings
ssh root@dot.local sh /data/rootdot/backup/rollback-stock.sh                # also restore pre-install state.json
```

The helper verifies `SHA256SUMS`, ownership, and permissions before stopping Muse Dot services, restoring the files atomically (verifying restored `echod` SHA-256), removing `/usr/local/bin/hey-muse`, and reloading BusyBox init. Its `EXIT` trap clears `/run/techo5/hold` and signals `init` if aborted while `echod` is still safe; if `echod` restoration itself fails, it preserves the hold and backup and prints manual recovery steps. Pass `--keep-state` to keep the current `/data/misc/echolocal/state.json` instead of restoring the pre-install snapshot (avoiding silent loss of alarms or timers created after installation). It leaves `/data/rootdot` in place (chroot, rollback backups, and pairing copies); remove it once the Dot is confirmed healthy.
