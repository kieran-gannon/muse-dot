#!/bin/bash
set -eu
root=$(realpath "${1:-../rootdot}")
python3 prepare.py "$root/harness"
export CARGO_HOME="$root/.build/cargo"
export ZIG_GLOBAL_CACHE_DIR="$root/.build/zig-cache" ZIG_LOCAL_CACHE_DIR="$root/.build/zig-local"
export CC_armv7_unknown_linux_musleabihf="$root/.build/harness-tools/armv7-cc"
export CARGO_TARGET_ARMV7_UNKNOWN_LINUX_MUSLEABIHF_LINKER="$CC_armv7_unknown_linux_musleabihf"
export CARGO_TARGET_ARMV7_UNKNOWN_LINUX_MUSLEABIHF_RUNNER=qemu-arm-static
args=(--locked --offline --manifest-path local/harness/Cargo.toml --target armv7-unknown-linux-musleabihf)
cargo test "${args[@]}" --lib muse::
cargo build "${args[@]}" --release
