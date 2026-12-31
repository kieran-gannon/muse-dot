#!/usr/bin/env bash
# Reproducibly install permanent full-duplex Muse voice on a rooted Echo Dot 2
# (Biscuit) running TECHO5 with an existing standalone Muse Dot setup.
#
# Preserves schedules, alarms, network/Wi-Fi, Tailscale, and Muse pairing.
# Never commits or prints secrets. Automatically rolls back on failure.
#
# Usage:
#   DOT=root@dot.local ./duplex/install.sh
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
    --ssh-opts) need_value "$1" "${2:-}"; SSH_OPTS="$2"; shift ;;
    --ssh-opt) need_value "$1" "${2:-}"; SSH_OPT_ARGS+=("$2"); shift ;;
    --echod) need_value "$1" "${2:-}"; ECHOD_BIN="$2"; shift ;;
    --hey-muse) need_value "$1" "${2:-}"; HEY_MUSE_BIN="$2"; shift ;;
    --expect-base-echod) need_value "$1" "${2:-}"; EXPECT_BASE_ECHOD="$2"; shift ;;
    --force) ALLOW_RINGING=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ] && [ -z "$DOT" ]; then DOT="$1"; shift; fi
      if [ "$#" -gt 0 ]; then echo "Unexpected arg: $1" >&2; exit 2; fi
      break
      ;;
    -*)
      echo "ERROR: unknown option: $1" >&2
      exit 2
      ;;
    *)
      if [ -z "$DOT" ]; then DOT="$1"; else echo "Unexpected arg: $1" >&2; exit 2; fi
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
if [ -n "$EXPECT_BASE_ECHOD" ] && ! printf '%s' "$EXPECT_BASE_ECHOD" | grep -Eq '^[0-9a-f]{64}$'; then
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
DUPLEX_SHA="$(sha256sum "$REPO_ROOT/duplex/duplex.py" | awk '{ print $1 }')"
AUDIO_SHA="$(sha256sum "$REPO_ROOT/standalone/dot_audio.py" | awk '{ print $1 }')"
RUNTIME_SHA="$(sha256sum "$REPO_ROOT/standalone/dot_runtime.py" | awk '{ print $1 }')"
RUN_SHA="$(sha256sum "$REPO_ROOT/standalone/run" | awk '{ print $1 }')"
ROLLBACK_SHA="$(sha256sum "$REPO_ROOT/standalone/rollback.sh" | awk '{ print $1 }')"

echo "=== Local artifact checksums ==="
echo "  echod-duplex:   $ECHOD_SHA"
echo "  duplex.py:      $DUPLEX_SHA"
echo "  dot_audio.py:   $AUDIO_SHA"
echo "  dot_runtime.py: $RUNTIME_SHA"
echo "  run:            $RUN_SHA"
echo "  rollback.sh:    $ROLLBACK_SHA"
if [ -f "$HEY_MUSE_BIN" ]; then
  echo "  hey-muse:     $(sha256sum "$HEY_MUSE_BIN" | awk '{ print $1 }') (verified if matching)"
fi

echo "=== Remote preflight ==="
"${SSH_CMD[@]}" "ALLOW_RINGING=$ALLOW_RINGING sh -s" <<'PREFLIGHT'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

test "$(uname -m)" = "armv7l" || { echo "ERROR: expected armv7l"; exit 1; }
test -x /usr/local/bin/echod || { echo "ERROR: /usr/local/bin/echod missing"; exit 1; }
test -x /usr/local/bin/hey-muse || { echo "ERROR: /usr/local/bin/hey-muse missing"; exit 1; }
test -f /etc/inittab || { echo "ERROR: /etc/inittab missing"; exit 1; }
grep -q 'techo5-run' /etc/inittab || { echo "ERROR: techo5-run missing from /etc/inittab"; exit 1; }
test ! -e /run/techo5/hold || { echo "ERROR: /run/techo5/hold is present"; exit 1; }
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
for mp in /store /data; do
  avail=$(df -k "$mp" | awk 'NR==2 { print $4 }')
  test "${avail:-0}" -ge 102400 || { echo "ERROR: less than 100 MB free on $mp (${avail} KB)"; exit 1; }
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
  echo "DRY RUN complete. No changes made to $DOT."
  exit 0
