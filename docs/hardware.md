# Hardware & Firmware Requirements

## Supported Target Device

| Component | Verified Specification |
| --- | --- |
| Device | Amazon Echo Dot (2nd Generation, codename **Biscuit**) |
| Model number | `RS03QR` |
| Architecture | ARMv7 (`armv7l`, Cortex-A7) |
| Memory | ~481 MiB RAM (no swap) |
| Storage | `/store` (rootfs slot, ~756 MB ext4), `/data` (userdata, ~1.2 GB ext4) |
| Kernel | `3.18.19-bt` (TECHO5 Dot) |
| Init system | BusyBox `init` (`/bin/busybox.static init`) |
| Firmware | [TECHO5 Dot](https://github.com/HuskerMinion/techo5-dot) (pinned source revision `7fb1631b3c5760fb09edf8d9526edd33a784d856`) |
| Runtime packages | Alpine Linux `v3.24` (inside isolated chroot: Python `3.14.11`, `py3-cryptography`, `py3-websockets`, `busybox`, `ca-certificates-bundle`, `tzdata`) |

Stock Amazon Alexa firmware cannot run Muse Dot. Other Echo models (Echo Dot 1/3/4/5, Echo Show, Echo Spot) are untested and outside the scope of this release.

## Disk & Memory Budget

Measured on the verified permanent full-duplex deployment after a clean reboot:

| Resource | Measured Usage |
| --- | --- |
| `/store` (rootfs slot) | ~114 MB used / ~618 MB free (16%) |
| `/data` (userdata, incl. rollback backup) | ~481 MB used / ~727 MB free (40%) |
| `/run` (tmpfs) | ~120 KB used / ~240 MB free (0%) |
| Available RAM | ~383 MB / ~481 MB |

Allow at least **100 MB free** on both `/store` and `/data` before upgrading (enforced by `duplex/install.sh`). A fresh install with Alpine Python packages, `echod-duplex`, `hey-muse`, and rollback backups needs roughly 150–200 MB of free space on `/data` and ~40 MB on `/store`.

## Build Machine Requirements

Use a Linux build machine (x86-64 or ARM64) with:

- Bash, SSH, Git, `tar`, `curl`, `unzip`
- Python 3.11+ (tested with Python 3.12 and 3.14)
- Go `1.27.3` (must match TECHO5’s `echod/go.mod` requirement `go 1.27.0`)
- Zig `0.13.0` (cross-compiles the static ARMv7 `hey-muse` wake-word binary against musl)

## Temporary Pairing Host

One-time Muse gadget pairing requires a **clean, dedicated Linux host with Bluetooth LE** and `sudo` access. This can be the same machine as the build host if it has BLE. It is not used after pairing files are transferred to the Dot. See [pairing.md](pairing.md) for security precautions.

## Network & Optional Equipment

- **Wi-Fi with internet access:** Required for NTP clock sync and Muse cloud voice calls.
- **Local SSH:** Use the Dot’s LAN hostname (`dot.local`) or IP address from your router (a DHCP reservation is convenient).
- **Optional — Tailscale:** Not required and not installed by Muse Dot. Useful only if you want remote SSH administration outside your LAN.
- **Optional — Meta Home Link:** Not required for Muse Dot’s voice path or local Dot controls. If you already own one, it can remain paired separately for other skills.
- **Optional — USB serial cable:** Useful during initial TECHO5 setup and recovery ([probe.py](../probe.py) works on an idle `/dev/ttyACM0` root console).
