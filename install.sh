#!/usr/bin/env bash
# Fresh, zero-to-continuous-calls Muse Dot installer for a rooted Echo Dot 2
# (Biscuit) running TECHO5 with no existing Muse Dot installation.
#
# Automates docs/installation.md phases 2-6 and then runs ./duplex/install.sh
# for permanent continuous-call operation (half-duplex by default; experimental
# full-duplex opt-in). Rooting, TECHO5 flashing, and BLE pairing stay manual.
#
# Usage:
#   ./install.sh root@dot.local --pair-dir ./muse-pair [options]
#
# Options:
#   --pair-dir DIR       Exported pairing files: identity.json, pairing.json,
#                        sdk_token, plus muse-ca.pem or ca-certificates.crt (required)
#   --ca-bundle FILE     CA bundle to install as muse-ca.pem (overrides --pair-dir)
#   --timezone ZONE      IANA timezone for local controls (default: America/New_York)
#   --zig PATH           Zig 0.13.0 binary (default: zig on PATH)
#   --sdk DIR            Existing meta/muse-gadget-sdk checkout (default: local/sdk)
#   --ssh-opts "OPTS"    Extra ssh options as one string (legacy)
#   --ssh-opt OPT        Extra ssh option; repeatable for paths with spaces
#   --force-schedules    Bypass imminent-alarm/timer check on stock TECHO5
#   --dry-run            Run local and remote preflight only; change nothing
#   --rebuild            Rebuild hey-muse, echod, and echod-duplex before installing
#   -h, --help           Show this help
#
# Refuses any Dot that already has /data/rootdot (use ./duplex/install.sh for
# upgrades). Uses an exclusive transaction marker so cleanup only ever deletes
# files created by this run. If a step fails after cutover begins, it restores
# stock TECHO5 and archives the partial install; if only the final continuous-call
# step fails, the Dot is left on verified standalone Muse Dot.
set -euo pipefail
umask 077

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
SDK_PIN="04ecfc85d6fa0ace66248d7dc781fc690ac39f21"
DEFAULT_TIMEZONE="America/New_York"

DOT="${DOT:-}"
SSH_OPTS="${SSH_OPTS:-}"
SSH_OPT_ARGS=()
PAIR_DIR=""
CA_BUNDLE=""
TIMEZONE="$DEFAULT_TIMEZONE"
ZIG="${ZIG:-zig}"
SDK_DIR="$REPO_ROOT/local/sdk"
FORCE_SCHEDULES=0
DRY_RUN=0
REBUILD=0

ART_HEY="$REPO_ROOT/local/ww/arm/hey-muse"
ART_ECHOD="$REPO_ROOT/local/ww/echod"
ART_ECHOD_DUPLEX="$REPO_ROOT/local/ww/echod-duplex"

T=""
TX_ID=""
DOT_ROOT_CREATED=0
CUTOVER_REACHED=0
ARM_ROLLBACK=0

die() {
  echo "ERROR: $*" >&2
  exit 1
}

need_value() {
  if [ "$#" -lt 2 ] || [ -z "$2" ]; then
    echo "ERROR: option $1 requires a non-empty value" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --pair-dir) need_value "$1" "${2:-}"; PAIR_DIR="$2"; shift ;;
    --ca-bundle) need_value "$1" "${2:-}"; CA_BUNDLE="$2"; shift ;;
    --timezone) need_value "$1" "${2:-}"; TIMEZONE="$2"; shift ;;
    --zig) need_value "$1" "${2:-}"; ZIG="$2"; shift ;;
    --sdk) need_value "$1" "${2:-}"; SDK_DIR="$2"; shift ;;
    --ssh-opts) need_value "$1" "${2:-}"; SSH_OPTS="$2"; shift ;;
    --ssh-opt) need_value "$1" "${2:-}"; SSH_OPT_ARGS+=("$2"); shift ;;
    --force-schedules) FORCE_SCHEDULES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --rebuild) REBUILD=1 ;;
    -h|--help)
      sed -n '2,30p' "$0"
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

# --- [1/7] Local validation & preflight ------------------------------------

if ! command -v python3 >/dev/null 2>&1; then
  die "python3 is required on the build machine"
fi
python3 - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit(f"ERROR: Python 3.11+ required (found {sys.version.split()[0]})")
PY

if [ -z "$PAIR_DIR" ]; then
  echo "ERROR: --pair-dir is required (identity.json, pairing.json, sdk_token, and muse-ca.pem from docs/pairing.md)" >&2
  exit 2
fi
if [ ! -d "$PAIR_DIR" ]; then
  echo "ERROR: pair directory not found: $PAIR_DIR" >&2
  exit 2
fi
PAIR_DIR="$(cd "$PAIR_DIR" && pwd)"
if [ -e "$PAIR_DIR/rejected.json" ]; then
  echo "ERROR: $PAIR_DIR contains rejected.json; re-pair in the Muse app (docs/pairing.md)" >&2
  exit 2
fi
for f in identity.json pairing.json sdk_token; do
  p="$PAIR_DIR/$f"
  if [ -L "$p" ] || [ ! -f "$p" ] || [ ! -s "$p" ]; then
    echo "ERROR: missing, empty, or symlinked pairing file: $p" >&2
    exit 2
  fi
done
# Validate pairing JSON structure without printing credential contents.
python3 - "$PAIR_DIR" <<'PY' || exit 2
import json, sys
from pathlib import Path
d = Path(sys.argv[1])
for name in ("identity.json", "pairing.json"):
    try:
        obj = json.loads((d / name).read_text(encoding="utf-8"))
    except Exception:
        raise SystemExit(f"ERROR: {name} is not valid JSON")
    if not isinstance(obj, dict) or not obj:
        raise SystemExit(f"ERROR: {name} must be a non-empty JSON object")
