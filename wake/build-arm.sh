#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath -m "$1")
sdk=$(realpath "$2")
ZIG=$(realpath "$3")
export ZIG
mkdir -p "$out"
export ZIG_GLOBAL_CACHE_DIR="$out/cache"
export ZIG_LOCAL_CACHE_DIR="$out/local"
cat >"$out/cc" <<'SH'
#!/bin/bash
if [ "$1" = -dumpmachine ]; then echo arm-linux-musleabihf; exit; fi
exec "$ZIG" "${0##*/}" -target arm-linux-musleabihf -mcpu=cortex_a7 "$@"
SH
cp "$out/cc" "$out/c++"
chmod +x "$out/cc" "$out/c++"
export CC="$out/cc" CXX="$out/c++" RUNNER="$here/runner.c"
sed -e '/^HERE=/c HERE="$SDK/linux/wakeword"' -e '/^cat > "\$OBJ\/exports.map"/,$d' "$sdk/linux/wakeword/build.sh" >"$out/build.sh"
cat >>"$out/build.sh" <<'SH'
"$CC" -O2 -std=c11 -I"$WW/include" -c "$RUNNER" -o "$OBJ/pipe.o"
"$CXX" -O2 -static -s -o "$OUT/hey-muse" "$OBJ/pipe.o" "${objs[@]}" -Wl,--gc-sections -lm
SH
export SDK=$sdk
bash "$out/build.sh" --out "$out" "${@:4}"
