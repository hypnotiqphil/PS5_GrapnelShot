#!/bin/bash
# win-prepare.sh: the shader preparation for a player's Windows PC (../package/make_prepare_tool.py), from what win-game.sh and the PS5 build left.
# Out: ~/grapnel-next/win-prepare
set -euo pipefail
HERE=$(realpath "$(dirname "${BASH_SOURCE[0]}")"); E=${GRAPNEL_NEXT:-$(realpath "$HERE/../../../..")}; H=${GRAPNEL_NEXT_HOME:-$HOME/grapnel-next}
S=$H/wintree; W=$H/win-tools
[ "$(git -C "$S" rev-parse HEAD)" = "$(git -c safe.directory='*' -C "$HERE" rev-parse HEAD)" ] || { echo "wintree is not at HEAD: win-game.sh first" >&2; exit 1; }
d=$(ls -td "$H"/win-cache/work/*/build | head -1); ps5=$(ls -td "$H"/cache/work/*/build | head -1)
python3 -I "$HERE/../package/make_prepare_tool.py" --root "$S" --build "$d" --ps5-commands "$ps5/compile_commands.json" --sdk-cxx "$E/kit/sdk/target/include/c++/v1" \
    --rust "$(dirname "$d")/rust/liblongshot_rs.a" --ffmpeg "$W/ffmpeg" --driver "$E/kit/prepare" --out "$H/win-prepare" --jobs "${JOBS:-10}" "$@"
