/* (Grapnel Shot Next, 2026-12-21) The driver's shader cache on the console: no rewriting of its times in play, and its slow
   reads and writes named.

   Why: play froze for 9 to 31 s at a time, in the middle of a walk with the scene already drawn, and again a minute later.
   In each freeze the process used 0.1 to 0.4 CPUs (nothing was compiling, though vk_draw.cpp said "the driver compiled it in
   15.4 s"), and each ended on the 0.96 s tick the console's disk syncs end on (ps5_trail_queue.h), 14 to 17 ticks long.
   Mesa's cache (mesa_cache_db.c) opens its parts exclusively by default, and then keeps the time of each entry read in
   memory; at each 256th entry of a part read since the last time (0x100, mesa_cache_db_read_entry), it writes them all:
   mesa_db_write_times, up to 256 records of 28 bytes, each rewritten in place across an index of 3 MB, under the part's
   lock, on the thread that asked for a shader. The replay thread asks for shaders too, or waits for that lock.

   The times are only what an eviction sorts by, once the cache is full (MESA_SHADER_CACHE_MAX_SIZE). So the count is put back
   to 0 after each read, and never reaches 256: nothing is rewritten in play, nor by the close and the compaction, which
   write only when the count is not 0. The entries themselves are appended as before. HOOKSHOT_PS5_CACHE_TIMES=1: as Mesa has it.

   The count is a field of a struct that is private to the driver: its place is that of the kit's one driver archive
   (kit/radv/PROVENANCE.txt, build id 1599cbb5b1a0), read from its code. It is only touched where the struct looks as expected:
   opened exclusively, a count of 256 or less. A new driver archive: check both places again.

   The link wraps both calls (builder/crates/build-compile/src/ps5.rs); mesa_cache_db_multipart.c, another object, calls them. */
#if defined(__PROSPERO__) || defined(HOOKSHOT_PS5_HOST_MODEL)
#include "ps5.h"

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

#define DB_EXCLUSIVE 0x69   /* bool: the part is this process's alone */
#define DB_TIMES 0x74       /* uint32_t: the entries whose time is not written yet */
#define DB_TIMES_MOST 0x100
#define SLOW_NS 100000000ull
#define SLOW_TOLD 80
#define SAY_EVERY_NS 10000000000ull

struct counts { uint64_t calls, hits, ns, longest, slow; };
static struct counts reads, writes;
static uint64_t said_ns;
static uint32_t told;

static uint64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

static int times_kept(void) {
    static int state;   /* 0 not read, 1 Mesa's way, 2 held back */
    int s = __atomic_load_n(&state, __ATOMIC_RELAXED);
    if (!s) {
        const char *e = getenv("HOOKSHOT_PS5_CACHE_TIMES");
        s = e && atoi(e) > 0 ? 1 : 2;
        if (__atomic_exchange_n(&state, s, __ATOMIC_RELAXED) == 0)
            hos_ps5_trail("shader cache: the times of what is read are %s (HOOKSHOT_PS5_CACHE_TIMES)",
                          s == 1 ? "rewritten in its index every 256 reads of a part, as Mesa does" : "not rewritten in its index in play");
    }
    return s == 1;
}

static void hold_times(void *db) {
    uint32_t *const n = (uint32_t *)((char *)db + DB_TIMES);
    if (*((const unsigned char *)db + DB_EXCLUSIVE) != 1) return;
    const uint32_t v = __atomic_load_n(n, __ATOMIC_RELAXED);
    if (v && v <= DB_TIMES_MOST) __atomic_store_n(n, 0, __ATOMIC_RELAXED);
}

static void count(struct counts *c, uint64_t began, int hit, const char *what, uint64_t bytes) {
    const uint64_t end = now_ns(), took = end - began;
    __atomic_add_fetch(&c->calls, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&c->hits, hit ? 1 : 0, __ATOMIC_RELAXED);
    __atomic_add_fetch(&c->ns, took, __ATOMIC_RELAXED);
    uint64_t most = __atomic_load_n(&c->longest, __ATOMIC_RELAXED);
    while (took > most && !__atomic_compare_exchange_n(&c->longest, &most, took, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
    if (took >= SLOW_NS) {
        __atomic_add_fetch(&c->slow, 1, __ATOMIC_RELAXED);
        if (__atomic_fetch_add(&told, 1, __ATOMIC_RELAXED) < SLOW_TOLD)
            hos_ps5_trail("shader cache: a slow %s: %llu ms (%s, %llu bytes)", what, (unsigned long long)(took / 1000000),
                          hit ? "done" : "nothing", (unsigned long long)bytes);
    }
    uint64_t last = __atomic_load_n(&said_ns, __ATOMIC_RELAXED);
    if (end - last < SAY_EVERY_NS || !__atomic_compare_exchange_n(&said_ns, &last, end, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) return;
    hos_ps5_trail("shader cache: so far %llu looks in a part, %llu found, %.1f ms in all, the longest %.1f ms, %llu over 100 ms; "
                  "%llu writes, %.1f ms in all, the longest %.1f ms, %llu over 100 ms",
                  (unsigned long long)reads.calls, (unsigned long long)reads.hits, reads.ns / 1e6, reads.longest / 1e6,
                  (unsigned long long)reads.slow, (unsigned long long)writes.calls, writes.ns / 1e6, writes.longest / 1e6,
                  (unsigned long long)writes.slow);
}

/* mesa_cache_db.c: void *mesa_cache_db_read_entry(struct mesa_cache_db *, const uint8_t *cache_key, size_t *size) */
void *__real_mesa_cache_db_read_entry(void *db, const uint8_t *key, size_t *size);
void *__wrap_mesa_cache_db_read_entry(void *db, const uint8_t *key, size_t *size) {
    const int kept = times_kept();
    const uint64_t began = now_ns();
    void *const r = __real_mesa_cache_db_read_entry(db, key, size);
    if (r && !kept) hold_times(db);
    count(&reads, began, r != NULL, "read", r && size ? *size : 0);
    return r;
}
/* mesa_cache_db.c: bool mesa_cache_db_entry_write(struct mesa_cache_db *, const uint8_t *cache_key, const void *blob, size_t size) */
_Bool __real_mesa_cache_db_entry_write(void *db, const uint8_t *key, const void *blob, size_t size);
_Bool __wrap_mesa_cache_db_entry_write(void *db, const uint8_t *key, const void *blob, size_t size) {
    const uint64_t began = now_ns();
    const _Bool r = __real_mesa_cache_db_entry_write(db, key, blob, size);
    count(&writes, began, r, "write", size);
    return r;
}
#endif /* __PROSPERO__ || HOOKSHOT_PS5_HOST_MODEL */
