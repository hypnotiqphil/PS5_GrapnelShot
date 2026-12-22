// (tests/test_tex_keep.py) tex_peaks.h's KeepRule and KeepPass on made-up textures: what a pass that is over its budget keeps
// while the console's memory is free, and that it gives it all back when it is not. And its Room: when textures go before an
// image is made, which may, and when the image is not to be asked for.
#include "tex_peaks.h"

#include <cstdio>
#include <cstdlib>

struct Tex {
    uint32_t id;
    uint64_t last_frame, bytes, pad;
    bool gpu_written;
};
static int fails;
#define CHECK(what, x) ((x) ? (void)0 : (void)(fails++, printf("FAILED: %s (line %d)\n", what, __LINE__)))

int main() {
    constexpr uint64_t MB = 1ull << 20;
    {   // the pause menu: 638 sampled textures of the scene behind it, unused 62 presents, 3.2 GiB free: all of them stay
        std::vector<Tex> t;
        for (uint32_t i = 0; i < 638; i++) t.push_back({i + 1, 1000 - 62, 700 << 10, 0, false});
        t.push_back({9000, 1000 - 62, 40 * MB, 0, true});   // (a render target goes as before)
        tex_peaks::KeepPass<Tex> look;
        for (Tex& x : t) look.chosen(&x, 1000, 36000);
        tex_peaks::KeepRule rule;
        std::vector<Tex*> held;
        const uint64_t room = rule.room(3200, look.let_go, 1200, 256, 1024 * MB);
        const uint64_t bytes = look.pick(room, held);
        CHECK("the rule is on with 3.2 GiB free", rule.on);
        CHECK("every sampled texture stays", held.size() == 638 && bytes == 638ull * (700 << 10));
        for (Tex* x : held) CHECK("no render target is held", !x->gpu_written);
    }
    {   // past the most it may hold: the most recently used stay
        std::vector<Tex> t;
        for (uint32_t i = 0; i < 20; i++) t.push_back({i + 1, 1000 - 60 - i, 100 * MB, 0, false});
        tex_peaks::KeepPass<Tex> look;
        for (Tex& x : t) look.chosen(&x, 1000, 36000);
        tex_peaks::KeepRule rule;
        std::vector<Tex*> held;
        CHECK("up to the cap", look.pick(rule.room(3200, look.let_go, 1200, 256, 1024 * MB), held) == 1000 * MB && held.size() == 10);
        for (Tex* x : held) CHECK("the most recently used", x->id <= 10);
    }
    {   // memory short: nothing is held, and it is not back on before the threshold and the hysteresis over it
        tex_peaks::KeepRule rule;
        CHECK("on", rule.room(3000, 0, 1200, 256, 1024 * MB) == 1024 * MB && rule.on);
        CHECK("room is what is free over the threshold", rule.room(1300, 0, 1200, 256, 1024 * MB) == 100 * MB);
        CHECK("under the threshold: off, all of it goes", rule.room(1100, 0, 1200, 256, 1024 * MB) == 0 && !rule.on);
        CHECK("just over it: still off", rule.room(1300, 0, 1200, 256, 1024 * MB) == 0 && !rule.on);
        CHECK("back on past the hysteresis", rule.room(1500, 0, 1200, 256, 1024 * MB) == 300 * MB && rule.on);
        CHECK("free memory not known: off", rule.room(-1, 0, 1200, 256, 1024 * MB) == 0 && !rule.on);
        CHECK("no threshold set: off", rule.room(3000, 0, 0, 256, 1024 * MB) == 0 && !rule.on);
        CHECK("held and short by over 64 MiB: the pass runs now", tex_peaks::keep_due(1, 1100, 1200) && !tex_peaks::keep_due(1, 1150, 1200));
    }
    {   // unused too long: not a candidate
        Tex a{1, 201, 10 * MB, 0, false}, b{2, 100, 10 * MB, 0, false};   // (unused 1799 and 1900 presents)
        tex_peaks::KeepPass<Tex> look;
        look.chosen(&a, 2000, 1800), look.chosen(&b, 2000, 1800);
        std::vector<Tex*> held;
        look.pick(1024 * MB, held);
        CHECK("only the one unused fewer presents than the limit", held.size() == 1 && held[0] == &a && look.let_go == 20 * MB);
    }
    {   // Room: going into Castle Town (22/12/2026): the line 640 MiB, the title's floor 192
        const int64_t line = 640 * MB, spare = 128 * MB, floor = 192 * MB, block = 16 * MB, shadow_map = 298 * MB;
        tex_peaks::Room rule;
        CHECK("far from the line: nothing goes", rule.wanted(1015 * MB, MB, line, spare, 100) == 0);
        CHECK("the big one is looked at with its size", rule.wanted(900 * MB, shadow_map, line, spare, 100) == uint64_t(line + spare - (602 * MB)));
        rule.passed(1200 * MB, shadow_map, 100);
        CHECK("made: enough is left", rule.wanted(902 * MB, MB, line, spare, 100) == 0);
        CHECK("under the line again: at once, in the same present", rule.wanted(640 * MB, MB, line, spare, 100) == uint64_t(129 * MB));
        rule.passed(640 * MB, MB, 100);   // (nothing more could go)
        CHECK("found nothing a moment ago: not looked at for each image", rule.wanted(638 * MB, MB, line, spare, 100) == 0);
        CHECK("48 MiB further down: looked at", rule.wanted(592 * MB, MB, line, spare, 100) != 0);
        CHECK("or 30 presents later", rule.wanted(638 * MB, MB, line, spare, 129) == 0 && rule.wanted(638 * MB, MB, line, spare, 130) != 0);
        CHECK("the big one after a pass that found nothing: looked at", rule.wanted(481 * MB, shadow_map, line, spare, 100) != 0);
        CHECK("not known, or off: nothing goes", rule.wanted(-1, shadow_map, line, spare, 200) == 0 && rule.wanted(MB, shadow_map, 0, spare, 200) == 0);
        CHECK("what ended the title is not asked for", !tex_peaks::room_enough(481 * MB, shadow_map, floor, block));
        CHECK("with 40 MiB more it is", tex_peaks::room_enough(521 * MB, shadow_map, floor, block));
        CHECK("a small one may take a block", !tex_peaks::room_enough(floor + 20 * MB, 4096, floor, block) &&
                                                  tex_peaks::room_enough(floor + 32 * MB, 4096, floor, block));
        CHECK("not known: asked for as before", tex_peaks::room_enough(-1, shadow_map, floor, block));
        using tex_peaks::room_may_go;
        CHECK("left behind", room_may_go(1000, 880, 120, false, 50, 60));
        CHECK("used 119 presents ago", !room_may_go(1000, 881, 120, false, 50, 60));
        CHECK("never one used in this present or the last, whatever is asked", !room_may_go(1000, 999, 0, false, 50, 60) && room_may_go(1000, 998, 0, false, 50, 60));
        CHECK("nor one the GPU may still read", !room_may_go(1000, 100, 120, false, 61, 60));
        CHECK("nor one the GPU drew", !room_may_go(1000, 100, 120, true, 50, 60));
    }
    printf(fails ? "tex_keep: %d failed\n" : "tex_keep: ok\n", fails);
    return fails != 0;
}
