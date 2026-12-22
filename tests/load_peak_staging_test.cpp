// (tests/test_load_peak.py) vk_texture.cpp's staging(), cut out as it stands and built as the console builds it (__PROSPERO__), over
// stubs: with RX_VK_STAGING_RECHECK=1 an arena whose submission the GPU finished since the present takes the next upload; without it,
// or while the GPU still reads it, a new one is made.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "../gpu/vk/load_peak.h"

using VkBuffer = uint64_t;
using VmaAllocation = void*;
#define VK_NULL_HANDLE 0
#define VK_BUFFER_USAGE_TRANSFER_SRC_BIT 1
#define VK_BUFFER_USAGE_STORAGE_BUFFER_BIT 2
struct { struct { struct { uint64_t nonCoherentAtomSize = 64; } limits; } props; } dev;
enum { log_debug };
static void logf(const char*, ...) {}
static void logf_at(int, const char*, ...) {}
static std::atomic<uint64_t> st_arena_makes{0};
static std::atomic<int64_t> st_arena_make_ns{0};
static uint64_t rec_value = 1, gpu_now = 0, asked = 0;
static uint64_t vk_timeline_completed() { asked++; return gpu_now; }
static uint8_t bytes[64];
static bool create_buffer(uint64_t, int, bool, VkBuffer& b, VmaAllocation& a, void** m) {
    static VkBuffer next;
    b = ++next, a = bytes, *m = bytes;
    return true;
}
static void destroy_buffer(VkBuffer, VmaAllocation) {}

#include CUT

static int fails;
#define CHECK(what, x) ((x) ? (void)0 : (void)(fails++, printf("FAILED: %s (line %d)\n", what, __LINE__)))

int main(int argc, char** argv) {
    const bool on = argc > 1 && !std::strcmp(argv[1], "1");
    setenv("RX_VK_STAGING_RECHECK", on ? "1" : "0", 1);
    constexpr uint64_t MB = 1ull << 20;
    completed_value = 100, gpu_now = 100;   // (as the present read it)
    rec_value = 101;
    const Staging first = staging(12 * MB);
    CHECK("the first upload makes an arena", arenas.size() == 1 && asked == 0);
    CHECK("the recording's own arena takes what still fits", staging(2 * MB).buffer == first.buffer && arenas.size() == 1);
    rec_value = 102;
    const Staging second = staging(12 * MB);   // (the GPU still at 100: 101's arena may be read)
    CHECK("an arena the GPU still reads is left alone", second.buffer != first.buffer && arenas.size() == 2);
    rec_value = 103, gpu_now = 101;            // (101 done since the present; the present's own value has not moved)
    const Staging third = staging(12 * MB);
    if (on) CHECK("the one done since the present is taken again", third.buffer == first.buffer && arenas.size() == 2);
    else CHECK("off: a new one, as before", third.buffer != first.buffer && third.buffer != second.buffer && arenas.size() == 3 && asked == 0);
    CHECK("from its start", third.offset == 0 && arenas[on ? 0 : 2].value == 103);
    rec_value = 104, gpu_now = 103;
    const Staging big = staging(40 * MB);
    CHECK("one too small is never taken", big.buffer != first.buffer && big.buffer != second.buffer && arenas.back().size == 40 * MB);
    CHECK("the present's value is the present's to move", completed_value == 100);
    printf(fails ? "staging (%s): %d failed\n" : "staging (%s): ok\n", on ? "recheck on" : "off", fails);
    return fails != 0;
}
