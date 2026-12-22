"""The meshlets' hidden-check and what it is given (RX_VK_HIDDEN_CHECK, RX_VK_HIDDEN_LIVE; no game/GPU required).

In Kokiri Forest on the PS5 rocks, trunks and a house drawn as meshlets were left out by the camera's angle: the game's check
against a coarse depth grid called them hidden. This compiles and runs the rules (gpu/vk/hidden_check.h, hidden_check_test.cpp)
and checks that the renderer asks them for the check's own block only, changes a copy and never the game's memory, and takes
what is asked a whole recording at a time.

python -I -B tests/test_hidden_check.py [--cxx g++]
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import block   # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu/vk"


def check_source():
    fail = []
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    uniform = block(draw, "VkDescriptorBufferInfo uniform_range(const NvnState& s, const Stage& st, uint32_t index) {")
    if "hidden_stage(st)" not in uniform or uniform.index("hidden_range(") > uniform.index("fast_read_bind("):
        fail.append("uniform_range binds the check's block in place before asking for its copy")
    own = block(draw, "VkDescriptorBufferInfo hidden_range(uint64_t addr, uint64_t n, uint64_t align) {")
    if "hidden_check::patch(hidden_now, cur->mapped + at, n)" not in own or "over != UINT64_MAX" not in own:
        fail.append("hidden_range does not change a copy of its own")
    begin = block(draw, "void mesh_conv_begin_recording() {")
    if "hidden_begin_recording();" not in begin:
        fail.append("a recording does not take what is asked at its start")
    if "used_sizes[3] >= 0x10000" not in block(draw, "bool hidden_stage(const Stage& st) {"):
        fail.append("hidden_stage does not know the check by its reads at a computed place")
    for start in ("bool fallback_record(VkCommandBuffer cmd, Program& p, const DrawArgs& d) {", "void fallback_batch_flush(VkCommandBuffer cmd) {"):
        if "hidden_note_draw(" not in block(draw, start):
            fail.append("a report has no line for: " + start)
    if "disk_write_later(" not in block(draw, "void hidden_check_frame(int64_t presents) {"):
        fail.append("the replay writes the report's file itself")
    if replay.count("hidden_check_frame(presents);") != 1:
        fail.append("the replay does not look at the live file at each present")
    return fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    fail = check_source()
    for f in fail:
        print("FAIL:", f)
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "hidden_check_test"
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", str(ROOT / "tests/hidden_check_test.cpp"), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)])
    return 1 if fail or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
