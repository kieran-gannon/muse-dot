# Architecture

Muse Dot runs entirely on the Echo Dot 2 without a companion mini PC. It combines a lightly patched TECHO5 `echod` daemon, the official Muse `hey-muse` wake-word binary, and three small Python services inside an isolated Alpine ARMv7 `chroot`.

## High-Level Diagram

```mermaid
flowchart TB
    INIT["BusyBox init (PID 1)"]
    INIT -->|respawn| ECHOD["echod (root, TECHO5 + adapter + duplex)"]
    INIT -->|respawn| LINK["muse/run link (UID 23170)"]
    INIT -->|respawn| VOICE["muse/run voice (UID 23170)"]
    INIT -->|respawn| DUPLEX["muse/run duplex (UID 23170)"]
    INIT -.->|"optional, external"| TS["tailscaled"]

    ECHOD -->|"stdin/stdout pipe"| WW["hey-muse (UID 23171)"]
    ECHOD <-->|"duplex.sock (AF_UNIX)"| DUPLEX
    ECHOD <-->|"HTTP 127.0.0.1:8792 (Bearer)"| VOICE
    LINK -->|"HTTP 127.0.0.1:8765 (Bearer)"| ECHOD

    DUPLEX <-->|"TLS / Noise"| CLOUD["Meta Muse Cloud"]
    VOICE <-->|"TLS / Noise"| CLOUD
    LINK <-->|"TLS / Noise"| CLOUD
```

## Components & Responsibilities

| Component | User / Privilege | Location | Purpose |
| --- | --- | --- | --- |
| `echod` | `root` | `/usr/local/bin/echod` | Hardware I/O (7-mic array, AEC, speaker, LED ring, buttons), local schedule/volume HTTP API (`127.0.0.1:8765`), wake integration, continuous-call client, and standard voice fallback client |
| `hey-muse` | `23171:23171` | `/usr/local/bin/hey-muse` | Static ARMv7 build of Meta Muse SDK’s ExecuTorch `hey_muse` wake-word runner; reads 16 kHz PCM on stdin, emits `R` (ready) and `0`/`1` per frame on stdout |
| `dot_runtime link` | `23170:23170`, grp `3003` | `/data/rootdot/muse/root` | Persistent Muse gadget link registering the five allowlisted `dot.*` commands; rejects shell/file commands |
| `dot_runtime voice` | `23170:23170`, grp `3003` | `/data/rootdot/muse/root` | Standard turn-by-turn HTTP voice fallback on `127.0.0.1:8792` (used when duplex is disabled or unavailable) |
| `duplex.py` | `23170:23170`, grp `3003` | `/data/rootdot/muse/root/opt/muse-duplex/` | Continuous-call Unix socket server (`/run/musegadget/duplex.sock`) managing one continuous Muse `VoiceCall` per wake |

Group `3003` (`inet`) is required by the Android-derived `3.18.19-bt` kernel for non-root network sockets.

## Continuous Call Audio Pipeline

```mermaid
sequenceDiagram
    participant U as User
    participant M as 7-Mic + AEC + Filter
    participant W as hey-muse
    participant E as echod
    participant D as duplex.py
    participant C as Meta Muse Cloud

    U->>M: "Hey Muse"
    M->>W: 16 kHz mono PCM frames
    W-->>E: 1 (wake trigger)
    E->>E: Play activation tone & claim speaker/mic
    E->>D: Connect AF_UNIX duplex.sock
    D->>C: Open VoiceCall (half_duplex=True, realtime_input=True)
    loop Continuous call
        M->>E: Filtered 16 kHz PCM (320 samples / 20 ms)
        E->>D: Stream PCM (speech gate + 80 ms lookback)
        D->>C: Resample to 24 kHz PCM
        C-->>D: 24 kHz reply audio / flush events
        D-->>E: Length-prefixed PCM or 0xffffffff (interrupt) / 0 (end)
        E->>E: Resample + Louder compressor + top curve (step > 16)
    end
```

### Key Audio Details

- **Echo cancellation & background filtering:**
  - Uses TECHO5’s built-in acoustic echo canceller on the 7-microphone mix with hardware speaker reference.
  - A pre-leveler tap (`duplex/mic.go`) compares residual signal against microphone input and speaker reference, pausing filter adaptation during likely overlapping speech to avoid corrupting the echo estimate.
  - A post-leveler speech gate (`duplex/voice.go`) tracks recent foreground speech RMS, requires sustained onset during playback, and retains an 80 ms lookback so initial consonants are preserved.
- **Framing:**
  - Mic → `duplex.py`: raw 16 kHz mono PCM16LE (320 samples / 20 ms per frame). Python pairs two blocks (1280 bytes) and upsamples to 24 kHz.
  - `duplex.py` → `echod`: big-endian `uint32` length header followed by up to 1920 bytes of 24 kHz PCM16LE. `0` ends playback after queued audio finishes; `0xffffffff` discards queued audio on live interruption (cleanup flushes after a normal end are ignored so final words are not clipped).
- **Latency hints:** `duplex.py` reports 150 ms output latency and 80 ms input latency to the SDK.
- **Call timeouts:** 6 s initial speech timeout, 20 s idle timeout, 30 min maximum call duration.
- **Speaker enhancement:** During isolated continuous-call Muse playback (no overlays, ringing, or mixed beds), `echod` applies TECHO5’s peak-limited `media.Louder` compressor (up to +8 dB lift) and a louder internal speaker curve above volume step 16 (reaching +8 dB limiter input at step 30).
- **Fallback:** If `/run/muse-duplex.enabled` is absent, `microphone.cancel` is false, or the Unix dial times out (100 ms), `echod` falls back to standard single-turn requests on `127.0.0.1:8792`.

## Supervision & Crash Recovery

`/data/rootdot/muse/run` is invoked directly by BusyBox `init` as `::respawn:` entries (no `setsid`, no background daemons) so `init` tracks each exact PID:

- Waits for `/data/rootdot/muse/enabled` and `/run/techo5/ntp-set` before starting.
- `duplex` additionally waits for `/data/rootdot/muse/duplex.enabled` and syncs `/run/muse-duplex.enabled`.
- Applies progressive crash-loop backoff (`2s → 4s → 8s → 16s → 30s`) when a service restarts within 60 seconds of its last start.
- Appends logs to `/run/muse-{link,voice,duplex}.log` (rotated to `.1` at 256 KB on startup) and sets `MUSE_LOG_MAX_BYTES=262144` so `dot_runtime.BoundedLogWriter` caps Python `stdout`/`stderr` in place while retaining the most recent tail (zero extra processes). Rare direct C-level writes to `fd 2` bypass the Python wrapper and are covered by startup rotation.
- `duplex.py` acquires an `flock` lock on `/run/musegadget/duplex.lock` so a second instance can never unlink an active `duplex.sock`. Python 3.14’s `asyncio.start_unix_server` automatically cleans up stale socket files left behind by hard crashes.

## Measured Memory Footprint (Post-Reboot)

| Process | Resident Memory (`VmRSS`) |
| --- | --- |
| `echod` | ~21.9 MB |
| `hey-muse` | ~0.2 MB |
| `dot_runtime link` | ~23.6 MB |
| `dot_runtime voice` | ~21.1 MB |
| `duplex.py` | ~18.3 MB |
| `tailscaled` *(optional)* | ~24.6 MB |
| **System total available** | **~383 MB / 481 MB** |
