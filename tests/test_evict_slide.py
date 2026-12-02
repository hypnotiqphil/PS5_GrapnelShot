"""(grapnel) The eviction's slide (gpu/vk/evict_slide.h, from rimidalv333's Longshot Oberon's TH1).

Compiles the plain rules and runs them: how long a texture is kept unused over the budget as the free memory falls from the keep
room to the texture reserve, the same time at 120 fps as at 30, the keep room's line, the pass's cap and the smoothed present
rate. Then reads vk_texture.cpp for where they are used: only on the console unless set, never under memory pressure, in a sweep
or for the compaction's hold; a burst's shorter age only under the keep room; the cap only for live textures, after every rule
that keeps one, and not for the hold. No Vulkan, no game.

    python -I -B tests/test_evict_slide.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include "evict_slide.h"
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace evict_slide;
constexpr uint64_t MB = 1ull << 20;

int main() {
    const uint64_t lo = 1024 * MB, hi = 1536 * MB;
    // the slide: 300 at the keep room and over, 60 at the reserve and under, linear between
    CHECK(keep_presents(3000 * MB, lo, hi, 60, 300) == 300);
    CHECK(keep_presents(1536 * MB, lo, hi, 60, 300) == 300);
    CHECK(keep_presents(1280 * MB, lo, hi, 60, 300) == 180);
    CHECK(keep_presents(1024 * MB, lo, hi, 60, 300) == 60);
    CHECK(keep_presents(200 * MB, lo, hi, 60, 300) == 60);
    CHECK(keep_presents(1400 * MB, lo, hi, 60, 30) == 60);   // (a top under the floor: the floor)
    CHECK(keep_presents(1400 * MB, hi, lo, 60, 300) == 60);  // (a room line under the reserve: the floor under it)
    // the same time at any rate
    CHECK(rate_scale(0) == 1.0 && rate_scale(20) == 1.0 && rate_scale(30) == 1.0);
    CHECK(rate_scale(60) == 2.0 && rate_scale(120) == 4.0 && rate_scale(240) == 4.0);
    CHECK(scaled(300, rate_scale(120)) == 1200 && scaled(60, rate_scale(60)) == 120 && scaled(60, 0.5) == 60);
    // the keep room's line
    CHECK(keep_room(nullptr, lo) == hi && keep_room("", lo) == hi);
    CHECK(keep_room("2048", lo) == 2048 * MB);
    CHECK(keep_room("1100", lo) == lo + 256 * MB);            // (never under the reserve and 256 MB)
    // the cap
    CHECK(!cap_full(63, 63 * MB, 64, 64 * MB) && cap_full(64, 0, 64, 64 * MB) && cap_full(1, 64 * MB, 64, 64 * MB));
    // the rate
    Rate r;
    CHECK(r.per_s == 0);
    r.note(0, 1000);  CHECK(r.per_s == 0);                    // (no presents: nothing learned)
    r.note(120, 1000000000); CHECK(r.per_s == 120);
    r.note(30, 1000000000); CHECK(r.per_s > 90 && r.per_s < 100);   // (smoothed)
    std::puts("ok");
    return 0;
}
'''


def between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def check_sources():
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    assert '#include "evict_slide.h"' in tex
    frame = between(tex, "void texture_frame(uint64_t completed) {", "\nvoid ")
    i_slide = frame.index("static const bool slide_on = [] {")
    on = frame[i_slide:frame.index("}();", i_slide)]
    assert "#if defined(__PROSPERO__)" in on and "return !e || atoi(e) != 0;" in on and "return e && atoi(e) != 0;" in on
    assert "!pressed && !sweep && evict_to == 0" in frame, "the slide under pressure, in a sweep or for the hold"
    assert "evict_slide::scaled(evict_slide::keep_presents(room, lo, hi, min_unused, top), scale)" in frame
    need = frame[frame.index("const uint64_t need_unused ="):frame.index(";", frame.index("const uint64_t need_unused ="))]
    assert "pressed ? std::min(min_unused, pressure_unused)" in need and ": slide_unused" in need
    assert "const bool burst_short = burst && !pressed && !slide_roomy;" in frame
    assert frame.count("burst_short, !sweep,") == 2 and "burst && !pressed, !sweep," not in frame
    # (the cap: live ones only, after every rule that keeps one, just before the choice, never for the hold)
    i_cap = frame.index("if (slide_cap && !by_hold && !overwritten) {")
    i_push = frame.index("evict.push_back({tex, !no_flush", i_cap)
    assert frame.index("if (!overwritten && tex->gpu_written && !tex->released && !evict_rendered && baked) continue;") < i_cap < i_push
    assert "evict_slide::cap_full(slide_live_n, slide_live_b, slide_cap_n, slide_cap_b)" in frame[i_cap:i_push]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_sources()
    with tempfile.TemporaryDirectory(prefix="evict-slide-") as tmp:
        src = Path(tmp) / "t.cpp"
        exe = Path(tmp) / "t"
        src.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip()
        assert out == "ok", out
    print("PASS: eviction slide: over the budget a texture is kept 10 s unused with room (2 s at the reserve), the same at 120 fps "
          "as at 30; a burst's shorter age only under the keep room; 64 live textures or 64 MB a pass at most")


if __name__ == "__main__":
    main()
