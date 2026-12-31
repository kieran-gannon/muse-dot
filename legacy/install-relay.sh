#!/bin/bash
# Run as root from a trusted staging directory containing bridge.py and relay.key.
set -euo pipefail
host=$1
dot=$2
python3 - "$host" "$dot" <<'PY'
import ipaddress,sys
for addr in sys.argv[1:]:
    if ipaddress.ip_address(addr) not in ipaddress.ip_network("100.64.0.0/10"):
        raise SystemExit("Expected Tailscale IPv4 addresses")
PY
getent group musedot >/dev/null
install -m 600 relay.key /etc/muse-dot.key
install -m 755 bridge.py /usr/local/bin/muse-dot-bridge
cat >/etc/systemd/system/muse-dot.service <<UNIT
[Unit]
Description=RootDot Muse text relay
After=tailscaled.service musegadget.service network-online.target
Wants=tailscaled.service musegadget.service
StartLimitIntervalSec=0

[Service]
DynamicUser=yes
SupplementaryGroups=musedot
LoadCredential=key:/etc/muse-dot.key
ExecStart=/usr/bin/python3 -I /usr/local/bin/muse-dot-bridge --bind $host --dot $dot --key %d/key
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_INET AF_UNIX
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable muse-dot.service
systemctl restart muse-dot.service
systemctl is-active muse-dot.service
