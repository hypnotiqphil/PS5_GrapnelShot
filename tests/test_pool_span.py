"""A repeated pool-end lookup in the same guest pool skips the lock, and says what the locked lookup says.

Storage-buffer entries ask where their pool ends. The locked lookup was about 8% of
replay time before buffer binds grew a cache; the pool-end query still took the lock.

The renderer aligns the pools outwards to what the driver imports by: 4 KB on a PC, 16 KB on the PS5. There a pool's end
reaches into the page where the next one starts, and the span remembered for the first one answered for the next one's
start too. The game names its lists of loose plants one after the other in a table without sizes, each bound up to its
pool's end: the second one was bound for 4 or 8 KB of its 400, and what a program wrote past that was dropped. A plant
that was cut there gave its rupee and stayed, or went, by where the lists had landed in memory.

The second fixture is vk_memory.cpp's GuestPool, memory_sync, game_pool_of and the lookups with the span they remember, as
they are, fed pools by a stand-in host: two lists in a row at every start inside a 16 KB page, then, over tables of
neighbouring, nested and overlapping pools, every lookup after every other one, against the same lookup with nothing
remembered. A lookup repeated in one pool must still take the lock once.
python -I -B tests/test_pool_span.py [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import block, between   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def before_lock(fn, name):
    lock = fn.index("std::lock_guard lk(pools_mu);")
    head = fn[:lock]
    if "guest_span_cached(" not in head:
        raise SystemExit(f"{name} takes the pool lock before checking the span cache")


LOOKUPS = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <string>
#include <utility>
#include <vector>
#include "gpu/vk/page_table_census.h"

namespace mkwvk {
// (stand-ins: no log, a lock that counts, a host that lists the pools it is given, no imports)
struct CountedLock {
    int locks = 0;
    void lock() { locks++; }
    void unlock() {}
};
enum LogLevel : int { log_error, log_warn, log_info, log_debug, log_trace };
static void logf(const char* fmt, ...) { (void)fmt; }
static void logf_at(LogLevel level, const char* fmt, ...) { (void)level, (void)fmt; }
struct Pool { uint64_t lo = 0, hi = 0; };
static const Pool* pool_of(uint64_t, uint64_t) { return nullptr; }
struct FakeHost {
    uint32_t gen = 1;
    std::vector<std::array<uint64_t, 2>> pools;   // {start, size}
    uint32_t maps_generation() { return gen; }
    int gpu_pools(uint64_t (*out)[2], int max) {
        int n = 0;
        for (const auto& p : pools)
            if (n < max) out[n][0] = p[0], out[n][1] = p[1], n++;
        return n;
    }
};
FakeHost fake_host;
FakeHost* host = &fake_host;
/* TYPES */
std::vector<GuestPool> guest_pools;
std::atomic<uint64_t> guest_pools_gen{1};
Pool* last_pool = nullptr;
Pool* pool_cache[4096];
CountedLock pools_mu;
uint32_t generation = ~0u;
uint64_t align = 4096;
std::mutex page_census_mu;
PageTableCensus page_census;
/* ACTUAL */
} // namespace mkwvk
using namespace mkwvk;

static constexpr uint64_t A = 0x1000000000ull, KB = 1024;
using Pools = std::vector<std::array<uint64_t, 2>>;
static int failures;
static void pools_are(const Pools& pools, uint64_t pool_align) {
    align = pool_align;
    fake_host.pools = pools;
    fake_host.gen++;
    memory_sync();
}
static void forget() { guest_pools_gen++; }   // (as a new table does: the next lookup asks it)

// Two lists as the game lays them out, a page between them, looked up one after the other
static void lists(uint64_t pool_align) {
    for (uint64_t at = 0; at < 16 * KB; at += 4 * KB) {
        const uint64_t second = A + 1424 * KB + at, size = 400 * KB;
        pools_are({{A, second - 4 * KB - A}, {second, size}}, pool_align);
        (void)gpu_pool_end(A);
        const uint64_t end = gpu_pool_end(second);
        if (end >= second + size && gpu_pool_start(second) <= second) continue;
        failures++;
        std::printf("FAIL pools aligned to %d KB: a list of 400 KB that starts %d KB into its page is said to end after %d KB once the one before "
                    "it was looked up\n", (int)(pool_align / KB), (int)(at / KB), (int)((int64_t)(end - second) / (int64_t)KB));
    }
}

// Every lookup after every other one, against the same one with nothing remembered
static void orders(const char* name, const Pools& pools, uint64_t pool_align) {
    pools_are(pools, pool_align);
    std::vector<uint64_t> at;
    for (const auto& p : pools)
        for (const uint64_t a : {p[0], p[0] + p[1] / 2, p[0] + p[1]})
            for (const uint64_t near : {a - 16 * KB, a - 4 * KB, a - 1, a, a + 4 * KB, a + 16 * KB}) at.push_back(near);
    std::vector<std::array<uint64_t, 2>> want;
    for (const uint64_t a : at) {
        forget();
        const uint64_t end = gpu_pool_end(a);
        forget();
        want.push_back({gpu_pool_start(a), end});
    }
    int wrong = 0;
    for (const uint64_t before : at)
        for (size_t i = 0; i < at.size(); i++) {
            forget(), (void)gpu_pool_end(before);
            const uint64_t end = gpu_pool_end(at[i]);
            forget(), (void)gpu_pool_start(before);
            const uint64_t start = gpu_pool_start(at[i]);
            if (start == want[i][0] && end == want[i][1]) continue;
            if (!wrong++)
                std::printf("FAIL %s, aligned to %d KB: %#llx is in [%#llx, %#llx), and in [%#llx, %#llx) after a lookup of %#llx\n", name,
                            (int)(pool_align / KB), (unsigned long long)at[i], (unsigned long long)want[i][0], (unsigned long long)want[i][1],
                            (unsigned long long)start, (unsigned long long)end, (unsigned long long)before);
        }
    failures += wrong;
}

int main() {
    for (const uint64_t pool_align : {4 * KB, 16 * KB, 64 * KB}) {
        lists(pool_align);
        orders("neighbours", {{A, 60 * KB}, {A + 64 * KB, 20 * KB}, {A + 88 * KB, 4 * KB}, {A + 96 * KB, 300 * KB}}, pool_align);
        orders("nested", {{A, 1024 * KB}, {A + 128 * KB, 64 * KB}, {A + 512 * KB, 256 * KB}, {A + 576 * KB, 16 * KB}}, pool_align);
        orders("overlapping", {{A, 256 * KB}, {A + 128 * KB, 256 * KB}, {A + 320 * KB, 256 * KB}, {A + 800 * KB, 8 * KB}}, pool_align);
        orders("the same start", {{A, 256 * KB}, {A, 32 * KB}, {A + 260 * KB, 32 * KB}}, pool_align);
        // (a lookup repeated in one pool asks the table once: alone, before a neighbour, and past a pool inside it)
        pools_are({{A, 1024 * KB}, {A + 128 * KB, 64 * KB}, {A + 1028 * KB, 64 * KB}}, pool_align);
        for (const auto& [from, to] : {std::pair{A, A + 64 * KB}, std::pair{A + 256 * KB, A + 900 * KB}}) {
            forget();
            pools_mu.locks = 0;
            for (uint64_t a = from; a < to; a += 256) (void)gpu_pool_end(a), (void)gpu_pool_start(a);
            if (pools_mu.locks == 1) continue;
            failures++;
            std::printf("FAIL aligned to %d KB: the lookups from %#llx to %#llx, all in one pool, took the lock %d times\n", (int)(pool_align / KB),
                        (unsigned long long)from, (unsigned long long)to, pools_mu.locks);
        }
    }
    if (failures) return 1;
    std::printf("PASS: a remembered pool answers only where the table itself names it\n");
    return 0;
}
"""


