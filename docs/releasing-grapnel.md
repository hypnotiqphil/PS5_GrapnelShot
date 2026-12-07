# Releasing the Grapnel Shot builder

The builder players download is a zip: `GrapnelShot-Builder-<version>-windows-x64.zip` (the folder in it is still `Grapnel\`, with `Grapnel.exe`). It holds this repository at a release's tag,
Python, LLVM 19.1.7 for Windows and the console toolchain. Since builder 0.2.7 a GitHub Actions workflow
(`.github/workflows/builder-release.yml`) makes it whenever a release is published here, checks it on Windows, and attaches it
to the release with its `MANIFEST.txt` and `SHA256SUMS.txt`. None of it holds game content: players add their own game on
their own PC, and the packaging refuses a file that looks like one (`make_windows_package.py`, `privacy_and_game_check`).

## Once: the console toolchain as a release of its own

The toolchain (the PS5 payload SDK, PS5_Vulkan's link parts, the console's RADV, dav1d, ftpsrv and the PC's shader preparation)
is not built by the workflow. Its sources are pinned in its `toolchain.json`, and making it needs a developer's Linux PC
(`scripts/grapnel-builder/make_toolchain.py`, `make_prepare_tool.py`). The workflow takes it from a release of this repository:

1. Zip the toolchain folder of a working builder. On Windows, from the builder's folder (for example `D:\Grapnel`):

   ```powershell
   Compress-Archive -Path .\toolchain -DestinationPath .\grapnel-toolchain-0.3.3-windows-x64.zip
   (Get-FileHash .\grapnel-toolchain-0.3.3-windows-x64.zip -Algorithm SHA256).Hash.ToLower()
   ```

2. On GitHub, make a release tagged `toolchain-0.3.3` (mark it as a pre-release so players don't take it for the builder), and
   attach the zip to it.
3. In the repository's Settings > Secrets and variables > Actions > Variables, add `TOOLCHAIN_SHA256` with the hash from step 1.
   The workflow refuses an asset with any other hash.

For a new toolchain, do the same with its own version, and change `TOOLCHAIN_TAG` and `TOOLCHAIN_ASSET` at the top of the
workflow.

Keep your own copies (forks) of the sources `toolchain.json` pins: `PS5_PayloadSDK`, `PS5_Vulkan`, the RADV branch
(`PS5_Mesa`, `game-radv-align-sync`), and dav1d. Without them the toolchain cannot be made again.

## Each release

1. Commit everything, and run the tests (`python -I -B tests/run_all.py`).
2. Change `VERSION` in `scripts/grapnel-builder/grapnel_core.py` (the builder's version, shown in its window and in
   `build_info.json`).
3. Tag the commit `v<version>` (for example `v0.2.7`) and push the tag. `git describe` names the package's `app\VERSION` from it,
   and that is the version the title's launch screen shows.
4. Publish a GitHub release for that tag, with its notes. The workflow runs on its own:
   - **checks**: the builder's and the send's tests;
   - **package**: the zip, made on Linux;
   - **check**: the zip unpacked on Windows, and `grapnel_build.py --check` run in it (LLVM, the toolchain, Python's packages,
     the ZBIC program, a compile for the console; no game);
   - **publish**: the zip, `MANIFEST.txt` and `SHA256SUMS.txt` attached to the release, only if the check passed.

"Run workflow" on the Actions tab does all of it but the publishing, with a version name you give, and keeps the zip as the run's
artifact for 14 days: a way to try a package before a release.

## The shader preparation and the toolchain

The toolchain's preparation makes the console driver's shader cache on the player's PC. It only fits the shader translator it
was made for (its `shader_stamp`). Since builder 0.2.7 a build whose translator differs (a change to `gpu/vk/vk_shader.cpp`,
`vk_bank.cpp`, `vk_state.h` or the recompiler's folders) no longer stops: the console prepares the shaders itself at its first
start instead (about an hour on a standard PS5). A release that changes the translator should say so in its notes. To give
players the PC's preparation again, make a new toolchain whose preparation is built from that translator
(`make_prepare_tool.py`).
