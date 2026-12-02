// (grapnel, from rimidalv333's Longshot Oberon, "TP1"-"TP6") A turn's new textures small first: a camera turn or an area's first
// view makes hundreds of textures in a frame, and that frame's texture lookups, uploads, descriptors and the GPU's ASTC decodes are
// the hitch (a 3-minute session here: 470 ms of descriptors, 200 of lookups and 120 of uploads in its slow submits). Oberon cut its
// real hitches by about a third with this.
//
// So once a frame's new decoded ASTC textures pass RX_VK_TEX_FIRST_SMALL_MB at their own size (24 on the console), the rest of that
// frame's are made at RX_VK_TEX_FIRST_SMALL_CAP texels at most (256; a single-layer one two levels down at least, tex_reserve.h's
// rule: one level as RGBA8 saves nothing). Once no texture has been made small for RX_VK_TEX_FIRST_SMALL_CALM presents (3) and
// more than the texture reserve is free, the eviction pass lets go of the small ones drawn in the last 2 presents (on screen now),
// the largest first, up to RX_VK_TEX_FIRST_SMALL_BACK_MB a pass (the frame's budget; one at least), and the next draw makes each
// at its own size, past the frame's budget (it is remembered by its address). Nothing off screen comes back until it is drawn again.
// The reserve's own restore leaves these to this. RX_VK_TEX_FIRST_SMALL_MB=0: off.
//
// The plain rules, no Vulkan: tests/test_tex_first.py checks them, and that vk_texture.cpp keeps to them.
#pragma once
#include <algorithm>
#include <cstdint>
#include <vector>

namespace tex_first {

/// The frame's budget passed: `used` bytes made this frame already and `add` more for this one (a budget of 0: off)
inline bool past(uint64_t used, uint64_t add, uint64_t budget) { return budget && used + add > budget; }

/// The turn over: no texture made small in the last `calm` presents (`last_small`: the present one last was; 0: none yet)
inline bool settled(uint64_t frame, uint64_t last_small, uint64_t calm) { return !last_small || frame >= last_small + calm; }

/// The cap a texture made small is made at: RX_VK_TEX_FIRST_SMALL_CAP as read (null or empty: 256), 64 at least
inline uint32_t cap_of(const char* env) {
    if (!env || !*env) return 256;
    uint32_t v = 0;
    for (const char* c = env; *c >= '0' && *c <= '9' && v < 65536; c++) v = v * 10 + (uint32_t)(*c - '0');
    return std::max<uint32_t>(v, 64);
}

/// Which of the textures to make again this pass, given their sizes at their own size (any order): the largest first, up to `back`
/// bytes, one at least. The indices chosen
inline std::vector<size_t> pick_back(const std::vector<uint64_t>& own, uint64_t back) {
    std::vector<size_t> idx(own.size());
    for (size_t i = 0; i < idx.size(); i++) idx[i] = i;
    std::stable_sort(idx.begin(), idx.end(), [&](size_t a, size_t b) { return own[a] > own[b]; });
    std::vector<size_t> out;
    uint64_t bytes = 0;
    for (size_t i : idx) {
        if (!out.empty() && bytes + own[i] > back) continue;
        out.push_back(i);
        bytes += own[i];
        if (bytes >= back) break;
    }
    return out;
}

/// A texture's size at its own size, decoded (RGBA8 with its levels): from its size now and the levels it left out
inline uint64_t own_bytes(uint32_t w, uint32_t h, uint32_t layers, uint32_t skip) {
    const uint32_t s = std::min<uint32_t>(skip, 8);
    return ((uint64_t)w * h * 4 * 4 / 3 << (2 * s)) * std::max<uint32_t>(layers, 1);
}

}  // namespace tex_first
