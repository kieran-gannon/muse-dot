# Upgrading

## Upgrading to v0.2.0

For a permanent v0.1.1 installation with continuous calls, use a clean checkout of v0.2.0 and the same build tools as the [installation guide](installation.md). Replace `root@dot.local` with your Dot’s SSH destination. Wait until calls and alarms are idle.

To install both the new half-duplex default and the native echo changes, follow the build and install commands in the next section. Rebuild even if you already have an older `echod-duplex` binary.

If you only want the half-duplex default, keep your current daemon and run these commands instead.

```sh
./duplex/install.sh root@dot.local --runtime-only --dry-run
./duplex/install.sh root@dot.local --runtime-only
```

Check that a follow-up works after the reply finishes. See [conversation mode](configuration.md#conversation-mode) to enable spoken interruptions again.

## Upgrading from Standalone Hey Muse to Continuous Calls

If you already have a working standalone Muse Dot (with `hey_muse`, `brain.llm=http://127.0.0.1:8792`, `microphone.cancel=true`, and paired Muse credentials), **do not** rerun the fresh-install credential generation steps.

Instead, build `echod-duplex` and run the upgrade installer:

```sh
MUSE_DUPLEX=1 python3 wake/build-daemon.py
./duplex/install.sh root@dot.local --dry-run
./duplex/install.sh root@dot.local
```

Optional flags:
- `--expect-base-echod <sha256>`: fail before modifying the Dot if the underlying on-flash `echod` does not match this hash.
- `--ssh-opts "..."`: pass custom SSH flags (e.g., dedicated key and `UserKnownHostsFile`).
- `--force`: skip the ringing-alarm preflight check (only use if you are intentionally recovering).

The installer preserves `state.json` (schedules, alarms, volume, wake, brain), Muse pairing (`identity.json`, `pairing.json`, `sdk_token`), Wi-Fi, and Tailscale (if installed).

## Upgrading from Temporary Bind-Mounted Duplex Trials

`duplex/install.sh` handles Dots running stacked tmpfs bind mounts over `/usr/local/bin/echod`:

- Preflight inspects the **real underlying on-flash binary** via a temporary bind mount of `/` so an experimental binary is never accidentally saved as `echod-standalone`.
- Backups are verified with `SHA256SUMS` before any mutation.
- All stacked bind mounts on `/usr/local/bin/echod` are unwound before installing `echod-duplex` atomically on flash.
- Legacy `/run/muse-{live,duplex,boost,top,quiet2}` staging copies are cleaned up.
- Running legacy `live.py` is stopped (leaving `/opt/muse-live/` archived on disk).

## Updating Pinned Upstream Revisions

This release pins:
- **TECHO5:** `7fb1631b3c5760fb09edf8d9526edd33a784d856`
- **Meta Muse Gadget SDK:** `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`
- **Alpine packages (chroot):** `v3.24`
- **Build tools:** Go `1.27.3`, Zig `0.13.0`

Before bumping any pinned revision:
1. Check `native/techo5.patch` and all overlay transforms in `wake/build-daemon.py` for conflicts.
2. Run all Go and Python unit tests ([development.md](development.md)).
3. Refresh `local/ww/arm/hey-muse` if the SDK’s `linux/wakeword/` or ExecuTorch runner changed.
4. Keep `/data/rootdot/muse-rollback/` intact until the new build is verified across a controlled reboot.
5. Refresh `/data/rootdot/muse/root/etc/muse-ca.pem` periodically using `./standalone/refresh-ca.sh` (see [pairing.md](pairing.md#ca-certificate-lifecycle--refresh)).

## Upgrading from `v0.1.0` to `v0.1.1` (Runtime-Only, Recommended)

`v0.1.1` changes only shell scripts and Python runtime code—**no `echod` or `hey-muse` rebuild and no reboot are required**. For an existing `v0.1.0` installation with continuous calls enabled:

```sh
./duplex/install.sh root@dot.local --runtime-only --dry-run
./duplex/install.sh root@dot.local --runtime-only
```

Use repeatable `--ssh-opt` flags if your SSH key path contains spaces (e.g., `--ssh-opt -i --ssh-opt /path/to/key`).

Some early backups kept the build machine's ownership on Python files. The installer rejects these before restarting services. Verify the affected files against trusted originals and the backup manifest before correcting their ownership to root. Never regenerate checksums to bypass a failed check.

What `--runtime-only` does:
1. Validates all sensitive file ownership/permissions, non-symlink status, `state.json`, free space (`>= 20 MB`), on-flash `echod` (0 bind mounts), and no ringing alarm/timer (passing `device.token` over `stdin`).
2. Leaves `/data/rootdot/muse-rollback/` (original standalone backup), `echod`, `hey-muse`, and `/etc/inittab` **completely untouched** and verifies `/data/rootdot/muse-rollback/SHA256SUMS` remains valid.
3. Captures a complete, checksum-verified snapshot of the currently working continuous-call runtime into `/data/rootdot/muse-runtime-rollback/` (`0700`, `0:0`, ~30 KB) and validates it with `rollback.sh --runtime --dry-run` before mutating anything.
4. Atomically pauses `enabled` → `.enabled.upgrade-hold`, installs the new supervisor before stopping verified `link`, `voice`, and `duplex` processes, replaces the Python files individually, clears stale backoff files, and releases `.enabled.upgrade-hold` → `enabled`.
5. Waits for BusyBox `init` to respawn **new** PIDs for all three services and verifies:
   - `MUSE_LOG_MAX_BYTES=262144` in `/proc/<pid>/environ` for `link`, `voice`, and `duplex`.
   - `127.0.0.1:8792` listening, `duplex.sock` and `musegadget.sock` present, `/run/muse-duplex.enabled` present.
   - `muse_name` and `dot.list` succeed.
   - Standalone backup (`/data/rootdot/muse-rollback/`) still passes `rollback.sh --standalone --dry-run`.
6. Automatically runs `/data/rootdot/muse/rollback.sh --runtime --force /data/rootdot/muse-runtime-rollback` if any post-backup step or verification check fails.
7. Optionally refresh `muse-ca.pem` with `./standalone/refresh-ca.sh root@dot.local`.

## TECHO5 Firmware Updates

A TECHO5 OS/slot update can replace `/usr/local/bin/echod` and `/etc/inittab`. After any firmware update, confirm `/usr/local/bin/echod`, `/usr/local/bin/hey-muse`, and the `/etc/inittab` lines for `link`, `voice`, and `duplex` are still present—or re-run `./duplex/install.sh` once verified.
