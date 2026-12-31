#!/bin/sh
# Roll back Muse Dot either to the backed-up stable standalone echod binary
# (--standalone, default) or to the previous working full-duplex runtime
# (--runtime) without overwriting schedules, network settings, or Muse pairing.
#
# Usage:
#   /data/rootdot/muse/rollback.sh [--standalone|--runtime] [--force] [--dry-run] [BACKUP_DIR]
set -eu

PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

MODE=standalone
FORCE=0
DRY_RUN=0
BACKUP_DIR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --standalone) MODE=standalone ;;
    --runtime) MODE=runtime ;;
    --force) FORCE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      sed -n '2,8p' "$0"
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
    *)
      if [ -n "$BACKUP_DIR" ]; then
        echo "rollback: ERROR: unexpected argument: $1" >&2
        exit 2
      fi
      BACKUP_DIR=$1
      ;;
  esac
  shift
done

MUSE_DIR=/data/rootdot/muse
CHROOT=$MUSE_DIR/root
DEST=/usr/local/bin/echod
ENABLED=$MUSE_DIR/enabled
HOLD_ENABLED=$MUSE_DIR/.enabled.upgrade-hold

if [ -z "$BACKUP_DIR" ]; then
  if [ "$MODE" = runtime ]; then
    BACKUP_DIR=/data/rootdot/muse-runtime-rollback
  else
    BACKUP_DIR=/data/rootdot/muse-rollback
  fi
fi

log() {
  echo "rollback: $*" >&2
}

is_allowed_entry() {
  _name=$1
  if [ "$MODE" = runtime ]; then
    case "$_name" in
      run.before|rollback.sh.before|site-dot_audio.py.before|dot_runtime.py.before|duplex-dot_audio.py.before|duplex.py.before|voice.py.before)
        return 0 ;;
    esac
  else
    case "$_name" in
      echod-standalone|hey-muse.before|inittab.before|run.before|rollback.sh.before|site-dot_audio.py.before|dot_runtime.py.before|voice.py.before|duplex-dot_audio.py.before|duplex.py.before)
        return 0 ;;
    esac
  fi
  return 1
}

check_backup_file_meta() {
  _path=$1
  if [ -L "$_path" ] || [ ! -f "$_path" ] || [ ! -s "$_path" ]; then
    log "ERROR: backup entry missing, empty, or symlink: $_path"
    exit 1
  fi
  _info=$(stat -c '%u:%g %a' "$_path")
  _owner=${_info% *}
  _mode=${_info#* }
  if [ "$_owner" != "0:0" ]; then
    log "ERROR: unexpected owner $_owner on $_path (expected 0:0)"
    exit 1
  fi
  if [ $((0$_mode & 0022)) -ne 0 ]; then
    log "ERROR: backup file is group/other writable (mode $_mode): $_path"
    exit 1
  fi
}

VERIFIED_FILES=""
has_verified() {
  case " $VERIFIED_FILES " in
    *" $1 "*) return 0 ;;
    *) return 1 ;;
  esac
}

