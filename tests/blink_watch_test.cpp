// SPDX-License-Identifier: GPL-3.0-or-later
// gpu/vk/blink_watch.h (tests/test_blink_watch.py)
#include "../gpu/vk/blink_watch.h"

#include <cstdio>

using namespace blink_watch;

static int failed;
static void check(bool ok, const char* what) {
    if (!ok) failed++, std::printf("FAIL: %s\n", what);
}
static Piece piece(uint64_t pass, uint64_t buffer) { return {pass, buffer, 300, 0, 1920, 1080}; }

/// frames: for each frame, whether the rock is drawn; ten other pieces of the pass are always there (others)
static uint64_t run(const char* rock, bool others = true, uint64_t whole = 1) {
    Watch w;
    uint64_t n = 0;
    for (const char* p = rock; *p; p++) {
        if (others)
            for (uint64_t i = 0; i < 10; i++) w.draw(piece(1, 100 + i), 300);
        if (*p == '1') w.draw(piece(1, 7), 300 * whole);
        if (*p == 'h') w.draw(piece(1, 7), 300 * whole / 2);   // (half its instances)
        if (*p == '0' && whole > 1) w.draw(piece(1, 7), 0);     // (an indirect draw of no instance)
        n += w.end_frame(true);
    }
    return n;
}

int main() {
    check(run("1111111") == 0, "a piece always there does not blink");
    check(run("1110111") == 1, "gone for a frame: one blink");
    check(run("1100111") == 1, "gone for two frames: one blink");
    check(run("1100011") == 0, "gone for three: it left and came back, no blink");
    check(run("0001111") == 0 && run("1110000") == 0, "coming into view or leaving it is no blink");
    check(run("10101010") == 3, "every other frame: a blink each time it is back");
    check(run("111h111", true, 8) == 1, "half its instances for a frame: a blink");
    check(run("1110111", true, 8) == 1, "an indirect draw with no instances for a frame: a blink");
    check(run("1110111", false) == 0, "a pass that was not drawn that frame has no blinks");

    {   // a cascade drawn every other frame, whole, beside the scene
        Watch w;
        uint64_t n = 0;
        for (int f = 0; f < 20; f++) {
            for (uint64_t i = 0; i < 10; i++) w.draw(piece(1, 100 + i), 300);
            if (f % 2)
                for (uint64_t i = 0; i < 10; i++) w.draw(piece(2, 100 + i), 300);
            n += w.end_frame(true);
        }
        check(n == 0, "a pass drawn every other frame is no blink");
    }
    {   // the take: the worst first, counted frames only, and a new run after it
        Watch w;
        for (int f = 0; f < 40; f++) {
            for (uint64_t i = 0; i < 10; i++) w.draw(piece(1, 100 + i), 300);
            if (f % 2) w.draw(piece(1, 7), 300);
            if (f % 10) w.draw(piece(1, 8), 300);
            w.end_frame(f >= 20);
        }
        std::vector<Blink> top;
        const Tally t = w.take(top, 1);
        check(t.frames == 20, "the frames counted");
        check(w.different() == 2 && top.size() == 1 && top[0].piece.buffer == 7, "two pieces blinked, the worst is first");
        check(top.size() == 1 && top[0].times == 10, "the times of the counted frames alone");
        check(t.blinks == 12, "all their blinks (10 and 2)");
        check(t.absent == 12 && top.size() == 1 && top[0].absent == 10, "the draw was not in the commands each time");
        const Tally u = w.take(top, 4);
        check(u.frames == 0 && u.blinks == 0 && top.empty() && w.different() == 0, "a take starts over");
    }
    {   // there for nothing: told from not there
        Watch w;
        for (int f = 0; f < 10; f++) {
            for (uint64_t i = 0; i < 10; i++) w.draw(piece(1, 100 + i), 300);
            w.draw(piece(1, 7), f % 2 ? 300 : 0);
            w.end_frame(true);
        }
        std::vector<Blink> top;
        const Tally t = w.take(top, 4);
        check(t.blinks == 4 && t.absent == 0 && top.size() == 1 && top[0].absent == 0, "there with nothing to draw is not absent");
    }
    {   // pieces not seen for long are let go: no growth, and no blink when one is back
        Watch w;
        w.draw(piece(1, 7), 300);
        for (int f = 0; f < 700; f++) w.draw(piece(1, 100), 300), w.end_frame(true);
        w.draw(piece(1, 100), 300), w.draw(piece(1, 7), 300);
        check(w.end_frame(true) == 0, "back after 700 frames is no blink");
    }
    {   // the turns: 10 s a mode, its halves 5 s, 1 s of each left out
        constexpr int64_t s = 1000000000;
        static_assert(!turn_at(-1, 10 * s, s).settled && turn_at(-1, 10 * s, s).mode == AsNow);
        static_assert(turn_at(0, 10 * s, s).mode == AsNow && !turn_at(0, 10 * s, s).settled);
        static_assert(turn_at(1 * s, 10 * s, s).settled && turn_at(4 * s, 10 * s, s).half == 0);
        static_assert(turn_at(5 * s, 10 * s, s).half == 1 && !turn_at(5 * s, 10 * s, s).settled);
        static_assert(turn_at(12 * s, 10 * s, s).mode == AnswersEarly && turn_at(22 * s, 10 * s, s).mode == InStep);
        static_assert(turn_at(39 * s, 10 * s, s).mode == ReadsWait && turn_at(39 * s, 10 * s, s).half == 1);
        static_assert(turn_at(41 * s, 10 * s, s).mode == AsNow && turn_at(41 * s, 10 * s, s).round == 8);
    }
    std::printf(failed ? "%d checks failed\n" : "all checks passed\n", failed);
    return failed ? 1 : 0;
}
