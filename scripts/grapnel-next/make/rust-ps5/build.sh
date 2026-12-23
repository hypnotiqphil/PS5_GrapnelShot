#!/bin/bash
# The game's Rust for the PS5: build.sh <source tree> <library to write> (WSL Ubuntu). build-next.sh runs it before the game's build
# and links what it writes (LONGSHOT_PS5_RUST); the kit's rust/liblongshot_rs.a, made elsewhere on 11/12/2026, stays as it is.
# TARGET_DIR=<folder> keeps another tree's build apart.
set -euo pipefail
. "$(dirname "$0")/env.sh"; . "$HERE/names.sh"
TREE=$(realpath "$1") OUT=$2
export CARGO_TARGET_DIR=${TARGET_DIR:-$W/target}
export LONGSHOT_GLSLANG=$H/tools-store/toolchain/glslang/bin/glslang SHADERC_LIB_DIR=
[ -e "$TREE/tools" ] || ln -sfn "$H/tools-store/tools" "$TREE/tools"
[ -e "$TREE/toolchain" ] || ln -sfn "$H/tools-store/toolchain" "$TREE/toolchain"
# (no folder of this PC in what is built: the tree is /longshot as in the builder's own builds, Rust's and the crates' sources likewise)
REG=$(ls -d "$HOME"/.cargo/registry/src/*/ | head -1); REG=${REG%/}
export RUSTFLAGS="$PS5_RUSTFLAGS --remap-path-prefix=$TREE=/longshot --remap-path-prefix=$W/library=/rust --remap-path-prefix=$REG=/crates --remap-path-prefix=$CARGO_TARGET_DIR=/target"
MAP="-ffile-prefix-map=$TREE=/longshot -ffile-prefix-map=$CARGO_TARGET_DIR=/target -ffile-prefix-map=$REG=/crates"
export CFLAGS_x86_64_sie_ps5="$PS5_C $MAP" CXXFLAGS_x86_64_sie_ps5="$PS5_C -stdlib++-isystem $SDK/target/include/c++/v1 $MAP"
export CARGO_PROFILE_GAME_DEBUG=false   # (nothing on the console reads it, and it is five sixths of the file)
cd "$TREE"
cargo build --locked $STD --target "$TARGET" -p longshot-rs --profile game 2>&1 | grep -v "^ *Compiling\|^ *Downloaded\|^$" | tail -40
L=$CARGO_TARGET_DIR/x86_64-sie-ps5/game/liblongshot_rs.a
# (FreeBSD 11's functions have a version in their names in Rust's libc; the console's libraries have one of each, without)
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT; cp "$L" "$D/lib.a"; cd "$D"
asks=$(names lib.a asks); old=$(grep '@FBSD' <<< "$asks" || true)
if [ -n "$old" ]; then
    sed 's/^\(\([^@]*\)@.*\)$/\1 \2/' <<< "$old" > rename.txt
    for m in $(nm -A lib.a 2>/dev/null | grep '@FBSD' | sed 's/^lib\.a:\([^:]*\):.*/\1/' | sort -u); do
        "$AR" x lib.a "$m"; objcopy --redefine-syms=rename.txt "$m"; "$AR" r lib.a "$m"
    done
    asks=$(names lib.a asks); echo "renamed: $(awk '{print $1}' rename.txt | tr '\n' ' ')"
fi
# (an import the console does not have can keep the title from starting: the names of the system it may ask for are listed, those of
# the library that ran there from 11/12 on; a new one is looked up in the last eboot's imports before it goes on the list)
new=$(grep -vE '^(hos_|rx_|game_|mod_watch_|opus_|recomp_|bc_)' <<< "$asks" | LC_ALL=C comm -23 - "$HERE/system-names.txt")
[ -z "$new" ] || { echo "asks the console for names that are not in system-names.txt: $(tr '\n' ' ' <<< "$new")" >&2; exit 1; }
strings -n 6 lib.a > strings.txt
if grep -m3 "$HOME" strings.txt; then echo "a folder of this PC is in the library" >&2; exit 1; fi
mkdir -p "$(dirname "$OUT")"; cp lib.a "$OUT.new"; mv "$OUT.new" "$OUT"
echo "$OUT: $(stat -c %s "$OUT") bytes, $("$AR" t "$OUT" | wc -l) objects, $(wc -l <<< "$asks") names asked for, $(names "$OUT" has | wc -l) given"
