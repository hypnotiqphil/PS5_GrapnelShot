// SPDX-License-Identifier: GPL-3.0-or-later
// (Grapnel Shot Next, 2026-12-21) The game's hidden-check for its meshlets, and what it is given
// (RX_VK_HIDDEN_CHECK, RX_VK_HIDDEN_LIVE; vk_draw.cpp).
//
// The rocks, trees and houses drawn as meshlets go through one task shader (code 2c56dc1006942f74): it puts each meshlet's box
// on the screen, and leaves the meshlet out when everything in the cells the box covers is nearer than the box. The cells are a
// coarse depth grid the game's CPU writes into the view's uniform block (c3): its width and height at +3088, its depths, a float
// a cell, from +3120. The word at +1920 says which tests are made, bit 4 at +2320 draws everything.
//
// On the PS5 (as on any GPU whose memory is the CPU's) a uniform block is bound where the game keeps it: the GPU reads what is
// there when it gets to the draw, not what was there at the submission. In Kokiri Forest whole rocks, trunks and a house were
// left out by the camera's angle. The ways below are how that is tried, and how it is cured:
//   AsSubmitted  the check gets a copy of its block as the game submitted it;
//   DrawAll      the copy has the game's own "draw everything" bit;
//   FarGrid      the copy's grid is empty (everything far): the other tests stay;
//   OneByOne     the mesh fallback's draws are not batched.
// Any of them can be changed while the game runs, by a line in the live file: "<ways> <tests to take out, hex> <report>".
//
// Nothing of Vulkan here: bytes and numbers.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

namespace hidden_check {

enum Way : uint32_t { AsSubmitted = 1, DrawAll = 2, FarGrid = 4, OneByOne = 8 };
constexpr uint32_t kTests = 1920, kDrawAllWord = 2320, kSize = 3088, kGrid = 3120;
constexpr uint32_t kDrawAllBit = 4;

struct Ask {
    uint32_t ways = 0, clear = 0, report = 0;   // (clear: bits taken out of the tests' word. report: a new number asks for one)
    bool copies() const { return (ways & (AsSubmitted | DrawAll | FarGrid)) || clear; }
    bool operator==(const Ask&) const = default;
};
/// "<ways> [<tests to take out, hex> [<report>]]". Nothing in it: no way
inline Ask parse(const char* text) {
    Ask a;
    if (!text) return a;
    char* end = nullptr;
    a.ways = (uint32_t)std::strtoul(text, &end, 10) & 15u;
    if (end == text) return {};
    const char* p = end;
    a.clear = (uint32_t)std::strtoul(p, &end, 16);
    if (end == p) return a.clear = 0, a;
    p = end;
    a.report = (uint32_t)std::strtoul(p, &end, 10);
    return a;
}
inline std::string told(const Ask& a) {
    std::string s;
    const auto add = [&](uint32_t bit, const char* what) {
        if (a.ways & bit) s += s.empty() ? what : std::string(", ") + what;
    };
    add(AsSubmitted, "its block as submitted"), add(DrawAll, "everything drawn"), add(FarGrid, "an empty grid"), add(OneByOne, "no batches");
    if (a.clear) {
        char b[48];
        std::snprintf(b, sizeof b, "%stests %#x taken out", s.empty() ? "" : ", ", a.clear);
        s += b;
    }
    return s.empty() ? "as now" : s;
}

inline uint32_t word(const uint8_t* b, uint32_t at) {
    uint32_t w;
    std::memcpy(&w, b + at, 4);
    return w;
}
inline void set_word(uint8_t* b, uint32_t at, uint32_t w) { std::memcpy(b + at, &w, 4); }

/// The copy of the block, made what the ways ask. n: its bytes (more than kGrid)
inline void patch(const Ask& a, uint8_t* b, uint64_t n) {
    if (n < kGrid + 4) return;
    if (a.clear) set_word(b, kTests, word(b, kTests) & ~a.clear);
    if (a.ways & DrawAll) set_word(b, kDrawAllWord, word(b, kDrawAllWord) | kDrawAllBit);
    if (a.ways & FarGrid)
        for (uint64_t at = kGrid; at + 4 <= n; at += 4) {
            const float far = 1e30f;
            std::memcpy(b + at, &far, 4);
        }
}

/// What a block holds
struct Look {
    int32_t w = 0, h = 0;
    uint32_t tests = 0, all = 0;
    uint64_t cells = 0, zero = 0, bad = 0, flagged = 0;   // (its grid's, as far as the block goes: 0, not a number, the sign set)
    float lo = 0, hi = 0;
    bool fits = false;                                    // (w x h cells are inside the block)
};
inline Look look(const uint8_t* b, uint64_t n) {
    Look l;
    if (n < kGrid + 4) return l;
    l.w = (int32_t)word(b, kSize), l.h = (int32_t)word(b, kSize + 4);
    l.tests = word(b, kTests), l.all = word(b, kDrawAllWord) & kDrawAllBit;
    const uint64_t room = (n - kGrid) / 4;
    const uint64_t asked = l.w > 0 && l.h > 0 ? (uint64_t)l.w * (uint64_t)l.h : 0;
    l.fits = asked && asked <= room;
    l.cells = std::min(asked, room);
    bool any = false;
    for (uint64_t i = 0; i < l.cells; i++) {
        float f;
        std::memcpy(&f, b + kGrid + i * 4, 4);
        if (!std::isfinite(f)) {
            l.bad++;
            continue;
        }
        l.zero += f == 0, l.flagged += std::signbit(f);
        f = std::fabs(f);
        l.lo = any ? std::min(l.lo, f) : f, l.hi = any ? std::max(l.hi, f) : f;
        any = true;
    }
    return l;
}
inline std::string told(const Look& l) {
    char b[240];
    std::snprintf(b, sizeof b, "tests %#x, grid %dx%d%s, depths %g to %g, %llu of %llu zero, %llu flagged, %llu not numbers%s", l.tests, l.w,
                  l.h, l.fits ? "" : " (not in the block)", l.lo, l.hi, (unsigned long long)l.zero, (unsigned long long)l.cells,
                  (unsigned long long)l.flagged, (unsigned long long)l.bad, l.all ? ", draws everything" : "");
    return b;
}

/// Two readings of a block: the words that differ, before the grid and in it, and the first one's place
struct Diff {
    uint64_t head = 0, grid = 0;
    int64_t first = -1;
};
inline Diff diff(const uint8_t* a, const uint8_t* b, uint64_t n) {
    Diff d;
    for (uint64_t at = 0; at + 4 <= n; at += 4)
        if (std::memcmp(a + at, b + at, 4)) {
            (at < kGrid ? d.head : d.grid)++;
            if (d.first < 0) d.first = (int64_t)at;
        }
    return d;
}
inline std::string told(const Diff& d) {
    if (d.first < 0) return "the same";
    char b[96];
    std::snprintf(b, sizeof b, "%llu words differ before the grid, %llu in it, the first at +%#llx", (unsigned long long)d.head,
                  (unsigned long long)d.grid, (unsigned long long)d.first);
    return b;
}

} // namespace hidden_check