tok = (d / "sdk_token").read_text(encoding="utf-8").strip()
if not tok or any(ch.isspace() or ord(ch) < 32 for ch in tok):
    raise SystemExit("ERROR: sdk_token must be a non-empty single-line token")
PY

CA_SRC=""
if [ -n "$CA_BUNDLE" ]; then
  CA_SRC="$CA_BUNDLE"
elif [ -f "$PAIR_DIR/muse-ca.pem" ]; then
  CA_SRC="$PAIR_DIR/muse-ca.pem"
elif [ -f "$PAIR_DIR/ca-certificates.crt" ]; then
  CA_SRC="$PAIR_DIR/ca-certificates.crt"
else
  echo "ERROR: no CA bundle found ($PAIR_DIR/muse-ca.pem, $PAIR_DIR/ca-certificates.crt, or --ca-bundle FILE)" >&2
  exit 2
fi
if [ ! -f "$CA_SRC" ] || [ ! -s "$CA_SRC" ]; then
  echo "ERROR: CA bundle missing or empty: $CA_SRC" >&2
  exit 2
fi
CA_CERTS="$(grep -c '^-----BEGIN CERTIFICATE-----' "$CA_SRC" || true)"
if [ "${CA_CERTS:-0}" -lt 1 ]; then
  echo "ERROR: CA bundle has no PEM certificates: $CA_SRC" >&2
  exit 2
fi

case "$TIMEZONE" in
  ''|*[!A-Za-z0-9_/+.-]*)
    echo "ERROR: invalid characters in timezone: $TIMEZONE" >&2
    exit 2
    ;;
esac
if ! python3 - "$TIMEZONE" <<'PY'
import sys
from zoneinfo import ZoneInfo
try:
    ZoneInfo(sys.argv[1])
except Exception:
    raise SystemExit(1)
PY
then
  echo "ERROR: unknown IANA timezone: $TIMEZONE" >&2
  exit 2
fi

