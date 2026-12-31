#!/usr/bin/env bash
# Reproducibly install or upgrade permanent full-duplex Muse voice on a rooted
# Echo Dot 2 (Biscuit) running TECHO5 with an existing Muse Dot setup.
#
# Modes:
#   Default:        Full upgrade from standalone (or full-duplex) to permanent full-duplex.
#   --runtime-only: Upgrade only the Python runtime, supervisor, and rollback script on an
#                   existing permanent full-duplex Dot (leaves echod, hey-muse, /etc/inittab,
#                   and /data/rootdot/muse-rollback untouched).
#
# Preserves schedules, alarms, network/Wi-Fi, Tailscale, and Muse pairing.
# Never commits or prints secrets. Automatically rolls back on failure.
#
# Usage:
#   DOT=root@dot.local ./duplex/install.sh [--runtime-only] [--dry-run]
#   ./duplex/install.sh root@<dot-ip> --ssh-opt -i --ssh-opt /path/to/key --ssh-opt -o --ssh-opt UserKnownHostsFile=/path/to/known_hosts
#   ./duplex/install.sh root@<dot-ip> --ssh-opts "-i /path/to/key -o UserKnownHostsFile=/path/to/known_hosts"
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DOT="${DOT:-}"
SSH_OPTS="${SSH_OPTS:-}"
SSH_OPT_ARGS=()
ECHOD_BIN="${ECHOD_BIN:-$REPO_ROOT/local/ww/echod-duplex}"
HEY_MUSE_BIN="${HEY_MUSE_BIN:-$REPO_ROOT/local/ww/arm/hey-muse}"
EXPECT_BASE_ECHOD="${EXPECT_BASE_ECHOD:-}"
RUNTIME_ONLY=0
ALLOW_RINGING=0
DRY_RUN=0

need_value() {
  if [ "$#" -lt 2 ] || [ -z "$2" ]; then
    echo "ERROR: option $1 requires a non-empty value" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --runtime-only) RUNTIME_ONLY=1 ;;
    --ssh-opts) need_value "$1" "${2:-}"; SSH_OPTS="$2"; shift ;;
    --ssh-opt) need_value "$1" "${2:-}"; SSH_OPT_ARGS+=("$2"); shift ;;
    --echod) need_value "$1" "${2:-}"; ECHOD_BIN="$2"; shift ;;
    --hey-muse) need_value "$1" "${2:-}"; HEY_MUSE_BIN="$2"; shift ;;
    --expect-base-echod) need_value "$1" "${2:-}"; EXPECT_BASE_ECHOD="$2"; shift ;;
    --force) ALLOW_RINGING=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      sed -n '2,18p' "$0"
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ] && [ -z "$DOT" ]; then DOT="$1"; shift; fi
      if [ "$#" -gt 0 ]; then echo "ERROR: unexpected argument: $1" >&2; exit 2; fi
      break
      ;;
    -*)
      echo "ERROR: unknown option: $1" >&2
      exit 2
      ;;
    *)
      if [ -z "$DOT" ]; then DOT="$1"; else echo "ERROR: unexpected argument: $1" >&2; exit 2; fi
      ;;
  esac
  shift
done

if [ -z "$DOT" ]; then
  echo "ERROR: set DOT=root@host or pass target as first argument" >&2
  exit 2
fi
case "$DOT" in
  -*) echo "ERROR: target host must not start with '-'" >&2; exit 2 ;;
esac
if [ -n "$EXPECT_BASE_ECHOD" ] && [[ ! "$EXPECT_BASE_ECHOD" =~ ^[0-9a-f]{64}$ ]]; then
  echo "ERROR: --expect-base-echod must be a 64-character lowercase hex SHA-256" >&2
  exit 2
fi

