# Installation

This guide covers building and installing Muse Dot from a rooted **Echo Dot 2 (Biscuit, `RS03QR`)** running TECHO5 Dot through the first continuous call.

> **Existing Muse Dot?** Skip the fresh-install sections—they generate new credentials. Go directly to [Upgrade to persistent conversation mode](#upgrade-to-persistent-conversation-mode) or [upgrading.md](upgrading.md).

## Unified Fresh Installer

After TECHO5 is installed on the Dot (Phase 1) and pairing files are exported (Phase 5), `./install.sh` performs the rest in one command: builds the pinned artifacts, stages them, creates the Alpine chroot, switches the daemon to standalone Muse Dot, hands off to `duplex/install.sh` for permanent continuous-call operation (**half-duplex by default**; experimental full-duplex opt-in), and verifies registration, wake readiness, and local controls.

```sh
./install.sh root@dot.local --pair-dir ./muse-pair --dry-run
./install.sh root@dot.local --pair-dir ./muse-pair
```

- `--pair-dir DIR` must contain `identity.json`, `pairing.json`, and `sdk_token` from [pairing.md](pairing.md), plus `muse-ca.pem` or `ca-certificates.crt`. Use `--ca-bundle FILE` to override the CA bundle path.
- `--timezone ZONE` sets the local control timezone (default `America/New_York`); `--zig` and `--sdk` point at the Zig 0.13.0 binary and a pinned `muse-gadget-sdk` checkout; `--rebuild` forces all three artifacts to rebuild; repeatable `--ssh-opt` flags (or legacy `--ssh-opts`) are forwarded to SSH and to `duplex/install.sh`.
- It refuses any Dot that already has `/data/rootdot`; existing installs keep using `./duplex/install.sh` ([upgrading.md](upgrading.md)).
- Set `--timezone` to the Dot’s local time zone and check the build machine’s clock. The installer reads stock timers, snoozes and one-time or recurring alarms during preflight and again just before stopping `echod`. It looks one minute back and two minutes ahead. This is a precaution based on saved state. Stock TECHO5 has no live ringing API, and skipped alarms may still trigger the check. Use `--force-schedules` only after confirming the Dot is idle.
- The installer claims the maintenance hold exclusively. It stops `echod` and verifies the final state and checksums in a staging directory before publishing the entire backup at `/data/rootdot/backup/`. If that fails, the installer releases its own hold and resumes the original daemon with its live state.
- During standalone installation, a failure triggers stock rollback from the published backup. After a successful restore, the installer archives the partial installation under `/data/rootdot.aborted.<timestamp>`. Treat this directory as sensitive because it can contain pairing files.
- The final continuous-call step has its own recovery path. If it fails, check the error and verify the current state before retrying `./duplex/install.sh`. See [recovery instructions](rollback.md).

The phase-by-phase walkthrough below remains the reference for what each automated step does.

## Phase 1: Install TECHO5 Dot Firmware

Follow the upstream [TECHO5 Dot instructions](https://github.com/HuskerMinion/techo5-dot) to:

1. Verify your Echo Dot is a 2nd-generation Biscuit (`RS03QR`).
2. Save a recovery backup and verify USB recovery.
3. Install TECHO5 Dot, join Wi-Fi, verify sound and NTP clock sync, and enable root SSH.

Do not proceed until the Dot boots cleanly, syncs time (`/run/techo5/ntp-set` exists), and responds to SSH over your LAN.

## Phase 2: Preflight Check on Build Machine

Run these steps in one Bash session on your Linux build machine (with Python 3.11+, Go `1.27.3`, Zig `0.13.0`, Git, `tar`, `curl`, `unzip`, and SSH). Replace `DOT` with your Dot’s LAN hostname or Wi-Fi IP address (a DHCP reservation helps keep it stable). No Tailscale or VPN is required.

```bash
set -euo pipefail
umask 077
DOT=root@dot.local
PAIR=user@pairing-host.local
git clone https://github.com/kieran-gannon/muse-dot.git
cd muse-dot
T=$(mktemp -d)
SDK=$PWD/local/sdk
PIN=04ecfc85d6fa0ace66248d7dc781fc690ac39f21

ssh "$DOT" 'set -e
uname -m; date; df -h /data /usr/local/bin
test -x /usr/local/bin/echod
test -s /data/misc/echolocal/state.json
test -e /run/techo5/ntp-set
test ! -e /run/techo5/hold
test ! -e /data/rootdot
test ! -e /usr/local/bin/hey-muse
command -v apk
grep echod /etc/inittab
if grep -Eq ":(23170|23171):" /etc/passwd; then exit 1; fi'
```

Stop on any failed check. Existing `/data/rootdot` installations should follow [upgrading.md](upgrading.md), not fresh installation.

## Phase 3: Build & Stage Standalone Artifacts

Clone the pinned Meta Muse Gadget SDK, compile the static ARMv7 `hey-muse` binary, and build the patched `echod` daemon from the pinned TECHO5 revision (`7fb1631b3c5760fb09edf8d9526edd33a784d856`). No separate RootDot checkout is required.

```bash
git clone https://github.com/meta/muse-gadget-sdk.git "$SDK"
git -C "$SDK" checkout --detach "$PIN"
bash wake/build-arm.sh local/ww/arm "$SDK" "$(command -v zig)"
python3 wake/build-daemon.py

mkdir "$T/payload"
cp local/ww/echod local/ww/arm/hey-muse \
   standalone/{run,provision.sh,dot_audio.py,dot_runtime.py,rollback.sh} \
   voice.py controls/dot.py "$T/payload/"
cp -r controls/commands "$SDK/linux/src/musegadget" "$T/payload/"
(cd "$T/payload" && sha256sum echod hey-muse >SHA256SUMS)

ssh "$DOT" 'umask 077; mkdir -p /data/rootdot/muse /data/rootdot/stage /data/rootdot/backup'
tar -C "$T/payload" -cf - . | ssh "$DOT" 'cd /data/rootdot/stage && tar xf - && sha256sum -c SHA256SUMS'
```

If you live outside `America/New_York`, regenerate schemas with `python3 controls/define.py --timezone <IANA-Zone>` before copying and pass `MUSE_DOT_TIMEZONE=<IANA-Zone>` when running `standalone/provision.sh` (or add it as line 3 of `etc/muse-dot-controls.conf`). See [configuration.md](configuration.md#changing-the-timezone).

## Phase 4: Create the Isolated Alpine Python Environment

```bash
ssh "$DOT" 'sh -se' <<'DOTSH'
set -eu
cd /data/rootdot/muse
mkdir -p root/etc/apk/keys root/dev/shm root/tmp root/run root/var/lib/musegadget
cp /etc/apk/keys/*.pub root/etc/apk/keys/
cp /etc/resolv.conf root/etc/
printf '%s\n' \
  https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
  https://dl-cdn.alpinelinux.org/alpine/v3.24/community \
  >root/etc/apk/repositories
apk --root "$PWD/root" --initdb --no-cache --no-scripts add \
  python3 py3-cryptography py3-websockets busybox ca-certificates-bundle tzdata

s=/data/rootdot/stage
p=root/usr/lib/python3.14/site-packages
test -d "$p"
mkdir -p root/usr/local/lib/muse-dot root/etc/musegadget/commands.d
cp -r "$s/musegadget" "$p/"
cp "$s/voice.py" "$s/dot_audio.py" "$s/dot_runtime.py" "$p/"
cp "$s/dot.py" root/usr/local/lib/muse-dot/
cp "$s"/commands/*.json root/etc/musegadget/commands.d/
chown -R 0:0 "$p/musegadget" "$p/voice.py" "$p/dot_audio.py" "$p/dot_runtime.py" \
             root/etc/musegadget root/usr/local/lib/muse-dot
chmod -R a+rX "$p/musegadget" root/etc/musegadget root/usr/local/lib/muse-dot
chmod 644 "$p/voice.py" "$p/dot_audio.py" "$p/dot_runtime.py"
chmod 755 root root/usr root/usr/local root/usr/local/lib root/etc root/var root/var/lib root/run root/dev
cp "$s/run" run
cp "$s/rollback.sh" rollback.sh
chmod 700 run rollback.sh
DOTSH
```

## Phase 5: Pair Once on a Bluetooth LE Host

Follow [pairing.md](pairing.md) to pair on a dedicated, clean BLE Linux host, disable the pairing host’s service, and transfer `identity.json`, `pairing.json`, `sdk_token`, and the CA bundle (`muse-ca.pem`) to the Dot. Do not continue until those files exist on the Dot with mode `0600` owned by `23170:23170`.

## Phase 6: Switch the Daemon & Enable Standalone Supervision

Choose a quiet moment with no active calls, ringing, or imminent alarms.

```bash
ssh "$DOT" 'sh -se' <<'DOTSH'
set -eu
cd /data/rootdot/backup
cp -p /usr/local/bin/echod /etc/inittab .
mkdir -p /data/misc/echolocal/models
touch /run/techo5/hold
killall -TERM echod
sleep 5
if pidof echod >/dev/null; then exit 1; fi
cp -p /data/misc/echolocal/state.json .
DOTSH

ssh "$DOT" 'cat /data/rootdot/backup/state.json' | python3 standalone/configure.py "$T/config"
tar -C "$T/config" -cf - . | ssh "$DOT" 'cd /data/rootdot && mkdir -m 700 config && cd config && tar xf -'

ssh "$DOT" 'sh -se' <<'DOTSH'
set -eu
cd /data/rootdot
test -e /run/techo5/hold
if pidof echod >/dev/null; then exit 1; fi
mv config/device.* .
chmod 600 device.json device.token
mv config/voice.key muse/root/etc/
chown 23170:23170 muse/root/etc/voice.key
chmod 600 muse/root/etc/voice.key
sh stage/provision.sh
for f in hey-muse echod; do
  cp "stage/$f" "/usr/local/bin/$f.new"
  chmod 755 "/usr/local/bin/$f.new"
  mv "/usr/local/bin/$f.new" "/usr/local/bin/$f"
done
chmod 600 config/state.json
mv config/state.json /data/misc/echolocal/state.json
sync
rm /run/techo5/hold
kill -HUP 1
DOTSH

sleep 15
ssh "$DOT" '/data/rootdot/muse/run check'
```

Once `run check` passes, enable BusyBox init supervision for `link` and `voice`:

```bash
ssh "$DOT" 'sh -se' <<'DOTSH'
set -eu
if grep -q /data/rootdot/muse/run /etc/inittab; then exit 1; fi
touch /data/rootdot/muse/enabled
printf '\n%s\n%s\n' '::respawn:/data/rootdot/muse/run link' '::respawn:/data/rootdot/muse/run voice' >>/etc/inittab
sync
kill -HUP 1
DOTSH
sleep 10
rm -rf -- "${T:?}/config" "${T:?}/payload"
rmdir "$T"
```

Verify standalone operation (`Hey Muse`, Action button, 1-minute timer, local time) with the pairing host powered off.

## Upgrade to Persistent Conversation Mode

From the repository root on your build machine, build the continuous-call daemon, run tests, dry-run the installer, and install permanently:

```bash
MUSE_DUPLEX=1 python3 wake/build-daemon.py
(cd local/ww/techo5/echod && CGO_ENABLED=0 go test -tags dot \
  -overlay="$(realpath ../../duplex.json)" \
  ./internal/hardware/speaker ./internal/hardware/mic \
  ./internal/feature/{voice,wakeword,rootdot,alarm,timer,detect})
PYTHONPATH=standalone python3 -m unittest discover -s duplex

./duplex/install.sh "$DOT" --dry-run
./duplex/install.sh "$DOT"
```

Pass `--ssh-opts "-i /path/to/key -o UserKnownHostsFile=/path/to/known_hosts"` if using a dedicated SSH key, and optionally `--expect-base-echod <sha256>` to pin the expected baseline on-flash binary.

What `duplex/install.sh` does:
1. Checks architecture, free space (`>= 100 MB` on `/store` and `/data`), pairing files, `voice.key`, `state.json` (`hermes`/`8792`/`hey_muse`/`microphone.cancel=true`), and ringing state.
2. Backs up the **underlying on-flash** `/usr/local/bin/echod` (never a bind mount), `hey-muse`, `/etc/inittab`, `/data/rootdot/muse/run`, and Python runtime files into `/data/rootdot/muse-rollback/` with verified `SHA256SUMS`.
3. Stops any legacy `live.py` or manually launched `duplex.py`, unwinds bind mounts on `/usr/local/bin/echod`, and atomically installs `echod-duplex` on flash.
4. Syncs `standalone/dot_audio.py` and `duplex/duplex.py`, normalizes chroot code/`commands.d` ownership to `root:root`, installs `standalone/run` and `standalone/rollback.sh`, creates `/data/rootdot/muse/duplex.enabled`, and idempotently adds `::respawn:/data/rootdot/muse/run duplex` to `/etc/inittab`.
5. Reloads BusyBox `init` and verifies `echod` hash, `hey-muse`, `duplex.sock`, `/run/muse-duplex.enabled`, `muse_name`, and `dot.list`.
6. **Automatically runs `rollback.sh --force`** if any post-backup step or verification fails.

## Post-Install Verification

Power off the pairing host and confirm:

1. Saying **Hey Muse** triggers the tone and opens a continuous call.
2. Speak during a reply and check that playback continues. Wait half a second after the reply, then ask a follow-up without another wake word.
3. Saying goodbye ends the call (`remote_stop` in `/run/muse-duplex.log`).
4. Setting a 1-minute timer rings locally and stops with the Action button.
5. After a controlled `reboot`, SSH, NTP, `echod`, `hey-muse`, `link`, `voice`, and `duplex` return automatically with `0` bind mounts on `/usr/local/bin/echod`.

For problems, see [troubleshooting.md](troubleshooting.md) and [rollback.md](rollback.md).
