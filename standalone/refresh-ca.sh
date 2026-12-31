#!/usr/bin/env bash
# Validate and atomically refresh /data/rootdot/muse/root/etc/muse-ca.pem on a
# Muse Dot without disabling TLS verification.
#
# Usage:
#   ./standalone/refresh-ca.sh --validate-only [--ca-file PATH]
#   ./standalone/refresh-ca.sh root@dot.local --dry-run [--ca-file PATH]
#   ./standalone/refresh-ca.sh root@dot.local [--ca-file PATH] [--ssh-opt -i --ssh-opt KEY]
set -euo pipefail

DOT="${DOT:-}"
CA_FILE="${CA_FILE:-/etc/ssl/certs/ca-certificates.crt}"
MIN_CERTS="${MIN_CERTS:-50}"
VERIFY_HOST="${VERIFY_HOST:-gadgets.muse.ai}"
LIVE_VERIFY=1
VALIDATE_ONLY=0
DRY_RUN=0
SSH_OPTS="${SSH_OPTS:-}"
SSH_OPT_ARGS=()

need_value() {
  if [ "$#" -lt 2 ] || [ -z "$2" ]; then
    echo "ERROR: option $1 requires a non-empty value" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --ca-file) need_value "$1" "${2:-}"; CA_FILE="$2"; shift ;;
    --min-certs) need_value "$1" "${2:-}"; MIN_CERTS="$2"; shift ;;
    --verify-host) need_value "$1" "${2:-}"; VERIFY_HOST="$2"; shift ;;
    --no-live-verify) LIVE_VERIFY=0 ;;
    --validate-only) VALIDATE_ONLY=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --ssh-opts) need_value "$1" "${2:-}"; SSH_OPTS="$2"; shift ;;
    --ssh-opt) need_value "$1" "${2:-}"; SSH_OPT_ARGS+=("$2"); shift ;;
    -h|--help)
      sed -n '2,9p' "$0"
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

case "$MIN_CERTS" in ''|*[!0-9]*) echo "ERROR: --min-certs must be a positive integer" >&2; exit 2 ;; esac
if [ "$MIN_CERTS" -lt 1 ]; then
  echo "ERROR: --min-certs must be >= 1" >&2
  exit 2
fi

if [ ! -f "$CA_FILE" ] || [ ! -s "$CA_FILE" ]; then
  echo "ERROR: CA bundle not found or empty: $CA_FILE" >&2
  exit 1
fi

echo "=== Validating CA bundle: $CA_FILE ==="
python3 - "$CA_FILE" "$MIN_CERTS" "$VERIFY_HOST" "$LIVE_VERIFY" <<'PY'
import socket, ssl, sys
from pathlib import Path

path = Path(sys.argv[1])
min_certs = int(sys.argv[2])
host = sys.argv[3]
live_verify = sys.argv[4] == "1"

raw = path.read_text(encoding="utf-8", errors="strict")
begin_count = raw.count("-----BEGIN CERTIFICATE-----")
end_count = raw.count("-----END CERTIFICATE-----")
if begin_count == 0 or begin_count != end_count:
    raise SystemExit("ERROR: malformed PEM certificate block count")

ctx = ssl.create_default_context(cafile=str(path))
if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
    raise SystemExit("ERROR: TLS verification unexpectedly disabled")

stats = ctx.cert_store_stats()
loaded = stats.get("x509_ca", 0)
if loaded < min_certs:
    raise SystemExit(f"ERROR: CA bundle loaded only {loaded} CA certs (minimum {min_certs})")
print(f"CA bundle OK: {loaded} X.509 CA certificates loaded (verify=CERT_REQUIRED)")

if live_verify:
    with socket.create_connection((host, 443), timeout=10) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            print(f"Live TLS handshake OK: {host} ({tls.version()})")
PY

if [ "$VALIDATE_ONLY" -eq 1 ]; then
  echo "Validation complete (--validate-only)."
  exit 0
fi

if [ -z "$DOT" ]; then
  echo "ERROR: set DOT=root@host or pass target as first argument (or use --validate-only)" >&2
  exit 2
fi
case "$DOT" in
  -*) echo "ERROR: target host must not start with '-'" >&2; exit 2 ;;
esac