def lookups_fixture(source):
    """vk_memory.cpp's pool table and its lookups by address, as they are, in the fixture"""
    code = between(source, "std::atomic<int64_t> memsync_lock_wait_ns{0};", "// ---- page write generations ----")
    code += "\n" + between(source, "static bool game_pool_of(", "/// (longshot) How much of [gpu, gpu + n) from gpu on one import can hold")
    return LOOKUPS.replace("/* TYPES */", block(source, "struct GuestPool {") + ";").replace("/* ACTUAL */", code)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()
    source = (ROOT / "gpu" / "vk" / "vk_memory.cpp").read_text(encoding="utf-8")
    fn = block(source, "bool guest_span_covers(")
    before_lock(block(source, "uint64_t gpu_pool_end("), "gpu_pool_end")
    before_lock(block(source, "uint64_t gpu_pool_start("), "gpu_pool_start")
    sync = block(source, "void memory_sync(")
    swap = sync.index("guest_pools.swap(next);")
    if "guest_pools_gen" not in sync[swap:swap + 200]:
        raise SystemExit("refreshing the guest pools does not drop the span cache")
    fixture = f'''#include <cstdint>
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do {{ if (!(x)) {{ std::fprintf(stderr, "FAIL:%d %s\\n", __LINE__, #x); std::exit(1); }} }} while (0)
{fn}
int main() {{
    CHECK(guest_span_covers(150, 100, 200, 4, 4));
    CHECK(guest_span_covers(100, 100, 200, 4, 4));
    CHECK(!guest_span_covers(200, 100, 200, 4, 4));
    CHECK(!guest_span_covers(150, 100, 200, 4, 5));
    CHECK(!guest_span_covers(150, 200, 100, 4, 4));
    CHECK(!guest_span_covers(150, 100, 100, 1, 1));
    std::printf("PASS: a pool span is reused only inside that generation\\n");
}}
'''
    with tempfile.TemporaryDirectory(prefix="pool-span-") as tmp:
        cpp = Path(tmp) / "fixture.cpp"
        exe = Path(tmp) / "fixture"
        cpp.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        cpp.write_text(lookups_fixture(source), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                        "-I" + str(ROOT), str(cpp), "-o", str(exe)], check=True)
        if subprocess.run([str(exe)], timeout=60).returncode:
            raise SystemExit("a remembered pool answers for an address that is another pool's")


if __name__ == "__main__":
    main()
