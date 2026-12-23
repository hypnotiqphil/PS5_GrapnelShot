// (Grapnel Shot Next, 2026-12-22) A frame one of whose render targets could not be made for want of memory is not shown: the picture before it
// stays on the screen for that long. What was to be drawn into it was left out, and in Castle Town at 1440p that was the scene: black for one
// picture, with the hearts and the map over it (the gaming PC's run with the console's memory: each black picture was the very frame an image of
// 2560x1440 was refused in, and the one after it was whole again). RX_VK_HOLD_BROKEN=<pictures> (8; 0: shown as they are, as before): at most so
// many one after another. Then all are shown until a whole one has come, so that the game never seems to stand still.
#pragma once
#include <cstdint>

struct HoldBroken {
    uint32_t row = 0;                  // (held one after another)
    uint64_t broken = 0, held = 0;     // (so far)
    // The frame about to be presented, one or more of its render targets missing or none: it is not to be shown
    bool hold(bool missing, uint32_t most) {
        if (!missing) {
            row = 0;
            return false;
        }
        broken++;
        if (row >= most) return false;
        row++, held++;
        return true;
    }
};
