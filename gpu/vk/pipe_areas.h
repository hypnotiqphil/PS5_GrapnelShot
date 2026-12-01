// (grapnel, from rimidalv333's Longshot Oberon, "PR1": pipelines of areas left behind let go) Every graphics pipeline made
// stayed for the session, so a long session through many areas only ever grew: on a PS5, the host heap went 608 -> 1,456 MiB
// over 75 minutes, and an area's load that then needed a gigabyte at once ended the title. Oberon measured the growth a new
// area at ~100-130 MiB before this and ~24 MiB with it (its README, 2.0.0).
//
// An area is told by the frames: a stretch of 8 or more presents of fewer than 250 draws (a load's black frames) and then,
// within the next 60 presents, 32 or more new textures (a pause menu makes none). Each pipeline notes the area it was last
// drawn in; at each new area the ones not drawn in the last `keep` areas (this one included) leave the table (vk_draw.cpp
// pipeline_sweep), and each is destroyed once the GPU is past every recording made so far. Drawn again later, one is made
// again like a new one (the driver's caches have it: a few ms on a worker; its draws may be left out a frame or two).
//
// The plain rules, no Vulkan: tests/test_pipe_areas.py checks them, and that vk_draw.cpp keeps to them.
#pragma once
#include <cstdint>

namespace pipe_areas {

constexpr int64_t kQuietDraws = 250;     // (a present with fewer draws: a load's frame)
constexpr int64_t kQuietPresents = 8;    // (that many in a row: a load)
constexpr int64_t kCheckIn = 60;         // (the presents after a load in which an area shows by its textures)
constexpr int64_t kAreaTextures = 32;    // (new textures in them: an area, not a pause menu)

/// The areas a pipeline outlives undrawn: RX_VK_PIPE_AREAS as read (null: not set, the platform's default). 0 or less: off;
/// 1 is taken as 2 (this area and the one before: a pipeline drawn on the way out of an area is not let go at its door)
inline int keep_of(const char* env, int platform_default) {
    int v = platform_default;
    if (env && *env) {
        v = 0;
        for (const char* c = env; *c >= '0' && *c <= '9'; c++) v = v * 10 + (*c - '0');
        if (*env == '-') v = 0;
    }
    if (v <= 0) return 0;
    return v == 1 ? 2 : v;
}

/// Tells a new area from the presents: present() once a present, with the draws and textures made so far (running totals).
/// True on the present an area was entered
struct AreaDetector {
    int64_t last_draws = 0, quiet = 0, made_at = 0, check_in = 0;
    bool present(int64_t draws_total, int64_t textures_made) {
        const int64_t d = draws_total - last_draws;
        last_draws = draws_total;
        if (d < kQuietDraws) {
            if (quiet++ == 0) made_at = textures_made;
        } else {
            if (quiet >= kQuietPresents) check_in = kCheckIn;   // (after a load's black frames: told an area by its textures)
            quiet = 0;
        }
        if (check_in > 0 && --check_in == 0) return textures_made - made_at >= kAreaTextures;
        return false;
    }
};

/// Whether a pipeline leaves the table at area `now`: one drawn last in `area`, not in the last `keep` areas, built, and with
/// nothing still working on its entry (a worker's build queued or running, a quick build being made)
inline bool let_go(uint32_t area, uint32_t now, int keep, bool has_pipeline, bool ready, bool job_open, bool making) {
    if (keep <= 0 || !has_pipeline || !ready || job_open || making) return false;
    return (uint64_t)area + (uint64_t)keep <= (uint64_t)now;
}

}  // namespace pipe_areas