CA_SHA="$(sha256sum "$CA_FILE" | awk '{ print $1 }')"
SSH_CMD=(ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
if [ -n "$SSH_OPTS" ]; then
  read -r -a _legacy_ssh_opts <<<"$SSH_OPTS"
  SSH_CMD+=("${_legacy_ssh_opts[@]}")
fi
if [ "${#SSH_OPT_ARGS[@]}" -gt 0 ]; then
  SSH_CMD+=("${SSH_OPT_ARGS[@]}")
fi
SSH_CMD+=(-- "$DOT")

echo "=== Remote CA check ($DOT) ==="
"${SSH_CMD[@]}" 'sh -s' <<'CHECK'
set -eu
DEST=/data/rootdot/muse/root/etc/muse-ca.pem
test -d /data/rootdot/muse/root/etc || { echo "ERROR: Muse chroot missing"; exit 1; }
test ! -L "$DEST" || { echo "ERROR: refusing symlink at $DEST"; exit 1; }
if [ -f "$DEST" ]; then
  echo "current_sha=$(sha256sum "$DEST" | awk '{ print $1 }')"
  stat -c 'current_owner=%u:%g current_mode=%a current_size=%s' "$DEST"
else
  echo "current_sha=missing"
fi
CHECK

if [ "$DRY_RUN" -eq 1 ]; then
  echo "DRY RUN complete. Candidate SHA-256: $CA_SHA. No changes made to $DOT."
  exit 0
fi

echo "=== Uploading and atomically replacing muse-ca.pem ==="
"${SSH_CMD[@]}" 'sh -c '\''set -eu; D=/data/rootdot/muse/root/etc; test -d "$D"; test ! -L "$D/muse-ca.pem"; test ! -L "$D/muse-ca.pem.new"; umask 022; cat >"$D/muse-ca.pem.new"'\''' <"$CA_FILE"
"${SSH_CMD[@]}" "CA_SHA='$CA_SHA' MIN_CERTS='$MIN_CERTS' sh -s" <<'REMOTE'
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

MUSE=/data/rootdot/muse
CHROOT=$MUSE/root
DEST=$CHROOT/etc/muse-ca.pem
TMP=$DEST.new
BACKUP=/data/rootdot/muse-rollback
BAK_FILE=$BACKUP/muse-ca.pem.before
REPLACED=0

restore() {
  rc=$?
  trap - EXIT
  rm -f "$TMP"
  if [ "$rc" -ne 0 ] && [ "$REPLACED" -eq 1 ] && [ -f "$BAK_FILE" ]; then
    echo "ERROR: CA refresh failed (rc=$rc); restoring previous muse-ca.pem..." >&2
    cp -p "$BAK_FILE" "$TMP"
    chown 0:0 "$TMP"
    chmod 644 "$TMP"
    sync
    mv "$TMP" "$DEST"
    sync
  fi
  exit "$rc"
}
trap restore EXIT

test ! -L "$DEST" || { echo "ERROR: refusing symlink at $DEST"; exit 1; }
test ! -L "$TMP" || { echo "ERROR: refusing symlink at $TMP"; exit 1; }
test ! -L "$BACKUP" || { echo "ERROR: refusing symlink at $BACKUP"; exit 1; }
mkdir -m 700 -p "$BACKUP"

GOT_SHA=$(sha256sum "$TMP" | awk '{ print $1 }')
test "$GOT_SHA" = "$CA_SHA" || { echo "ERROR: SHA-256 mismatch after transfer"; exit 1; }
chown 0:0 "$TMP"
chmod 644 "$TMP"

# Validate candidate bundle inside the Dot's own Python chroot before swap.
chroot "$CHROOT" /usr/bin/python3 -IB -c '
import ssl, sys
min_certs = int(sys.argv[1])
ctx = ssl.create_default_context(cafile="/etc/muse-ca.pem.new")
assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
loaded = ctx.cert_store_stats().get("x509_ca", 0)
if loaded < min_certs:
    raise SystemExit(f"ERROR: chroot loaded only {loaded} CA certs (min {min_certs})")
print(f"chroot CA validation OK ({loaded} X.509 CA certs)")
' "$MIN_CERTS"

if [ -f "$DEST" ]; then
  cp -p "$DEST" "$BAK_FILE"
  chmod 600 "$BAK_FILE"
fi
REPLACED=1
sync
mv "$TMP" "$DEST"
sync

# Verify TLS + DNS + controls using the new bundle (verification remains enabled).
"$MUSE/run" check
echo "CA_REFRESH_OK sha256=$GOT_SHA"
echo "Note: restart link, voice, and duplex when idle so running processes load the new bundle."
REMOTE
