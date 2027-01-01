# Development & Testing

## Repository Layout

| Path | Description |
| --- | --- |
| `native/` | Pinned TECHO5 patch (`techo5.patch`), overlay Go files (HTTP adapter, durable config, timers/alarms), `LICENSE`, and `NOTICE` |
| `wake/` | Official `hey-muse` ARMv7 build script (`build-arm.sh`), Go backend (`muse.go`), C pipe runner (`runner.c`), and pinned daemon builder (`build-daemon.py`) |
| `duplex/` | Continuous-call Python bridge (`duplex.py`), Go mic/voice overlays (`mic.go`, `voice.go`), reproducible installer (`install.sh`), and unit tests |
| `standalone/` | BusyBox supervisor (`run`), rollback scripts (`rollback.sh`, `rollback-stock.sh`), `dot_runtime.py`, `dot_audio.py`, `configure.py`, `provision.sh`, tests, and archived 5-turn prototype (`LIVE.md`, `live.*`) |
| `controls/` | Five allowlisted Muse gadget command definitions (`commands/*.json`), `dot.py`, schema generator (`define.py`), tests, and archived Tailscale gateway (`gateway.go`, `install.sh`) |
| `install.sh`, `test_install.py` | Unified fresh zero-to-continuous-calls installer and its CLI/dry-run/simulated E2E tests |
| `voice.py`, `test_voice.py` | Loopback HTTP streaming voice server and tests |
| `probe.py` | USB serial console diagnostic helper (`/dev/ttyACM0`) |
| `legacy/` | Archived earlier mini-PC text/voice prototypes (`legacy/README.md`, `legacy/mini-pc.md`) — requires private sibling `../rootdot` tree |

## Running Local Tests

All tests use simulated inputs and require no live Muse account or Echo Dot.

### Python Tests

Install the pinned Meta Muse Gadget SDK (or place it in a virtualenv) and run from the repository root:

```sh
python -m unittest test_voice
python -m unittest test_install
python -m unittest discover -s controls
PYTHONPATH=standalone python -m unittest discover -s standalone
PYTHONPATH=standalone python -m unittest discover -s duplex
```

### Optional ARM BusyBox tests

On Linux with `qemu-arm-static` or `qemu-arm`, point the simulator at a trusted static ARMv7 BusyBox binary from your TECHO5 build.

```sh
MUSE_TEST_ARM_BUSYBOX=/path/to/busybox.static python -m unittest test_install.InstallEndToEndTests
```

The emulator runs the shell and selected utilities including tar, link creation and checksum verification. Tests use temporary directories and simulated SSH. Package installation, ownership, init, audio, pairing and the final duplex installer still use test doubles. This does not validate a complete ARM OS installation.

### Go Tests (TECHO5 Overlays)

After running `MUSE_DUPLEX=1 python3 wake/build-daemon.py` (which creates `local/ww/techo5` and `local/ww/duplex.json`):

```sh
(cd local/ww/techo5/echod && CGO_ENABLED=0 go test -tags dot \
  -overlay="$(realpath ../../duplex.json)" \
  ./internal/hardware/speaker ./internal/hardware/mic \
  ./internal/feature/{voice,wakeword,rootdot,alarm,timer,detect})
```

### Shell Syntax Checks

```sh
for f in standalone/run standalone/rollback.sh standalone/rollback-stock.sh standalone/provision.sh; do sh -n "$f" || exit 1; done
for f in install.sh duplex/install.sh wake/build-arm.sh; do bash -n "$f" || exit 1; done
```

## Building Variants

`wake/build-daemon.py` clones TECHO5 at commit `7fb1631b3c5760fb09edf8d9526edd33a784d856`, verifies it matches `native/techo5.patch` and `native/overlay/`, and builds into `local/ww/`:

- Standard Hey Muse (no duplex): `python3 wake/build-daemon.py` → `local/ww/echod`
- Five-turn half-duplex trial (archived): `MUSE_LIVE=1 python3 wake/build-daemon.py` → `local/ww/echod-live`
- Continuous-call (production): `MUSE_DUPLEX=1 python3 wake/build-daemon.py` → `local/ww/echod-duplex`

## Permanent vs. Temporary Testing Workflows

- **Permanent deployment (recommended):** Use `./duplex/install.sh` (see [installation.md](installation.md)). Installs directly on flash with zero bind mounts, BusyBox supervision, verified backups, and automatic rollback.
- **Temporary experiments (developers only):**
  - Keep a recovery shell open and verify no alarm/timer is ringing or imminent.
  - Temporary bind mounts (`mount -o bind /run/test/echod /usr/local/bin/echod`) live in tmpfs and disappear on reboot. **Never stack multiple bind mounts**—unmount the previous layer before mounting a new one, and clean up `/run/test` copies so `/run` tmpfs stays healthy.
  - Always check the *underlying* on-flash binary before saving rollback backups.
  - The archived 5-turn live trial lives in [standalone/LIVE.md](../standalone/LIVE.md) and is disabled in standard and continuous-call builds.

## Legacy Files

`install-voice.sh`, `controls/install.sh`, `controls/gateway.go`, and everything under `legacy/` belong to earlier mini-PC architectures and are kept only for reference. They are not used in standalone or continuous-call deployments.
