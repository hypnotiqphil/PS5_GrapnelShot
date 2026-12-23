// (ps5, Grapnel Shot Next) vk_texture.cpp's own pass that makes room before an image is made (room_textures, room_make, room_for), over
// stand-ins for the textures' table, the dead list, the targets' pool and the console's free memory. tests/test_room_pass.py cuts the
// code in and builds this with the address sanitizer: what the pass lets go is let go once, and what may still be read stays.
#define __PROSPERO__ 1
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <random>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#include "gpu/vk/tex_peaks.h"

static int failures;
#define NEED(ok, ...) do { if (!(ok)) { if (failures++ < 12) { std::printf("FAIL line %d: ", __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } } while (0)
constexpr uint64_t MB = 1ull << 20;
int64_t hos_ps5_free_estimate;   // (the console's free direct memory: given back only when an image is destroyed)
int64_t direct_free() { return hos_ps5_free_estimate == -1 ? -1 : std::max<int64_t>(hos_ps5_free_estimate, 0); }   // (vk_vma.cpp's)
struct Texture {
    uint32_t id;
    uint64_t gpu, guest_size, bytes, pad, last_frame, last_value;
    bool sparse, retiring, gpu_written, uploaded;
    uint32_t width = 64, height = 64, nvn_format = 0x25;
};
std::unordered_map<uint32_t, std::unique_ptr<Texture>> textures;
std::unordered_multimap<uint64_t, Texture*> by_gpu;
std::unordered_set<const Texture*> rendered;
uint64_t frame_no, completed_value, total_bytes;
uint8_t pool_pressure;
uint64_t pool_young, gpu_now;   // (vk_texture.cpp's; what the GPU has done by now, for the last resort)
uint64_t vk_timeline_completed() { return gpu_now; }
std::mutex from_memory_mu;
std::unordered_map<uint64_t, uint64_t> evicted_from_memory;
struct Gone { uint64_t bytes, value; };
std::vector<Gone> dead, on_its_way;
struct Waiting { uint64_t bytes, since; };
std::vector<Waiting> pool;   // (the render targets waiting in it, the oldest first)
size_t went_n, lines;
uint64_t went_newest;
bool env_on_or(const char*, bool) { return true; }
uint64_t evicted_key(uint64_t gpu, uint32_t w, uint32_t h, uint32_t fmt) { return gpu ^ (uint64_t)w << 40 ^ (uint64_t)h << 20 ^ fmt; }
void watch_tex(const Texture*, const char*) {}
void destroy_later(Texture& t, uint64_t completed) {
    NEED(completed == completed_value, "another completed value");
    NEED(t.last_frame + 2 <= frame_no, "#%u went though used %llu presents ago", t.id, (unsigned long long)(frame_no - t.last_frame));
    NEED(t.last_value <= completed_value, "#%u went with the GPU not past it", t.id);
    NEED(!t.gpu_written && !t.sparse && !t.retiring, "#%u may not go", t.id);
    dead.push_back({t.bytes + t.pad, t.last_value});
    total_bytes -= std::min(total_bytes, t.bytes + t.pad);
    went_n++, went_newest = std::max(went_newest, t.last_frame);
}
void forget_gpu(Texture* t) {
    auto [a, b] = by_gpu.equal_range(t->gpu);
    for (auto it = a; it != b; ++it)
        if (it->second == t) return void(by_gpu.erase(it));
    NEED(false, "#%u was not in by_gpu", t->id);
}
template <class Set> void rendered_forget(const Set& gone) {   // (reads each one: before it leaves the table)
    for (const Texture* t : gone) {
        NEED(t->id && textures.count(t->id), "gone from the table already");
        rendered.erase(t);
    }
}
size_t dead_send(uint64_t completed, uint64_t& sent) {
    size_t k = 0;
    std::vector<Gone> stay;
    for (const Gone& d : dead)
        if (d.value <= completed) on_its_way.push_back(d), sent += d.bytes, k++;
        else stay.push_back(d);
    dead = std::move(stay);
    return k;
}
void reap_now(uint64_t, bool) {
    for (const Gone& d : on_its_way) hos_ps5_free_estimate += (int64_t)d.bytes;
    on_its_way.clear();
}
size_t pool_trim() {   // (all of the pool under pressure 2, a few at a time, but for its youngest)
    size_t k = 0;
    for (; pool_pressure == 2 && !pool.empty() && k < 4 && frame_no - pool.front().since >= pool_young; k++)
        dead.push_back({pool.front().bytes, 0}), pool.erase(pool.begin());
    return k;
}
bool compact_on() { return false; }
bool kinds[4096];   // (which lines were the last resort's)
void logf(const char* f, ...) {
    char line[700];
    va_list a;
    va_start(a, f), std::vsnprintf(line, sizeof line, f, a), va_end(a);
    if (lines < 4096) kinds[lines] = std::strstr(line, "the last resort") != nullptr;
    if (lines++ < 3) std::printf("   %s\n", line);
}
struct ImageNeed { struct { uint64_t size; } mr; void get() {} };
@ROOM@
uint32_t next_id = 1;
Texture* add(uint64_t bytes, uint64_t last_frame, uint64_t value, bool written = false, bool sparse = false, bool retiring = false) {
    const uint32_t id = next_id++;
    auto t = std::make_unique<Texture>(Texture{id, (uint64_t)(id / 2) << 16, bytes, bytes, 0, last_frame, value, sparse, retiring, written, true});
    Texture* p = t.get();
    by_gpu.emplace(p->gpu, p), textures.emplace(id, std::move(t));
    total_bytes += bytes, hos_ps5_free_estimate -= (int64_t)bytes;
    return p;
}
void sound(const char* where) {   // (the table, by_gpu and the bytes agree)
    uint64_t sum = 0;
    for (auto& kv : textures) sum += kv.second->bytes;
    NEED(sum == total_bytes && by_gpu.size() == textures.size(), "%s: %zu textures, %zu in by_gpu, %llu against %llu bytes", where,
         textures.size(), by_gpu.size(), (unsigned long long)sum, (unsigned long long)total_bytes);
    for (auto& kv : by_gpu) NEED(textures.count(kv.second->id), "%s: by_gpu holds a texture that went", where);
}
void start(int64_t free_mb, uint64_t frame) {
    textures.clear(), by_gpu.clear(), rendered.clear(), dead.clear(), on_its_way.clear(), pool.clear(), evicted_from_memory.clear();
    total_bytes = 0, went_n = 0, went_newest = 0, pool_pressure = 0, frame_no = frame, completed_value = frame * 10 - 25, lines = 0;
    hos_ps5_free_estimate = free_mb * (int64_t)MB;
    pool_young = room_reserve() ? kRoomYoung : 0, gpu_now = completed_value;
}
void wait_in_pool(uint64_t bytes, uint64_t presents) { pool.push_back({bytes, frame_no - presents}), hos_ps5_free_estimate -= (int64_t)bytes; }

