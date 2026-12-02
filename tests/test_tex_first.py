"""(grapnel) A turn's new textures small first (gpu/vk/tex_first.h, from rimidalv333's Longshot Oberon's TP1-TP6).

Compiles the plain rules and runs them: the frame's budget, the turn settled, the cap read, the choice of the textures made again
(largest first, up to the budget, one at least) and a texture's size at its own size. Then reads vk_texture.cpp for where they are
used: in create, after the memory's own cap and before the last size rule, for decoded ASTC only, never a target, a sparse one, one
already made small for memory, or one let go to be made again; the remake on screen only, after the turn settled and over the
reserve, before the reserve's own restore, which leaves these alone. No Vulkan, no game.

    python -I -B tests/test_tex_first.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include "tex_first.h"
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace tex_first;
constexpr uint64_t MB = 1ull << 20;

int main() {
    CHECK(!past(0, 24 * MB, 24 * MB) && past(1, 24 * MB, 24 * MB) && !past(100 * MB, 100 * MB, 0));
    CHECK(settled(10, 0, 3) && !settled(10, 9, 3) && settled(12, 9, 3) && settled(9, 9, 0));
    CHECK(cap_of(nullptr) == 256 && cap_of("") == 256 && cap_of("512") == 512 && cap_of("16") == 64);
    {   // the largest first, up to the budget, one at least
        const auto a = pick_back({4 * MB, 30 * MB, 10 * MB, 12 * MB}, 24 * MB);
        CHECK(a.size() == 1 && a[0] == 1);                 // (one past the budget alone: it still goes)
        const auto b = pick_back({4 * MB, 10 * MB, 12 * MB, 1 * MB}, 24 * MB);
        CHECK(b.size() == 3 && b[0] == 2 && b[1] == 1 && b[2] == 3);   // (12 + 10, the 4 over, the 1 fits)
        CHECK(pick_back({}, 24 * MB).empty());
    }
    CHECK(own_bytes(128, 128, 1, 2) == (128ull * 128 * 4 * 4 / 3) << 4);   // (a sixteenth of the texels, each level)
    CHECK(own_bytes(128, 128, 3, 0) == 128ull * 128 * 4 * 4 / 3 * 3);
    std::puts("ok");
    return 0;
}
'''


def between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def check_sources():
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    hdr = (ROOT / "gpu/vk/vk_texture.h").read_text(encoding="utf-8")
    assert '#include "tex_first.h"' in tex and "bool first_small = false;" in hdr and "uint32_t first_small_skip = 0;" in hdr
    bud = between(tex, "uint64_t tex_first_budget() {", "\n}\n")
    assert "#if defined(__PROSPERO__)" in bud and ": 24) << 20;" in bud and ": 0) << 20;" in bud
    create = between(tex, "Texture* create(const Key& key, const nvn_tex* t, VkFormat vf, bool astc,", "\n}\n")
    i_res = create.index("if (astc && !x.sparse && !as_target && tex_reserve_bytes()) {")
    i_tf = create.index("if (astc && !x.sparse && !as_target && !x.pressed && tex_first_budget()) {")
    i_max = create.index("bytes_at(x.skip) > max_bytes) x.skip++;")
    assert i_res < i_tf < i_max
    tf = create[i_tf:i_max]
    assert "tf_remaking.find(t->gpu)" in tf and "if (!remake) {" in tf, "a texture made again goes through the budget again"
    assert "tex_reserve::extra_skip(x.width, x.height, x.levels, x.skip, tf_cap, x.layers == 1)" in tf
    assert "x.first_small = x.pressed = true" in tf
    frame = between(tex, "void texture_frame(uint64_t completed) {", "\nvoid ")
    i_back = frame.index("for (size_t i : tex_first::pick_back(own, back))")
    i_rest = frame.index("tex_reserve::restore_room(")
    assert frame.index("keep_bytes = look.pick(room, keep_list);") < i_back < i_rest
    back = frame[frame.rindex("if (tex_first_budget()) {", 0, i_back):i_rest]
    assert "tex_first::settled(frame_no," in back and "(uint64_t)free_now > tex_reserve_bytes()" in back
    assert "frame_no - it->first <= 2" in back, "only those on screen"
    assert "if (!tex->first_small || tex->gpu_written || tex->released || tex->last_value > completed) continue;" in back
    assert "tf_remaking[tex->gpu] = tex->guest_size;" in back and "evict.push_back({tex, false, false, false, false, false});" in back
    assert "tex->first_small ||" in frame[i_rest:i_rest + 1500], "the reserve's restore takes these too"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_sources()
    with tempfile.TemporaryDirectory(prefix="tex-first-") as tmp:
        src = Path(tmp) / "t.cpp"
        exe = Path(tmp) / "t"
        src.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip()
        assert out == "ok", out
    print("PASS: textures small first: past 24 MB of new ASTC textures a frame the rest made at 256 texels at most, made again at "
          "their own size on screen once the turn settles, the largest first, a frame's budget a pass")


if __name__ == "__main__":
    main()