verify_manifest() {
  if [ ! -d "$BACKUP_DIR" ] || [ -L "$BACKUP_DIR" ]; then
    log "ERROR: backup directory not found or is a symlink: $BACKUP_DIR"
    exit 1
  fi
  _dinfo=$(stat -c '%u:%g %a' "$BACKUP_DIR")
  _downer=${_dinfo% *}
  _dmode=${_dinfo#* }
  if [ "$_downer" != "0:0" ] || [ $((0$_dmode & 0077)) -ne 0 ]; then
    log "ERROR: backup directory must be owned by 0:0 with no group/other access (got $_downer $_dmode): $BACKUP_DIR"
    exit 1
  fi

  _manifest=$BACKUP_DIR/SHA256SUMS
  check_backup_file_meta "$_manifest"

  VERIFIED_FILES=""
  _count=0
  while IFS= read -r _line || [ -n "$_line" ]; do
    case "$_line" in
      "")
        log "ERROR: blank line in SHA256SUMS"
        exit 1
        ;;
      *"  "*"  "*)
        log "ERROR: malformed line in SHA256SUMS"
        exit 1
        ;;
    esac
    _hash=${_line%%  *}
    _rest=${_line#*  }
    if [ "$_hash" = "$_line" ] || [ -z "$_rest" ]; then
      log "ERROR: malformed separator in SHA256SUMS"
      exit 1
    fi
    # Reject anything other than a 64-char lowercase hex SHA-256 digest.
    case "$_hash" in
      *[!0-9a-f]*)
        log "ERROR: invalid digest characters in SHA256SUMS"
        exit 1
        ;;
    esac
    if [ "${#_hash}" -ne 64 ]; then
      log "ERROR: invalid digest length in SHA256SUMS"
      exit 1
    fi
    # Reject slashes, leading dot/dash, spaces, or unexpected characters in filename.
    case "$_rest" in
      .*|-*|*/*|*" "*|*[!A-Za-z0-9._-]*)
        log "ERROR: unsafe filename in SHA256SUMS: $_rest"
        exit 1
        ;;
    esac
    if ! is_allowed_entry "$_rest"; then
      log "ERROR: unexpected filename in SHA256SUMS for mode=$MODE: $_rest"
      exit 1
    fi
    if has_verified "$_rest"; then
      log "ERROR: duplicate entry in SHA256SUMS: $_rest"
      exit 1
    fi
    _target=$BACKUP_DIR/$_rest
    check_backup_file_meta "$_target"
    _actual=$(sha256sum "$_target" | awk '{ print $1 }')
    if [ "$_actual" != "$_hash" ]; then
      log "ERROR: checksum mismatch for $_rest (expected=$_hash actual=$_actual)"
      exit 1
    fi
    VERIFIED_FILES="$VERIFIED_FILES $_rest"
    _count=$((_count + 1))
  done <"$_manifest"

  if [ "$_count" -eq 0 ]; then
    log "ERROR: SHA256SUMS is empty"
    exit 1
  fi

  # Verify required entries exist for the requested mode.
  if [ "$MODE" = runtime ]; then
    for _req in run.before site-dot_audio.py.before dot_runtime.py.before duplex-dot_audio.py.before duplex.py.before; do
      if ! has_verified "$_req"; then
        log "ERROR: runtime backup missing required entry: $_req"
        exit 1
      fi
    done
  else
    if ! has_verified "echod-standalone"; then
      log "ERROR: standalone backup missing required entry: echod-standalone"
      exit 1
    fi
  fi

  # Reject any restorable file present on disk in BACKUP_DIR that is absent from SHA256SUMS.
  for _cand in echod-standalone hey-muse.before inittab.before run.before rollback.sh.before site-dot_audio.py.before dot_runtime.py.before voice.py.before duplex-dot_audio.py.before duplex.py.before; do
    if [ -e "$BACKUP_DIR/$_cand" ] || [ -L "$BACKUP_DIR/$_cand" ]; then
      if is_allowed_entry "$_cand" && ! has_verified "$_cand"; then
        log "ERROR: unverified file present in backup directory: $_cand"
        exit 1
      fi
    fi
  done

  log "Verified all $_count backup manifest entries in $BACKUP_DIR (mode=$MODE)"
}

stop_verified_service() {
  _mode=$1
  _needle=$2
  _pidfile=/run/muse-$_mode.pid
  if [ -f "$_pidfile" ]; then
    _p=$(cat "$_pidfile" 2>/dev/null || true)
    case "$_p" in
      ''|*[!0-9]*) _p="" ;;
    esac
    if [ -n "$_p" ] && [ -r "/proc/$_p/cmdline" ]; then
      if tr '\0' ' ' <"/proc/$_p/cmdline" | grep -qF -e "$_needle"; then
        kill -TERM "$_p" 2>/dev/null || true
        _n=0
        while [ "$_n" -lt 20 ] && kill -0 "$_p" 2>/dev/null; do
          /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
          _n=$((_n + 1))
        done
        if kill -0 "$_p" 2>/dev/null; then
          kill -KILL "$_p" 2>/dev/null || true
          sleep 1
        fi
      fi
    fi
    rm -f "$_pidfile"
  fi
}

restore_file() {
  _src_name=$1
  _dst=$2
  _mode=$3
  if ! has_verified "$_src_name"; then
    return 0
  fi
  cp "$BACKUP_DIR/$_src_name" "$_dst.rollback-new"
  chown 0:0 "$_dst.rollback-new"
  chmod "$_mode" "$_dst.rollback-new"
  sync
  mv "$_dst.rollback-new" "$_dst"
}

restore_enabled_on_exit() {
  if [ -e "$HOLD_ENABLED" ] && [ ! -e "$ENABLED" ]; then
    mv "$HOLD_ENABLED" "$ENABLED" 2>/dev/null || true
  fi
}

check_ringing() {
  if [ "$FORCE" -ne 0 ] || [ "$DRY_RUN" -ne 0 ]; then
    return 0
  fi
  if [ ! -f /data/rootdot/device.token ] || [ -L /data/rootdot/device.token ]; then
    return 0
  fi
  _tok_info=$(stat -c '%u:%g %a' /data/rootdot/device.token 2>/dev/null || echo "")
  _tok_owner=${_tok_info% *}
  _tok_mode=${_tok_info#* }
  if [ "$_tok_owner" != "0:0" ] || [ $((0$_tok_mode & 0077)) -ne 0 ]; then
    log "WARNING: skipping ringing check because /data/rootdot/device.token has unexpected owner or permissions"
    return 0
  fi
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
    _rc=$?
    if [ "$_rc" -eq 2 ]; then
      log "ERROR: alarm or timer is currently ringing; stop it or pass --force"
      exit 1
    fi
  fi
}

# Verify EVERYTHING before stopping any service or changing any file.
verify_manifest
check_ringing

if [ "$DRY_RUN" -eq 1 ]; then
  if [ "$MODE" = runtime ]; then
    log "DRY RUN (runtime): would hold enabled, stop link/voice/duplex, restore verified runtime files from $BACKUP_DIR,"
    log "DRY RUN (runtime): keep echod/hey-muse/inittab/muse-rollback untouched, re-enable services, and verify health."
  else
    log "DRY RUN (standalone): would disable duplex, stop echod, unmount any bind mounts on $DEST,"
    log "DRY RUN (standalone): restore verified echod-standalone and listed runtime backups from $BACKUP_DIR,"
    log "DRY RUN (standalone): remove duplex inittab line, and reload BusyBox init. Schedules, pairing, and network untouched."
  fi
  exit 0
fi

trap restore_enabled_on_exit EXIT

if [ "$MODE" = runtime ]; then
  # 1. Prevent BusyBox init from respawning services midway through replacement.
  if [ -e "$ENABLED" ]; then
    mv "$ENABLED" "$HOLD_ENABLED"
  fi
  restore_file run.before "$MUSE_DIR/run" 700
  stop_verified_service duplex "/opt/muse-duplex/duplex.py"
  stop_verified_service voice "-m dot_runtime voice"
  stop_verified_service link "-m dot_runtime link"

  # 2. Restore verified runtime files atomically without touching echod or muse-rollback.
  restore_file rollback.sh.before "$MUSE_DIR/rollback.sh" 700
  restore_file site-dot_audio.py.before "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" 644
  restore_file dot_runtime.py.before "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" 644
  restore_file voice.py.before "$CHROOT/usr/lib/python3.14/site-packages/voice.py" 644
  restore_file duplex-dot_audio.py.before "$CHROOT/opt/muse-duplex/dot_audio.py" 644
  restore_file duplex.py.before "$CHROOT/opt/muse-duplex/duplex.py" 644
  touch "$MUSE_DIR/duplex.enabled"
  chmod 644 "$MUSE_DIR/duplex.enabled"
  rm -f /run/muse-link.backoff /run/muse-voice.backoff /run/muse-duplex.backoff
  sync

  # 3. Release hold so BusyBox init respawns all three services cleanly.
  restore_enabled_on_exit
  sync

  # 4. Verify all three services came back cleanly.
  _ok=0
  _n=0
  while [ "$_n" -lt 45 ]; do
    _lp=$(cat /run/muse-link.pid 2>/dev/null || true)
    _vp=$(cat /run/muse-voice.pid 2>/dev/null || true)
    _dp=$(cat /run/muse-duplex.pid 2>/dev/null || true)
    if [ -n "$_lp" ] && kill -0 "$_lp" 2>/dev/null && \
       [ -n "$_vp" ] && kill -0 "$_vp" 2>/dev/null && \
       [ -n "$_dp" ] && kill -0 "$_dp" 2>/dev/null && \
       [ -S "$CHROOT/run/musegadget/duplex.sock" ] && \
       [ -S "$CHROOT/run/musegadget/musegadget.sock" ] && \
       [ -e /run/muse-duplex.enabled ] && \
       netstat -ltn 2>/dev/null | grep -q '127\.0\.0\.1:8792 '; then
      _ok=1
      break
    fi
    sleep 1
    _n=$((_n + 1))
  done
  if [ "$_ok" -ne 1 ]; then
    log "ERROR: runtime rollback timed out waiting for link/voice/duplex health"
    exit 1
  fi

  chroot "$CHROOT" /usr/bin/python3 -IB - <<'PY'
import json, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect("/run/musegadget/musegadget.sock")
s.sendall(json.dumps(dict(op="muse_name")).encode() + b"\n")
resp = json.loads(s.makefile().readline())
assert resp.get("ok"), "muse_name failed"
sys.path.insert(0, "/usr/lib/python3.14/site-packages")
import dot_runtime
dot_runtime.drop_privileges()
r = dot_runtime.controls().run("dot.list", {})
assert r.get("ok"), "dot.list failed"
PY

  log "Runtime rollback complete from $BACKUP_DIR (echod, hey-muse, schedules, pairing, and network untouched)."
  exit 0
fi

# --- Standalone rollback mode ---
expected_sha=$(awk '$2 == "echod-standalone" { print $1 }' "$BACKUP_DIR/SHA256SUMS")

# 1. Disable duplex immediately and hold enabled during runtime file restore.
rm -f "$MUSE_DIR/duplex.enabled" /run/muse-duplex.enabled
if [ -e "$ENABLED" ]; then
  mv "$ENABLED" "$HOLD_ENABLED"
fi

# 2. Remove only the duplex respawn entry from /etc/inittab (preserve all others).
if grep -q '/data/rootdot/muse/run duplex' /etc/inittab; then
  grep -v '/data/rootdot/muse/run duplex' /etc/inittab >/etc/inittab.rollback
  chmod 644 /etc/inittab.rollback
  mv /etc/inittab.rollback /etc/inittab
  sync
  kill -HUP 1 || true
fi

restore_file run.before "$MUSE_DIR/run" 700
# 3. Stop verified duplex, voice, and link processes cleanly before restoring files.
stop_verified_service duplex "/opt/muse-duplex/duplex.py"
stop_verified_service voice "-m dot_runtime voice"
stop_verified_service link "-m dot_runtime link"

# 4. Hold and stop echod.
touch /run/techo5/hold
if pidof echod >/dev/null 2>&1; then
  killall -TERM echod 2>/dev/null || true
  _n=0
  while pidof echod >/dev/null 2>&1 && [ "$_n" -lt 40 ]; do
    /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
    _n=$((_n + 1))
  done
  if pidof echod >/dev/null 2>&1; then
    killall -KILL echod 2>/dev/null || true
    sleep 1
  fi
fi

# 5. Unwind any bind mounts over /usr/local/bin/echod.
_n=0
while grep -q " $DEST " /proc/mounts && [ "$_n" -lt 10 ]; do
  umount "$DEST" || break
  _n=$((_n + 1))
done
if grep -q " $DEST " /proc/mounts; then
  log "ERROR: could not unmount all bind mounts on $DEST"
  exit 1
fi

# 6. Atomically restore the verified on-flash standalone echod binary.
restore_file echod-standalone "$DEST" 755
restored_sha=$(sha256sum "$DEST" | awk '{ print $1 }')
if [ "$restored_sha" != "$expected_sha" ]; then
  log "ERROR: restored binary checksum mismatch! expected=$expected_sha actual=$restored_sha"
  exit 1
fi

# 7. Restore verified backed-up supervisor and Python runtime files listed in SHA256SUMS.
restore_file rollback.sh.before "$MUSE_DIR/rollback.sh" 700
restore_file site-dot_audio.py.before "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" 644
restore_file dot_runtime.py.before "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" 644
restore_file voice.py.before "$CHROOT/usr/lib/python3.14/site-packages/voice.py" 644
restore_file duplex-dot_audio.py.before "$CHROOT/opt/muse-duplex/dot_audio.py" 644
restore_file duplex.py.before "$CHROOT/opt/muse-duplex/duplex.py" 644
rm -f /run/muse-link.backoff /run/muse-voice.backoff /run/muse-duplex.backoff
sync

# 8. Release holds and reload BusyBox init.
rm -f /run/techo5/hold
restore_enabled_on_exit
kill -HUP 1

# 9. Verify echod restarted with the standalone binary.
_ok=0
_n=0
while [ "$_n" -lt 40 ]; do
  ep=$(pidof echod 2>/dev/null || true)
  if [ -n "$ep" ]; then
    exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
    if [ "$exe_sha" = "$expected_sha" ]; then
      _ok=1
      break
    fi
  fi
  sleep 1
  _n=$((_n + 1))
done
if [ "$_ok" -ne 1 ]; then
  log "ERROR: echod did not come back on expected standalone binary $expected_sha"
  exit 1
fi

log "Rollback complete: echod running $restored_sha (pid=$ep)"
log "Schedules, Muse pairing, Wi-Fi, and Tailscale were not modified."
