# Upgrading

## Upgrading from Standalone Hey Muse to Full-Duplex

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

## Upgrading from `v0.1.0` to `v0.1.1` (Security & Reliability)

`v0.1.1` changes only shell scripts and Python runtime code—**no `echod` or `hey-muse` rebuild and no reboot are required**. On an existing `v0.1.0` permanent full-duplex Dot:

1. Back up `/data/rootdot/muse/run`, `/data/rootdot/muse/rollback.sh`, `site-packages/dot_runtime.py`, and `opt/muse-duplex/duplex.py` into `/data/rootdot/muse-rollback/` (or run `./duplex/install.sh "$DOT"` which preserves the original `echod-standalone` backup).
2. Deploy the updated `standalone/run`, `standalone/rollback.sh`, `standalone/dot_runtime.py`, and `duplex/duplex.py` atomically with original owners/modes (`0700` for `run`/`rollback.sh`, `0644` `0:0` for Python files).
3. Terminate the verified `link`, `voice`, and `duplex` PIDs one by one so BusyBox `init` respawns them with `MUSE_LOG_MAX_BYTES=262144` and `BoundedLogWriter` active.
4. Confirm `muse_name`, `dot.list`, `duplex ready`, and `127.0.0.1:8792`.
5. Optionally refresh `muse-ca.pem` with `./standalone/refresh-ca.sh "$DOT"`.

## TECHO5 Firmware Updates

A TECHO5 OS/slot update can replace `/usr/local/bin/echod` and `/etc/inittab`. After any firmware update, confirm `/usr/local/bin/echod`, `/usr/local/bin/hey-muse`, and the `/etc/inittab` lines for `link`, `voice`, and `duplex` are still present—or re-run `./duplex/install.sh` once verified.
