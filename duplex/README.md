# Continuous Voice Bridge (`duplex/`)

The Echo Dot 2 (Biscuit, `RS03QR`) uses half-duplex by default. Wait about half a second after Muse finishes, then speak again. See [conversation mode](../docs/configuration.md#conversation-mode) to opt into experimental full-duplex.

- `duplex.py` — Private `AF_UNIX` server (`/run/musegadget/duplex.sock`, `SO_PEERCRED` UID `0`, `flock` single-instance lock on `/run/musegadget/duplex.lock`) running one continuous Muse `VoiceCall` per wake.
- `mic.go` — Pre-leveler residual tap pausing AEC adaptation on likely overlapping speech.
- `voice.go` — Continuous-call TECHO5 voice handler, post-leveler speech gate (80 ms lookback), compressor (`media.Louder`), and isolated top-end speaker curve hook.
- `install.sh` — Reproducible upgrade installer with preflight checks, underlying on-flash backup verification, BusyBox `init` supervision, and automatic rollback on failure.
- `mic_test.go`, `voice_test.go`, `test_duplex.py` — Unit tests.

## Documentation

- **Install / upgrade:** [docs/installation.md](../docs/installation.md) and [docs/upgrading.md](../docs/upgrading.md)
- **Architecture & audio framing:** [docs/architecture.md](../docs/architecture.md)
- **Configuration & toggling:** [docs/configuration.md](../docs/configuration.md)
- **Known limitations:** [docs/known-issues.md](../docs/known-issues.md)
- **Rollback & recovery:** [docs/rollback.md](../docs/rollback.md)

## Quick Build & Test

```sh
MUSE_DUPLEX=1 python3 wake/build-daemon.py
(cd local/ww/techo5/echod && CGO_ENABLED=0 go test -tags dot \
  -overlay="$(realpath ../../duplex.json)" \
  ./internal/hardware/speaker ./internal/hardware/mic \
  ./internal/feature/{voice,wakeword,rootdot,alarm,timer,detect})
PYTHONPATH=standalone python3 -m unittest discover -s duplex
./duplex/install.sh root@dot.local --dry-run
./duplex/install.sh root@dot.local
```

Works over local Wi-Fi SSH without Tailscale. Use `--ssh-opts` for custom SSH keys and `--expect-base-echod <sha256>` to pin the baseline on-flash binary before backing it up.
