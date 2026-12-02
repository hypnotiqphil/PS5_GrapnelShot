"""(grapnel) The PS5's texture reserve (gpu/vk/tex_reserve.h, from rimidalv333's Longshot Oberon).

Compiles the plain rules and runs them: the size a new texture is capped at as the free memory falls, how many levels a texture
loses for it (a single-layer one two at least, as one level left out costs it BC3 and saves nothing), and the line over which the
textures made smaller are made again at their own size. Then reads vk_texture.cpp for where they are used: the cap only for new
decoded ASTC textures that are neither render targets nor sparse, the restore after the keep rule and never for one the GPU wrote,
one finalized or one recorded work may still read, the console's default memory-pressure eviction at the reserve, and all of it
off where the free memory is not measured. No Vulkan, no game.

    python -I -B tests/test_tex_reserve.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include "tex_reserve.h"
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace tex_reserve;
constexpr uint64_t MB = 1ull << 20;

int main() {
    const uint64_t R = 1024 * MB;
    // the cap as the free memory falls
    CHECK(cap(2000 * MB, R) == 0 && cap(1024 * MB, R) == 0);      // (enough room: none)
    CHECK(cap(1000 * MB, R) == 256 && cap(896 * MB, R) == 256);   // (over 7/8 of the reserve)
    CHECK(cap(895 * MB, R) == 128 && cap(512 * MB, R) == 128);    // (over half)
    CHECK(cap(511 * MB, R) == 32 && cap(0, R) == 32);
    CHECK(cap(10 * MB, 0) == 0);                                   // (the reserve off)

    // the levels left out: a 1024 single-layer texture, 11 levels
    CHECK(extra_skip(1024, 1024, 11, 0, 256, true) == 2);     // (to 256: two levels, a sixteenth of the texels)
    CHECK(extra_skip(1024, 1024, 11, 0, 128, true) == 3);
    CHECK(extra_skip(1024, 1024, 11, 0, 32, true) == 5);
    CHECK(extra_skip(512, 512, 10, 0, 256, true) == 0);       // (one level alone, as RGBA8: no smaller than the whole as BC3)
    CHECK(extra_skip(512, 512, 10, 0, 256, false) == 1);      // (an array keeps BC3 with a level left out: one is worth it)
    CHECK(extra_skip(256, 256, 9, 0, 256, true) == 0);        // (already at the cap)
    CHECK(extra_skip(2048, 1024, 12, 1, 256, true) == 2);     // (one left out already by another rule: the rest to the cap)
    CHECK(extra_skip(4096, 4096, 1, 0, 32, true) == 0);       // (one level only: never the last one)
    CHECK(extra_skip(4096, 4096, 3, 0, 32, true) == 2);       // (no further than its last level)
    CHECK(extra_skip(1024, 1024, 11, 0, 0, true) == 0);       // (no cap)
    // what it saves, a 1024 square: BC3 at its own size against RGBA8 at the capped size
    {
        const uint64_t bc3 = 1024ull * 1024 * 1;                       // (a byte a texel, level 0)
        const uint32_t s = extra_skip(1024, 1024, 11, 0, 256, true);
        const uint64_t rgba8 = (1024ull >> s) * (1024ull >> s) * 4;
        CHECK(rgba8 * 4 <= bc3);                                       // (a quarter at most)
    }

    // the line for making them again at their own size
    CHECK(restore_room(nullptr, R) == 1280 * MB && restore_room("", R) == 1280 * MB);
    CHECK(restore_room("1152", R) == 1152 * MB);
    CHECK(restore_room("900", R) == R + 64 * MB);                 // (never under the reserve and 64 MiB)
    CHECK(restore_room(nullptr, 0) == 64 * MB);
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
    assert '#include "tex_reserve.h"' in tex
    assert "bool pressed = false;" in hdr
    # (the reserve: the console's alone, 1024 by default; the free memory the console's own count)
    res = between(tex, "uint64_t tex_reserve_bytes() {", "\n}\n")
    assert "#if defined(__PROSPERO__)" in res and ': 1024) << 20;' in res and "return 0;" in res
    free = between(tex, "int64_t tex_free_now() {", "\n}\n")
    assert "hos_ps5_free_estimate" in free and "return -1;" in free

    # (the cap: in create, after the size rules and before the last one, for decoded ASTC only, never a target or a sparse one)
    create = between(tex, "Texture* create(const Key& key, const nvn_tex* t, VkFormat vf, bool astc,", "\n}\n")
    i_dim = create.index("(std::max(x.width, x.height) >> x.skip) > max_dim)")
    i_cap = create.index("tex_reserve::extra_skip(")
    i_max = create.index("bytes_at(x.skip) > max_bytes) x.skip++;")
    i_apply = create.index("x.width = std::max(1u, x.width >> x.skip)")
    assert i_dim < i_cap < i_max < i_apply, "the cap is not between the size rules and the image's size"
    assert "if (astc && !x.sparse && !as_target && tex_reserve_bytes()) {" in create
    assert "x.layers == 1)" in create[i_cap:i_cap + 200], "a single-layer texture's BC3 is not weighed"
    assert "x.skip += extra, x.pressed = true;" in create
    assert "free_now < 0 ? 0 :" in create, "an unknown free count caps nothing"

    # (the pressure eviction: the reserve unless set; 0 still turns it off)
    assert ': (int64_t)(tex_reserve_bytes() >> 20);' in tex

    # (the restore: after the keep rule, which would hold them; only what nothing reads any more)
    frame = between(tex, "void texture_frame(uint64_t completed) {", "\nvoid ")
    i_keep = frame.index("keep_bytes = look.pick(room, keep_list);")
    i_rest = frame.index("tex_reserve::restore_room(")
    assert i_keep < i_rest, "the restore's choices would be held back by the keep rule"
    rest = frame[i_rest:frame.index("{   // (longshot) nor one whose storage another image", i_rest)]
    assert "if (!tex->pressed || tex->first_small || tex->gpu_written || tex->released || tex->last_value > completed) continue;" in rest
    assert "e.tex == tex" in rest, "a texture already chosen chosen twice"
    assert "evict.push_back({tex, false, false, false, false, false});" in rest, "a restore writes nothing back"
    assert "order.rbegin()" in rest and "n < restore_n" in rest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_sources()
    with tempfile.TemporaryDirectory(prefix="tex-reserve-") as tmp:
        src = Path(tmp) / "t.cpp"
        exe = Path(tmp) / "t"
        src.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip()
        assert out == "ok", out
    print("PASS: texture reserve: new ASTC textures capped at 256/128/32 texels as the free memory falls under the reserve (two "
          "levels at least for a single-layer one), made again at their own size over the reserve and a quarter, a few at a time, "
          "never one the GPU wrote or still reads; old textures evicted under the reserve too")


if __name__ == "__main__":
    main()
