# Muse Dot

Ask a rooted Echo Dot 2 (Biscuit) a question in a dedicated Muse side chat. This prototype extends an existing **RootDot** installation with the standalone Rust voice harness. Stock TECHO5 alone is insufficient.

Say **“Alexa, ask Muse, what is the capital of Iceland?”** or press Action and say **“Ask Muse, what is the capital of Iceland?”** Repeat “Ask Muse” for each turn. The chat retains context. Speech recognition must produce the prefix for the new route to run. Other requests continue through RootDot.

## Data flow

1. TECHO5 captures the utterance. RootDot's existing speech provider transcribes it.
2. The Rust extension strips the spoken prefix and posts the question to the mini PC over Tailscale with a separate bearer key.
3. The relay accepts one Dot address and forwards only text to the local [Muse Linux Device SDK](https://github.com/meta/muse-gadget-sdk/tree/04ecfc85d6fa0ace66248d7dc781fc690ac39f21/linux) socket. It waits up to 30 seconds for a complete answer in a dedicated side chat with a stable UUID.
4. RootDot sends the reply to its existing speech synthesis provider and plays the audio. Long answers are shortened for speech. A timeout does not trigger a resend. Check the Muse app before repeating an action.

The physical [Home Link](https://gadgets.muse.ai/home-link) can remain paired for local device skills. The SDK host pairs separately. Existing RootDot speech services may incur charges. The SDK service runs as root for Bluetooth and credentials. Give its command account no administrative rights. Anyone within earshot can potentially invoke connected Muse tools.

## Build and verify

Use a sibling RootDot source tree matching the November 2026 standalone harness. The private harness, its ARM toolchain and device keys are external dependencies. From this directory on Linux with Python 3.12, uv and Rust:

```sh
uv venv --python 3.12
uv pip install 'git+https://github.com/meta/muse-gadget-sdk@04ecfc85d6fa0ace66248d7dc781fc690ac39f21#subdirectory=linux'
python3 prepare.py ../rootdot/harness
cargo test --locked --manifest-path local/harness/Cargo.toml
.venv/bin/python -m unittest test_bridge
bash build-arm.sh ../rootdot
```

The test uses loopback ports 8791 and 18766, real SDK socket handling and simulated cloud responses. The ARM script expects RootDot's prepared Zig wrapper, dependency cache, QEMU and Rust ARMv7 musl target. It runs the prefix test under emulation and builds an optimized binary. It does not deploy. The original source is untouched.

For USB checks, run `python3 probe.py /dev/ttyACM0` with an idle root console. It checks interface availability without recording.

## Setup

- On a Bluetooth LE Linux host, create a dedicated unprivileged account and group named `musedot`. Install the pinned SDK from its linux directory with `bash install.sh --from "$PWD" --run-as musedot --no-bluez-config` as root. Enter the [SDK token](https://gadgets.muse.ai/settings/sdk-tokens) at the hidden prompt. Enable community devices in Muse developer mode and pair the advertised gadget. To reopen the pairing window, run `musegadget pair` as root.
- Use a trusted private staging directory with `bridge.py` and `install-relay.sh`. Generate a separate key once with `(umask 077 && openssl rand -hex 32 > relay.key)`. As root run `bash install-relay.sh HOST_TAILSCALE_IP DOT_TAILSCALE_IP`. The dynamic systemd user has access to the SDK socket. Use Tailscale policy to restrict TCP 8791 to the Dot. The relay uses HTTP inside Tailscale.
- Place `muse.conf` in the configured RootDot state directory, mode 0600. Line one is the host Tailscale IPv4 address and line two is the relay key. Never put the SDK token on the Dot.
- Back up the existing voice binary and check that no turn is active. Use the RootDot binary update procedure with the ARM release build, preserving config and native schedules. Check voice health, then try a harmless question. For rollback restore the prior binary and restart only the voice harness.

Keep credentials, logs, recordings and deployment files out of Git.