case "$SDK_DIR" in
  /*) ;;
  *) SDK_DIR="$REPO_ROOT/$SDK_DIR" ;;
esac
if [ -d "$SDK_DIR" ]; then
  SDK_DIR="$(cd "$SDK_DIR" && pwd)"
fi

SSH_CMD=(ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
if [ -n "$SSH_OPTS" ]; then
  read -r -a _legacy_ssh_opts <<<"$SSH_OPTS"
  SSH_CMD+=("${_legacy_ssh_opts[@]}")
fi
if [ "${#SSH_OPT_ARGS[@]}" -gt 0 ]; then
  SSH_CMD+=("${SSH_OPT_ARGS[@]}")
fi
SSH_CMD+=(-- "$DOT")

echo "=== [1/7] Local preflight ==="
for cmd in ssh tar sha256sum git; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    die "required command not found: $cmd"
  fi
done

NEED_HEY=0
NEED_ECHOD=0
NEED_DUPLEX=0
if [ "$REBUILD" -eq 1 ]; then
  NEED_HEY=1
  NEED_ECHOD=1
  NEED_DUPLEX=1
else
  if [ ! -f "$ART_HEY" ]; then NEED_HEY=1; fi
  if [ ! -f "$ART_ECHOD" ]; then NEED_ECHOD=1; fi
  if [ ! -f "$ART_ECHOD_DUPLEX" ]; then NEED_DUPLEX=1; fi
fi

ZIG_BIN=""
if [ "$NEED_HEY" -eq 1 ]; then
  ZIG_BIN="$(command -v "$ZIG" 2>/dev/null || true)"
  if [ -z "$ZIG_BIN" ]; then
    die "Zig 0.13.0 not found (install Zig 0.13.0 or pass --zig PATH)"
  fi
  ZVER="$("$ZIG_BIN" version 2>/dev/null || true)"
  if [ "$ZVER" != "0.13.0" ]; then
    die "Zig 0.13.0 required, found ${ZVER:-unknown} at $ZIG_BIN"
  fi
fi

if [ "$NEED_ECHOD" -eq 1 ] || [ "$NEED_DUPLEX" -eq 1 ]; then
  if ! command -v go >/dev/null 2>&1; then
    die "Go 1.27.3 required to build echod (not found on PATH)"
  fi
  GVER="$(go version | awk '{ print $3 }')"
  case "$GVER" in
    go1.27.*) ;;
    *) die "Go 1.27.x required (pinned 1.27.3), found $GVER" ;;
  esac
fi

if [ -e "$SDK_DIR" ]; then
  SDK_ACTUAL="$(git -C "$SDK_DIR" rev-parse HEAD 2>/dev/null || true)"
  if [ -z "$SDK_ACTUAL" ]; then
    die "SDK path is not a git checkout: $SDK_DIR"
  fi
  if [ "$SDK_ACTUAL" != "$SDK_PIN" ]; then
    die "SDK checkout at $SDK_DIR is not the pinned revision; run: git -C $SDK_DIR checkout --detach $SDK_PIN"
  fi
  if [ -n "$(git -C "$SDK_DIR" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
    die "SDK checkout at $SDK_DIR has local modifications; use a clean checkout"
  fi
  SDK_STATUS="present at pinned revision"
else
  SDK_STATUS="will clone into $SDK_DIR"
fi

if [ "$NEED_HEY" -eq 1 ]; then HEY_STATUS="will build"; else HEY_STATUS="present"; fi
if [ "$NEED_ECHOD" -eq 1 ]; then ECHOD_STATUS="will build"; else ECHOD_STATUS="present"; fi
if [ "$NEED_DUPLEX" -eq 1 ]; then DUPLEX_STATUS="will build"; else DUPLEX_STATUS="present"; fi
echo "  target:       $DOT"
echo "  timezone:     $TIMEZONE"
echo "  mode:         half-duplex default (experimental full-duplex opt-in)"
echo "  pair dir:     $PAIR_DIR"
echo "  CA bundle:    $CA_SRC ($CA_CERTS certificates)"
echo "  SDK:          $SDK_STATUS"
echo "  hey-muse:     $HEY_STATUS"
echo "  echod:        $ECHOD_STATUS"
echo "  echod-duplex: $DUPLEX_STATUS"

# --- [2/7] Remote preflight ------------------------------------------------

echo "=== [2/7] Remote preflight ==="
"${SSH_CMD[@]}" 'sh -s' <<'PREFLIGHT'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

[ "$(uname -m)" = "armv7l" ] || fail "expected armv7l, got $(uname -m)"
[ -x /usr/local/bin/echod ] || fail "/usr/local/bin/echod missing; install TECHO5 Dot first (docs/fresh-device-testing.md)"
[ -f /etc/inittab ] || fail "/etc/inittab missing"
grep -q 'techo5-run' /etc/inittab || fail "TECHO5 techo5-run entry missing from /etc/inittab"
command -v apk >/dev/null 2>&1 || fail "apk not found; TECHO5 Dot expected"
if [ ! -e /run/techo5/ntp-set ]; then
  fail "clock not synced yet (missing /run/techo5/ntp-set); wait for NTP and retry"
fi
if [ -e /run/techo5/hold ]; then
  fail "/run/techo5/hold is present; confirm no maintenance is active, clear it, and retry"
fi
if [ -e /data/rootdot ] || [ -L /data/rootdot ]; then
  fail "/data/rootdot already exists; this installer is fresh-install only (use ./duplex/install.sh for upgrades, or inspect/remove the old directory)"
fi
if [ -e /usr/local/bin/hey-muse ]; then
  fail "/usr/local/bin/hey-muse already exists; existing installation detected"
fi
if [ -L /data/misc/echolocal/state.json ] || [ ! -f /data/misc/echolocal/state.json ] || [ ! -s /data/misc/echolocal/state.json ]; then
  fail "missing or invalid /data/misc/echolocal/state.json"
fi
if grep -Eq ':(23170|23171):' /etc/passwd; then
  fail "UID/GID 23170 or 23171 already present in /etc/passwd"
fi
if grep -Eq ':23170:' /etc/group; then
  fail "GID 23170 already present in /etc/group"
fi
for spec in /store:102400 /data:256000; do
  mp=${spec%:*}
  min=${spec#*:}
  avail=$(df -k "$mp" | awk 'NR==2 { print $4 }')
  if [ "${avail:-0}" -lt "$min" ]; then
    fail "insufficient free space on $mp (${avail:-0} KB < $min KB)"
  fi
done
if [ -e /data/rootdot.aborted ]; then
  echo "NOTE: /data/rootdot.aborted exists from a previous attempt; remove it later to reclaim space"
fi
echo "preflight OK: armv7l, free /data=$(df -k /data | awk 'NR==2 { print $4 }') KB"
PREFLIGHT

# Check stock TECHO5 state.json for imminent alarms/timers (best-effort; stock
# TECHO5 does not expose a live ringing API before Muse Dot is installed).
if [ "$FORCE_SCHEDULES" -eq 0 ]; then
  _pre_state="$(mktemp)"
  "${SSH_CMD[@]}" 'cat /data/misc/echolocal/state.json' >"$_pre_state"
  python3 - "$_pre_state" <<'PY' || { rm -f "$_pre_state"; exit 1; }
import json, sys, time
from datetime import datetime, timezone

try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        s = json.load(fh)
except Exception:
    raise SystemExit("ERROR: stock /data/misc/echolocal/state.json is not valid JSON")
now = time.time()

def check_list(items, kind):
    if not isinstance(items, list):
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("enabled") is False:
            continue
        if item.get("ringing") or item.get("state") in ("ringing", "snoozed"):
            raise SystemExit(f"ERROR: active {kind} is ringing or snoozed; stop it or pass --force-schedules")
        for key in ("due_at", "next_fire", "fire_at", "ends_at"):
            val = item.get(key)
            if isinstance(val, str):
                try:
                    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    delta = dt.timestamp() - now
                    if -60 <= delta <= 120:
                        raise SystemExit(f"ERROR: {kind} is due within 2 minutes; wait or pass --force-schedules")
                except ValueError:
                    pass
        rem = item.get("remaining_seconds")
        if isinstance(rem, (int, float)) and 0 <= rem <= 120 and item.get("state") in ("running", "scheduled"):
            raise SystemExit(f"ERROR: {kind} is due within 2 minutes; wait or pass --force-schedules")

alarms = s.get("alarms")
if isinstance(alarms, dict):
    check_list(alarms.get("items") or alarms.get("list") or [], "alarm")
else:
    check_list(alarms or [], "alarm")
timers = s.get("timers")
if isinstance(timers, dict):
    check_list(timers.get("items") or timers.get("list") or [], "timer")
else:
    check_list(timers or [], "timer")
print("stock schedule check OK (no imminent alarms/timers found)")
PY
  rm -f "$_pre_state"
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "DRY RUN complete. No changes were made to $DOT or the local tree."
  exit 0
fi

# --- [3/7] Build pinned artifacts ------------------------------------------

echo "=== [3/7] Building pinned artifacts ==="
if [ "$REBUILD" -eq 1 ]; then
  rm -f "$ART_HEY" "$ART_ECHOD" "$ART_ECHOD_DUPLEX"
fi

if [ ! -d "$SDK_DIR" ]; then
  echo "Cloning pinned Meta Muse Gadget SDK into $SDK_DIR..."
  mkdir -p "$(dirname "$SDK_DIR")"
  git clone https://github.com/meta/muse-gadget-sdk.git "$SDK_DIR"
  git -C "$SDK_DIR" checkout --detach --quiet "$SDK_PIN"
fi
SDK_ACTUAL="$(git -C "$SDK_DIR" rev-parse HEAD 2>/dev/null || true)"
if [ "$SDK_ACTUAL" != "$SDK_PIN" ]; then
  die "SDK checkout at $SDK_DIR is not the pinned revision $SDK_PIN"
fi

if [ "$NEED_HEY" -eq 1 ]; then
  echo "Building hey-muse (Zig 0.13.0)..."
  ( cd "$REPO_ROOT" && bash wake/build-arm.sh local/ww/arm "$SDK_DIR" "$ZIG_BIN" )
fi
if [ ! -s "$ART_HEY" ]; then
  die "hey-muse build did not produce $ART_HEY"
fi

if [ "$NEED_ECHOD" -eq 1 ]; then
  echo "Building standalone echod..."
  ( cd "$REPO_ROOT" && python3 wake/build-daemon.py )
fi
if [ ! -s "$ART_ECHOD" ]; then
  die "echod build did not produce $ART_ECHOD"
fi

if [ "$NEED_DUPLEX" -eq 1 ]; then
  echo "Building continuous-call echod..."
  ( cd "$REPO_ROOT" && MUSE_DUPLEX=1 python3 wake/build-daemon.py )
fi
if [ ! -s "$ART_ECHOD_DUPLEX" ]; then
  die "echod-duplex build did not produce $ART_ECHOD_DUPLEX"
fi

ECHOD_SHA="$(sha256sum "$ART_ECHOD" | awk '{ print $1 }')"
HEY_SHA="$(sha256sum "$ART_HEY" | awk '{ print $1 }')"
DUPLEX_SHA="$(sha256sum "$ART_ECHOD_DUPLEX" | awk '{ print $1 }')"
echo "  echod:        $ECHOD_SHA"
echo "  hey-muse:     $HEY_SHA"
echo "  echod-duplex: $DUPLEX_SHA"

TX_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$-$(python3 -c 'import secrets; print(secrets.token_hex(4))')"
T="$(mktemp -d)"
cleanup() {
  rc=$?
  trap - EXIT
  if [ "$rc" -ne 0 ]; then
    if [ "$ARM_ROLLBACK" -eq 1 ]; then
      ARM_ROLLBACK=0
      echo "ERROR: install failed after cutover began; restoring stock TECHO5 on $DOT..." >&2
      if "${SSH_CMD[@]}" 'sh /data/rootdot/backup/rollback-stock.sh'; then
        if "${SSH_CMD[@]}" 'ts=$(date +%Y%m%d%H%M%S); mv /data/rootdot "/data/rootdot.aborted.$ts" && echo "archived /data/rootdot as /data/rootdot.aborted.$ts"'; then
          echo "Restored stock TECHO5 on $DOT; partial install archived under /data/rootdot.aborted.* (safe to inspect/delete)." >&2
        else
          echo "WARNING: restored stock TECHO5 but could not archive /data/rootdot; remove or move it before retrying." >&2
        fi
      else
        echo "ERROR: automatic stock rollback failed. Recover over SSH with:" >&2
        echo "  ssh $DOT 'sh /data/rootdot/backup/rollback-stock.sh'" >&2
        echo "  If echod is still held stopped after verifying /usr/local/bin/echod:" >&2
        echo "  ssh $DOT 'rm -f /run/techo5/hold && kill -HUP 1'" >&2
      fi
    elif [ "$DOT_ROOT_CREATED" -eq 1 ] && [ "$CUTOVER_REACHED" -eq 0 ]; then
      echo "ERROR: install failed before cutover; cleaning up transaction-owned /data/rootdot ($TX_ID)..." >&2
      if ! "${SSH_CMD[@]}" "TX_ID='$TX_ID' sh -s" <<'TXCLEAN'
set -eu
MARKER=/data/rootdot/.muse-install-tx
if [ -L /data/rootdot ] || [ ! -d /data/rootdot ]; then
  echo "WARNING: /data/rootdot is missing or a symlink; refusing cleanup" >&2
  exit 1
fi
if [ -L "$MARKER" ] || [ ! -f "$MARKER" ]; then
  echo "WARNING: missing transaction marker; refusing to remove /data/rootdot" >&2
  exit 1
fi
ACTUAL=$(cat "$MARKER")
if [ "$ACTUAL" != "$TX_ID" ]; then
  echo "WARNING: transaction marker mismatch; refusing to remove /data/rootdot" >&2
  exit 1
fi
rm -rf /data/rootdot
echo "removed transaction-owned /data/rootdot"
TXCLEAN
      then
        echo "WARNING: could not safely clean up /data/rootdot on $DOT; inspect it before retrying." >&2
      fi
    fi
  fi
  if [ -n "$T" ] && [ -d "$T" ]; then
    rm -rf -- "$T"
  fi
  exit "$rc"
}
trap cleanup EXIT

# --- [4/7] Stage & upload payload and pairing files ------------------------

echo "=== [4/7] Staging and uploading payload ==="
mkdir -p "$T/payload" "$T/commands" "$T/pair"
python3 "$REPO_ROOT/controls/define.py" --timezone "$TIMEZONE" --output "$T/commands"
cp "$ART_ECHOD" "$T/payload/echod"
cp "$ART_HEY" "$T/payload/hey-muse"
cp "$REPO_ROOT/standalone/run" \
   "$REPO_ROOT/standalone/provision.sh" \
   "$REPO_ROOT/standalone/dot_audio.py" \
   "$REPO_ROOT/standalone/dot_runtime.py" \
   "$REPO_ROOT/standalone/rollback.sh" \
   "$REPO_ROOT/standalone/rollback-stock.sh" \
   "$REPO_ROOT/voice.py" \
   "$REPO_ROOT/controls/dot.py" \
   "$T/payload/"
cp -R "$T/commands" "$T/payload/commands"
cp -R "$SDK_DIR/linux/src/musegadget" "$T/payload/musegadget"
(
  cd "$T/payload"
  find . -type f ! -name SHA256SUMS -printf '%P\n' | LC_ALL=C sort >"$T/files.txt"
  while IFS= read -r f; do
    sha256sum -- "$f"
  done <"$T/files.txt" >SHA256SUMS
)
rm -f "$T/files.txt"
if [ ! -s "$T/payload/SHA256SUMS" ]; then
  die "failed to generate payload SHA256SUMS"
fi

cp "$PAIR_DIR/identity.json" "$PAIR_DIR/pairing.json" "$PAIR_DIR/sdk_token" "$T/pair/"
cp "$CA_SRC" "$T/pair/muse-ca.pem"
(
  cd "$T/pair"
  sha256sum identity.json pairing.json sdk_token muse-ca.pem >SHA256SUMS
)

# Exclusively claim /data/rootdot so concurrent or pre-existing installs fail safely.
"${SSH_CMD[@]}" "TX_ID='$TX_ID' sh -s" <<'CLAIM'
set -eu
umask 077
if [ -e /data/rootdot ] || [ -L /data/rootdot ]; then
  echo "ERROR: /data/rootdot already exists; refusing to overwrite" >&2
  exit 1
fi
mkdir -m 700 /data/rootdot
printf '%s\n' "$TX_ID" >/data/rootdot/.muse-install-tx
chown 0:0 /data/rootdot /data/rootdot/.muse-install-tx
chmod 600 /data/rootdot/.muse-install-tx
mkdir -m 700 /data/rootdot/muse /data/rootdot/stage /data/rootdot/backup /data/rootdot/pair-import
chown 0:0 /data/rootdot/muse /data/rootdot/stage /data/rootdot/backup /data/rootdot/pair-import
CLAIM
DOT_ROOT_CREATED=1

tar -C "$T/payload" -cf - . | "${SSH_CMD[@]}" 'cd /data/rootdot/stage && tar xf - && chown -R 0:0 . && sha256sum -c SHA256SUMS >/dev/null && echo "payload checksums OK"'
tar -C "$T/pair" -cf - identity.json pairing.json sdk_token muse-ca.pem SHA256SUMS | "${SSH_CMD[@]}" 'cd /data/rootdot/pair-import && tar xf - && chown -R 0:0 . && chmod 600 identity.json pairing.json sdk_token muse-ca.pem SHA256SUMS && sha256sum -c SHA256SUMS >/dev/null && echo "pairing checksums OK"'

# --- [5/7] Create isolated Alpine ARMv7 chroot -----------------------------

echo "=== [5/7] Preparing Alpine v3.24 chroot on Dot (downloading packages) ==="
"${SSH_CMD[@]}" 'sh -se' <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

cd /data/rootdot/muse
if [ -L root ]; then
  echo "ERROR: refusing symlink at /data/rootdot/muse/root" >&2
  exit 1
fi
mkdir -p root/etc/apk/keys root/dev/shm root/tmp root/run root/var/lib/musegadget
cp /etc/apk/keys/*.pub root/etc/apk/keys/
cp /etc/resolv.conf root/etc/
printf '%s\n' \
  https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
  https://dl-cdn.alpinelinux.org/alpine/v3.24/community \
  >root/etc/apk/repositories
apk --root "$PWD/root" --initdb --no-cache --no-scripts add \
  python3 py3-cryptography py3-websockets busybox ca-certificates-bundle tzdata

s=/data/rootdot/stage
p=root/usr/lib/python3.14/site-packages
if [ ! -d "$p" ]; then
  echo "ERROR: expected Python 3.14 site-packages in Alpine v3.24 chroot ($p); did the pinned Alpine image change?" >&2
  exit 1
fi
mkdir -p root/usr/local/lib/muse-dot root/etc/musegadget/commands.d
cp -r "$s/musegadget" "$p/"
cp "$s/voice.py" "$s/dot_audio.py" "$s/dot_runtime.py" "$p/"
cp "$s/dot.py" root/usr/local/lib/muse-dot/
cp "$s"/commands/*.json root/etc/musegadget/commands.d/
chown -R 0:0 "$p/musegadget" "$p/voice.py" "$p/dot_audio.py" "$p/dot_runtime.py" \
             root/etc/musegadget root/usr/local/lib/muse-dot
chmod -R a+rX "$p/musegadget" root/etc/musegadget root/usr/local/lib/muse-dot
chmod 644 "$p/voice.py" "$p/dot_audio.py" "$p/dot_runtime.py"
chmod 755 root root/usr root/usr/local root/usr/local/lib root/etc root/var root/var/lib root/run root/dev
cp "$s/run" run
cp "$s/rollback.sh" rollback.sh
chown 0:0 run rollback.sh
chmod 700 run rollback.sh
sync
echo "chroot prepared (Alpine v3.24)"
DOTSH

# --- [6/7] Cutover: stop echod, take FINAL backup, install & supervise -----

echo "=== [6/7] Stopping echod, saving final stock backup, and cutting over ==="
# Stage rollback-stock.sh and take an initial verified backup BEFORE holding/stopping echod.
# Checking /run/techo5/hold and echod here prevents rollback from touching an external hold.
"${SSH_CMD[@]}" 'sh -se' <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

BACKUP=/data/rootdot/backup
STAGE=/data/rootdot/stage
if [ -e /run/techo5/hold ]; then
  echo "ERROR: /run/techo5/hold already present" >&2
  exit 1
fi
if ! pidof echod >/dev/null 2>&1; then
  echo "ERROR: echod is not running; cannot cut over" >&2
  exit 1
fi
for f in /usr/local/bin/echod /etc/inittab /data/misc/echolocal/state.json; do
  if [ -L "$f" ] || [ ! -f "$f" ] || [ ! -s "$f" ]; then
    echo "ERROR: missing, empty, or symlinked $f" >&2
    exit 1
  fi
done
cd "$BACKUP"
cp -p /usr/local/bin/echod echod
cp -p /etc/inittab inittab
cp -p /data/misc/echolocal/state.json state.json
cp "$STAGE/rollback-stock.sh" rollback-stock.sh
chown 0:0 echod inittab state.json rollback-stock.sh
chmod 755 echod
chmod 644 inittab
chmod 600 state.json
chmod 700 rollback-stock.sh
sha256sum echod inittab state.json >SHA256SUMS
chown 0:0 SHA256SUMS
chmod 600 SHA256SUMS
sync
sha256sum -c SHA256SUMS >/dev/null
DOTSH

# Stop echod under hold, then capture the FINAL consistent state.json snapshot.
CUTOVER_REACHED=1
ARM_ROLLBACK=1

"${SSH_CMD[@]}" 'sh -se' <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

BACKUP=/data/rootdot/backup
if [ -e /run/techo5/hold ]; then
  echo "ERROR: /run/techo5/hold appeared before cutover" >&2
  exit 1
fi
touch /run/techo5/hold
mkdir -p /data/misc/echolocal/models
killall -TERM echod
n=0
while pidof echod >/dev/null 2>&1 && [ "$n" -lt 40 ]; do
  /bin/busybox.static usleep 250000 2>/dev/null || sleep 1
  n=$((n + 1))
done
if pidof echod >/dev/null 2>&1; then
  killall -KILL echod 2>/dev/null || true
  sleep 1
fi
if pidof echod >/dev/null 2>&1; then
  echo "ERROR: echod did not stop" >&2
  rm -f /run/techo5/hold
  exit 1
fi

# Capture final consistent state.json AFTER echod has fully stopped.
cd "$BACKUP"
cp -p /data/misc/echolocal/state.json state.json.new
chown 0:0 state.json.new
chmod 600 state.json.new
sync
mv state.json.new state.json
sha256sum echod inittab state.json >SHA256SUMS.new
chown 0:0 SHA256SUMS.new
chmod 600 SHA256SUMS.new
sync
mv SHA256SUMS.new SHA256SUMS
sync
sha256sum -c SHA256SUMS >/dev/null
echo "FINAL_BACKUP_OK: echod $(sha256sum echod | awk '{ print $1 }')"
DOTSH

echo "Generating device configuration from final post-stop state.json..."
"${SSH_CMD[@]}" 'cat /data/rootdot/backup/state.json' >"$T/stock-state.json"
python3 "$REPO_ROOT/standalone/configure.py" "$T/config" <"$T/stock-state.json"
# Verify unrelated keys, alarms, and timers were preserved identically.
python3 - "$T/stock-state.json" "$T/config/state.json" <<'PY'
import json, sys
before = json.load(open(sys.argv[1]))
after = json.load(open(sys.argv[2]))
for key in ("alarms", "timers"):
    if before.get(key) != after.get(key):
        raise SystemExit(f"ERROR: configure.py altered {key}")
for key in before:
    if key not in ("brain", "wake") and before[key] != after.get(key):
        raise SystemExit(f"ERROR: configure.py altered unrelated key {key}")
print("state.json preservation OK")
PY
rm -f "$T/stock-state.json"

tar -C "$T/config" -cf - . | "${SSH_CMD[@]}" 'umask 077; mkdir -m 700 /data/rootdot/config && cd /data/rootdot/config && tar xf - && chown -R 0:0 . && chmod 600 device.json device.token voice.key state.json && echo "config staged"'

"${SSH_CMD[@]}" "ECHOD_SHA='$ECHOD_SHA' HEY_SHA='$HEY_SHA' MUSE_DOT_TIMEZONE='$TIMEZONE' sh -se" <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

MUSE=/data/rootdot/muse
CHROOT=$MUSE/root
cd /data/rootdot
if [ ! -e /run/techo5/hold ]; then
  echo "ERROR: expected /run/techo5/hold before applying" >&2
  exit 1
fi
if pidof echod >/dev/null 2>&1; then
  echo "ERROR: echod is running during apply" >&2
  exit 1
fi
for f in config/device.json config/device.token config/voice.key config/state.json; do
  if [ ! -s "$f" ] || [ -L "$f" ]; then
    echo "ERROR: missing or invalid staged configuration file: $f" >&2
    exit 1
  fi
done

# Normalize ownership and permissions explicitly (never trust tar UID/GID).
mv config/device.json config/device.token ./
chown 0:0 device.json device.token
chmod 600 device.json device.token
mv config/voice.key "$CHROOT/etc/"
chown 23170:23170 "$CHROOT/etc/voice.key"
chmod 600 "$CHROOT/etc/voice.key"

sh stage/provision.sh

for f in identity.json pairing.json sdk_token; do
  mv "pair-import/$f" "$CHROOT/var/lib/musegadget/$f"
  chown 23170:23170 "$CHROOT/var/lib/musegadget/$f"
  chmod 600 "$CHROOT/var/lib/musegadget/$f"
done
mv pair-import/muse-ca.pem "$CHROOT/etc/muse-ca.pem"
chown 0:0 "$CHROOT/etc/muse-ca.pem"
chmod 644 "$CHROOT/etc/muse-ca.pem"
rm -f pair-import/SHA256SUMS
rmdir pair-import

for f in hey-muse echod; do
  cp "stage/$f" "/usr/local/bin/$f.new"
  chown 0:0 "/usr/local/bin/$f.new"
  chmod 755 "/usr/local/bin/$f.new"
  sync
  mv "/usr/local/bin/$f.new" "/usr/local/bin/$f"
done
mv config/state.json /data/misc/echolocal/state.json
chown 0:0 /data/misc/echolocal/state.json
chmod 600 /data/misc/echolocal/state.json
sync

rm /run/techo5/hold
kill -HUP 1

ep=""
ok=0
n=0
while [ "$n" -lt 60 ]; do
  ep=$(pidof echod 2>/dev/null | awk '{ print $1 }' || true)
  if [ -n "$ep" ]; then
    exe_sha=$(sha256sum "/proc/$ep/exe" 2>/dev/null | awk '{ print $1 }' || true)
    if [ "$exe_sha" = "$ECHOD_SHA" ]; then
      ok=1
      break
    fi
  fi
  sleep 1
  n=$((n + 1))
done
if [ "$ok" -ne 1 ]; then
  echo "ERROR: new echod did not start with expected checksum $ECHOD_SHA" >&2
  exit 1
fi
hs=$(sha256sum /usr/local/bin/hey-muse | awk '{ print $1 }')
if [ "$hs" != "$HEY_SHA" ]; then
  echo "ERROR: hey-muse checksum mismatch" >&2
  exit 1
fi

# run check validates chroot imports, DNS/TLS, scheduler, and restricted commands.
n=0
chk=0
while [ "$n" -lt 6 ]; do
  if "$MUSE/run" check; then
    chk=1
    break
  fi
  sleep 5
  n=$((n + 1))
done
if [ "$chk" -ne 1 ]; then
  echo "ERROR: run check failed" >&2
  exit 1
fi
echo "STANDALONE_OK echod_sha=$ECHOD_SHA"
DOTSH

echo "Enabling standalone supervision (link, voice)..."
"${SSH_CMD[@]}" 'sh -se' <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

MUSE=/data/rootdot/muse
CHROOT=$MUSE/root

add_inittab_line() {
  _line=$1
  if ! grep -qF "$_line" /etc/inittab; then
    cp /etc/inittab /etc/inittab.muse-new
    printf '%s\n' "$_line" >>/etc/inittab.muse-new
    chmod 644 /etc/inittab.muse-new
    mv /etc/inittab.muse-new /etc/inittab
  fi
}
add_inittab_line '::respawn:/data/rootdot/muse/run link'
add_inittab_line '::respawn:/data/rootdot/muse/run voice'
: >"$MUSE/enabled"
chmod 644 "$MUSE/enabled"
sync
kill -HUP 1

ok=0
n=0
while [ "$n" -lt 60 ]; do
  lp=$(cat /run/muse-link.pid 2>/dev/null || true)
  vp=$(cat /run/muse-voice.pid 2>/dev/null || true)
  if [ -n "$lp" ] && kill -0 "$lp" 2>/dev/null && \
     [ -n "$vp" ] && kill -0 "$vp" 2>/dev/null && \
     [ -S "$CHROOT/run/musegadget/musegadget.sock" ] && \
     netstat -ltn 2>/dev/null | grep -q '127\.0\.0\.1:8792 '; then
    ok=1
    break
  fi
  sleep 1
  n=$((n + 1))
done
if [ "$ok" -ne 1 ]; then
  echo "ERROR: link/voice did not become healthy" >&2
  echo "--- /run/muse-link.log ---" >&2
  tail -n 20 /run/muse-link.log >&2 2>/dev/null || true
  echo "--- /run/muse-voice.log ---" >&2
  tail -n 20 /run/muse-voice.log >&2 2>/dev/null || true
  exit 1
fi
echo "SUPERVISION_OK link=$lp voice=$vp"
DOTSH

# --- Hand off to the permanent continuous-call installer -------------------

ARM_ROLLBACK=0
DUPLEX_ARGS=()
if [ -n "$SSH_OPTS" ]; then
  DUPLEX_ARGS+=(--ssh-opts "$SSH_OPTS")
fi
if [ "${#SSH_OPT_ARGS[@]}" -gt 0 ]; then
  for opt in "${SSH_OPT_ARGS[@]}"; do
    DUPLEX_ARGS+=(--ssh-opt "$opt")
  done
fi
DUPLEX_ARGS+=(--expect-base-echod "$ECHOD_SHA" -- "$DOT")

echo "=== [7/7] Installing permanent continuous-call mode & verifying ==="
# Clear inherited DOT/SSH_OPTS so duplex/install.sh takes our explicit arguments.
if ! env -u DOT -u SSH_OPTS -u ECHOD_BIN -u HEY_MUSE_BIN -u EXPECT_BASE_ECHOD \
    "$REPO_ROOT/duplex/install.sh" "${DUPLEX_ARGS[@]}"; then
  echo "ERROR: the continuous-call step failed (see above). The Dot is left on standalone Muse Dot; fix the cause and retry:" >&2
  echo "  ./duplex/install.sh $DOT" >&2
  exit 1
fi

# Comprehensive post-install verification (never report success if unhealthy).
"${SSH_CMD[@]}" "DUPLEX_SHA='$DUPLEX_SHA' HEY_SHA='$HEY_SHA' sh -se" <<'VERIFY'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

CHROOT=/data/rootdot/muse/root

# 1. Binary checksums and zero bind mounts.
ep=$(pidof echod 2>/dev/null | awk '{ print $1 }' || true)
[ -n "$ep" ] || { echo "ERROR: echod is not running" >&2; exit 1; }
[ "$(sha256sum "/proc/$ep/exe" | awk '{ print $1 }')" = "$DUPLEX_SHA" ] || { echo "ERROR: running echod checksum mismatch" >&2; exit 1; }
[ "$(sha256sum /usr/local/bin/echod | awk '{ print $1 }')" = "$DUPLEX_SHA" ] || { echo "ERROR: on-flash echod checksum mismatch" >&2; exit 1; }
[ "$(sha256sum /usr/local/bin/hey-muse | awk '{ print $1 }')" = "$HEY_SHA" ] || { echo "ERROR: hey-muse checksum mismatch" >&2; exit 1; }
pidof hey-muse >/dev/null 2>&1 || { echo "ERROR: hey-muse is not running" >&2; exit 1; }
[ "$(grep -c ' /usr/local/bin/echod ' /proc/mounts || true)" -eq 0 ] || { echo "ERROR: unexpected bind mount on /usr/local/bin/echod" >&2; exit 1; }

# 2. Wake word readiness in echod.log.
n=0
wok=0
while [ "$n" -lt 30 ]; do
  if grep -q 'wake word ready.*id=hey_muse' /data/techo5-linux/echod.log 2>/dev/null; then
    wok=1
    break
  fi
  sleep 1
  n=$((n + 1))
done
[ "$wok" -eq 1 ] || { echo "ERROR: wake word ready line for hey_muse not found in echod.log" >&2; exit 1; }

# 3. Half-duplex default check (full-duplex opt-in flag must NOT be present).
if [ -e "$CHROOT/etc/muse-full-duplex.enabled" ]; then
  echo "ERROR: expected half-duplex default, but $CHROOT/etc/muse-full-duplex.enabled exists" >&2
  exit 1
fi

# 4. Voice listener, continuous-call bridge, and socket checks.
netstat -ltn 2>/dev/null | grep -q '127\.0\.0\.1:8792 ' || { echo "ERROR: voice listener 127.0.0.1:8792 not listening" >&2; exit 1; }
netstat -ltn 2>/dev/null | grep -q '127\.0\.0\.1:8765 ' || { echo "ERROR: scheduler 127.0.0.1:8765 not listening" >&2; exit 1; }
[ -S "$CHROOT/run/musegadget/duplex.sock" ] || { echo "ERROR: duplex.sock missing" >&2; exit 1; }
[ -e /run/muse-duplex.enabled ] || { echo "ERROR: /run/muse-duplex.enabled missing" >&2; exit 1; }

# 5. Actual Muse registration, dot.list, and clock validity.
chroot "$CHROOT" /usr/bin/python3 -IB - <<'PY'
import json, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect("/run/musegadget/musegadget.sock")
s.sendall(json.dumps(dict(op="muse_name")).encode() + b"\n")
resp = json.loads(s.makefile().readline())
if not resp.get("ok") or not resp.get("muse_name"):
    raise SystemExit(f"ERROR: Muse registration check failed: {resp}")
print("Muse registration OK:", resp["muse_name"])

sys.path.insert(0, "/usr/lib/python3.14/site-packages")
import dot_runtime
dot_runtime.drop_privileges()
r = dot_runtime.controls().run("dot.list", {})
if not r.get("ok"):
    raise SystemExit(f"ERROR: dot.list failed: {r}")
if not r.get("payload", {}).get("clock_valid"):
    raise SystemExit("ERROR: dot.list reports clock_valid=false")
print("dot.list OK, clock_valid=true")
PY

echo "VERIFY_ALL_OK mode=half-duplex"
VERIFY

if ! "${SSH_CMD[@]}" 'sh -se' <<'DOTSH'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH
for d in /data/rootdot/stage /data/rootdot/config; do
  if [ -e "$d" ] && [ ! -L "$d" ]; then
    rm -rf "$d"
  fi
done
rm -f /data/rootdot/.muse-install-tx
echo "staging directories and transaction marker removed"
DOTSH
then
  echo "WARNING: final cleanup failed; remove /data/rootdot/stage, /data/rootdot/config, and /data/rootdot/.muse-install-tx manually." >&2
fi

echo
echo "Muse Dot installed on $DOT (standalone + continuous calls, half-duplex default)."
echo "  echod checksum: $DUPLEX_SHA"
echo "  optional full-duplex opt-in: touch /data/rootdot/muse/root/etc/muse-full-duplex.enabled"
echo "  stock TECHO5 backup + rollback: /data/rootdot/backup/rollback-stock.sh"
echo "  standalone/runtime rollback:    /data/rootdot/muse/rollback.sh"
echo "Next: power off the pairing host, then run docs/fresh-device-testing.md checks."
