#!/usr/bin/env bash
# (grapnel next, 2026-12-14) FFmpeg's libavcodec, libswscale and libavutil for the console, static, against the kit's
# dav1d. After Longshot Oberon's ps5/tools/build-ffmpeg.sh (GPL-3.0), which is how its PS5 port decodes the game's
# movies: there host/nn_video.c talks to a real FFmpeg on the console. Next has none, and host/posix/ps5_dav1d.c
# stands in for libavcodec and libswscale with dav1d alone.
#
# Two things differ from Oberon's script:
#   - the kit already has dav1d cross-built (kit/dav1d), so FFmpeg is built against that one and dav1d is not built
#     again (no meson or ninja needed);
#   - the compiler is the kit's own clang with the flags in kit/ps5_recipe.json, not the payload SDK's prospero-*
#     wrappers: those ask prospero-llvm-config for LLVM's bindir, which needs an llvm-config on the PATH that only
#     build-next.sh puts there.
#
#   wsl bash /mnt/e/GrapnelNext/src/scripts/grapnel-next/build-ffmpeg-ps5.sh
#
# It writes E:\GrapnelNext\ps5-deps\ffmpeg (outside the kit, which a toolchain update replaces), and does nothing when
# that is already built from these versions. Needs the network and make; nasm, llvm-ar and llvm-nm are used when they
# are there, else the assembly is left out and the system's ar, ranlib and nm are used.
set -euo pipefail

root=${GRAPNEL_NEXT_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)}
kit=${GRAPNEL_NEXT_KIT:-$root/kit}
prefix=${1:-$root/ps5-deps/ffmpeg}
work=${GRAPNEL_NEXT_WORK:-$root/work}/ps5-deps
FFMPEG_VER=9.0.2
DAV1D_VER=1.5.1          # (the kit's: what the console's log names)

sdk=$kit/sdk
recipe=$kit/ps5_recipe.json
dav1d_lib=$kit/dav1d/src/libdav1d.a
dav1d_inc=$kit/dav1d/include-src
H=${GRAPNEL_NEXT_HOME:-$HOME/grapnel-next}   # (build-next.sh's build home, where tools.lock's tools are)
# (a clang that runs: the build home's first. The copy under the Windows drive is the same binary, but that drive is
#  not always mounted with the execute bit, which is what "no clang at ..." means when it is there)
pick_exe() {
    local p
    for p in "$@"; do
        [[ -x $p && -f $p ]] && { echo "$p"; return 0; }
    done
    return 1
}
clang_where=("$H/src/tools/llvm/bin/clang" "$H"/tools-store/toolchain/llvm*/bin/clang "$root/src/tools/llvm/bin/clang")
clang=${GRAPNEL_NEXT_CLANG:-$(pick_exe "${clang_where[@]}" || true)}
[[ -d $sdk/target/include ]] || { echo "no PS5 payload SDK at $sdk (GRAPNEL_NEXT_KIT)" >&2; exit 2; }
[[ -f $recipe ]] || { echo "no $recipe" >&2; exit 2; }
if [[ -z $clang || ! -x $clang ]]; then
    # (a Windows drive is often mounted without the execute bit, so the binary is there and will not run: a copy on
    #  the Linux side, made once and used again after that)
    src_clang=""
    for p in "${clang_where[@]}"; do
        [[ -f $p ]] && { src_clang=$p; break; }
    done
    if [[ -n $src_clang ]]; then
        cache=${GRAPNEL_NEXT_TOOLS:-$HOME/.cache/grapnel-next/llvm/bin}
        mkdir -p "$cache"
        for t in clang ld.lld; do
            from=$(dirname "$src_clang")/$t
            [[ -f $from ]] || continue
            if [[ ! -x $cache/$t || $from -nt $cache/$t ]]; then
                echo "the toolchain on that drive does not run there: copying $t to $cache" >&2
                cp -f "$from" "$cache/$t"
                chmod +x "$cache/$t"
            fi
        done
        [[ -x $cache/clang ]] && clang=$cache/clang
    fi