int main() {
    setenv("HOOKSHOT_PS5_MEMORY_FLOOR_MB", "192", 1);   // (the console's)
    {   // Castle Town as it was on 22/12/2026: 481 MiB free, the shadow map's 298 asked for, the Field's textures still held
        start(481 + 400 + 500 + 60, 100000);
        std::vector<Texture*> field, town;
        for (int i = 0; i < 400; i++) field.push_back(add(MB, frame_no - 400 + (uint64_t)i / 2, completed_value - 100));
        for (int i = 0; i < 500; i++) town.push_back(add(MB, frame_no, completed_value + 20));
        for (int i = 0; i < 60; i++) rendered.insert(add(MB, frame_no - 900, 1, i % 3 == 0, i % 3 == 1, i % 3 == 2));   // (never these)
        NEED(hos_ps5_free_estimate == 481 * (int64_t)MB, "481 MiB free");
        ImageNeed map{{298 * MB}};
        NEED(room_for(map), "the shadow map may be made");
        NEED(hos_ps5_free_estimate >= (int64_t)((298 + 192) * MB), "it leaves the floor: %lld MiB free", (long long)(hos_ps5_free_estimate / (int64_t)MB));
        NEED(went_n >= 280 && went_n <= 400, "%zu of the Field's went", went_n);
        for (Texture* t : town) NEED(textures.count(t->id), "one of the town's went");
        NEED(rendered.size() == 60 && evicted_from_memory.size() > 0, "what may not go is still there");
        sound("Castle Town");
        std::printf("Castle Town: 481 MiB free, 298 asked for: %zu old textures went, %lld MiB free, the image may be made\n", went_n,
                    (long long)(hos_ps5_free_estimate / (int64_t)MB));
    }
    {   // nothing old: the young ones and the pooled targets go; and when that is not enough the image is not asked for
        start(300 + 90 + 40, 200000);
        for (int i = 0; i < 90; i++) add(MB, frame_no - (i < 60 ? 30 : 1), completed_value - 1);
        for (int i = 0; i < 10; i++) wait_in_pool(4 * MB, 20);
        ImageNeed small{{100 * MB}}, big{{298 * MB}};
        NEED(room_for(small), "100 MiB may be made with %lld free", (long long)(hos_ps5_free_estimate / (int64_t)MB));
        NEED(pool.empty() && pool_pressure == 0 && went_n == 60, "the pool went (%zu left), and %zu young ones", pool.size(), went_n);
        hos_ps5_free_estimate -= 100 * (int64_t)MB;
        NEED(!room_for(big), "298 MiB may not be made with %lld free", (long long)(hos_ps5_free_estimate / (int64_t)MB));
        NEED(textures.size() == 30, "the ones in use are still there");
        sound("too little");
    }
    {   // the last resort, Castle Town at 1440p: 215 MiB free, a pass that found nothing a moment ago, the screen's own target asked for
        start(215 + 200 + 90, 250000);
        for (int i = 0; i < 200; i++) add(MB, frame_no, completed_value + 20);   // (this view)
        for (int i = 0; i < 90; i++) add(MB, frame_no - 6, completed_value - 1);   // (what the camera has just left)
        ImageNeed screen{{8 * MB}};
        NEED(!room_make(screen.mr.size), "the usual pass takes nothing used six presents ago: %lld MiB free", (long long)(hos_ps5_free_estimate / (int64_t)MB));
        NEED(room_for(screen), "the screen's target is refused with 90 MB of it to let go");
        NEED(went_n > 0 && textures.size() >= 200 && hos_ps5_free_estimate >= (int64_t)(224 * MB), "%zu went, %zu left, %lld MiB free", went_n, textures.size(),
             (long long)(hos_ps5_free_estimate / (int64_t)MB));
        sound("the last resort");
        // all of it in use: refused, and the table is looked through once a present for it, not at every image
        for (auto& kv : textures) kv.second->last_frame = frame_no;
        hos_ps5_free_estimate = 210 * (int64_t)MB;
        frame_no++;
        const size_t said = lines;
        for (int i = 0; i < 50; i++) NEED(!room_for(screen), "an image takes the title below its floor");
        size_t passes = 0;
        for (size_t i = said; i < lines && i < 4096; i++) passes += kinds[i];
        NEED(passes == 1, "%zu passes of the last resort in one present", passes);
        frame_no += 2, completed_value += 40;   // (the GPU past it all)
        const size_t before = went_n;
        NEED(room_for(screen) && went_n > before, "two presents later what was in use may go");
        sound("the last resort, again");
    }
    {   // the last of the memory is the render targets' while textures can go (RX_VK_ROOM_TARGETS_MB, 64): 250 MiB free, 100 of the 300 unused
        start(250 + 300, 255000);
        for (int i = 0; i < 300; i++) add(MB, frame_no - (i < 100 ? 5 : 0), completed_value - 1);
        ImageNeed one{{MB}};
        NEED(room_for(one, false) && went_n == 100 && hos_ps5_free_estimate == 350 * (int64_t)MB, "%zu went for a texture, %lld MiB free", went_n,
             (long long)(hos_ps5_free_estimate / (int64_t)MB));
    }
    {   // and all of the scene in use: a texture takes of it, down to where a target would be refused
        start(250 + 300 + 5 * 15 + 2 * 8, 260000);
        for (int i = 0; i < 300; i++) add(MB, frame_no, completed_value + 20);
        for (int i = 0; i < 2; i++) wait_in_pool(8 * MB, 9);    // (a shape that does not come back)
        for (int i = 0; i < 5; i++) wait_in_pool(15 * MB, 1);   // (the screen's own, about to be taken again)
        ImageNeed one{{MB}}, screen{{15 * MB}};
        NEED(room_for(one, false), "a texture of the view is missing with %lld MiB free", (long long)(hos_ps5_free_estimate / (int64_t)MB));
        NEED(pool.size() == 5 && pool_young == kRoomYoung && !pool_pressure, "%zu of the pool's 7 are left: its youngest go for a texture", pool.size());
        const int64_t had = hos_ps5_free_estimate;
        for (int64_t mb : {225, 223}) {
            hos_ps5_free_estimate = mb * (int64_t)MB;
            NEED(room_for(one, false) == (mb >= 224), "a texture with %lld MiB free", (long long)mb);
        }
        frame_no++, hos_ps5_free_estimate = had;   // (another present: each kind has a pass in it)
        for (auto& kv : textures) kv.second->last_frame = frame_no;
        for (auto& w : pool) w.since++;
        NEED(room_for(screen) && pool.size() == 5, "a render target is refused with %lld MiB free, %zu in the pool", (long long)(hos_ps5_free_estimate / (int64_t)MB),
             pool.size());
        // and when that is gone too, the pool's youngest go for the one asked for now; the texture's fruitless pass has not spent this present's
        hos_ps5_free_estimate = 200 * (int64_t)MB;
        NEED(!room_for(one, false), "a texture below the floor");
        NEED(room_for(screen) && pool.empty() && went_n == 0, "the target of this picture is refused though the pool holds five: %lld MiB free, %zu left",
             (long long)(hos_ps5_free_estimate / (int64_t)MB), pool.size());
        NEED(pool_young == kRoomYoung && !pool_pressure, "the pool's rule is as it was");
        sound("the targets' own");
        // what is on its way out goes as soon as the GPU is past it, not a present later
        frame_no++, hos_ps5_free_estimate = 200 * (int64_t)MB;
        dead.push_back({40 * MB, completed_value + 5}), dead.push_back({40 * MB, completed_value + 15});
        gpu_now = completed_value + 10;
        const uint64_t then = completed_value;
        NEED(room_for(screen) && dead.size() == 1 && completed_value == then, "%zu wait still, %lld MiB free", dead.size(),
             (long long)(hos_ps5_free_estimate / (int64_t)MB));
    }
    {   // a long session at random: never one in use, never below the floor for an image, the books always right
        std::mt19937 rng(20261222);
        start(1500, 300000);
        size_t made = 0, refused = 0;
        for (int f = 0; f < 6000; f++) {
            frame_no++, completed_value = frame_no * 10 - 25;
            room_make(0);
            const int news = f % 400 < 6 ? 60 : (int)(rng() % 3);   // (a new area now and then)
            for (int i = 0; i < news; i++) {
                ImageNeed need{{(1 + rng() % 8) * MB / (1 + rng() % 4)}};
                std::vector<uint32_t> before;
                if (i == 0) for (auto& kv : textures) if (kv.second->last_frame + 2 > frame_no) before.push_back(kv.first);
                if (!room_for(need, rng() % 4 == 0)) { refused++; continue; }
                NEED(hos_ps5_free_estimate - (int64_t)need.mr.size >= 192 * (int64_t)MB, "an image takes the title below its floor");
                add(need.mr.size, frame_no, frame_no * 10, rng() % 40 == 0), made++;
                for (uint32_t id : before) NEED(textures.count(id), "one in use went");
            }
            for (auto& kv : textures)   // (what the scene draws: the newest 300, and an old one now and then)
                if (kv.first + 300 > next_id || rng() % 997 == 0) kv.second->last_frame = frame_no, kv.second->last_value = frame_no * 10;
            if (f % 50 == 0) sound("at random");
            if (f % 1000 == 999)   // (the regular eviction takes what the GPU drew)
                for (auto it = textures.begin(); it != textures.end();) {
                    Texture* t = it->second.get();
                    if (!t->gpu_written || t->last_frame + 600 > frame_no) { ++it; continue; }
                    forget_gpu(t), total_bytes -= t->bytes, hos_ps5_free_estimate += (int64_t)t->bytes, it = textures.erase(it);
                }
        }
        NEED(went_n > 1000 && made > 3000, "%zu made, %zu went", made, went_n);
        std::printf("at random: 6000 presents, %zu images made, %zu refused, %zu let go; %zu textures left, %lld MiB free\n", made, refused, went_n,
                    textures.size(), (long long)(hos_ps5_free_estimate / (int64_t)MB));
    }
    std::printf("%d failures\n", failures);
    return failures != 0;
}
