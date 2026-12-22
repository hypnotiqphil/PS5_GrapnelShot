// (tests/test_tex_keep.py) tex_peaks.h's KeepRule and KeepPass on made-up textures: what a pass that is over its budget keeps
// while the console's memory is free, and that it gives it all back when it is not.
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
    printf(fails ? "tex_keep: %d failed\n" : "tex_keep: ok\n", fails);
    return fails != 0;
}
