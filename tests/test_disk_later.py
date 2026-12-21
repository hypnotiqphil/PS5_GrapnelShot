"""The renderer's small lists written by a thread of their own (RX_VK_DISK_LATER; no game/GPU required).

On the PS5 a write that reaches the disk returns on a tick of 0.96 s, and the thread replaying the game's frames wrote the
pipeline notes, the state list, the compute lists and the list of drawn textures itself. This compiles and runs the writer
(gpu/vk/disk_later.h, disk_later_test.cpp) and checks that each of those lists goes through it, with no list's lock held.

python -I -B tests/test_disk_later.py [--cxx g++]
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
    tex = (VK / "vk_texture.cpp").read_text(encoding="utf-8")
    for start in ("void state_record(const Program& p, const NvnState& s, const Targets& at, VkPrimitiveTopology topo, "
                  "const uint8_t color_types[8]) {", "void state_record_compute(uint64_t key) {", "void compute_note(uint64_t key) {",
                  "void compute_variant_note(uint64_t key, uint64_t variant) {", "bool pipeline_note(uint64_t key,"):
        body = block(draw, start)
        if "disk_write_later(" not in body:
            fail.append("written by the thread that meets the entry: " + start)
        elif "fflush(" in body[:body.index("disk_write_later(")]:
            fail.append("flushed before it is handed over: " + start)
    if "disk_write_later(" not in block(tex, "void texture_ahead_frame(int64_t draws)"):
        fail.append("texture_ahead_frame writes the list of drawn textures itself")
    if "disk_write_later(" not in block(tex, "void kinds_file_frame()"):
        fail.append("kinds_file_frame writes the list of ASTC blocks' kinds itself")
    if "disk_write_drain(" not in block(draw, "std::string state_list_flush()"):
        fail.append("state_list_flush does not wait for the records still queued")
    if "disk_write_drain(" not in block(draw, "void pipeline_cache_close()"):
        fail.append("the close does not wait for the lists' last entries")
    return fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    fail = check_source()
    for f in fail:
        print("FAIL:", f)
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "disk_later_test"
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-pthread", str(ROOT / "tests/disk_later_test.cpp"), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe), d])
    return 1 if fail or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
