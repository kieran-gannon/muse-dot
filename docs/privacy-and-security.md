# Privacy & Security

## Data Flow & Privacy

- **Local wake detection:** Audio is processed continuously on-device by `hey-muse` (`UID 23171`). Raw microphone audio is not sent to the cloud while idle.
- **Active voice sessions:** Once triggered by “Hey Muse” (or the Action button), speech streams over TLS / Noise to Meta Muse’s cloud. A false wake (such as “Hey news”) can send unintended room speech to Muse.
- **Open microphone.** The default half-duplex mode captures audio locally throughout a call. The SDK discards input during audible playback and a short settling period. In experimental full-duplex mode, the LED ring stays in the listening state and room speech (including background conversations and residual echo) may reach Muse until the call ends (6 s initial speech timeout, 20 s idle timeout, 30 min max).
- **Zero local audio/transcript storage:** Neither `duplex.py` nor `dot_runtime` writes raw room audio or transcripts to disk. Logs record only lifecycle events and aggregate frame/gate counts.
- **Physical mute switch:** Hardware/TECHO5 mute stops duplex capture immediately.
- **Session takeover:** Opening a Muse voice call on the Dot can replace an active Muse call on your phone.

## Sandboxing & Least Privilege

- **Isolated Alpine `chroot`:** Python `link`, `voice`, and `duplex` run inside `/data/rootdot/muse/root` and immediately drop to `UID 23170`, `GID 23170`, supplementary group `3003` (`inet` only).
- **Unprivileged wake runner:** `hey-muse` runs as `UID 23171`, `GID 23171` with an empty environment (`Env: []`) and communicates only over stdin/stdout pipes.
- **Restricted command executor:** `dot_runtime.controls()` overrides the SDK executor (`DotOnly`) to expose strictly five commands: `dot.alarm`, `dot.timer`, `dot.list`, `dot.cancel`, `dot.volume`. Arbitrary shell commands (`system.run`) and file access (`file.read`, `file.write`) are rejected.
- **Private IPC:**
  - `duplex.sock` (`0700` dir, `0700` socket) verifies `SO_PEERCRED` UID `0` (root `echod` only).
  - Fallback HTTP voice (`127.0.0.1:8792`) and local scheduler (`127.0.0.1:8765`) bind only to loopback and require separate 64-char random bearer tokens.
- **Pairing host isolation:** Initial upstream SDK pairing exposes shell execution under its service account before Muse Dot’s `DotOnly` executor runs. Always pair on a dedicated, clean BLE host using a non-admin account (`musepair`) and delete exported files after migrating ([pairing.md](pairing.md)).
- **Code ownership:** Code and command schemas inside the chroot are owned by `root:root` (`0644`/`0755`), preventing the unprivileged service user from modifying its own code or allowlist.
- **TLS verification:** Certificate verification remains enabled using `/etc/muse-ca.pem`.

## Threat Model & Limitations

- **Physical / vocal access:** Anyone who can speak within earshot of the Dot can ask Muse questions or invoke the five local controls (alarms, timers, volume). There is no speaker identification.
- **Account access:** Anyone with access to the paired Muse account can invoke the five local Dot commands remotely.
- **Unencrypted loopback:** Localhost ports `8765` and `8792` use authenticated HTTP on `127.0.0.1`. External LAN devices cannot reach them directly.
- **Network administration:** Use key-based SSH over your local LAN. Disable password login. Tailscale is optional and outside the voice path.
- **CA bundle hygiene:** `muse-ca.pem` is copied from a maintained Linux CA bundle and does not auto-update on the Dot. Periodically refresh it using `./standalone/refresh-ca.sh` ([pairing.md](pairing.md#ca-certificate-lifecycle--refresh)), which validates the bundle, backs up the previous file, replaces it atomically, and keeps TLS verification enabled.
- **Bounded runtime logs:** `link`, `voice`, and `duplex` wrap Python `stdout`/`stderr` in `BoundedLogWriter` (`MUSE_LOG_MAX_BYTES=262144`) alongside startup `.1` rotation in `standalone/run`, capping Python log growth in `/run` tmpfs at ~512 KB per service (~1.5 MB total) without spawning extra processes.

## Secret Hygiene

Never commit, paste into issues, or share:

- `sdk_token`, `identity.json`, `pairing.json`, `rejected.json`, `error_report.json`
- `voice.key`, `device.token`, `device.json`, `muse-dot-controls.conf`, `*.key`, `*.token`, `*.pem`
- `state.json` (contains `brain.key` and personal alarms/settings)
- SSH keys, `known_hosts`, Tailscale state, device IPs/hostnames
- Private audio recordings, transcripts, or unredacted diagnostic logs

Report security vulnerabilities following [SECURITY.md](../SECURITY.md).
