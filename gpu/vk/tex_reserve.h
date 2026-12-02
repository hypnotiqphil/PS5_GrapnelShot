// (grapnel, from rimidalv333's Longshot Oberon, "T1"/"RS1") The texture reserve: the console's last RX_VK_TEX_RESERVE_MB of free
// direct memory (1024) are the game's. The game's memory, the renderer's and the textures share the title's memory, and a request
// of the game's that finds none ends the title: on a PS5, arriving in an area, its textures went from 1.1 to 2.0 GB in seconds,
// the free memory from 1,146 to 244 MiB in under a second, and a game thread then read from a pointer it never got.
//
// So while less than the reserve is free, a new decoded ASTC texture (the renderer's largest kind, and the only one a level may
// be left out of) is made smaller for now: at 256 texels at most while more than 7/8 of the reserve is free, 128 while more than
// half, 32 under that; and once more than RX_VK_RESTORE_ROOM_MB is free (the reserve and a quarter), the eviction pass lets go of
// a few of those at a time and the next draw makes each again at its own size. With RX_VK_EVICT_PRESSURE_MB at the reserve too
// (vk_texture.cpp: the console's default now), every old texture unused for 8 presents goes under it as well.
//
// Grapnel's tiers differ from Oberon's 512/128/32: a single-layer texture with a level left out is not kept as BC3 (vk_texture.cpp
// bc_candidate) but as RGBA8, four times the bytes a texel, so one level left out saves nothing (a 1024 texture at 512 as RGBA8 is
// a 1024 one's size as BC3). Such a texture is made smaller by two levels at least, or not at all: a quarter of its size at most.
//
// The plain rules, no Vulkan: tests/test_tex_reserve.py checks them, and that vk_texture.cpp keeps to them.
#pragma once
#include <algorithm>
#include <cstdint>

namespace tex_reserve {

/// The largest side a new texture is made at with `room` bytes free and `reserve` kept for the game; 0: no cap (enough room, or
/// the reserve off)
inline uint32_t cap(uint64_t room, uint64_t reserve) {
    if (!reserve || room >= reserve) return 0;
    if (room >= reserve / 8 * 7) return 256;
    if (room >= reserve / 2) return 128;
    return 32;
}

/// The top levels to leave out of a texture of w x h with `levels` levels (already `skip` of them left out by the other rules)
/// to bring it to `cap`; `single_layer`: one that loses BC3 with a level left out, so 0 unless two or more levels go. Never the
/// last level
inline uint32_t extra_skip(uint32_t w, uint32_t h, uint32_t levels, uint32_t skip, uint32_t cap, bool single_layer) {
    if (!cap) return 0;
    uint32_t s = skip;
    while (s + 1 < levels && (std::max(w, h) >> s) > cap) s++;
    const uint32_t extra = s - skip;
    if (single_layer && skip == 0 && extra < 2) return 0;   // (one level as RGBA8: no smaller than the whole as BC3)
    return extra;
}

/// The free bytes over which the textures made smaller are made again at their own size: RX_VK_RESTORE_ROOM_MB as read (MiB, null
/// or empty: the reserve and a quarter), never under the reserve and 64 MiB (made again under it, one would only be made small)
inline uint64_t restore_room(const char* env, uint64_t reserve) {
    const uint64_t floor = reserve + (64ull << 20);
    if (env && *env) {
        uint64_t mb = 0;
        for (const char* c = env; *c >= '0' && *c <= '9'; c++) mb = mb * 10 + (uint64_t)(*c - '0');
        return std::max(mb << 20, floor);
    }
    return std::max(reserve / 4 * 5, floor);
}

}  // namespace tex_reserve
