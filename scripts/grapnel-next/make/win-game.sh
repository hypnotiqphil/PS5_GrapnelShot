#!/bin/bash
# win-game.sh: Next as a Windows game folder, built in WSL (or a Linux) from the committed source. The shader preparation is made from its objects
# (win-prepare.sh). Nothing is downloaded: tools.lock's parts for windows-x64 are in ~/grapnel-next/win-tools (see README.md here), and the builder
# itself is ~/grapnel-next/target/release/longshot-builder (cargo build --release -p longshot-builder).
#   win-game.sh tools    only sets up the compilers
#   JOBS=10              how many compiles at once
# Out: ~/grapnel-next/win-builds/default (longshot-game.exe, longshot_vk.dll, SDL, data).
set -euo pipefail
E=${GRAPNEL_NEXT:-$(realpath "$(dirname "${BASH_SOURCE[0]}")/../../../..")}; H=${GRAPNEL_NEXT_HOME:-$HOME/grapnel-next}; W=$H/win-tools; L=$H/tools-store; BRANCH=next/longshot4; S=$H/wintree
export CARGO_NET_OFFLINE=true

# --- the compilers: Linux programs with Windows' headers and libraries
if [ ! -d $W/mingw ]; then   # llvm-mingw's folder with this PC's own clang, lld and llvm-ar in place of its .exe files
    M=$W/llvm-mingw; T=$W/mingw.new; rm -rf $T; mkdir -p $T/bin
    cp -al $M/include $M/lib $M/x86_64-w64-mingw32 $T/; cp -a $M/bin/*.cfg $T/bin/
    for f in clang ld.lld; do ln "$(readlink -f $L/tools/llvm/bin/$f)" $T/bin/$f; done; cp "$(readlink -f $L/toolchain/llvm-ar/bin/llvm-ar)" $T/bin/llvm-ar
    for f in clang++ x86_64-w64-mingw32-clang x86_64-w64-mingw32-clang++; do ln -s clang $T/bin/$f; done
    ln -s ../include $T/x86_64-w64-mingw32/include   # (clang on Linux looks for the headers there; on Windows it finds them one folder up)
    mv $T $W/mingw
fi
if [ ! -d $W/rust ]; then    # Rust 1.99.1 with the Windows library beside its own: a copy by hard links, the installed one stays as it is
    rm -rf $W/rust.new; cp -al $HOME/.rustup/toolchains/1.99.1-x86_64-unknown-linux-gnu $W/rust.new
    cp -a $W/rust-std/rust-std-1.99.1-x86_64-pc-windows-gnullvm/rust-std-x86_64-pc-windows-gnullvm/lib/rustlib/x86_64-pc-windows-gnullvm $W/rust.new/lib/rustlib/
    mv $W/rust.new $W/rust
fi
# (the builder gives cargo an empty SHADERC_LIB_DIR for another system's game, and the crate would then want CMake: tools.lock's library instead)
printf '#!/bin/bash\nexport SHADERC_LIB_DIR=%s\nexport PATH=%s:$PATH\nexec %s/cargo "$@"\n' $W/shaderc/lib $W/rust/bin $W/rust/bin > $W/cargo-win.sh; chmod +x $W/cargo-win.sh
[ "${1:-}" != tools ] || exit 0

# --- the source as committed, in a folder of its own (the PS5's and the Linux build share another)
[ -d $S/.git ] || git clone -q --no-checkout "$H/src" "$S"
git -c safe.directory='*' -C "$S" fetch -q "$E/src" "$BRANCH"; git -C "$S" checkout -q -f -B "$BRANCH" FETCH_HEAD
sed -i 's|^api = { workspace = true, default-features = false }|api = { path = "../../../game/crates/api", default-features = false }|' \
    "$S/builder/crates/build-driver/Cargo.toml" "$S/builder/crates/longshot-builder/Cargo.toml"
for d in tools toolchain; do ln -sfn "$L/$d" "$S/$d"; done
git -C "$S" log -1 --format='%h %s'

# --- the game. x86-64-v3: any PC with AVX2, not this one's processor alone
B=$H/target/release; NUP=$(ls "$E"/*.nup)
cp $B/longshot-builder $W/longshot-builder; touch $W/longshot-builder   # (its time tells the builder that the sources may have changed)
export PATH=$W/rust/bin:$L/toolchain/llvm-ar/bin:$PATH SHADERC_LIB_DIR=$L/toolchain/shaderc/lib LONGSHOT_GLSLANG=$L/toolchain/glslang/bin/glslang
(cd $S && LONGSHOT_ROOT=$S $B/gen-shaders all --pinned 2>&1 | tail -1)
date '+%T game'; cd $S
env -u LONGSHOT_PS5_KIT RX_TARGET=windows RX_MARCH=x86-64-v3 LONGSHOT_OWN_TOOLS=1 LONGSHOT_ROOT=$S LONGSHOT_CACHE=$H/win-cache LONGSHOT_STORE=$H/win-store \
    LONGSHOT_MINGW=$W/mingw LONGSHOT_LLVM=$L/tools/llvm LONGSHOT_HEADERS=$L/tools/headers LONGSHOT_FFMPEG=$W/ffmpeg LONGSHOT_SDL_DIR=$W/sdl \
    LONGSHOT_SHADERC=$W/shaderc LONGSHOT_CARGO=$W/cargo-win.sh \
    $W/longshot-builder build --profile "$H/win-profile" --builds-dir "$H/win-builds" --game "$NUP" --upscaler none \
    --output text --jobs ${JOBS:-10} --prepare-shaders off 2>&1 | tail -${TAIL:-60}
date '+%T done'; ls -la "$H/win-builds/default" | head -30
