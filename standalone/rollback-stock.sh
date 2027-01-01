#!/bin/sh
# Restore the pre-install TECHO5 state saved by ./install.sh: the original
# /usr/local/bin/echod, /etc/inittab, and (unless --keep-state is given)
# /data/misc/echolocal/state.json.
# Stops Muse Dot services, removes /usr/local/bin/hey-muse, and leaves
# /data/rootdot in place for inspection or deletion.
#
# Usage: sh rollback-stock.sh [--dry-run] [--keep-state] [BACKUP_DIR]
set -eu

PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

DRY_RUN=0
KEEP_STATE=0
BACKUP_DIR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --keep-state) KEEP_STATE=1 ;;
    -h|--help)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ]; then BACKUP_DIR=$1; shift; fi
      if [ "$#" -gt 0 ]; then
        echo "rollback-stock: ERROR: unexpected argument: $1" >&2
        exit 2
      fi
      break
      ;;
    -*)
      echo "rollback-stock: ERROR: unknown option: $1" >&2
      exit 2
      ;;
    *)
      if [ -n "$BACKUP_DIR" ]; then
        echo "rollback-stock: ERROR: unexpected argument: $1" >&2
        exit 2
      fi
      BACKUP_DIR=$1
      ;;
  esac
  shift
done

if [ -z "$BACKUP_DIR" ]; then
  BACKUP_DIR=/data/rootdot/backup
fi

log() {
  echo "rollback-stock: $*" >&2
}

MUSE_DIR=/data/rootdot/muse
DEST=/usr/local/bin/echod
STATE=/data/misc/echolocal/state.json
HOLD=/run/techo5/hold
ALLOWED=" echod inittab state.json "

HOLD_TAG=${MUSE_INSTALL_TX:-rollback-$$}
owns_hold() {
  [ ! -L "$HOLD" ] && [ -f "$HOLD" ] && [ "$(cat "$HOLD")" = "$HOLD_TAG" ]
}

HOLD_TAKEN=0
ECHOD_DIRTY=0
ECHOD_VERIFIED=0

cleanup_on_exit() {
  _rc=$?
  trap - EXIT
  rm -f "$DEST.rollback-new" /etc/inittab.rollback-new "$STATE.rollback-new" 2>/dev/null || true
  if [ "$_rc" -ne 0 ]; then
    if [ "$HOLD_TAKEN" -eq 1 ] && owns_hold; then
      if [ "$ECHOD_DIRTY" -eq 0 ] || [ "$ECHOD_VERIFIED" -eq 1 ]; then
        rm -f "$HOLD" 2>/dev/null || true
        kill -HUP 1 2>/dev/null || true
        log "WARNING: cleared $HOLD and signaled init to keep TECHO5 available."
      else
        log "ERROR: echod restoration did not complete safely; $HOLD left in place."
        log "Manual recovery:"
        log "  1. Verify backup: (cd $BACKUP_DIR && sha256sum -c SHA256SUMS)"
        log "  2. Restore echod: cp $BACKUP_DIR/echod $DEST.new && chmod 755 $DEST.new && sync && mv $DEST.new $DEST && sync"
        log "  3. Restore inittab: cp $BACKUP_DIR/inittab /etc/inittab.new && chmod 644 /etc/inittab.new && mv /etc/inittab.new /etc/inittab"
        log "  4. Remove hold and reload init: rm -f $HOLD && kill -HUP 1"
        log "  Original backup preserved at $BACKUP_DIR"
      fi
    elif [ "$ECHOD_DIRTY" -eq 1 ]; then
      log "ERROR: echod was restored and $HOLD was cleared, but post-restore verification failed. Backup preserved at $BACKUP_DIR."
    else
      log "ERROR: rollback aborted before modifying live files. Backup preserved at $BACKUP_DIR."
    fi
  fi
  exit "$_rc"
}

check_regular_root() {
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

verify_backup() {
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
  check_regular_root "$_manifest"

  VERIFIED=""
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
    case " $ALLOWED " in
      *" $_rest "*) ;;
      *)
        log "ERROR: unexpected filename in SHA256SUMS: $_rest"
        exit 1
        ;;
    esac
    case " $VERIFIED " in
      *" $_rest "*)
        log "ERROR: duplicate entry in SHA256SUMS: $_rest"
        exit 1
        ;;
    esac
    _target=$BACKUP_DIR/$_rest
    check_regular_root "$_target"
    _actual=$(sha256sum "$_target" | awk '{ print $1 }')
    if [ "$_actual" != "$_hash" ]; then
      log "ERROR: checksum mismatch for $_rest (expected=$_hash actual=$_actual)"
      exit 1
    fi
    VERIFIED="$VERIFIED $_rest"
    _count=$((_count + 1))
  done <"$_manifest"

  for _req in echod inittab state.json; do
    case " $VERIFIED " in
      *" $_req "*) ;;
      *)
        log "ERROR: backup manifest missing required entry: $_req"
        exit 1
        ;;
    esac
  done

  EXPECTED_ECHOD=$(awk '$2 == "echod" { print $1 }' "$_manifest")
  log "Verified $_count backup manifest entries in $BACKUP_DIR"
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
  cp "$BACKUP_DIR/$_src_name" "$_dst.rollback-new"
  chown 0:0 "$_dst.rollback-new"
  chmod "$_mode" "$_dst.rollback-new"
  sync
  mv "$_dst.rollback-new" "$_dst"
}

