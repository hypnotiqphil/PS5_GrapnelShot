# What a build of Rust for the PS5 needs, sourced by check.sh and build.sh here (WSL Ubuntu; Grapnel Shot Next, 22/12/2026).
# (E: the folder that holds src/, kit/ and work/; H: the build's own files on the Linux disk)
HERE=$(realpath "$(dirname "${BASH_SOURCE[0]}")"); E=${GRAPNEL_NEXT:-$(realpath "$HERE/../../../../..")}; H=${GRAPNEL_NEXT_HOME:-$HOME/grapnel-next}; W=$H/rust-ps5
. "$HOME/.cargo/env"
export RUSTUP_TOOLCHAIN=1.99.1
export RUSTC_BOOTSTRAP=1   # (-Zbuild-std and a target of our own are not stable: the compiler is the pinned stable one)
export CARGO_NET_OFFLINE=${CARGO_NET_OFFLINE:-true}
mkdir -p "$W"
cp "$HERE/x86_64-sie-ps5.json" "$W/"; TARGET=$W/x86_64-sie-ps5.json; T=x86_64_sie_ps5
CLANG=$H/tools-store/tools/llvm/bin/clang; AR=$H/tools-store/toolchain/llvm-ar/bin/llvm-ar; SDK=$E/kit/sdk
[ -x "$CLANG" ] && [ -x "$AR" ] || { echo "no clang or llvm-ar in $H/tools-store (build-next.sh fetches them)" >&2; exit 1; }
# (the C and C++ in the Rust: the PS5 build's own flags, compile_commands.json's; -femulated-tls: the console has no other thread-locals)
PS5_C="-target x86_64-sie-ps5 -isysroot $SDK -fvisibility-nodllstorageclass=default -fno-stack-protector -fno-plt -femulated-tls -fdenormal-fp-math=ieee -march=x86-64-v3 -mtune=znver2 -ffp-contract=off"
export CC_$T="$CLANG" CXX_$T="$CLANG" AR_$T="$AR" CFLAGS_$T="$PS5_C" CXXFLAGS_$T="$PS5_C -stdlib++-isystem $SDK/target/include/c++/v1"
# (the console's system is FreeBSD 11's: libc's build.rs reads the version from this cfg, for std's copy and the game's)
PS5_RUSTFLAGS="-Ctarget-cpu=x86-64-v3 -Ztune-cpu=znver2 --cfg libc_unstable_freebsd_version=\"${FREEBSD:-11}\""
STD="-Zjson-target-spec -Zbuild-std=std,panic_abort"
# (std's source: a copy of the toolchain's rust-src with our patch, made again when either changes; cargo takes it from this variable)
LIB=$(rustc --print sysroot)/lib/rustlib/src/rust/library
[ -d "$LIB/std" ] || { echo "no rust-src: rustup component add rust-src --toolchain $RUSTUP_TOOLCHAIN" >&2; exit 1; }
want="$(rustc --version) $(sha256sum < "$HERE/std-for-freebsd11.patch" | cut -c1-16)"
if [ "$(cat "$W/library.of" 2>/dev/null)" != "$want" ]; then
    rm -rf "$W/library"; cp -r "$LIB" "$W/library"
    [ "${FREEBSD:-11}" = 12 ] || patch -s -p1 -d "$W/library" < "$HERE/std-for-freebsd11.patch"
    echo "$want" > "$W/library.of"
fi
export __CARGO_TESTS_ONLY_SRC_ROOT=$W/library
