# Contributing

Thank you for helping improve Muse Dot.

## Before You Open a PR or Issue

**Never post secrets or private data**, including:
- `sdk_token`, `identity.json`, `pairing.json`, `rejected.json`, `error_report.json`
- `voice.key`, `device.token`, `device.json`, `muse-dot-controls.conf`, `*.key`, `*.token`, `*.pem`
- `state.json` (contains bearer keys and personal alarms/schedules)
- SSH keys, `known_hosts`, personal IP addresses, Tailscale hostnames, or account IDs
- Private audio recordings, voice transcripts, or unredacted logs

Review `git diff` before pushing and run local tests.

## Development Workflow

See [docs/development.md](docs/development.md) for full build and test commands.

1. Run Python tests from the repo root (with the pinned Muse SDK installed):
   ```sh
   python -m unittest test_voice
   python -m unittest discover -s controls
   PYTHONPATH=standalone python -m unittest discover -s standalone
   PYTHONPATH=standalone python -m unittest discover -s duplex
   ```
2. If you modify `duplex/*.go`, `native/`, `wake/`, or `standalone/live*.go`, rebuild with `MUSE_DUPLEX=1 python3 wake/build-daemon.py` and run the Go overlay tests.
3. If you modify shell scripts, run `sh -n` / `bash -n`.
4. Keep changes focused. Do not introduce unnecessary infrastructure requirements (no mandatory companion server or VPN).
5. Preserve upstream copyright headers and notices in [native/LICENSE](native/LICENSE) and [native/NOTICE](native/NOTICE).
6. For any new audio, model, or third-party asset, document its exact source and license so redistribution rights remain clear.

## Documentation Changes

- Keep instructions aligned with `docs/` rather than duplicating conflicting guides in subdirectories.
- Clearly distinguish verified behavior from unverified concerns or upstream limitations.
- Avoid committing device-specific paths, IPs, or hostnames. Use placeholders such as `dot.local` or `<dot-ip>`.