SSH_CMD=(ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
if [ -n "$SSH_OPTS" ]; then
  # Backward-compatible splitting for --ssh-opts; prefer repeatable --ssh-opt for paths with spaces.
  read -r -a _legacy_ssh_opts <<<"$SSH_OPTS"
  SSH_CMD+=("${_legacy_ssh_opts[@]}")
fi
if [ "${#SSH_OPT_ARGS[@]}" -gt 0 ]; then
  SSH_CMD+=("${SSH_OPT_ARGS[@]}")
fi
SSH_CMD+=(-- "$DOT")

ECHOD_SHA=""
if [ "$RUNTIME_ONLY" -eq 0 ]; then
  if [ ! -f "$ECHOD_BIN" ]; then
    if command -v go >/dev/null 2>&1; then
      echo "Building echod-duplex with MUSE_DUPLEX=1..."
      (cd "$REPO_ROOT" && MUSE_DUPLEX=1 python3 wake/build-daemon.py)
    else
      echo "ERROR: missing $ECHOD_BIN and 'go' is not on PATH." >&2
      echo "Build first with: MUSE_DUPLEX=1 python3 wake/build-daemon.py" >&2
      exit 1
    fi
  fi
  ECHOD_SHA="$(sha256sum "$ECHOD_BIN" | awk '{ print $1 }')"
fi

DUPLEX_SHA="$(sha256sum "$REPO_ROOT/duplex/duplex.py" | awk '{ print $1 }')"
AUDIO_SHA="$(sha256sum "$REPO_ROOT/standalone/dot_audio.py" | awk '{ print $1 }')"
RUNTIME_SHA="$(sha256sum "$REPO_ROOT/standalone/dot_runtime.py" | awk '{ print $1 }')"
RUN_SHA="$(sha256sum "$REPO_ROOT/standalone/run" | awk '{ print $1 }')"
ROLLBACK_SHA="$(sha256sum "$REPO_ROOT/standalone/rollback.sh" | awk '{ print $1 }')"

echo "=== Local artifact checksums (runtime_only=$RUNTIME_ONLY) ==="
[ "$RUNTIME_ONLY" -eq 0 ] && echo "  echod-duplex:   $ECHOD_SHA"
echo "  duplex.py:      $DUPLEX_SHA"
echo "  dot_audio.py:   $AUDIO_SHA"
echo "  dot_runtime.py: $RUNTIME_SHA"
echo "  run:            $RUN_SHA"
echo "  rollback.sh:    $ROLLBACK_SHA"
if [ "$RUNTIME_ONLY" -eq 0 ] && [ -f "$HEY_MUSE_BIN" ]; then
  echo "  hey-muse:       $(sha256sum "$HEY_MUSE_BIN" | awk '{ print $1 }') (verified if matching)"
fi

echo "=== Remote preflight ==="
"${SSH_CMD[@]}" "ALLOW_RINGING='$ALLOW_RINGING' RUNTIME_ONLY='$RUNTIME_ONLY' sh -s" <<'PREFLIGHT'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

test "$(uname -m)" = "armv7l" || { echo "ERROR: expected armv7l"; exit 1; }
test -x /usr/local/bin/echod || { echo "ERROR: /usr/local/bin/echod missing"; exit 1; }
test -x /usr/local/bin/hey-muse || { echo "ERROR: /usr/local/bin/hey-muse missing"; exit 1; }
test -f /etc/inittab || { echo "ERROR: /etc/inittab missing"; exit 1; }
grep -q 'techo5-run' /etc/inittab || { echo "ERROR: techo5-run missing from /etc/inittab"; exit 1; }
test ! -e /run/techo5/hold || { echo "ERROR: /run/techo5/hold is present"; exit 1; }
test ! -e /data/rootdot/muse/.enabled.upgrade-hold || { echo "ERROR: stale .enabled.upgrade-hold present"; exit 1; }

if [ "${RUNTIME_ONLY:-0}" -eq 1 ]; then
  for m in link voice duplex; do
    grep -q "/data/rootdot/muse/run $m" /etc/inittab || { echo "ERROR: --runtime-only requires existing inittab entry for $m"; exit 1; }
  done
  test -e /data/rootdot/muse/enabled || { echo "ERROR: --runtime-only requires /data/rootdot/muse/enabled"; exit 1; }
  test -e /data/rootdot/muse/duplex.enabled || { echo "ERROR: --runtime-only requires /data/rootdot/muse/duplex.enabled"; exit 1; }
  test "$(grep -c ' /usr/local/bin/echod ' /proc/mounts || true)" -eq 0 || { echo "ERROR: --runtime-only requires permanent on-flash echod (no bind mounts)"; exit 1; }
fi

# Validate ownership and permissions of sensitive files, credentials, and runtime directories.
check_meta() {
  _path=$1 _kind=$2 _uid=$3 _gid=$4 _mask=$5
  test ! -L "$_path" || { echo "ERROR: refusing symlink at $_path"; exit 1; }
  if [ "$_kind" = dir ]; then
    test -d "$_path" || { echo "ERROR: missing directory $_path"; exit 1; }
  else
    test -f "$_path" && test -s "$_path" || { echo "ERROR: missing or empty file $_path"; exit 1; }
  fi
  _info=$(stat -c '%u:%g %a' "$_path")
  _owner=${_info% *}
  _mode=${_info#* }
  test "$_owner" = "$_uid:$_gid" || { echo "ERROR: unexpected owner on $_path (got $_owner, want $_uid:$_gid)"; exit 1; }
  _dec=$((0$_mode))
  if [ $((_dec & _mask)) -ne 0 ]; then
    echo "ERROR: overly permissive mode $_mode on $_path"
    exit 1
  fi
}

check_meta /data/rootdot dir 0 0 $((0077))
check_meta /data/rootdot/device.token file 0 0 $((0077))
check_meta /data/rootdot/muse dir 0 0 $((0077))
check_meta /data/rootdot/muse/root/var/lib/musegadget dir 23170 23170 $((0077))
for f in identity.json pairing.json sdk_token; do
  check_meta "/data/rootdot/muse/root/var/lib/musegadget/$f" file 23170 23170 $((0077))
done
check_meta /data/rootdot/muse/root/etc/voice.key file 23170 23170 $((0077))
check_meta /data/rootdot/muse/root/etc/muse-ca.pem file 0 0 $((0022))
if [ -e /data/rootdot/muse/root/etc/muse-dot-controls.conf ]; then
  check_meta /data/rootdot/muse/root/etc/muse-dot-controls.conf file 23170 23170 $((0077))
fi
if [ -e /data/rootdot/muse/root/run/musegadget ]; then
  check_meta /data/rootdot/muse/root/run/musegadget dir 23170 23170 $((0077))
fi
test -f /data/misc/echolocal/state.json && test ! -L /data/misc/echolocal/state.json && test -s /data/misc/echolocal/state.json || { echo "ERROR: missing or invalid state.json"; exit 1; }
_st_mode=$((0$(stat -c '%a' /data/misc/echolocal/state.json)))
test $((_st_mode & 0022)) -eq 0 || { echo "ERROR: state.json is group/other writable"; exit 1; }
echo "sensitive path ownership and permissions OK"

# Ensure enough free flash space (KB).
_min_kb=102400
if [ "${RUNTIME_ONLY:-0}" -eq 1 ]; then _min_kb=20480; fi
for mp in /store /data; do
  avail=$(df -k "$mp" | awk 'NR==2 { print $4 }')
  test "${avail:-0}" -ge "$_min_kb" || { echo "ERROR: insufficient free space on $mp (${avail} KB < ${_min_kb} KB)"; exit 1; }
done

# Validate non-secret state.json fields without printing secrets.
chroot /data/rootdot/muse/root /usr/bin/python3 -IB -c '
import json, sys
s = json.load(sys.stdin)
b = s.get("brain", {})
if b.get("mode") != "hermes" or b.get("llm") != "http://127.0.0.1:8792" or len(b.get("key", "")) < 32:
    raise SystemExit("ERROR: brain config is not standalone 127.0.0.1:8792")
if not s.get("microphone", {}).get("cancel"):
    raise SystemExit("ERROR: microphone.cancel must be enabled for full-duplex")
words = (s.get("wake") or {}).get("words") or []
if not words or words[0].get("id") != "hey_muse":
    raise SystemExit("ERROR: slot 0 wake word must be hey_muse")
print("state.json OK: hermes/8792, hey_muse, mic.cancel=true")
' </data/misc/echolocal/state.json

# Pass device.token over stdin (fd 0), never on argv or in the environment.
if [ "${ALLOW_RINGING:-0}" -eq 0 ] && [ -f /data/rootdot/device.token ]; then
  chroot /data/rootdot/muse/root /usr/bin/python3 -IB -c '
import json, sys, urllib.request
tok = sys.stdin.read().strip()
if len(tok) < 32:
    raise SystemExit("ERROR: device.token invalid")
req = urllib.request.Request(
    "http://127.0.0.1:8765/v1/health",
    headers={"Authorization": "Bearer " + tok},
)
try:
    with urllib.request.urlopen(req, timeout=5) as resp:
        h = json.loads(resp.read(65536))
except Exception as exc:
    raise SystemExit(f"ERROR: scheduler health check failed ({type(exc).__name__})")
if h.get("alarm_ringing") or h.get("timer_ringing"):
    raise SystemExit("ERROR: alarm or timer is currently ringing")
print("scheduler health OK")
' </data/rootdot/device.token
fi

# Inspect the real underlying on-flash echod (not any bind mount).
mkdir -p /tmp/muse-preflight-root
mount -o bind / /tmp/muse-preflight-root
trap 'umount /tmp/muse-preflight-root 2>/dev/null || true; rmdir /tmp/muse-preflight-root 2>/dev/null || true' EXIT
echo "underlying_on_flash_echod=$(sha256sum /tmp/muse-preflight-root/usr/local/bin/echod | awk '{ print $1 }')"
echo "mount_count=$(grep -c ' /usr/local/bin/echod ' /proc/mounts || true)"
PREFLIGHT

if [ "$DRY_RUN" -eq 1 ]; then
  echo "DRY RUN complete (runtime_only=$RUNTIME_ONLY). No changes made to $DOT."
  exit 0
fi

TMP_STAGE="$(mktemp -d)"
trap 'rm -rf "$TMP_STAGE"' EXIT
cp "$REPO_ROOT/duplex/duplex.py" "$TMP_STAGE/duplex.py"
cp "$REPO_ROOT/standalone/dot_audio.py" "$TMP_STAGE/dot_audio.py"
cp "$REPO_ROOT/standalone/dot_runtime.py" "$TMP_STAGE/dot_runtime.py"
cp "$REPO_ROOT/standalone/run" "$TMP_STAGE/run"
cp "$REPO_ROOT/standalone/rollback.sh" "$TMP_STAGE/rollback.sh"
if [ "$RUNTIME_ONLY" -eq 0 ]; then
  cp "$ECHOD_BIN" "$TMP_STAGE/echod-duplex"
  (cd "$TMP_STAGE" && sha256sum echod-duplex duplex.py dot_audio.py dot_runtime.py run rollback.sh > SHA256SUMS)
else
  (cd "$TMP_STAGE" && sha256sum duplex.py dot_audio.py dot_runtime.py run rollback.sh > SHA256SUMS)
fi

echo "=== Staging payload on Dot ==="
"${SSH_CMD[@]}" 'umask 077; test ! -L /data/rootdot/muse-stage || { echo "ERROR: symlink at muse-stage"; exit 1; }; rm -rf /data/rootdot/muse-stage; mkdir -m 700 -p /data/rootdot/muse-stage'
tar -C "$TMP_STAGE" -cf - . | "${SSH_CMD[@]}" 'cd /data/rootdot/muse-stage && tar xf - && sha256sum -c SHA256SUMS'

echo "=== Applying deployment (runtime_only=$RUNTIME_ONLY, auto-rollback on error) ==="
"${SSH_CMD[@]}" "ECHOD_SHA='$ECHOD_SHA' EXPECT_BASE_ECHOD='$EXPECT_BASE_ECHOD' RUNTIME_ONLY='$RUNTIME_ONLY' sh -s" <<'DEPLOY'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

STAGE=/data/rootdot/muse-stage
STANDALONE_BACKUP=/data/rootdot/muse-rollback
RUNTIME_BACKUP=/data/rootdot/muse-runtime-rollback
MUSE=/data/rootdot/muse
CHROOT=$MUSE/root
DEST=/usr/local/bin/echod
ENABLED=$MUSE/enabled
HOLD_ENABLED=$MUSE/.enabled.upgrade-hold
RUNTIME_MUTATED=0
ECHOD_MUTATED=0

restore_enabled() {
  if [ -e "$HOLD_ENABLED" ] && [ ! -e "$ENABLED" ]; then
    mv "$HOLD_ENABLED" "$ENABLED" 2>/dev/null || true
  fi
}

auto_rollback() {
  rc=$?
  trap - EXIT
  if [ -d /tmp/muse-real-root ]; then
    umount /tmp/muse-real-root 2>/dev/null || true
    rmdir /tmp/muse-real-root 2>/dev/null || true
  fi
  if [ "$rc" -ne 0 ]; then
    if [ "$ECHOD_MUTATED" -eq 1 ] && [ -x "$MUSE/rollback.sh" ]; then
      echo "ERROR: deployment failed (rc=$rc); attempting standalone rollback..." >&2
      "$MUSE/rollback.sh" --standalone --force "$STANDALONE_BACKUP" || echo "ERROR: automatic standalone rollback failed!" >&2
    elif [ "$RUNTIME_MUTATED" -eq 1 ] && [ -x "$MUSE/rollback.sh" ]; then
      echo "ERROR: runtime upgrade failed (rc=$rc); attempting runtime rollback..." >&2
      "$MUSE/rollback.sh" --runtime --force "$RUNTIME_BACKUP" || echo "ERROR: automatic runtime rollback failed!" >&2
    fi
  fi
  restore_enabled
  exit "$rc"
}
trap auto_rollback EXIT

cd "$STAGE"
sha256sum -c SHA256SUMS

# Helper: return PID only if its /proc/$p/cmdline matches the expected needle.
verified_pid() {
  _mode=$1
  _needle=$2
  _pf=/run/muse-$_mode.pid
  [ -f "$_pf" ] || return 0
  _p=$(cat "$_pf" 2>/dev/null || true)
  case "$_p" in ''|*[!0-9]*) return 0 ;; esac
  if [ -r "/proc/$_p/cmdline" ] && tr '\0' ' ' <"/proc/$_p/cmdline" | grep -qF -e "$_needle"; then
    echo "$_p"
  fi
}

stop_verified() {
  _mode=$1
  _needle=$2
  _p=$(verified_pid "$_mode" "$_needle")
  if [ -n "$_p" ]; then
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
  rm -f "/run/muse-$_mode.pid"
}

has_log_limit() {
  _p=$1
  [ -r "/proc/$_p/environ" ] && tr '\0' '\n' <"/proc/$_p/environ" | grep -qx 'MUSE_LOG_MAX_BYTES=262144'
}

# 1. Capture backups WITHOUT ever overwriting the original standalone backup.
umask 077
test ! -L "$STANDALONE_BACKUP" || { echo "ERROR: refusing symlink at $STANDALONE_BACKUP"; exit 1; }
test ! -L "$RUNTIME_BACKUP" || { echo "ERROR: refusing symlink at $RUNTIME_BACKUP"; exit 1; }

if [ "${RUNTIME_ONLY:-0}" -eq 0 ]; then
  mkdir -p /tmp/muse-real-root
  mount -o bind / /tmp/muse-real-root
  REAL_ECHOD=/tmp/muse-real-root/usr/local/bin/echod
  ORIG_ECHOD_SHA=$(sha256sum "$REAL_ECHOD" | awk '{ print $1 }')
  if [ ! -f "$STANDALONE_BACKUP/echod-standalone" ]; then
    mkdir -m 700 -p "$STANDALONE_BACKUP"
    cp -p "$REAL_ECHOD" "$STANDALONE_BACKUP/echod-standalone"
    cp -p /usr/local/bin/hey-muse "$STANDALONE_BACKUP/hey-muse.before"
    cp -p /etc/inittab "$STANDALONE_BACKUP/inittab.before"
    cp -p "$MUSE/run" "$STANDALONE_BACKUP/run.before"
    cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" "$STANDALONE_BACKUP/site-dot_audio.py.before"
    cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" "$STANDALONE_BACKUP/dot_runtime.py.before"
    cp -p "$CHROOT/usr/lib/python3.14/site-packages/voice.py" "$STANDALONE_BACKUP/voice.py.before"
    [ -f "$CHROOT/opt/muse-duplex/dot_audio.py" ] && cp -p "$CHROOT/opt/muse-duplex/dot_audio.py" "$STANDALONE_BACKUP/duplex-dot_audio.py.before"
    [ -f "$CHROOT/opt/muse-duplex/duplex.py" ] && cp -p "$CHROOT/opt/muse-duplex/duplex.py" "$STANDALONE_BACKUP/duplex.py.before"
    (cd "$STANDALONE_BACKUP" && sha256sum echod-standalone hey-muse.before inittab.before run.before *.py.before > SHA256SUMS)
    echo "Created standalone rollback backup in $STANDALONE_BACKUP"
  else
    echo "Preserving existing standalone rollback backup in $STANDALONE_BACKUP"
  fi
  umount /tmp/muse-real-root
  rmdir /tmp/muse-real-root

  (cd "$STANDALONE_BACKUP" && sha256sum -c SHA256SUMS)
  BAK_ECHOD_SHA=$(awk '$2 == "echod-standalone" { print $1 }' "$STANDALONE_BACKUP/SHA256SUMS")
  echo "Verified echod-standalone backup: $BAK_ECHOD_SHA (current on-flash: $ORIG_ECHOD_SHA)"
  if [ -n "${EXPECT_BASE_ECHOD:-}" ]; then
    if [ "$BAK_ECHOD_SHA" != "$EXPECT_BASE_ECHOD" ]; then
      echo "ERROR: backup echod-standalone ($BAK_ECHOD_SHA) != expected ($EXPECT_BASE_ECHOD)" >&2
      exit 1
    fi
    echo "Matched expected baseline echod checksum: $EXPECT_BASE_ECHOD"
  fi
else
  if [ -f "$STANDALONE_BACKUP/SHA256SUMS" ]; then
    (cd "$STANDALONE_BACKUP" && sha256sum -c SHA256SUMS)
    echo "Verified existing standalone backup remains intact in $STANDALONE_BACKUP"
  fi
fi

# Capture a fresh, independent runtime rollback snapshot whenever a duplex runtime exists.
HAVE_RUNTIME_BACKUP=0
if [ -f "$CHROOT/opt/muse-duplex/duplex.py" ] && [ -f "$CHROOT/opt/muse-duplex/dot_audio.py" ]; then
  _rt_new=$RUNTIME_BACKUP.new
  _rt_prev=$RUNTIME_BACKUP.prev
  rm -rf "$_rt_new" "$_rt_prev"
  mkdir -m 700 -p "$_rt_new"
  cp -p "$MUSE/run" "$_rt_new/run.before"
  [ -f "$MUSE/rollback.sh" ] && cp -p "$MUSE/rollback.sh" "$_rt_new/rollback.sh.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" "$_rt_new/site-dot_audio.py.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" "$_rt_new/dot_runtime.py.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/voice.py" "$_rt_new/voice.py.before"
  cp -p "$CHROOT/opt/muse-duplex/dot_audio.py" "$_rt_new/duplex-dot_audio.py.before"
  cp -p "$CHROOT/opt/muse-duplex/duplex.py" "$_rt_new/duplex.py.before"
  (cd "$_rt_new" && sha256sum -- *.before > SHA256SUMS && sha256sum -c SHA256SUMS)
  if [ -d "$RUNTIME_BACKUP" ]; then
    mv "$RUNTIME_BACKUP" "$_rt_prev"
  fi
  mv "$_rt_new" "$RUNTIME_BACKUP"
  rm -rf "$_rt_prev"
  chmod 700 "$RUNTIME_BACKUP"
  chmod 600 "$RUNTIME_BACKUP/SHA256SUMS"
  HAVE_RUNTIME_BACKUP=1
  echo "Created independent runtime rollback backup in $RUNTIME_BACKUP"
fi

# Reject incompatible backups before replacing any live files.
if [ "$RUNTIME_ONLY" -eq 1 ] && [ "$HAVE_RUNTIME_BACKUP" -ne 1 ]; then
  echo "ERROR: missing full-duplex runtime snapshot" >&2
  exit 1
fi
if [ -f "$STANDALONE_BACKUP/SHA256SUMS" ]; then
  sh "$STAGE/rollback.sh" --standalone --dry-run "$STANDALONE_BACKUP"
fi
if [ "$HAVE_RUNTIME_BACKUP" -eq 1 ]; then
  sh "$STAGE/rollback.sh" --runtime --dry-run "$RUNTIME_BACKUP"
fi

# Install rollback.sh first so auto_rollback uses the latest manifest verifier.
cp "$STAGE/rollback.sh" "$MUSE/rollback.sh.new"
chown 0:0 "$MUSE/rollback.sh.new"
chmod 700 "$MUSE/rollback.sh.new"
sync
mv "$MUSE/rollback.sh.new" "$MUSE/rollback.sh"

OLD_LP=$(verified_pid link "-m dot_runtime link")
OLD_VP=$(verified_pid voice "-m dot_runtime voice")
OLD_DP=$(verified_pid duplex "/opt/muse-duplex/duplex.py")

RUNTIME_MUTATED=1

# 2. Prevent BusyBox init from respawning any service midway through file replacement.
if [ -e "$ENABLED" ]; then
  mv "$ENABLED" "$HOLD_ENABLED"
fi

install_file() {
  _src=$1 _dst=$2 _mode=$3
  cp "$_src" "$_dst.new"
  chown 0:0 "$_dst.new"
  chmod "$_mode" "$_dst.new"
  sync
  mv "$_dst.new" "$_dst"
}

# Init may respawn a waiting shell immediately. It must open the new supervisor.
install_file "$STAGE/run" "$MUSE/run" 700

# Stop legacy live.py if running (keep /opt/muse-live/ archived on disk).
rm -f /run/muse-live.enabled
if [ -f /run/muse-live.pid ]; then
  lpid=$(cat /run/muse-live.pid 2>/dev/null || true)
  case "$lpid" in ''|*[!0-9]*) lpid="" ;; esac
  if [ -n "$lpid" ] && [ -r "/proc/$lpid/cmdline" ]; then
    if tr '\0' ' ' <"/proc/$lpid/cmdline" | grep -qF '/opt/muse-live/live.py'; then
      kill -TERM "$lpid" 2>/dev/null || true
      sleep 1
    fi
  fi
  rm -f /run/muse-live.pid