fi

TMP_STAGE="$(mktemp -d)"
trap 'rm -rf "$TMP_STAGE"' EXIT
cp "$ECHOD_BIN" "$TMP_STAGE/echod-duplex"
cp "$REPO_ROOT/duplex/duplex.py" "$TMP_STAGE/duplex.py"
cp "$REPO_ROOT/standalone/dot_audio.py" "$TMP_STAGE/dot_audio.py"
cp "$REPO_ROOT/standalone/dot_runtime.py" "$TMP_STAGE/dot_runtime.py"
cp "$REPO_ROOT/standalone/run" "$TMP_STAGE/run"
cp "$REPO_ROOT/standalone/rollback.sh" "$TMP_STAGE/rollback.sh"
(cd "$TMP_STAGE" && sha256sum echod-duplex duplex.py dot_audio.py dot_runtime.py run rollback.sh > SHA256SUMS)

echo "=== Staging payload on Dot ==="
"${SSH_CMD[@]}" 'umask 077; test ! -L /data/rootdot/muse-stage || { echo "ERROR: symlink at muse-stage"; exit 1; }; rm -rf /data/rootdot/muse-stage; mkdir -m 700 -p /data/rootdot/muse-stage'
tar -C "$TMP_STAGE" -cf - . | "${SSH_CMD[@]}" 'cd /data/rootdot/muse-stage && tar xf - && sha256sum -c SHA256SUMS'

echo "=== Applying permanent full-duplex deployment (with auto-rollback on error) ==="
"${SSH_CMD[@]}" "ECHOD_SHA='$ECHOD_SHA' EXPECT_BASE_ECHOD='$EXPECT_BASE_ECHOD' sh -s" <<'DEPLOY'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

STAGE=/data/rootdot/muse-stage
BACKUP=/data/rootdot/muse-rollback
MUSE=/data/rootdot/muse
CHROOT=$MUSE/root
DEST=/usr/local/bin/echod
MUTATED=0

auto_rollback() {
  rc=$?
  trap - EXIT
  if [ -d /tmp/muse-real-root ]; then
    umount /tmp/muse-real-root 2>/dev/null || true
    rmdir /tmp/muse-real-root 2>/dev/null || true
  fi
  if [ "$rc" -ne 0 ] && [ "$MUTATED" -eq 1 ]; then
    echo "ERROR: deployment failed (rc=$rc); attempting automatic rollback..." >&2
    if [ -x "$MUSE/rollback.sh" ]; then
      "$MUSE/rollback.sh" --force "$BACKUP" || echo "ERROR: automatic rollback failed!" >&2
    fi
  fi
  exit "$rc"
}
trap auto_rollback EXIT

cd "$STAGE"
sha256sum -c SHA256SUMS

# 1. Capture backups of EVERY file being replaced (including the underlying
#    on-flash echod, never a bind-mounted experimental binary).
mkdir -p /tmp/muse-real-root
mount -o bind / /tmp/muse-real-root
REAL_ECHOD=/tmp/muse-real-root/usr/local/bin/echod
ORIG_ECHOD_SHA=$(sha256sum "$REAL_ECHOD" | awk '{ print $1 }')