fi
if [[ -z $clang || ! -x $clang ]]; then
    echo "no clang that runs (set GRAPNEL_NEXT_CLANG). Looked at:" >&2
    printf '  %s\n' "${clang_where[@]}" >&2
    exit 2
fi
ld_where=("$(dirname "$clang")/ld.lld" "$H/src/tools/llvm/bin/ld.lld" "$H"/tools-store/toolchain/llvm*/bin/ld.lld)
ld=${GRAPNEL_NEXT_LD:-$(pick_exe "${ld_where[@]}" || true)}
if [[ -z $ld || ! -x $ld ]]; then
    echo "no ld.lld that runs (set GRAPNEL_NEXT_LD). Looked at:" >&2
    printf '  %s\n' "${ld_where[@]}" >&2
    exit 2
fi
[[ -f $dav1d_lib ]] || { echo "no cross-built dav1d at $dav1d_lib" >&2; exit 2; }
[[ -f $dav1d_inc/dav1d/dav1d.h ]] || { echo "no dav1d headers at $dav1d_inc" >&2; exit 2; }
command -v pkg-config >/dev/null || { echo "pkg-config is needed (sudo apt install pkg-config)" >&2; exit 2; }
command -v make >/dev/null || { echo "make is needed (sudo apt install build-essential)" >&2; exit 2; }
command -v python3 >/dev/null || { echo "python3 is needed (it reads the kit's recipe)" >&2; exit 2; }
host_cc=${PS5_CLANG:-$(command -v clang || command -v gcc || true)}
[[ -n $host_cc ]] || { echo "a native clang or gcc is needed for FFmpeg's build-time tools" >&2; exit 2; }