fi

stop_verified duplex "/opt/muse-duplex/duplex.py"
stop_verified voice "-m dot_runtime voice"
stop_verified link "-m dot_runtime link"

# 3. Atomically replace Python runtime, duplex code, and supervisor.
mkdir -p "$CHROOT/opt/muse-duplex"
chmod 755 "$CHROOT/opt" "$CHROOT/opt/muse-duplex"

install_file "$STAGE/dot_audio.py" "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" 644
install_file "$STAGE/dot_runtime.py" "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" 644
install_file "$STAGE/dot_audio.py" "$CHROOT/opt/muse-duplex/dot_audio.py" 644
install_file "$STAGE/duplex.py" "$CHROOT/opt/muse-duplex/duplex.py" 644
chown 0:0 "$CHROOT/usr/lib/python3.14/site-packages/voice.py"
chown -R 0:0 "$CHROOT/etc/musegadget/commands.d"
chmod 755 "$CHROOT/etc/musegadget/commands.d"
chmod 644 "$CHROOT/etc/musegadget/commands.d"/*.json

touch "$MUSE/duplex.enabled"
chmod 644 "$MUSE/duplex.enabled"

# Reset backoff state so BusyBox starts the new services promptly.
rm -f /run/muse-link.backoff /run/muse-voice.backoff /run/muse-duplex.backoff

if [ "${RUNTIME_ONLY:-0}" -eq 0 ]; then
  ECHOD_MUTATED=1
  # 4. Hold and stop echod, unwind bind mounts, atomically install echod-duplex.
  touch /run/techo5/hold
  if pidof echod >/dev/null 2>&1; then
    killall -TERM echod 2>/dev/null || true
    n=0
    while pidof echod >/dev/null 2>&1 && [ "$n" -lt 40 ]; do
      /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
      n=$((n + 1))
    done
    test -z "$(pidof echod || true)" || { echo "ERROR: echod did not stop"; exit 1; }
  fi

  n=0
  while grep -q " $DEST " /proc/mounts && [ "$n" -lt 10 ]; do
    umount "$DEST"
    n=$((n + 1))
  done
  if grep -q " $DEST " /proc/mounts; then
    echo "ERROR: bind mounts remain on $DEST"
    exit 1
  fi

  install_file "$STAGE/echod-duplex" "$DEST" 755
  INSTALLED_SHA=$(sha256sum "$DEST" | awk '{ print $1 }')
  test "$INSTALLED_SHA" = "$ECHOD_SHA" || { echo "ERROR: installed echod hash mismatch"; exit 1; }

  # 5. Add BusyBox init respawn entry for duplex idempotently.
  if ! grep -q '/data/rootdot/muse/run duplex' /etc/inittab; then
    cp /etc/inittab /etc/inittab.new
    printf '%s\n' '::respawn:/data/rootdot/muse/run duplex' >>/etc/inittab.new
    chmod 644 /etc/inittab.new
    mv /etc/inittab.new /etc/inittab
  fi
  sync

  rm -f /run/techo5/hold
  kill -HUP 1
  rm -rf /run/muse-live /run/muse-duplex /run/muse-boost /run/muse-top /run/muse-quiet2
fi

# 6. Release enabled hold so BusyBox init starts all three updated services cleanly.
restore_enabled
sync

# 7. Verify NEW PIDs, MUSE_LOG_MAX_BYTES=262144 on all 3 services, sockets, port, and echod.
ok=0
n=0
while [ "$n" -lt 45 ]; do
  lp=$(verified_pid link "-m dot_runtime link")
  vp=$(verified_pid voice "-m dot_runtime voice")
  dp=$(verified_pid duplex "/opt/muse-duplex/duplex.py")
  if [ -n "$lp" ] && [ "$lp" != "$OLD_LP" ] && has_log_limit "$lp" && \
     [ -n "$vp" ] && [ "$vp" != "$OLD_VP" ] && has_log_limit "$vp" && \
     [ -n "$dp" ] && [ "$dp" != "$OLD_DP" ] && has_log_limit "$dp" && \
     [ -S "$CHROOT/run/musegadget/duplex.sock" ] && \
     [ -S "$CHROOT/run/musegadget/musegadget.sock" ] && \
     [ -e /run/muse-duplex.enabled ] && \
     netstat -ltn 2>/dev/null | grep -q '127\.0\.0\.1:8792 '; then
    if [ "${RUNTIME_ONLY:-0}" -eq 1 ]; then
      ok=1
      break
    fi
    ep=$(pidof echod 2>/dev/null || true)
    if [ -n "$ep" ] && pidof hey-muse >/dev/null 2>&1; then
      exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
      if [ "$exe_sha" = "$ECHOD_SHA" ]; then
        ok=1
        break
      fi
    fi
  fi
  sleep 1
  n=$((n + 1))
done
test "$ok" -eq 1 || { echo "ERROR: verification timed out waiting for updated link/voice/duplex/echod"; exit 1; }
test "$(grep -c ' /usr/local/bin/echod ' /proc/mounts || true)" -eq 0 || { echo "ERROR: unexpected bind mount on $DEST"; exit 1; }

# Verify Muse link registration and dot.list.
chroot "$CHROOT" /usr/bin/python3 -IB - <<'PY'
import json, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect("/run/musegadget/musegadget.sock")
s.sendall(json.dumps(dict(op="muse_name")).encode() + b"\n")
resp = json.loads(s.makefile().readline())
assert resp.get("ok"), f"muse_name failed: {resp}"
print("muse_name OK:", resp.get("muse_name"))

sys.path.insert(0, "/usr/lib/python3.14/site-packages")
import dot_runtime
dot_runtime.drop_privileges()
r = dot_runtime.controls().run("dot.list", {})
assert r.get("ok"), f"dot.list failed: {r}"
print("dot.list OK, clock_valid:", r["payload"].get("clock_valid"))
PY

# Verify standalone rollback backup remains completely intact.
if [ -f "$STANDALONE_BACKUP/SHA256SUMS" ]; then
  "$MUSE/rollback.sh" --standalone --dry-run "$STANDALONE_BACKUP"
fi

rm -rf "$STAGE"
if [ "${RUNTIME_ONLY:-0}" -eq 1 ]; then
  echo "RUNTIME_UPGRADE_OK link=$lp voice=$vp duplex=$dp"
else
  echo "DEPLOY_OK echod_sha=$INSTALLED_SHA link=$lp voice=$vp duplex=$dp"
fi
DEPLOY

echo "=== Deployment verified (runtime_only=$RUNTIME_ONLY) ==="
