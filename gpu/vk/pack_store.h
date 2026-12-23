// pack_store.h: where the console keeps the packed SPIR-V of the programs it has read (vk_progcache.cpp, the lazy shader modules).
//
// (ps5, Grapnel Shot Next, 2026-12-22) A title has two memories there. The direct memory is what the game, its pictures and the heap share, and what ran
// out in Castle Town at 1440p. The other is 448 MiB of flexible memory, which a plain mmap takes, and 253 MiB of that was free from the first
// minute of the run of 22/12/2026 to the last. The packings, 146 MB held at once at the most and 120 to 143 MB in play, were in the heap, and each one let
// go left a hole there between blocks that stay. Here they have the flexible memory to themselves: regions of 16 MiB, asked for as they are
// needed and kept, the best fitting free piece for each, pieces beside each other joined when one is given back. What it has no room for goes
// to the heap, as before.
//
// Where a region comes from is the caller's (Map: null when there is none to have), so that tests/pack_store_test.cpp runs this very code.
#pragma once
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <map>
#include <mutex>
#include <set>
#include <utility>

namespace pack_store {
constexpr size_t kRegion = 16u << 20;   // (asked of the system at once)
constexpr size_t kGrain = 64;           // (a piece's size is a multiple of it, and its address)

// Where the console may put a region. Asked for with no address it lands at 8 GiB, in the 4 GiB that the graphics driver takes its 32 bit addresses
// from; the kit's own placements keep out of those too (libps5platform's placement.o: not from 0x2_0000_0000 to 0x3_0000_0000). So from 16 GiB
// up, and below the driver's own memory (0x40_0000_0000 on, ps5_window.c) and the guest window after it.
constexpr uintptr_t kPlaceFrom = 0x400000000, kPlaceStep = 0x100000000, kPlaceLow = 0x300000000, kPlaceEnd = 0x4000000000;
constexpr int kPlaceTries = 8;
/// n bytes of the system's at such a place: ask(place, n) gives where they are, null for none; back(p, n) takes back what is anywhere else
template <class Ask, class Back>
void* placed(size_t n, Ask&& ask, Back&& back) {
    uintptr_t place = kPlaceFrom;   // (not "near": a macro of Windows' headers)
    for (int i = 0; i < kPlaceTries; i++, place += kPlaceStep) {
        void* const p = ask(reinterpret_cast<void*>(place), n);
        if (!p) return nullptr;
        if ((uintptr_t)p >= kPlaceLow && (uintptr_t)p + n <= kPlaceEnd) return p;
        back(p, n);
    }
    return nullptr;
}

class Store {
public:
    using Map = void* (*)(size_t bytes);
    explicit Store(Map m) : map(m) {}
    Store(const Store&) = delete;
    Store& operator=(const Store&) = delete;

    /// n bytes, or null: none to have here (nothing asked, larger than a region, or no more regions)
    uint8_t* take(size_t n) {
        if (!n || n > kRegion) return nullptr;
        n = rounded(n);
        std::lock_guard lk(mu);
        auto it = by_size.lower_bound({n, 0});
        if (it == by_size.end()) {
            uint8_t* const at = refused ? nullptr : static_cast<uint8_t*>(map(kRegion));
            if (!at) return refused = true, nullptr;   // (not asked for again: whoever has no room here takes the heap's)
            if (!regions_n++) first = (uintptr_t)at;
            add((uintptr_t)at, kRegion);
            it = by_size.lower_bound({n, 0});
        }
        const auto [have, at] = *it;
        remove(at, have);
        if (have > n) add(at + n, have - n);
        used += n;
        return reinterpret_cast<uint8_t*>(at);
    }
    /// A piece of take's given back, n as it was asked for
    void give(const uint8_t* p, size_t n) {
        if (!p || !n) return;
        n = rounded(n);
        uintptr_t at = (uintptr_t)p;
        std::lock_guard lk(mu);
        used -= n;
        auto after = free_at.lower_bound(at);
        if (after != free_at.begin()) {
            const auto before = std::prev(after);
            if (before->first + before->second == at) {
                const auto [b, size] = *before;
                remove(b, size), at = b, n += size;
            }
        }
        after = free_at.lower_bound(at);
        if (after != free_at.end() && at + n == after->first) {
            const auto [a, size] = *after;
            remove(a, size), n += size;
        }
        add(at, n);
    }
    struct Stats {
        size_t used = 0, held = 0, pieces = 0, largest = 0;   // (bytes taken, bytes of the regions, free pieces, the largest)
        uintptr_t first = 0;                                  // (where the first region is)
    };
    Stats stats() {
        std::lock_guard lk(mu);
        return {used, regions_n * kRegion, free_at.size(), by_size.empty() ? 0 : by_size.rbegin()->first, first};
    }

private:
    static size_t rounded(size_t n) { return (n + kGrain - 1) & ~(kGrain - 1); }
    void add(uintptr_t at, size_t n) { free_at.emplace(at, n), by_size.emplace(n, at); }
    void remove(uintptr_t at, size_t n) { free_at.erase(at), by_size.erase({n, at}); }

    std::mutex mu;
    const Map map;
    std::map<uintptr_t, size_t> free_at;                // (each free piece by its place)
    std::set<std::pair<size_t, uintptr_t>> by_size;     // (and by its size)
    size_t used = 0, regions_n = 0;
    uintptr_t first = 0;
    bool refused = false;
};
}  // namespace pack_store
