#!/bin/bash
# Install on the paired Linux host. controls.conf contains the two-line gateway configuration.
set -euo pipefail
id musedot >/dev/null
install -d -m 755 /usr/local/lib/muse-dot /etc/musegadget/commands.d
install -m 644 dot.py /usr/local/lib/muse-dot/dot.py
install -o root -g musedot -m 640 controls.conf /etc/muse-dot-controls.conf
runuser -u musedot -- /usr/bin/python3 -I /usr/local/lib/muse-dot/dot.py list <<<'{}' >/dev/null
for file in commands/dot.*.json; do
    install -m 644 "$file" /etc/musegadget/commands.d/
done
/opt/musegadget/venv/bin/python -I - <<'PY'
from pathlib import Path
from musegadget.commands import load
items = load(Path('/etc/musegadget/commands.d'))
assert len(items) >= 5
print('Parsed commands:', len(items))
PY
systemctl restart musegadget
sleep 4
systemctl is-active musegadget muse-voice
journalctl -u musegadget --since '20 seconds ago' --no-pager -o cat | grep -E 'commands from |registered with the Muse' || true
