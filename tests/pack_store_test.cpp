// gpu/vk/pack_store.h by itself: what it hands out never overlaps and keeps its bytes, what comes back joins up again, no more memory
// is asked for once it was refused, and how much room the console's packings take in it (tests/test_pack_store.py).
#include "gpu/vk/pack_store.h"

#include <sys/mman.h>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <thread>
#include <vector>

static int bad, most = 1 << 30, asked;
#define NEED(c, what) do { if (!(c)) bad++, std::printf("FAILED: %s (line %d)\n", what, __LINE__); } while (0)
static void* region(size_t n) {
    asked++;
    if (most-- <= 0) return nullptr;
    void* const p = mmap(nullptr, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? nullptr : p;
}
struct Piece {
    uint8_t* at;
    size_t n;
    uint8_t mark;
    bool whole() const {
        for (size_t i = 0; i < n; i++) if (at[i] != (uint8_t)(mark + i)) return false;
        return true;
    }
    void write() const { for (size_t i = 0; i < n; i++) at[i] = (uint8_t)(mark + i); }
};

/// Where a region goes (placed), with a system of numbers alone: `gives` says where what is asked for near an address lands
template <class Gives>
static uintptr_t place(Gives&& gives, int* tries, int* kept) {
    *tries = *kept = 0;
    void* const p = pack_store::placed(pack_store::kRegion, [&](void* near, size_t) { ++*tries, ++*kept; const uintptr_t at = gives((uintptr_t)near); if (!at) --*kept; return (void*)at; },
                                       [&](void*, size_t) { --*kept; });
    return (uintptr_t)p;
}

int main() {
    using pack_store::kRegion;
    {
        int tries, kept;
        const uintptr_t G = 1ull << 30;
        NEED(place([](uintptr_t near) { return near; }, &tries, &kept) == 16 * G && tries == 1 && kept == 1, "at 16 GiB when that is free");
        NEED(place([&](uintptr_t near) { return near + 3 * G; }, &tries, &kept) == 19 * G && tries == 1, "or the next place after it");
        NEED(place([&](uintptr_t) { return 8 * G; }, &tries, &kept) == 0 && tries == pack_store::kPlaceTries && kept == 0,
             "never in the driver's 4 GiB, whatever the system does: all given back");
        NEED(place([&](uintptr_t) { return 12 * G - kRegion / 2; }, &tries, &kept) == 0 && kept == 0, "nor half in them");
        NEED(place([&](uintptr_t near) { return near < 24 * G ? 9 * G : near; }, &tries, &kept) == 24 * G && tries == 3 && kept == 1, "asked again further up");
        NEED(place([&](uintptr_t) { return 256 * G; }, &tries, &kept) == 0 && kept == 0, "nor in the driver's own memory");
        NEED(place([&](uintptr_t) { return 256 * G - kRegion; }, &tries, &kept) == 256 * G - kRegion && kept == 1, "up to its first byte");
        NEED(place([](uintptr_t) { return (uintptr_t)0; }, &tries, &kept) == 0 && tries == 1 && kept == 0, "none to have: not asked again");
    }
    {
        pack_store::Store s(region);
        most = 1, asked = 0;
        NEED(!s.take(0) && !s.take(kRegion + 1) && asked == 0, "nothing, and more than a region, are not asked of it");
        uint8_t* const a = s.take(100), * const b = s.take(1), * const c = s.take(200);
        NEED(a && b && c && b == a + 128 && c == b + 64 && !((uintptr_t)a & 63), "pieces on the grain, one after the other");
        s.give(b, 1);
        NEED(s.stats().pieces == 2 && s.take(64) == b, "the piece that fits best is taken again");
        s.give(a, 100), s.give(b, 64);
        NEED(s.stats().pieces == 2 && s.stats().used == 256, "two beside each other are one");
        s.give(c, 200);
        NEED(s.stats().pieces == 1 && s.stats().largest == kRegion && s.stats().used == 0, "all of it back is a whole region");
        NEED(s.stats().first == (uintptr_t)a, "it says where its first region is");
        uint8_t* const whole = s.take(kRegion);
        NEED(whole == a && !s.take(1) && asked == 2, "no second region: refused");
        s.give(whole, kRegion);
        NEED(s.take(10) && !s.take(kRegion) && asked == 2, "and not asked for again");
        s.give(nullptr, 0);
    }
    {   // a session at random: sizes as the console's packings have (17,678 of 22 KB in the middle), most of them let go soon after
        pack_store::Store s(region);
        most = 10, asked = 0;   // (253 MiB free, 80 of it left alone: ten regions)
        std::mt19937_64 r(20261222);
        std::normal_distribution<double> g(9.53, 0.95);
        std::vector<Piece> have, lasting;
        size_t none = 0, live = 0, peak = 0;
        double over = 0;
        int seen = 0;
        for (int i = 0; i < 17678; i++) {
            const size_t n = (size_t)std::min(std::max(std::exp(g(r)), 700.0), 700000.0);
            Piece p{s.take(n), n, (uint8_t)r()};
            if (!p.at) { none++; continue; }
            p.write(), live += n, peak = std::max(peak, live);
            (r() % 100 < 36 ? lasting : have).push_back(p);
            while (have.size() > 1500) {   // (10 s after its program's pipelines were built)
                const size_t k = r() % 200;
                NEED(have[k].whole(), "a piece keeps its bytes");
                s.give(have[k].at, have[k].n), live -= have[k].n;
                have.erase(have.begin() + (long)k);
            }
            if (i > 9000) over += (double)s.stats().held / (double)s.stats().used, seen++;
        }
        const auto m = s.stats();
        std::printf("a session: %zu KB held at the end, %zu KB at the most, in %zu MiB; %zu without room; %zu free pieces, the largest %zu KB; "
                    "the regions %.2f times what is in them\n", live >> 10, peak >> 10, m.held >> 20, none, m.pieces, m.largest >> 10, over / seen);
        NEED(m.held <= 10 * kRegion && m.used >= live && m.used < live + 64 * (have.size() + lasting.size()), "its own count is right");
        for (auto* v : {&have, &lasting})
            for (const Piece& p : *v) {
                NEED(p.whole(), "every piece is whole at the end");
                s.give(p.at, p.n);
            }
        NEED(s.stats().used == 0 && s.stats().pieces <= m.held / kRegion, "all of it back, in whole regions");
    }
    {   // four loaders at once
        pack_store::Store s(region);
        most = 1 << 30;
        std::vector<std::thread> t;
        for (int k = 0; k < 4; k++)
            t.emplace_back([&s, k] {
                std::mt19937 r(k);
                std::vector<Piece> mine;
                for (int i = 0; i < 20000; i++) {
                    if (mine.size() > 60 || (r() % 3 == 0 && !mine.empty())) {
                        const size_t j = r() % mine.size();
                        if (!mine[j].whole()) bad++;
                        s.give(mine[j].at, mine[j].n), mine[j] = mine.back(), mine.pop_back();
                    } else {
                        const size_t n = 1 + r() % 5000;
                        mine.push_back({s.take(n), n, (uint8_t)r()});
                        mine.back().write();
                    }
                }
                for (const Piece& p : mine) s.give(p.at, p.n);
            });
        for (auto& x : t) x.join();
        NEED(s.stats().used == 0 && s.stats().largest == kRegion && s.stats().held == kRegion, "four threads, and all of it back");
    }
    std::printf("%d failures\n", bad);
    return bad != 0;
}
