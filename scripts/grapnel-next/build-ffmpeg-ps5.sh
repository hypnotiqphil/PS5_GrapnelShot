#!/usr/bin/env bash
# (grapnel next, 2026-12-14) FFmpeg's libavcodec, libswscale and libavutil for the console, static, against the kit's
# dav1d. After Longshot Oberon's ps5/tools/build-ffmpeg.sh (GPL-3.0), which is how its PS5 port decodes the game's
# movies: there host/nn_video.c talks to a real FFmpeg on the console. Next has none, and host/posix/ps5_dav1d.c
# stands in for libavcodec and libswscale with dav1d alone.
#
# Oberon builds dav1d here too; the kit already has it cross-built (kit/dav1d), so this uses that one and builds
# FFmpeg alone.
#
#   wsl bash /mnt/e/GrapnelNext/src/scripts/grapnel-next/build-ffmpeg-ps5.sh
#
# It writes E:\GrapnelNext\ps5-deps\ffmpeg (outside the kit, which a toolchain update replaces), and does nothing
# when that is already built from these versions. Needs the network, pkg-config, make, and nasm for the assembly.
set -euo pipefail

root=${GRAPNEL_NEXT_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)}
kit=${GRAPNEL_NEXT_KIT:-$root/kit}
prefix=${1:-$root/ps5-deps/ffmpeg}
work=${GRAPNEL_NEXT_WORK:-$root/work}/ps5-deps
FFMPEG_VER=9.0.2
DAV1D_VER=1.5.1          # (the kit's: what the console's log names)

sdk=$kit/sdk
dav1d_lib=$kit/dav1d/src/libdav1d.a
dav1d_inc=$kit/dav1d/include-src
[[ -x $sdk/bin/prospero-clang ]] || { echo "no PS5 SDK at $sdk (GRAPNEL_NEXT_KIT)" >&2; exit 2; }
[[ -f $dav1d_lib ]] || { echo "no cross-built dav1d at $dav1d_lib" >&2; exit 2; }
[[ -f $dav1d_inc/dav1d/dav1d.h ]] || { echo "no dav1d headers at $dav1d_inc" >&2; exit 2; }
command -v pkg-config >/dev/null || { echo "pkg-config is needed (sudo apt install pkg-config)" >&2; exit 2; }
command -v make >/dev/null || { echo "make is needed (sudo apt install build-essential)" >&2; exit 2; }
host_cc=${PS5_CLANG:-$(command -v clang || command -v gcc)}
[[ -n $host_cc ]] || { echo "a native clang or gcc is needed for FFmpeg's build-time tools" >&2; exit 2; }
nasm=$(command -v nasm || true)
asm_args=()
if [[ -n $nasm ]]; then
    asm_args+=(--x86asmexe="$nasm")
else
    asm_args+=(--disable-x86asm)
    echo "nasm not found: FFmpeg's x86 assembly is left out (slower swscale; dav1d keeps its own)" >&2
fi

stamp="$FFMPEG_VER $DAV1D_VER $(sha256sum "$0" | cut -c1-16) $(sha256sum "$dav1d_lib" | cut -c1-16)"
if [[ -f $prefix/.stamp && $(<"$prefix/.stamp") == "$stamp" ]]; then
    echo "ffmpeg: built already ($prefix)"
    exit 0
fi

build=$work/build-ffmpeg
rm -rf -- "$build"
mkdir -p "$build/ffmpeg" "$build/empty-libs" "$work/downloads" "$prefix"

tar=$work/downloads/ffmpeg-$FFMPEG_VER.tar.xz
if [[ ! -f $tar ]]; then
    echo "ffmpeg: fetching $FFMPEG_VER"
    curl -fL --retry 5 --retry-all-errors --proto '=https' -o "$tar.part" "https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VER.tar.xz"
    mv "$tar.part" "$tar"
fi
tar -xJf "$tar" -C "$build/ffmpeg" --strip-components=1

# (the SDK has no libm of its own: an empty one for the link tests that ask for it, as Oberon's script does)
"$sdk/bin/prospero-ar" rc "$build/empty-libs/libm.a"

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
    --cc="$sdk/bin/prospero-clang" --cxx="$sdk/bin/prospero-clang++" --ar="$sdk/bin/prospero-ar" \
    --ranlib="$sdk/bin/prospero-ranlib" --nm="$sdk/bin/prospero-nm" --host-cc="$host_cc" \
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
