# Pairing Muse

Muse gadget pairing uses Bluetooth LE once to link the Echo Dot’s identity to your Meta Muse account. Because the Dot’s `3.18.19-bt` kernel environment is not used for BLE gadget pairing, pairing is performed on a temporary Linux host with Bluetooth LE and then migrated securely to the Dot.

> **Security warning:** Use a **dedicated, clean pairing host** and a non-admin service account (`musepair`) with no personal files. During initial upstream SDK pairing, the SDK exposes shell execution under that service account before Muse Dot’s restricted executor takes over. Never commit or share pairing files or tokens.

## 1. Pair on the Temporary BLE Host

Replace `PAIR` with your SSH target on the pairing host (must have `sudo` and working Bluetooth LE). Generate a fresh SDK token from [Muse Gadgets](https://gadgets.muse.ai) and enter it only at the hidden interactive prompt.

```bash
ssh -t "$PAIR" 'set -e
sudo useradd -m -s /bin/bash musepair
git clone https://github.com/meta/muse-gadget-sdk.git muse-pair-sdk
cd muse-pair-sdk
git checkout --detach 04ecfc85d6fa0ace66248d7dc781fc690ac39f21
cd linux
bash install.sh --from . --run-as musepair
sudo musegadget info'
```

In the Muse mobile app, open **Settings → Devices → Add Device** near the pairing host and confirm the gadget pairs. If the pairing window expires, reopen it with `sudo musegadget pair`.

For upstream Bluetooth/headless requirements, see the [Meta Muse SDK headless guide](https://github.com/meta/muse-gadget-sdk/blob/04ecfc85d6fa0ace66248d7dc781fc690ac39f21/linux/docs/raspberry-pi-2-headless.md).

## 2. Disable the Host Service & Migrate Identity

**Never run the same Muse identity on two devices at once.** Disable and stop `musegadget` on the pairing host before transferring credentials:

```bash
ssh -t "$PAIR" 'set -e; umask 077; mkdir ~/muse-export
sudo systemctl disable --now musegadget
sudo sh -ec "cd /var/lib/musegadget; test ! -e rejected.json; tar -cf - identity.json pairing.json sdk_token" > ~/muse-export/pair.tar'

ssh "$PAIR" 'cat ~/muse-export/pair.tar' | ssh "$DOT" 'set -e
cd /data/rootdot/muse/root/var/lib/musegadget
tar xf - identity.json pairing.json sdk_token
chmod 600 identity.json pairing.json sdk_token
chown 23170:23170 identity.json pairing.json sdk_token'

ssh "$PAIR" 'rm ~/muse-export/pair.tar && rmdir ~/muse-export'
```

Also copy the pairing host’s maintained CA certificate bundle into the Dot’s chroot:

```bash
ssh "$PAIR" 'cat /etc/ssl/certs/ca-certificates.crt' | ssh "$DOT" 'cd /data/rootdot/muse/root/etc && cat >muse-ca.pem && chmod 644 muse-ca.pem'
```

Keep TLS verification enabled. If TLS fails on the Dot later, verify NTP time sync first (`/run/techo5/ntp-set`), then refresh `muse-ca.pem`.

## CA Certificate Lifecycle & Refresh

`/data/rootdot/muse/root/etc/muse-ca.pem` is a static copy of a system CA bundle and does **not** update automatically on the Dot. Over time, root certificates expire or are retired (for example, the SDK may log a non-fatal warning if retired `emSign` roots remain in an older bundle).

Refresh it periodically (for example, every 6–12 months or after major CA bundle updates on your build machine) using [refresh-ca.sh](../standalone/refresh-ca.sh):

```bash
# Validate your local CA bundle (checks PEM syntax, CERT_REQUIRED, cert count, and live TLS)
./standalone/refresh-ca.sh --validate-only

# Preview current remote hash/permissions without changing the Dot
./standalone/refresh-ca.sh root@dot.local --dry-run

# Atomically replace muse-ca.pem and verify via /data/rootdot/muse/run check
./standalone/refresh-ca.sh root@dot.local
```

Use repeatable `--ssh-opt` flags if your SSH key path contains spaces. On failure, `refresh-ca.sh` automatically restores `/data/rootdot/muse-rollback/muse-ca.pem.before`. After a successful refresh, restart `link`, `voice`, and `duplex` when idle so long-running processes load the new bundle. Never disable TLS verification.

## 3. Verify Registration on the Dot

After starting the `link` service:

```bash
ssh "$DOT" 'chroot /data/rootdot/muse/root /usr/bin/python3 -IB -c "
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5)
s.connect(\"/run/musegadget/musegadget.sock\")
s.sendall(json.dumps(dict(op=\"muse_name\")).encode() + b\"\n\")
print(json.loads(s.makefile().readline()))
"'
```

Expect `{'ok': True, 'muse_name': '<your-muse-name>'}`.

## 4. Clean Up the Pairing Host

Once the Dot is verified across a reboot, remove the stale exported credentials and disable/remove the temporary `musepair` service account so old tokens are not left behind. Note that token refreshes happen on the Dot (`pairing.json` updates in place), so any backup left on the pairing host quickly becomes stale.

## Multiple Devices / Re-Pairing

Each Echo Dot needs its own Muse gadget identity and pairing. If a pairing is rejected (`rejected.json` appears in `var/lib/musegadget/`), re-pair from scratch and migrate the fresh files. Do not copy `pairing.json` between two simultaneously running Dots.
