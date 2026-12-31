# Standalone Runtime (`standalone/`)

This directory holds the on-device Python runtime, BusyBox `init` supervisor, provisioning helpers, and rollback script used inside `/data/rootdot/muse`.

- `run` — Foreground BusyBox `init` supervisor for `link`, `voice`, `duplex`, and `check` (progressive crash backoff `2s -> 30s`, 256 KB log rotation in `/run`, `resolv.conf` refresh, `/run/muse-duplex.enabled` sync).
- `rollback.sh` — Verified rollback script restoring the backed-up underlying on-flash standalone `echod` and runtime files without touching schedules, pairing, Wi-Fi, or Tailscale.
- `dot_runtime.py` — Drops privileges to `UID 23170`, `GID 23170`, group `3003` (`inet`), enforces the five-command `DotOnly` allowlist, and dispatches `check`, `link`, and `voice`.
- `dot_audio.py` — Loopback HTTP streaming voice backend (`127.0.0.1:8792`) and shared `connected()` Muse link context manager.
- `configure.py` — Generates fresh-install `state.json`, `device.json`, `device.token`, and `voice.key` in a private staging directory.
- `provision.sh` — Creates chroot device nodes, `muse` account (`23170`), and `etc/muse-dot-controls.conf`.
- `LIVE.md`, `live.go`, `live.py`, `live_settings.go`, `live_test.go`, `test_live.py` — Archived five-turn half-duplex prototype (disabled in standard and continuous-call deployments).
- `test_runtime.py`, `test_configure.py` — Unit tests.

## Documentation

- **Fresh install:** [docs/installation.md](../docs/installation.md)
- **Architecture & memory usage:** [docs/architecture.md](../docs/architecture.md)
- **Configuration & `init` entries:** [docs/configuration.md](../docs/configuration.md)
- **Rollback:** [docs/rollback.md](../docs/rollback.md)
- **Troubleshooting:** [docs/troubleshooting.md](../docs/troubleshooting.md)
