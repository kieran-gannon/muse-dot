#!/bin/sh
# Run on TECHO5 from /data/rootdot/muse after installing the signed APKs.
# Safe to re-run: preserves customized etc/passwd and etc/group entries.
set -eu
ROOT_DIR=${MUSE_CHROOT_DIR:-/data/rootdot/muse/root}
TOKEN_FILE=${MUSE_DEVICE_TOKEN:-/data/rootdot/device.token}
cd "$ROOT_DIR"
umask 022
mkdir -p etc/musegadget/commands.d usr/local/lib/muse-dot var/lib/musegadget run/musegadget tmp
for item in null:3 zero:5 random:8 urandom:9; do
  n=${item%:*}
  test -c "dev/$n" || mknod "dev/$n" c 1 "${item#*:}"
  chmod 666 "dev/$n"
done

# Preserve existing customized chroot account files; only add the muse entry if missing.
ensure_entry() {
  _file=$1
  _name=$2
  _id=$3
  _line=$4
  if [ -e "$_file" ] && [ -L "$_file" ]; then
    echo "ERROR: refusing symlink at $_file" >&2
    exit 1
  fi
  if [ ! -f "$_file" ]; then
    printf '%s\n' "$_line" >"$_file"
    chmod 644 "$_file"
    return
  fi
  if grep -q "^${_name}:" "$_file"; then
    _existing=$(grep "^${_name}:" "$_file" | head -n 1)
    case "$_existing" in
      "${_name}:x:${_id}:"*) return ;;
      *)
        echo "ERROR: $_file already has ${_name} with a different ID" >&2
        exit 1
        ;;
    esac
  fi
  if grep -q ":${_id}:" "$_file"; then
    echo "ERROR: $_file already assigns ID ${_id} to another account/group" >&2
    exit 1
  fi
  printf '%s\n' "$_line" >>"$_file"
}

ensure_entry etc/passwd muse 23170 'muse:x:23170:23170:Muse:/var/lib/musegadget:/sbin/nologin'
ensure_entry etc/group muse 23170 'muse:x:23170:'

chown 23170:23170 var/lib/musegadget run/musegadget tmp
chmod 700 var/lib/musegadget run/musegadget tmp

if [ ! -f "$TOKEN_FILE" ] || [ -L "$TOKEN_FILE" ] || [ ! -s "$TOKEN_FILE" ]; then
  echo "ERROR: missing or invalid token file: $TOKEN_FILE" >&2
  exit 1
fi
_tok_info=$(stat -c '%u:%g %a' "$TOKEN_FILE")
_tok_owner=${_tok_info% *}
_tok_mode=${_tok_info#* }
if [ "$_tok_owner" != "0:0" ] || [ $((0$_tok_mode & 0077)) -ne 0 ]; then
  echo "ERROR: $TOKEN_FILE must be owned by 0:0 with no group/other permissions" >&2
  exit 1
fi

if [ -n "${MUSE_DOT_TIMEZONE:-}" ]; then
  case "$MUSE_DOT_TIMEZONE" in
    *[!A-Za-z0-9_/+-]*)
      echo "ERROR: invalid characters in MUSE_DOT_TIMEZONE" >&2
      exit 1
      ;;
  esac
fi

umask 077
{
  echo 127.0.0.1
  cat "$TOKEN_FILE"
  if [ -n "${MUSE_DOT_TIMEZONE:-}" ]; then echo "$MUSE_DOT_TIMEZONE"; fi
} > etc/muse-dot-controls.conf.new
chown 23170:23170 etc/muse-dot-controls.conf.new
chmod 600 etc/muse-dot-controls.conf.new
mv etc/muse-dot-controls.conf.new etc/muse-dot-controls.conf