# Verify everything before stopping any service or changing any file.
verify_backup

if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY RUN: would stop link/voice/duplex and echod, restore verified"
  if [ "$KEEP_STATE" -eq 1 ]; then
    log "DRY RUN: echod and inittab from $BACKUP_DIR (keeping current state.json), remove hey-muse,"
  else
    log "DRY RUN: echod, inittab, and state.json from $BACKUP_DIR, remove hey-muse,"
  fi
  log "DRY RUN: and reload BusyBox init. /data/rootdot is left in place."
  exit 0
fi

# Acquire the hold before changing flags. Only the installer can hand off
# a hold it already owns; manual rollback must not take another job's hold.
if [ -e "$HOLD" ] || [ -L "$HOLD" ]; then
  if [ -z "${MUSE_INSTALL_TX:-}" ] || ! owns_hold; then
    log "ERROR: another maintenance operation owns $HOLD"
    exit 1
  fi
else
  claim=$(mktemp /run/techo5/.rollback.XXXXXX)
  printf '%s\n' "$HOLD_TAG" >"$claim"
  if ! ln -T "$claim" "$HOLD"; then
    rm -f "$claim"
    exit 1
  fi
  rm -f "$claim"
fi
HOLD_TAKEN=1
trap cleanup_on_exit EXIT

# 1. Disable Muse Dot supervision so services cannot respawn mid-restore.
if [ -e "$MUSE_DIR" ]; then
  rm -f "$MUSE_DIR/enabled" "$MUSE_DIR/duplex.enabled" /run/muse-duplex.enabled
fi
stop_verified_service duplex "/opt/muse-duplex/duplex.py"
stop_verified_service voice "-m dot_runtime voice"
stop_verified_service link "-m dot_runtime link"
rm -f /run/muse-link.backoff /run/muse-voice.backoff /run/muse-duplex.backoff

# 2. Hold and stop echod, then unwind any bind mounts over /usr/local/bin/echod.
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
_n=0
while grep -q " $DEST " /proc/mounts && [ "$_n" -lt 10 ]; do
  if ! umount "$DEST"; then
    log "ERROR: failed to unmount bind mount on $DEST"
    exit 1
  fi
  _n=$((_n + 1))
done
if grep -q " $DEST " /proc/mounts; then
  log "ERROR: could not unmount all bind mounts on $DEST"
  exit 1
fi

# 3. Atomically restore the verified stock files and remove the wake binary.
ECHOD_DIRTY=1
restore_file echod "$DEST" 755
_restored_sha=$(sha256sum "$DEST" | awk '{ print $1 }')
if [ "$_restored_sha" != "$EXPECTED_ECHOD" ]; then
  log "ERROR: restored echod checksum mismatch (expected=$EXPECTED_ECHOD actual=$_restored_sha)"
  exit 1
fi
ECHOD_VERIFIED=1
restore_file inittab /etc/inittab 644
if [ "$KEEP_STATE" -eq 0 ]; then
  restore_file state.json "$STATE" 600
else
  log "Keeping current $STATE (--keep-state)"
fi
rm -f /usr/local/bin/hey-muse
sync

# 4. Release the hold and reload BusyBox init with the original inittab.
owns_hold || { log "ERROR: maintenance hold changed during rollback"; exit 1; }
rm -f "$HOLD"
HOLD_TAKEN=0
kill -HUP 1

# 5. Verify the restored echod is running with the expected checksum.
_ok=0
_n=0
while [ "$_n" -lt 40 ]; do
  ep=$(pidof echod 2>/dev/null | awk '{ print $1 }' || true)
  if [ -n "$ep" ]; then
    exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
    if [ "$exe_sha" = "$EXPECTED_ECHOD" ]; then
      _ok=1
      break
    fi
  fi
  sleep 1
  _n=$((_n + 1))
done
if [ "$_ok" -ne 1 ]; then
  log "ERROR: restored echod did not come back on expected checksum $EXPECTED_ECHOD"
  exit 1
fi

log "Stock TECHO5 restored: echod running $EXPECTED_ECHOD (pid=$ep)"
log "Muse Dot services were disabled; /data/rootdot was left in place."
