// A part of the picture that goes black and stays so for a while (Grapnel Shot Next; RX_VK_FLASH_DARK, vk_replay.cpp).
// The flash finder beside it compares a picture with both its neighbours, so it knows a flash of one frame alone. A render target refused for
// want of memory (Castle Town at 1440p on the PS5, 22/12/2026) leaves its part black for as long as the memory is short.
// The picture, made small, is cut into 4x3 blocks. A block is dark once it falls under a share of what it was over the last half second, and until
// it is back over twice that share. A block hardly lit before does not count, and one dark for 600 pictures is a dark place, not a fault.
#pragma once
#include <cstdint>

namespace mkwvk {

struct DarkWatch {
    static constexpr int BX = 4, BY = 3, BLOCKS = BX * BY, FIRST = 30, PLACE = 600;
    struct Said {
        bool began = false, over = false;
        int blocks = 0, frames = 0, now = 0, before = 0;   // (dark blocks; how long so far; the darkest one's brightness, and what it was)
    };
    float was[BLOCKS] = {};
    int dark[BLOCKS] = {};   // (pictures it has been dark for)
    int seen = 0, frames = 0;

    /// One picture more, `rgb` w x h x 3 bytes: whether a dark stretch began or ended with it.
    Said next(const uint8_t* rgb, int w, int h, int percent) {
        Said s;
        for (int by = 0; by < BY; by++)
            for (int bx = 0; bx < BX; bx++) {
                uint64_t sum = 0, n = 0;
                for (int y = by * h / BY; y < (by + 1) * h / BY; y++)
                    for (int x = bx * w / BX; x < (bx + 1) * w / BX; x++) {
                        const uint8_t* p = rgb + ((size_t)y * w + x) * 3;
                        sum += p[0] + p[1] + p[2], n += 3;
                    }
                const float m = n ? (float)sum / (float)n : 0.0f;
                const int i = by * BX + bx;
                if (seen < FIRST) {
                    was[i] += (m - was[i]) / (float)(seen + 1);
                    continue;
                }
                const float line = was[i] * (float)percent / 100.0f;
                if (dark[i]) {
                    if (m >= line * 2.0f) dark[i] = 0;
                    else if (++dark[i] > PLACE) dark[i] = 0, was[i] = m;
                } else if (was[i] > 12.0f && m < line) {
                    dark[i] = 1;
                }
                if (dark[i]) {
                    if (!s.blocks++ || m < (float)s.now) s.now = (int)m, s.before = (int)was[i];
                } else {
                    was[i] += (m - was[i]) / 32.0f;
                }
            }
        if (seen < FIRST) seen++;
        s.began = s.blocks && !frames;
        s.over = !s.blocks && frames;
        s.frames = s.blocks ? ++frames : frames;
        if (!s.blocks) frames = 0;
        return s;
    }
};

}   // namespace mkwvk
