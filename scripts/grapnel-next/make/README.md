# How Grapnel Shot Next's Windows package is made

Everything here runs on Linux (or WSL), and nothing of it is needed to use the package. The folder that holds this checkout as `src/` is
`$GRAPNEL_NEXT` (found from the scripts' own place); what is built goes into `~/grapnel-next` (`$GRAPNEL_NEXT_HOME`).

| Part of the package | Made by | From |
|---|---|---|
| `builder/grapnel-next-builder.exe` | `win-builder.sh` | `builder/crates/ps5-builder` and the crates it uses |
| `LICENSES/Rust-crates.txt` | `crate-licences.py` | the crates inside the package's three Rust programs, asked of cargo |
| `prepare/longshot-game.exe`, `longshot_vk.dll` | `win-game.sh`, then `win-prepare.sh` | this source, with the PS5 build's compile commands for the renderer |
| `prepare/vulkan_radeon.dll` | Grapnel's kit 0.3.3 | Mesa's RADV for the PS5, the same commit as the console's driver |
| `kit/rust/liblongshot_rs.a` | `rust-ps5/build.sh <tree> <out>` | `game/`, and Rust 1.99.1's own library with `rust-ps5/std-for-freebsd11.patch` |
| `kit/ffmpeg` | `../build-ffmpeg-ps5.sh` | FFmpeg 9.0.2 |
| the rest of `kit/` | Grapnel's kit 0.3.3 (this repository's release `toolchain-0.3.3`) | `kit/NOTICE.md` names each part's source |
| `tools/llvm`, `tools/headers` | nobody here: tools.lock's own downloads for Windows, less what a PS5 build does not run | `tools.lock` |
| `python/` | python-build-standalone 3.13 with Tkinter, and zstandard 0.25 | their projects |
| `app/gen`, `app/gpu/vk/**/*_spv.h` | `gen-shaders all --pinned` | the GLSL beside them |
| `GrapnelNext.exe`, `README.txt`, the zip | `../package/make_package.py` | `../package/window` |

`win-tools/` holds tools.lock's parts for `windows-x64`: `llvm-mingw`, `ffmpeg`, `sdl`, `shaderc`, and Rust's `rust-std` for
`x86_64-pc-windows-gnullvm`.

## The order

```bash
bash scripts/grapnel-next/make/win-game.sh          # the source as committed into ~/grapnel-next/wintree, and the Windows game from it (JOBS=8)
bash scripts/grapnel-next/make/win-prepare.sh       # the shader preparation from its objects; after a change of the renderer alone: --only renderer
bash scripts/grapnel-next/make/win-builder.sh       # the build program. Cargo.lock's crates must be there: cargo fetch --locked, once
python3 -I scripts/grapnel-next/make/crate-licences.py --tree ~/grapnel-next/wintree --cargo ~/grapnel-next/win-tools/cargo-win.sh \
    --out ~/grapnel-next/win-builder/rust-crates.txt
python3 -I scripts/grapnel-next/package/make_package.py --version <version> --generated ~/grapnel-next/wintree --out ~/grapnel-next/package \
    --builder ~/grapnel-next/win-builder/grapnel-next-builder.exe --crates ~/grapnel-next/win-builder/rust-crates.txt --prepare ~/grapnel-next/win-prepare --kit <kit> --rust <liblongshot_rs.a> \
    --ffmpeg <ffmpeg> --llvm ~/grapnel-next/win-tools/llvm-mingw --headers ~/grapnel-next/tools-store/tools/headers --python <python> \
    --mingw ~/grapnel-next/win-tools/mingw --name <this PC's user>
```

The package is HEAD: `make_package.py` refuses a checkout with changes, a file that looks like a game's, one that names this PC, its user or a
private address, generated shaders of another source, and a path too long for Windows. It publishes nothing.

A change of the shader translator (`builder/crates/build-compile/src/generated/shader_stamp.rs` says which files) needs the new program stamp in
`make_prepare_tool.py`'s `PROGRAM_STAMPS`: the head of the `hookshot_programs.bin` a PS5 writes with that build, bytes 8 to 15.

## Trying one

A package is good when a player's first hour with it is. In this order, on Windows:

1. `python -I tests/test_next_build.py`, `test_next_send.py` and `test_next_flat.py` (any Python with zstandard; no game needed).
2. Unzip it as a player does (Explorer's *Extract All*, a folder with a space in its name) and start `GrapnelNext.exe`.
3. Build from the window, press *Stop* once and *Go on*. The title must be the same as the PS5 build's from the same source, but for the
   compiler's name and the paths in it; its shader files the same as another PC's: `next-shaders.json` names their programs.
4. Send to `tests/ftp_fake.py`, a console's stand-in, with `GRAPNEL_NEXT_TEST_ROOT` set to its folder; then to a PS5.
