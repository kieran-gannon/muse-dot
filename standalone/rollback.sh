#!/bin/sh
# Roll back the Echo Dot from persistent full-duplex to the backed-up stable
# standalone Hey Muse echod binary without overwriting schedules, network
# settings, or Muse pairing state.
#
# Usage: /data/rootdot/muse/rollback.sh [--force] [--dry-run] [BACKUP_DIR]
set -eu

PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

FORCE=0
DRY_RUN=0
BACKUP_DIR=/data/rootdot/muse-rollback

while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      echo "usage: $0 [--force] [--dry-run] [BACKUP_DIR]"
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ]; then BACKUP_DIR=$1; shift; fi
      if [ "$#" -gt 0 ]; then echo "rollback: ERROR: unexpected argument: $1" >&2; exit 2; fi
      break
      ;;
    -*)
      echo "rollback: ERROR: unknown option: $1" >&2
      exit 2
      ;;
    *) BACKUP_DIR=$1 ;;
  esac
  shift
done

MUSE_DIR=/data/rootdot/muse
CHROOT=$MUSE_DIR/root
DEST=/usr/local/bin/echod

log() {
  echo "rollback: $*" >&2
}

if [ ! -d "$BACKUP_DIR" ] || [ -L "$BACKUP_DIR" ]; then
  log "ERROR: backup directory not found or is a symlink: $BACKUP_DIR"
  exit 1
fi
if [ ! -f "$BACKUP_DIR/echod-standalone" ] || [ -L "$BACKUP_DIR/echod-standalone" ] || [ ! -f "$BACKUP_DIR/SHA256SUMS" ] || [ -L "$BACKUP_DIR/SHA256SUMS" ]; then
  log "ERROR: backup incomplete or contains symlinks in $BACKUP_DIR (need echod-standalone and SHA256SUMS)"
  exit 1
fi

expected_sha=$(awk '$2 == "echod-standalone" { print $1 }' "$BACKUP_DIR/SHA256SUMS")
if [ -z "$expected_sha" ]; then
  log "ERROR: echod-standalone missing from $BACKUP_DIR/SHA256SUMS"
  exit 1
fi
actual_sha=$(sha256sum "$BACKUP_DIR/echod-standalone" | awk '{ print $1 }')
if [ "$actual_sha" != "$expected_sha" ]; then
  log "ERROR: backup checksum mismatch! expected=$expected_sha actual=$actual_sha"
  exit 1
fi
log "Verified backup echod-standalone checksum: $actual_sha"