umask 077
test ! -L "$BACKUP" || { echo "ERROR: refusing symlink at $BACKUP"; exit 1; }
if [ ! -f "$BACKUP/echod-standalone" ]; then
  mkdir -m 700 -p "$BACKUP"
  cp -p "$REAL_ECHOD" "$BACKUP/echod-standalone"
  cp -p /usr/local/bin/hey-muse "$BACKUP/hey-muse.before"
  cp -p /etc/inittab "$BACKUP/inittab.before"
  cp -p "$MUSE/run" "$BACKUP/run.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py" "$BACKUP/site-dot_audio.py.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py" "$BACKUP/dot_runtime.py.before"
  cp -p "$CHROOT/usr/lib/python3.14/site-packages/voice.py" "$BACKUP/voice.py.before"
  [ -f "$CHROOT/opt/muse-duplex/dot_audio.py" ] && cp -p "$CHROOT/opt/muse-duplex/dot_audio.py" "$BACKUP/duplex-dot_audio.py.before"
  [ -f "$CHROOT/opt/muse-duplex/duplex.py" ] && cp -p "$CHROOT/opt/muse-duplex/duplex.py" "$BACKUP/duplex.py.before"
  (cd "$BACKUP" && sha256sum echod-standalone hey-muse.before inittab.before run.before *.py.before > SHA256SUMS)
  echo "Created rollback backup in $BACKUP"
else
  echo "Preserving existing rollback backup in $BACKUP"
fi
umount /tmp/muse-real-root
rmdir /tmp/muse-real-root

# Verify backup checksums before touching anything on the device.
(cd "$BACKUP" && sha256sum -c SHA256SUMS)
BAK_ECHOD_SHA=$(awk '$2 == "echod-standalone" { print $1 }' "$BACKUP/SHA256SUMS")
echo "Verified echod-standalone backup: $BAK_ECHOD_SHA (current on-flash: $ORIG_ECHOD_SHA)"
if [ -n "${EXPECT_BASE_ECHOD:-}" ]; then
  if [ "$BAK_ECHOD_SHA" != "$EXPECT_BASE_ECHOD" ]; then
    echo "ERROR: backup echod-standalone ($BAK_ECHOD_SHA) != expected ($EXPECT_BASE_ECHOD)" >&2
    exit 1
  fi
  echo "Matched expected baseline echod checksum: $EXPECT_BASE_ECHOD"
fi

# Install rollback script early so auto_rollback can use it if anything fails.
cp "$STAGE/rollback.sh" "$MUSE/rollback.sh.new"
chmod 700 "$MUSE/rollback.sh.new"
mv "$MUSE/rollback.sh.new" "$MUSE/rollback.sh"

MUTATED=1

# 2. Stop legacy live.py if running (keep /opt/muse-live/ archived on disk).
rm -f /run/muse-live.enabled
if [ -f /run/muse-live.pid ]; then
  lpid=$(cat /run/muse-live.pid 2>/dev/null || true)
  if [ -n "$lpid" ] && [ -r "/proc/$lpid/cmdline" ]; then
    if tr '\0' ' ' <"/proc/$lpid/cmdline" | grep -q '/opt/muse-live/live.py'; then
      kill -TERM "$lpid" 2>/dev/null || true
      sleep 1
    fi
  fi
  rm -f /run/muse-live.pid
fi

# 3. Stop any manually launched duplex.py before BusyBox takes over.
if [ -f /run/muse-duplex.pid ]; then
  dpid=$(cat /run/muse-duplex.pid 2>/dev/null || true)
  if [ -n "$dpid" ] && [ -r "/proc/$dpid/cmdline" ]; then
    if tr '\0' ' ' <"/proc/$dpid/cmdline" | grep -q '/opt/muse-duplex/duplex.py'; then
      kill -TERM "$dpid" 2>/dev/null || true
      n=0
      while [ "$n" -lt 20 ] && kill -0 "$dpid" 2>/dev/null; do
        /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
        n=$((n + 1))
      done
      kill -KILL "$dpid" 2>/dev/null || true
    fi
  fi
  rm -f /run/muse-duplex.pid
fi

# 4. Sync Python runtime and duplex code, normalize ownership to root:root.
mkdir -p "$CHROOT/opt/muse-duplex"
chmod 755 "$CHROOT/opt" "$CHROOT/opt/muse-duplex"
cp "$STAGE/dot_audio.py" "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.new"
chmod 644 "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.new"
chown 0:0 "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.new"
mv "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py.new" "$CHROOT/usr/lib/python3.14/site-packages/dot_audio.py"