# (the archive tools: LLVM's where the build keeps them, else the system's. Either reads and writes these objects)
pick() {
    local n=$1 d
    for d in ${GRAPNEL_NEXT_LLVM_BIN:-} "$HOME"/grapnel-next/tools-store/toolchain/*/bin "$(dirname "$clang")"; do
        [[ -x $d/$n ]] && { echo "$d/$n"; return 0; }
    done
    command -v "$n" 2>/dev/null || command -v "${n#llvm-}" 2>/dev/null || return 1
}
ar=$(pick llvm-ar) || { echo "no llvm-ar or ar (sudo apt install binutils)" >&2; exit 2; }
ranlib=$(pick llvm-ranlib) || { echo "no llvm-ranlib or ranlib" >&2; exit 2; }
nm=$(pick llvm-nm) || { echo "no llvm-nm or nm" >&2; exit 2; }
nasm=$(command -v nasm || true)
asm_args=()
if [[ -n $nasm ]]; then
    asm_args+=(--x86asmexe="$nasm")
else
    asm_args+=(--disable-x86asm)
    echo "nasm not found: FFmpeg's x86 assembly is left out (sudo apt install nasm for a faster swscale)" >&2
fi

stamp="$FFMPEG_VER $DAV1D_VER $(sha256sum "$0" | cut -c1-16) $(sha256sum "$dav1d_lib" | cut -c1-16)"
if [[ -f $prefix/.stamp && $(<"$prefix/.stamp") == "$stamp" ]]; then
    echo "ffmpeg: built already ($prefix)"
    exit 0
fi

build=$work/build-ffmpeg
rm -rf -- "$build"
mkdir -p "$build/ffmpeg" "$build/empty-libs" "$work/downloads" "$prefix"

# The console's compiler as the builder drives it: kit/ps5_recipe.json's compile.c flags, the SDK filled in.
python3 - "$recipe" "$sdk" "$clang" "$build/ps5-cc" <<'PY'
import json, os, shlex, sys
recipe, sdk, clang, out = sys.argv[1:5]
c = json.load(open(recipe))["compile"]["c"]
fill = lambda xs: " ".join(shlex.quote(x.replace("{sdk}", sdk)) for x in xs)
with open(out, "w") as f:
    f.write('#!/usr/bin/env bash\nexec %s %s "$@" %s\n' % (shlex.quote(clang), fill(c["before"]), fill(c.get("after", []))))
os.chmod(out, 0o755)
PY
# (clang's PS5 driver runs "prospero-lld": the payload SDK's wrapper of that name needs an llvm-config on the PATH,
#  so this one stands for it and is the builder's own lld)
mkdir -p "$build/bin"
printf '#!/usr/bin/env bash\nexec %s "$@"\n' "$ld" > "$build/bin/prospero-lld"
chmod +x "$build/bin/prospero-lld"
export PATH="$build/bin:$PATH"

# (the SDK has no libm of its own: an empty one for the link tests that ask for it, as Oberon's script does)
"$ar" rc "$build/empty-libs/libm.a"

# (before the download: that the console's compiler compiles and links here, which is all FFmpeg's configure does)
printf 'int main(void){return 0;}\n' > "$build/probe.c"
if ! "$build/ps5-cc" "$build/probe.c" -o "$build/probe.elf" -L"$build/empty-libs" -lm > "$build/probe.log" 2>&1; then
    echo "the console's compiler cannot build here:" >&2
    tail -12 "$build/probe.log" >&2
    exit 1
fi

tar=$work/downloads/ffmpeg-$FFMPEG_VER.tar.xz
if [[ ! -f $tar ]]; then
    echo "ffmpeg: fetching $FFMPEG_VER"
    curl -fL --retry 5 --retry-all-errors --proto '=https' -o "$tar.part" "https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VER.tar.xz"
    mv "$tar.part" "$tar"
fi
tar -xJf "$tar" -C "$build/ffmpeg" --strip-components=1


cat > "$build/dav1d.pc" <<PC
Name: dav1d
Description: dav1d (the kit's, cross-built for the console)
Version: $DAV1D_VER
Libs: -L$kit/dav1d/src -ldav1d
Cflags: -I$dav1d_inc -I$kit/dav1d/include
PC

echo "ffmpeg: configuring ($FFMPEG_VER, dav1d $DAV1D_VER)"
(cd "$build/ffmpeg" && PKG_CONFIG_LIBDIR="$build" ./configure --prefix="$prefix" \
    --enable-cross-compile --target-os=freebsd --arch=x86_64 --cpu=znver2 \
    --cc="$build/ps5-cc" --ar="$ar" --ranlib="$ranlib" --nm="$nm" --host-cc="$host_cc" \
    "${asm_args[@]}" \
    --pkg-config=pkg-config --pkg-config-flags=--static \
    --enable-static --disable-shared --enable-pic --disable-programs --disable-doc --disable-debug \
    --disable-autodetect --disable-avdevice --disable-avfilter --disable-avformat --disable-swresample \
    --disable-network --disable-everything --enable-libdav1d \
    --enable-decoder=libdav1d --enable-decoder=vp8 --enable-decoder=vp9 --enable-parser=vp9 --enable-parser=av1 \
    --extra-cflags="-fno-omit-frame-pointer" --extra-ldflags="-L$build/empty-libs" > "$build/configure.log" 2>&1) || {
    tail -25 "$build/configure.log" >&2
    [[ -f $build/ffmpeg/ffbuild/config.log ]] && tail -40 "$build/ffmpeg/ffbuild/config.log" >&2
    exit 1
}
echo "ffmpeg: compiling"
make -C "$build/ffmpeg" -j"$(nproc)" > "$build/make.log" 2>&1 || { tail -30 "$build/make.log" >&2; exit 1; }
make -C "$build/ffmpeg" install > "$build/install.log" 2>&1 || { tail -30 "$build/install.log" >&2; exit 1; }
printf '%s\n' "$stamp" > "$prefix/.stamp"
echo "ffmpeg: $FFMPEG_VER with dav1d $DAV1D_VER in $prefix ($(du -sh "$prefix/lib" | cut -f1))"
ls "$prefix/lib" | sed 's/^/  /'
