#!/bin/bash
# Rust's libc for the console beside the kit's headers: every structure and constant of abi-check/ (made here, compared on the PC)
set -euo pipefail
. "$(dirname "$0")/env.sh"
export CARGO_TARGET_DIR=$W/target-abi RUSTFLAGS=$PS5_RUSTFLAGS
rm -rf "$W/abi-check"; cp -r "$HERE/abi-check" "$W/abi-check"; cd "$W/abi-check"
cargo build --release $STD --target "$TARGET" ${CARGO_MORE:-} 2>&1 | grep -v "^ *Compiling" | tail -30
L=$CARGO_TARGET_DIR/x86_64-sie-ps5/release/libabi_check.a; ls -la "$L"
"$CLANG" $PS5_C -O1 -g0 -c abi.c -o abi.o
gcc -c compare.c -o compare.o
# (the constants alone are read: what only the console has is left open)
gcc -no-pie compare.o abi.o "$L" -Wl,--unresolved-symbols=ignore-all -o compare 2>link.txt || { head -5 link.txt; exit 1; }
./compare || true
nm -u "$L" 2>/dev/null | awk '/ U /{print $2}' | sort -u > undefined.txt; echo "asks the system for $(wc -l < undefined.txt) names; with a version: $(grep -c @ undefined.txt || true): $(grep @ undefined.txt | tr '\n' ' ')"
