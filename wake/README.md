# Hey Muse Wake Detector (`wake/`)

Builds the official Meta Muse `hey_muse` wake-word runner (`hey-muse`) as a static ARMv7 executable and builds the patched TECHO5 `echod` daemon with the `muse` wake backend.

- `build-arm.sh` — Cross-compiles the pinned Meta Muse SDK ExecuTorch runner (`esp32/components/muse_wakeword`) statically for ARMv7 musl using Zig `0.13.0`.
- `runner.c` — Minimal stdin/stdout pipe protocol wrapper (`R` ready byte, uint16 sample count + up to 2048 signed 16-bit 16 kHz mono PCM samples, emits `0` or `1` per frame).
- `muse.go` — TECHO5 wake backend spawning `/usr/local/bin/hey-muse` as unprivileged `UID 23171`, `GID 23171` with an empty environment (`Env: []`).
- `build-daemon.py` — Clones TECHO5 at pinned commit `7fb1631b3c5760fb09edf8d9526edd33a784d856` into `local/ww/techo5`, applies `native/techo5.patch` and `native/overlay/`, and builds standard (`echod`), live (`MUSE_LIVE=1`), or continuous-call (`MUSE_DUPLEX=1`) binaries.

## Build Commands

Use the pinned Meta Muse Gadget SDK checkout at `local/sdk` (revision `04ecfc85d6fa0ace66248d7dc781fc690ac39f21`), Zig `0.13.0`, and Go `1.27.3` on `PATH`:

```sh
bash wake/build-arm.sh local/ww/arm local/sdk "$(command -v zig)"
python3 -B wake/build-daemon.py                # standard standalone echod
MUSE_DUPLEX=1 python3 -B wake/build-daemon.py  # continuous-call echod-duplex
```

Neither script deploys files to the Dot. See [docs/installation.md](../docs/installation.md) for deployment and [docs/known-issues.md](../docs/known-issues.md) for wake accuracy notes.

## Protocol & Behavior Notes

- SDK default smoothing and threshold control detection; TECHO5’s threshold slider cannot fine-tune binary `0`/`1` events from `hey-muse`.
- Pipe errors trigger automatic child restart with backoff.
- The physical Action button always remains available to start a turn manually.
