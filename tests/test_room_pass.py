"""(ps5, Grapnel Shot Next) The pass that makes room before an image is made, vk_texture.cpp's own code, over stand-ins, with the address
sanitizer: going into Hyrule Castle Town as it was on 22/12/2026, a console with nothing old to let go of, the last resort before an image
is refused (Castle Town at 1440p), and a long session at random.
The rule alone (tex_peaks::Room) is in test_tex_keep.py; the order of the calls in the renderer too."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    ap.add_argument("--source", type=Path, default=ROOT)
    a = ap.parse_args()
    src = (a.source / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    try:
        room = src[src.index("constexpr uint64_t kRoomSpare"):src.index("/// (as_target: texture_get's for a render target")]
    except ValueError:
        raise SystemExit("vk_texture.cpp's room pass is not where this test looks for it")
    with tempfile.TemporaryDirectory(prefix="room-pass-") as tmp:
        cpp, exe = Path(tmp) / "t.cpp", Path(tmp) / "t"
        cpp.write_text((ROOT / "tests/room_pass_test.cpp").read_text(encoding="utf-8").replace("@ROOM@", room), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-I", str(a.source),
                        str(cpp), "-o", str(exe)], check=True, timeout=120)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=100)
    print(r.stdout[-3000:] + r.stderr[-3000:])
    if r.returncode or "\n0 failures" not in r.stdout:
        raise SystemExit("room_pass: FAILED")
    print("room_pass: ok")


if __name__ == "__main__":
    main()
