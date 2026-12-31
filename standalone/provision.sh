#!/bin/sh
# Run on TECHO5 from /data/rootdot/muse after installing the signed APKs.
set -eu
cd /data/rootdot/muse/root
umask 022
mkdir -p etc/musegadget/commands.d usr/local/lib/muse-dot var/lib/musegadget run/musegadget tmp
for item in null:3 zero:5 random:8 urandom:9; do
  n=${item%:*}
  test -c dev/$n || mknod dev/$n c 1 ${item#*:}
  chmod 666 dev/$n
done
echo 'muse:x:23170:23170:Muse:/var/lib/musegadget:/sbin/nologin' >etc/passwd
echo 'muse:x:23170:' >etc/group
chown 23170:23170 var/lib/musegadget run/musegadget tmp
chmod 700 var/lib/musegadget run/musegadget tmp
umask 077
{
  echo 127.0.0.1
  cat /data/rootdot/device.token
  if [ -n "${MUSE_DOT_TIMEZONE:-}" ]; then echo "$MUSE_DOT_TIMEZONE"; fi
} > etc/muse-dot-controls.conf
chown 23170:23170 etc/muse-dot-controls.conf
