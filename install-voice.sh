#!/bin/bash
set -eu
host=$1
dot=$2
for addr in "$host" "$dot"; do [[ $addr =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2; done
test -s /etc/muse-dot.key
test -s /var/lib/musegadget/pairing.json
test -s /var/lib/musegadget/identity.json
install -m 755 voice.py /usr/local/bin/muse-dot-voice
cat >/etc/systemd/system/muse-voice.service <<UNIT
[Unit]
Description=Native Muse voice for one TECHO5 satellite
After=tailscaled.service musegadget.service
Wants=tailscaled.service musegadget.service
StartLimitIntervalSec=0

[Service]
DynamicUser=yes
LoadCredential=key:/etc/muse-dot.key
LoadCredential=pairing.json:/var/lib/musegadget/pairing.json
LoadCredential=identity.json:/var/lib/musegadget/identity.json
ExecStart=/opt/musegadget/venv/bin/python -I /usr/local/bin/muse-dot-voice $host $dot
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
PrivateDevices=yes
TemporaryFileSystem=/dev/shm:size=16M,mode=1777
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
cat >/etc/systemd/system/muse-refresh.path <<'UNIT'
[Path]
PathChanged=/var/lib/musegadget/pairing.json
[Install]
WantedBy=multi-user.target
UNIT
cat >/etc/systemd/system/muse-refresh.service <<'UNIT'
[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl restart muse-voice.service
UNIT
systemctl daemon-reload
systemctl enable --now muse-refresh.path muse-voice.service
systemctl restart muse-voice
sleep 2
systemctl is-active muse-voice
