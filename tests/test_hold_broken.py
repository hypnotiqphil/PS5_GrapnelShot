"""(Grapnel Shot Next) A frame one of whose render targets could not be made for want of memory is not shown (gpu/vk/hold_broken.h,
RX_VK_HOLD_BROKEN): the rule, and that the renderer counts what it could not make and asks before a present."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # (python -I)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="hold-broken-") as tmp:
        exe = Path(tmp) / "t"
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT), str(ROOT / "tests/hold_broken_test.cpp"), "-o", str(exe)],
                       check=True, timeout=100)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
    print(r.stdout + r.stderr, end="")
    assert r.returncode == 0

    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    made = tex[tex.index("take_output_trial_image(t, ci, x.image, x.allocation);"):]
    count = made.index("if (as_target && !is_bc(x.format) && !is_astc(x.format)) targets_missing.fetch_add(1")
    assert made.index("room_for(need") < count < made.index("return nullptr;", count) < made.index("st_pool_made++;"), "counted where the image is given up"
    assert "uint32_t texture_targets_missing() { return targets_missing.exchange(0" in tex

    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    present = replay[replay.index("void do_present(const nvn_tex* t, const int crop[4]"):]
    present = present[:present.index("\n}\n")]
    asked = present.index("broken = present_broken(presents + 1) && !framegen_on();")
    assert asked < present.index("begin_recording(value)"), "asked before this present's own images are made: those are the next frame's"
    assert present.index("submit_recording(r);") < present.index("if (broken) return;") < present.index("present_image_with_trial(src"), \
        "all of the frame's work is done, and it is not shown"
    assert "shot = shot && !broken;" in present
    print("hold_broken in the renderer: ok")


if __name__ == "__main__":
    main()
