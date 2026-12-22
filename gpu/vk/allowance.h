// (ps5, Grapnel Shot Next, 2026-12-22) What the title may still take of the console's memory, worked out from what is really free.
//
// The renderer's rules for a full card all read one number, what the driver allows the process (VK_EXT_memory_budget). RADV, on a
// GPU that shares the system's memory, answers with what the process uses and two thirds of what the system has free, and the
// console's driver asks the system for that with sceKernelAvailableDirectMemorySize, which answers with the LARGEST FREE PIECE. The
// title's direct memory is soon in pieces. In Hyrule Castle Town (run of 82873453, 22/12/2026) 1255 MiB were free in pieces of
// 107 MiB at most: the driver "allowed" 4227 MB with 4155 of them used. So the renderer took the console for full from the first
// step into the town to the end of the run, with 850 to 1450 MiB free most of that time, and did what is right on a full card:
//   - the pool of render targets given back at every present: none kept, 5 to 8 images destroyed and made anew a frame;
//   - the textures' budget cut by the excess at every look, the looks at every present: what went was uploaded again at its next use;
//   - no image got memory of its own (VMA's WITHIN_BUDGET), so it went into the blocks for the small ones, each a new one of 16 MB:
//     432 MB of blocks around 32 MB of images. That was the memory missing when the title really ran short, at 1440p.
//
// Here the allowance is what is used and what is free, less what must stay free: the title ends itself below its floor
// (HOOKSHOT_PS5_MEMORY_FLOOR_MB), and the game's own heap grows out of the same memory. Only the console counts its free memory
// (vk_vma.cpp direct_free); elsewhere the driver's answer stands, as before. RX_VK_ALLOWED_FREE=0: the driver's there too.
#pragma once

#include <cstdint>

namespace mkwvk::allowance {

/// Over the title's memory floor: what the next few images may take while the numbers are a frame old
inline constexpr uint64_t kSpare = 64ull << 20;

/// What stays free whatever is asked: the title's floor and the spare
inline uint64_t keep(uint64_t floor) { return floor + kSpare; }

/// What a heap allows: `used` and what is free less `keep`. `free` < 0, not known: the driver's own answer
inline uint64_t of(uint64_t used, uint64_t driver, int64_t free, uint64_t keep) {
    if (free < 0) return driver;
    return used + ((uint64_t)free > keep ? (uint64_t)free - keep : 0);
}

} // namespace mkwvk::allowance
