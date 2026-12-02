// (grapnel, from rimidalv333's Longshot Oberon, "TH1") The eviction's slide: over the textures' budget, how long a texture must have
// gone unused before it goes slides with the free memory, and a budget pass lets go of a few live textures at most.
//
// Why: the budget (RX_VK_VRAM_MB, 1024 on the console) is under what a view holds (1.7 GB sampled in a 3-minute session), so the
// pass runs all the time and lets go of what is behind the camera; turning back made it all again in one frame. One session made
// 784 textures again within 600 presents of their eviction, in the same windows as its stutter. And the ages are counted in
// presents: unlocked at 120 fps, 60 presents is half a second, where Oberon, at 30, measured its 60 as two seconds.
//
// So, while more than RX_VK_EVICT_KEEP_ROOM_MB is free (the texture reserve and 512 MB: 1536), a texture is kept until unused for
// 300 presents at 30 fps (10 s); at the reserve (1024) and less, 60 as before; linear between. Both scale with the present rate
// (presents a second / 30, 1 to 4), so the time is the same at 120 fps as at 30. Under the reserve the memory-pressure rule has
// the pass, as before. A burst's shorter age (RX_VK_EVICT_BURST_UNUSED) applies only under the keep room: over it there is room
// for the view behind. And a budget pass lets go of RX_VK_EVICT_CAP_N live textures (64) or RX_VK_EVICT_CAP_MB (64) at most,
// oldest first, so a dip doesn't let go of a turn's worth at once; not capped: render targets drawn over, the memory pressure's
// pass, a sweep, the compaction's hold. RX_VK_EVICT_SLIDE=0: as before.
//
// The plain rules, no Vulkan: tests/test_evict_slide.py checks them, and that vk_texture.cpp keeps to them.
#pragma once
#include <algorithm>
#include <cstdint>

namespace evict_slide {

/// The presents (at 30 fps) a texture must have gone unused: `top` at `hi` bytes free and more, `floor` at `lo` and less, linear
/// between
inline uint64_t keep_presents(uint64_t room, uint64_t lo, uint64_t hi, uint64_t floor, uint64_t top) {
    top = std::max(top, floor);
    if (hi <= lo) return floor;   // (no room line over the reserve: never kept longer)
    if (room >= hi) return top;
    if (room <= lo) return floor;
    return floor + (uint64_t)((double)(top - floor) * (double)(room - lo) / (double)(hi - lo));
}

/// How many presents of this rate make one at 30 fps: 1 to 4 (a rate not yet measured, or under 30: 1)
inline double rate_scale(double presents_a_second) {
    if (!(presents_a_second > 30.0)) return 1.0;
    return std::min(presents_a_second / 30.0, 4.0);
}

/// `presents` at 30 fps, at the rate whose rate_scale is `scale`
inline uint64_t scaled(uint64_t presents, double scale) { return (uint64_t)((double)presents * std::max(1.0, scale) + 0.5); }

/// The free bytes over which a texture is kept the longest: RX_VK_EVICT_KEEP_ROOM_MB as read (MiB; null or empty: the reserve and
/// 512 MB), never under the reserve and 256 MB
inline uint64_t keep_room(const char* env, uint64_t reserve) {
    const uint64_t floor = reserve + (256ull << 20);
    if (env && *env) {
        uint64_t mb = 0;
        for (const char* c = env; *c >= '0' && *c <= '9'; c++) mb = mb * 10 + (uint64_t)(*c - '0');
        return std::max(mb << 20, floor);
    }
    return reserve + (512ull << 20);
}

/// The pass's cap reached: `n` live textures or `bytes` of them chosen already
inline bool cap_full(uint64_t n, uint64_t bytes, uint64_t cap_n, uint64_t cap_bytes) { return n >= cap_n || bytes >= cap_bytes; }

/// The present rate, smoothed: each pass gives the presents and nanoseconds since the last one
struct Rate {
    double per_s = 0;
    void note(uint64_t presents, int64_t ns) {
        if (!presents || ns <= 0) return;
        const double now = (double)presents * 1e9 / (double)ns;
        per_s = per_s <= 0 ? now : per_s * 0.75 + now * 0.25;
    }
};

}  // namespace evict_slide
