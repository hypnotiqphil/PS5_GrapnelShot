#!/bin/bash
# win-builder.sh: grapnel-next-builder.exe (builder/crates/ps5-builder) for Windows, from the committed source, with Linux programs alone.
# Out: ~/grapnel-next/win-builder/grapnel-next-builder.exe. The crates are Cargo.lock's, in cargo's own folder already (cargo fetch --locked).
set -euo pipefail
HERE=$(realpath "$(dirname "${BASH_SOURCE[0]}")"); E=${GRAPNEL_NEXT:-$(realpath "$HERE/../../../..")}; H=${GRAPNEL_NEXT_HOME:-$HOME/grapnel-next}
W=$H/win-tools; L=$H/tools-store; S=$H/wintree; R=$HOME/.cargo
export CARGO_NET_OFFLINE=true
[ "$(git -C "$S" rev-parse HEAD)" = "$(git -c safe.directory='*' -C "$HERE" rev-parse HEAD)" ] || { echo "wintree is not at HEAD: win-game.sh first" >&2; exit 1; }
T=x86_64-pc-windows-gnullvm; u=${T//-/_}; U=${u^^}
cd "$S"
env CXXSTDLIB_$u= CC_$u=$W/mingw/bin/x86_64-w64-mingw32-clang CXX_$u=$W/mingw/bin/x86_64-w64-mingw32-clang++ AR_$u=$W/mingw/bin/llvm-ar \
    CFLAGS_$u="-ffile-prefix-map=$S=. -ffile-prefix-map=$R=cargo" CXXFLAGS_$u="-ffile-prefix-map=$S=. -ffile-prefix-map=$R=cargo" \
    CARGO_TARGET_${U}_LINKER=$W/mingw/bin/x86_64-w64-mingw32-clang \
    CARGO_TARGET_${U}_RUSTFLAGS="-C target-feature=+crt-static -C link-arg=-Wl,--no-insert-timestamp -C link-arg=-fuse-ld=lld -C link-arg=-l:libc++.a -C link-arg=-l:libc++abi.a --remap-path-prefix=$S=. --remap-path-prefix=$R=cargo --remap-path-prefix=$W/rust/lib/rustlib/src/rust=rust" \
    CARGO_TARGET_DIR=$H/target-win $W/cargo-win.sh build --release --locked --offline -j "${JOBS:-8}" -p ps5-builder --target $T 2>&1 | tail -"${TAIL:-25}"
mkdir -p "$H/win-builder"
LD_LIBRARY_PATH=$W/rust/lib $W/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-objcopy --strip-all $H/target-win/$T/release/grapnel-next-builder.exe "$H/win-builder/grapnel-next-builder.exe"
ls -la "$H/win-builder"
