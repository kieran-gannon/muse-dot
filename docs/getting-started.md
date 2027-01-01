# Getting Started

Muse Dot turns a rooted 2nd-generation Amazon Echo Dot (Biscuit, `RS03QR`) running TECHO5 into a standalone Meta Muse voice assistant.

## End-to-End Journey

1. **Check hardware and firmware:** Confirm you have an Echo Dot 2 (`RS03QR`) and follow the [TECHO5 Dot](https://github.com/HuskerMinion/techo5-dot) guide to install TECHO5, configure Wi-Fi, and enable root SSH. See [hardware.md](hardware.md).
2. **Understand the architecture:** Muse Dot runs everything locally on the Dot inside an unprivileged Alpine ARMv7 `chroot`, supervised by BusyBox `init`. No mini PC, Home Link, or Tailscale is needed for normal operation. See [architecture.md](architecture.md).
3. **Build and install standalone Muse Dot:** Compile the pinned `hey-muse` wake runner and patched `echod` daemon, prepare the Alpine chroot, and install the standalone services. See [installation.md](installation.md).
4. **Pair once over Bluetooth LE:** Pair on a dedicated, clean BLE-capable Linux host and migrate pairing state to the Dot over SSH. See [pairing.md](pairing.md).
5. **Upgrade to persistent conversation mode:** Build `echod-duplex` and run `./duplex/install.sh` to install permanently on flash with BusyBox supervision, crash recovery, and verified rollback backups. See [installation.md#upgrade-to-persistent-conversation-mode](installation.md#upgrade-to-persistent-conversation-mode).
6. **Configure and verify:** Adjust timezone or wake/speaker settings if needed ([configuration.md](configuration.md)), test wake, follow-ups, timers, alarms, and a controlled reboot.

Once TECHO5 is on the Dot and the pairing files are exported, `./install.sh root@dot.local --pair-dir ./muse-pair` performs steps 3–5 in one command with half-duplex continuous calls as the default ([installation.md](installation.md#unified-fresh-installer)). For a clean stock-device acceptance run, follow [fresh-device-testing.md](fresh-device-testing.md).

## Prerequisites Checklist

- [ ] Rooted Echo Dot 2 (`RS03QR`) running TECHO5 Dot with working audio, Wi-Fi, NTP sync, and root SSH.
- [ ] Recovery image saved and USB recovery verified before modifying `/usr/local/bin/echod`.
- [ ] Linux build machine with Bash, SSH, Git, `tar`, `curl`, `unzip`, Python 3.11+, Go `1.27.3`, and Zig `0.13.0`.
- [ ] Temporary Linux host with Bluetooth LE and `sudo` access for one-time Muse pairing (may be the build machine).
- [ ] Active Meta Muse account with voice and SDK access, plus the Muse mobile app.
- [ ] Stable LAN Wi-Fi connection (internet access is required for Muse cloud voice; no Tailscale or VPN is required).

## Important Notes

- **Fresh install vs. existing working Dot:** Do not run the fresh standalone setup commands on an already-paired Muse Dot—they generate new credentials. Use [upgrading.md](upgrading.md) instead.
- **Timezone default:** The included local control commands default to `America/New_York`. Change this before deploying if you live in another timezone ([configuration.md](configuration.md)).
- **Maturity:** The reference deployment was built in stages and upgraded in place. While the scripts and clean-checkout tests pass, an end-to-end fresh install on a second Echo Dot 2 has not yet been tested.
