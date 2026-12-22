"""The draws gone for a frame (RX_VK_BLINK_WATCH; no game/GPU required).

Compiles and runs the counter (gpu/vk/blink_watch.h, blink_watch_test.cpp), and checks in vk_replay.cpp that every kind of
draw is counted, also one a render condition holds, and that with the switch unset the replay runs as it did: the ways of
running tried in turn are taken from blink_mode, which only blink_present moves.

python -I -B tests/test_blink_watch.py [--cxx g++]
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import block   # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def check_source():
    fail = []
    s = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    for op in ("NOP_DRAW", "NOP_DRAW_IDX", "NOP_DRAW_INDIRECT", "NOP_DRAW_MESH"):
        body = block(s, "        case %s: {" % op)
        if "if (blink_on())\n                blink_draw(s, s.render_enabled && !s.raster_discard," not in body:
            fail.append(op + ": not counted, or only when it is drawn")
    if len(re.findall(r"blink_mode\.store\(", s)) != 1 or "blink_mode.store(" not in block(s, "void blink_present(uint64_t value) {"):
        fail.append("the way of running is changed outside blink_present")
    if s.count("blink_present(") != 2 or "if (blink_on()) blink_present(rec_cur_value);" not in s:
        fail.append("blink_present is called without the switch")
    early = block(s, "void occ_answers_early(const uint64_t* handles, int n) {")
    if "if ((!always && !turn) || occ_can_list()) return;" not in early:
        fail.append("the visibility answers are written early unasked, or over real queries")
    if "if (blink_mode.load(std::memory_order_relaxed) != blink_watch::InStep) return;" not in block(s, "void blink_in_step() {"):
        fail.append("the present waits outside its turn")
    return fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    fail = check_source()
    for f in fail:
        print("FAIL:", f)
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "blink_watch_test"
        subprocess.run([a.cxx, "-std=c++20", "-O1", str(ROOT / "tests/blink_watch_test.cpp"), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)])
    return 1 if fail or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