if [ "$FORCE" -eq 0 ] && [ "$DRY_RUN" -eq 0 ] && [ -f /data/rootdot/device.token ] && [ ! -L /data/rootdot/device.token ]; then
  _tok_info=$(stat -c '%u:%g %a' /data/rootdot/device.token 2>/dev/null || echo "")
  _tok_owner=${_tok_info% *}
  _tok_mode=${_tok_info#* }
  if [ "$_tok_owner" = "0:0" ] && [ $((0$_tok_mode & 0077)) -eq 0 ]; then
    # Pass device.token over stdin (fd 0), never on argv or in the environment.
    if chroot "$CHROOT" /usr/bin/python3 -IB -c '
import json, sys, urllib.request
tok = sys.stdin.read().strip()
if len(tok) < 32:
    sys.exit(0)
try:
    req = urllib.request.Request(
        "http://127.0.0.1:8765/v1/health",
        headers={"Authorization": "Bearer " + tok},
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        h = json.loads(resp.read(65536))
except Exception:
    sys.exit(0)
if h.get("alarm_ringing") or h.get("timer_ringing"):
    print("ringing", file=sys.stderr)
    sys.exit(2)
' </data/rootdot/device.token
    then
      :
    else
      rc=$?
      if [ "$rc" -eq 2 ]; then
        log "ERROR: alarm or timer is currently ringing; stop it or pass --force"
        exit 1
      fi
    fi
  else
    log "WARNING: skipping ringing check because /data/rootdot/device.token has unexpected owner or permissions"
  fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: would disable duplex, stop echod, unmount any bind mounts on $DEST,"
  log "DRY RUN: restore $BACKUP_DIR/echod-standalone ($expected_sha) -> $DEST,"
  log "DRY RUN: remove duplex inittab line, restore run/python backups if present,"
  log "DRY RUN: and reload BusyBox init. Schedules, pairing, and network untouched."
  exit 0
fi

# 1. Disable duplex immediately so no new duplex calls start.
rm -f "$MUSE_DIR/duplex.enabled" /run/muse-duplex.enabled

# 2. Remove only the duplex respawn entry from /etc/inittab (preserve all others).
if grep -q '/data/rootdot/muse/run duplex' /etc/inittab; then
  grep -v '/data/rootdot/muse/run duplex' /etc/inittab >/etc/inittab.rollback
  chmod 644 /etc/inittab.rollback
  mv /etc/inittab.rollback /etc/inittab
  sync
  kill -HUP 1 || true
fi

# 3. Stop any running duplex.py verified by cmdline.
if [ -f /run/muse-duplex.pid ]; then
  dpid=$(cat /run/muse-duplex.pid 2>/dev/null || true)
  if [ -n "$dpid" ] && [ -r "/proc/$dpid/cmdline" ]; then
    if tr '\0' ' ' <"/proc/$dpid/cmdline" | grep -q '/opt/muse-duplex/duplex.py'; then
      kill -TERM "$dpid" 2>/dev/null || true
      n=0
      while [ "$n" -lt 20 ] && kill -0 "$dpid" 2>/dev/null; do
        sleep 0.25 2>/dev/null || sleep 1
        n=$((n + 1))
      done
      kill -KILL "$dpid" 2>/dev/null || true
    fi
  fi
  rm -f /run/muse-duplex.pid
fi

# 4. Hold and stop echod.
touch /run/techo5/hold
if pidof echod >/dev/null 2>&1; then
  killall -TERM echod 2>/dev/null || true
  n=0
  while pidof echod >/dev/null 2>&1 && [ "$n" -lt 40 ]; do
    /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
    n=$((n + 1))
  done
  if pidof echod >/dev/null 2>&1; then
    killall -KILL echod 2>/dev/null || true
    sleep 1
  fi
fi

# 5. Unwind any bind mounts over /usr/local/bin/echod.
n=0
while grep -q " $DEST " /proc/mounts && [ "$n" -lt 10 ]; do
  umount "$DEST" || break
  n=$((n + 1))
done
if grep -q " $DEST " /proc/mounts; then
  log "ERROR: could not unmount all bind mounts on $DEST"
  exit 1
fi

# 6. Atomically restore the backed-up on-flash standalone echod binary.
cp "$BACKUP_DIR/echod-standalone" "$DEST.rollback-new"
chmod 755 "$DEST.rollback-new"
sync
mv "$DEST.rollback-new" "$DEST"
sync

restored_sha=$(sha256sum "$DEST" | awk '{ print $1 }')
if [ "$restored_sha" != "$expected_sha" ]; then
  log "ERROR: restored binary checksum mismatch! expected=$expected_sha actual=$restored_sha"
  exit 1
fi

# 7. Restore backed-up supervisor and Python runtime files if present.
if [ -f "$BACKUP_DIR/run.before" ]; then
  cp "$BACKUP_DIR/run.before" "$MUSE_DIR/run.rollback-new"
  chmod 700 "$MUSE_DIR/run.rollback-new"
  mv "$MUSE_DIR/run.rollback-new" "$MUSE_DIR/run"
fi
if [ -f "$BACKUP_DIR/site-dot_audio.py.before" ]; then
  cp "$BACKUP_DIR/site-dot_audio.py.before" "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.rollback-new"
  chmod 644 "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.rollback-new"
  mv "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.rollback-new" "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py"
fi
if [ -f "$BACKUP_DIR/dot_runtime.py.before" ]; then
  cp "$BACKUP_DIR/dot_runtime.py.before" "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.rollback-new"
  chmod 644 "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.rollback-new"
  mv "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.rollback-new" "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py"
fi
if [ -f "$BACKUP_DIR/duplex-dot_audio.py.before" ]; then
  cp "$BACKUP_DIR/duplex-dot_audio.py.before" "$CHROOT/opt/muse-duplex/dot_audio.py.rollback-new"
  chmod 644 "$CHROOT/opt/muse-duplex/dot_audio.py.rollback-new"
  mv "$CHROOT/opt/muse-duplex/dot_audio.py.rollback-new" "$CHROOT/opt/muse-duplex/dot_audio.py"
fi
if [ -f "$BACKUP_DIR/duplex.py.before" ]; then
  cp "$BACKUP_DIR/duplex.py.before" "$CHROOT/opt/muse-duplex/duplex.py.rollback-new"
  chmod 644 "$CHROOT/opt/muse-duplex/duplex.py.rollback-new"
  mv "$CHROOT/opt/muse-duplex/duplex.py.rollback-new" "$CHROOT/opt/muse-duplex/duplex.py"
fi
sync

# 8. Clear hold and reload BusyBox init.
rm -f /run/techo5/hold
kill -HUP 1

# 9. Verify echod restarted with the standalone binary.
ok=0
n=0
while [ "$n" -lt 40 ]; do
  ep=$(pidof echod 2>/dev/null || true)
  if [ -n "$ep" ]; then
    exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
    if [ "$exe_sha" = "$expected_sha" ]; then
      ok=1
      break
    fi
  fi
  sleep 1
  n=$((n + 1))
done
if [ "$ok" -ne 1 ]; then
  log "ERROR: echod did not come back on expected standalone binary $expected_sha"
  exit 1
fi

log "Rollback complete: echod running $restored_sha (pid=$ep)"
log "Schedules, Muse pairing, Wi-Fi, and Tailscale were not modified."
