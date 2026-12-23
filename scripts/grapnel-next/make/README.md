# How Grapnel Shot Next's Windows package is made

Everything here runs on Linux (or WSL), and nothing of it is needed to use the package. The folder that holds this checkout as `src/` is
`$GRAPNEL_NEXT` (found from the scripts' own place); what is built goes into `~/grapnel-next` (`$GRAPNEL_NEXT_HOME`).

| Part of the package | Made by | From |
|---|---|---|
| `builder/grapnel-next-builder.exe` | `win-builder.sh` | `builder/crates/ps5-builder` and the crates it uses |
| `prepare/longshot-game.exe`, `longshot_vk.dll` | `win-game.sh`, then `win-prepare.sh` | this source, with the PS5 build's compile commands for the renderer |
| `prepare/vulkan_radeon.dll` | Grapnel's kit 0.3.3 | Mesa's RADV for the PS5, the same commit as the console's driver |
| `kit/rust/liblongshot_rs.a` | `rust-ps5/build.sh <tree> <out>` | `game/`, and Rust 1.99.1's own library with `rust-ps5/std-for-freebsd11.patch` |
| `kit/ffmpeg` | `../build-ffmpeg-ps5.sh` | FFmpeg 9.0.2 |
| the rest of `kit/` | Grapnel's kit 0.3.3 | `kit/NOTICE.md` names each part's source |
| `tools/llvm`, `tools/headers` | nobody here: tools.lock's own downloads for Windows, less what a PS5 build does not run | `tools.lock` |
| `python/` | python-build-standalone 3.13 with Tkinter, and zstandard 0.25 | their projects |
| `app/gen`, `app/gpu/vk/**/*_spv.h` | `gen-shaders all --pinned` | the GLSL beside them |
| `GrapnelNext.exe`, `README.txt`, the zip | `../package/make_package.py` | `../package/window` |

`win-tools/` holds tools.lock's parts for `windows-x64`: `llvm-mingw`, `ffmpeg`, `sdl`, `shaderc`, and Rust's `rust-std` for
`x86_64-pc-windows-gnullvm`.