cp "$STAGE/dot_audio.py" "$CHROOT/opt/muse-duplex/dot_audio.py.new"
chmod 644 "$CHROOT/opt/muse-duplex/dot_audio.py.new"
chown 0:0 "$CHROOT/opt/muse-duplex/dot_audio.py.new"
mv "$CHROOT/opt/muse-duplex/dot_audio.py.new" "$CHROOT/opt/muse-duplex/dot_audio.py"

cp "$STAGE/duplex.py" "$CHROOT/opt/muse-duplex/duplex.py.new"
chmod 644 "$CHROOT/opt/muse-duplex/duplex.py.new"
chown 0:0 "$CHROOT/opt/muse-duplex/duplex.py.new"
mv "$CHROOT/opt/muse-duplex/duplex.py.new" "$CHROOT/opt/muse-duplex/duplex.py"

cp "$STAGE/dot_runtime.py" "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.new"
chmod 644 "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.new"
chown 0:0 "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.new"
mv "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py.new" "$CHROOT/usr/lib/python3.14/site-packages/dot_runtime.py"

chown 0:0 "$CHROOT/usr/lib/python3.14/site-packages/voice.py"
chown -R 0:0 "$CHROOT/etc/musegadget/commands.d"
chmod 755 "$CHROOT/etc/musegadget/commands.d"
chmod 644 "$CHROOT/etc/musegadget/commands.d"/*.json

# 5. Install updated supervisor and enable persistent duplex marker.
cp "$STAGE/run" "$MUSE/run.new"
chmod 700 "$MUSE/run.new"
mv "$MUSE/run.new" "$MUSE/run"
touch "$MUSE/duplex.enabled"
chmod 644 "$MUSE/duplex.enabled"

# 6. Hold and stop echod, unwind bind mounts, atomically install echod-duplex.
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

cp "$STAGE/echod-duplex" "$DEST.new"
chmod 755 "$DEST.new"
sync
mv "$DEST.new" "$DEST"
sync

INSTALLED_SHA=$(sha256sum "$DEST" | awk '{ print $1 }')
test "$INSTALLED_SHA" = "$ECHOD_SHA" || { echo "ERROR: installed echod hash mismatch"; exit 1; }

# 7. Add BusyBox init respawn entry for duplex idempotently.
if ! grep -q '/data/rootdot/muse/run duplex' /etc/inittab; then
  cp /etc/inittab /etc/inittab.new
  printf '%s\n' '::respawn:/data/rootdot/muse/run duplex' >>/etc/inittab.new
  chmod 644 /etc/inittab.new
  mv /etc/inittab.new /etc/inittab
fi
sync

# 8. Resume echod and reload BusyBox init (starts supervised duplex).
rm -f /run/techo5/hold
kill -HUP 1

# 9. Clean up old experimental tmpfs staging copies.
rm -rf /run/muse-live /run/muse-duplex /run/muse-boost /run/muse-top /run/muse-quiet2

# 10. Verify startup and exact running binary hash.
ok=0
n=0
while [ "$n" -lt 45 ]; do
  ep=$(pidof echod 2>/dev/null || true)
  dp=$(cat /run/muse-duplex.pid 2>/dev/null || true)
  if [ -n "$ep" ] && [ -n "$dp" ] && kill -0 "$dp" 2>/dev/null && \
     pidof hey-muse >/dev/null 2>&1 && \
     [ -S "$CHROOT/run/musegadget/duplex.sock" ] && \
     [ -e /run/muse-duplex.enabled ]; then
    exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
    if [ "$exe_sha" = "$ECHOD_SHA" ]; then
      ok=1
      break
    fi
  fi
  sleep 1
  n=$((n + 1))
done
test "$ok" -eq 1 || { echo "ERROR: verification timed out waiting for echod/hey-muse/duplex"; exit 1; }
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

rm -rf "$STAGE"
echo "DEPLOY_OK echod_sha=$INSTALLED_SHA"
DEPLOY

echo "=== Permanent full-duplex deployment verified ==="
