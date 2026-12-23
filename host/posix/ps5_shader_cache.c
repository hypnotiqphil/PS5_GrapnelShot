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

   The link wraps both calls (builder/crates/build-compile/src/ps5.rs); mesa_cache_db_multipart.c, another object, calls them.

   And (2026-12-22) what the driver puts into the cache is written later, and no look waits for a write. Entering Hyrule Field
   for the first time 637 pipelines were asked for, 300 at once, and the castle and more were not drawn for 25 s: a draw whose
   pipeline is not there is left out. The two threads that make them stood still for 24.5 s of 31, 28 times for about 0.95 s. A
   write (its two fflush) returns on the disk's tick, under its part's lock, and a look goes through the parts one by one, each
   under its lock: it stopped at the part being written, whatever it asked for.
   So what the driver hands over (mesa_cache_db_multipart_entry_write, on its thread disk$) is copied, and a thread of this
   file's own writes it, one entry at a time, once nothing was looked for during a second; and in between when much waits. Until
   then a look finds the copy. And a look passes over the part being written: what is in there alone (one entry in thirty) is
   compiled again, which costs less than the wait. What still waits when the title ends is lost, and compiled again the next
   time it is asked for. HOOKSHOT_PS5_CACHE_LATER=0: written at once, on the driver's thread, as Mesa does.
   (Until the evening of 22/12/2026 the copy kept 20 bytes of the key where the driver has 32: what was written later was never found
   again. ps5_shader_index.c writes the right ones beside those.)

   And (2026-12-22) the list of what is in the parts is kept by ps5_shader_index.c, at a tenth of the memory: the other wraps here ask it
   first, and Mesa's own functions for a part that is not opened there. */
#if defined(__PROSPERO__) || defined(HOOKSHOT_PS5_HOST_MODEL)
#include "ps5.h"
#include "ps5_shader_index.h"

#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define DB_EXCLUSIVE 0x69   /* bool: the part is this process's alone */
#define DB_TIMES 0x74       /* uint32_t: the entries whose time is not written yet */
#define DB_TIMES_MOST 0x100
#define SLOW_NS 100000000ull
#define SLOW_TOLD 80
#define SAY_EVERY_NS 10000000000ull
#define KEY_BYTES 32   /* (the driver's, BLAKE3's whole) */
#ifndef LATER_MOST   /* (a test's own) */
#define LATER_MOST ((uint64_t)32 << 20)   /* what may wait: past it, the driver's thread writes, as before */
#endif
#define CALM_NS 1000000000ull

struct counts { uint64_t calls, hits, ns, longest, slow; };
static struct counts reads, writes;
/* what waits to be written: the bytes follow the struct. In a list in the order it came, and in one by its key's first byte */
struct put {
    struct put *next, *same;
    void *cache;
    size_t size;
    uint8_t key[KEY_BYTES];
};
static struct {
    struct put *first, **end, *by[256];
    uint64_t n, bytes, peak, put_off, answered, passed;
    int thread;   /* 0 none yet, 1 made, -1 refused: written at once from then on */
} later = {.end = &later.first};
/* write_mu: one write at a time, and who may take a put out of the lists. later_mu: the lists; never held across a write. In that order */
static pthread_mutex_t write_mu = PTHREAD_MUTEX_INITIALIZER, later_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t later_cv = PTHREAD_COND_INITIALIZER;   /* (something waits) */
static void *part_written;                                   /* the part a write has the lock of; NULL: none */
static uint64_t looked_ns;                                   /* when a look in the cache began last */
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
                  "%llu writes, %.1f ms in all, the longest %.1f ms, %llu over 100 ms; %llu put off (%llu wait, %llu KB; at most %llu KB), "
                  "%llu looks answered by one that waits, %llu passed over the part being written",
                  (unsigned long long)reads.calls, (unsigned long long)reads.hits, reads.ns / 1e6, reads.longest / 1e6,
                  (unsigned long long)reads.slow, (unsigned long long)writes.calls, writes.ns / 1e6, writes.longest / 1e6,
                  (unsigned long long)writes.slow, (unsigned long long)__atomic_load_n(&later.put_off, __ATOMIC_RELAXED),
                  (unsigned long long)__atomic_load_n(&later.n, __ATOMIC_RELAXED), (unsigned long long)__atomic_load_n(&later.bytes, __ATOMIC_RELAXED) >> 10,
                  (unsigned long long)__atomic_load_n(&later.peak, __ATOMIC_RELAXED) >> 10,
                  (unsigned long long)__atomic_load_n(&later.answered, __ATOMIC_RELAXED),
                  (unsigned long long)__atomic_load_n(&later.passed, __ATOMIC_RELAXED));
    static char list_said[200];   /* (one thread at a time comes here, 10 s after the last) */
    char list[200];
    hos_ps5_shader_index_note(list, sizeof list);
    if (strcmp(list, list_said)) hos_ps5_trail("shader cache: %s", strcpy(list_said, list));
}

/* mesa_cache_db.c: void *mesa_cache_db_read_entry(struct mesa_cache_db *, const uint8_t *cache_key, size_t *size) */
void *__real_mesa_cache_db_read_entry(void *db, const uint8_t *key, size_t *size);
void *__wrap_mesa_cache_db_read_entry(void *db, const uint8_t *key, size_t *size) {
    const uint64_t began = now_ns();
    void *r;
    if (hos_ps5_shader_index_read(db, key, size, &r)) {   /* (it stops for no write) */
        count(&reads, began, r != NULL, "read", r ? *size : 0);
        return r;
    }
    if (__atomic_load_n(&part_written, __ATOMIC_ACQUIRE) == db) {   /* (NULL with HOOKSHOT_PS5_CACHE_LATER=0) */
        __atomic_add_fetch(&later.passed, 1, __ATOMIC_RELAXED);
        return NULL;
    }
    const int kept = times_kept();
    r = __real_mesa_cache_db_read_entry(db, key, size);
    if (r && !kept) hold_times(db);
    count(&reads, began, r != NULL, "read", r && size ? *size : 0);
    return r;
}
static int written_later(void) {
    static int state;   /* 0 not read, 1 at once, 2 later */
    int s = __atomic_load_n(&state, __ATOMIC_RELAXED);
    if (!s) {
        const char *e = getenv("HOOKSHOT_PS5_CACHE_LATER");
        s = e && *e && atoi(e) == 0 ? 1 : 2;
        if (__atomic_exchange_n(&state, s, __ATOMIC_RELAXED) == 0)
            hos_ps5_trail("shader cache: what the driver compiles is written into it %s (HOOKSHOT_PS5_CACHE_LATER)",
                          s == 1 ? "at once, and looks wait for it" : "later, by a thread of its own, and no look waits for it");
    }
    return s == 2;
}
/* mesa_cache_db.c: bool mesa_cache_db_entry_write(struct mesa_cache_db *, const uint8_t *cache_key, const void *blob, size_t size) */
_Bool __real_mesa_cache_db_entry_write(void *db, const uint8_t *key, const void *blob, size_t size);
_Bool __wrap_mesa_cache_db_entry_write(void *db, const uint8_t *key, const void *blob, size_t size) {
    const int pass = written_later();
    const uint64_t began = now_ns();
    int done;
    if (hos_ps5_shader_index_write(db, key, blob, size, &done)) {
        count(&writes, began, done, "write", size);
        return done;
    }
    if (pass) __atomic_store_n(&part_written, db, __ATOMIC_RELEASE);
    const _Bool r = __real_mesa_cache_db_entry_write(db, key, blob, size);
    if (pass) __atomic_store_n(&part_written, NULL, __ATOMIC_RELEASE);
    count(&writes, began, r, "write", size);
    return r;
}

/* ---- a part's list, ps5_shader_index.c's ---- */
_Bool __real_mesa_cache_db_open_exclusive(void *db, const char *path);
_Bool __wrap_mesa_cache_db_open_exclusive(void *db, const char *path) {
    return hos_ps5_shader_index_open(db, path) || __real_mesa_cache_db_open_exclusive(db, path);
}
void __real_mesa_cache_db_close(void *db);
void __wrap_mesa_cache_db_close(void *db) {
    if (!hos_ps5_shader_index_close(db)) __real_mesa_cache_db_close(db);
}
void __real_mesa_cache_db_set_size_limit(void *db, uint64_t bytes);
void __wrap_mesa_cache_db_set_size_limit(void *db, uint64_t bytes) {
    hos_ps5_shader_index_limit(db, bytes);
    __real_mesa_cache_db_set_size_limit(db, bytes);
}
_Bool __real_mesa_cache_db_has_space(void *db, size_t size);
_Bool __wrap_mesa_cache_db_has_space(void *db, size_t size) {
    int room;
    return hos_ps5_shader_index_room(db, size, &room) ? room : __real_mesa_cache_db_has_space(db, size);
}
_Bool __real_mesa_cache_db_entry_remove(void *db, const uint8_t *key);
_Bool __wrap_mesa_cache_db_entry_remove(void *db, const uint8_t *key) {
    int removed;
    return hos_ps5_shader_index_remove(db, key, &removed) ? removed : __real_mesa_cache_db_entry_remove(db, key);
}
double __real_mesa_cache_db_eviction_score(void *db);   /* (asked of every part when all are full: which one is to let its oldest half go) */
double __wrap_mesa_cache_db_eviction_score(void *db) {
    int room;
    return hos_ps5_shader_index_room(db, 0, &room) ? 0 : __real_mesa_cache_db_eviction_score(db);
}

/* ---- later ---- */
static struct put *waiting(void *cache, const uint8_t *key) {   /* (later_mu held) */
    struct put *p = later.by[key[0]];
    while (p && (p->cache != cache || memcmp(p->key, key, KEY_BYTES))) p = p->same;
    return p;
}
static void take_out(struct put *p) {   /* (both held) */
    struct put **at = &later.first;
    while (*at != p) at = &(*at)->next;
    if (!(*at = p->next)) later.end = at;
    for (at = &later.by[p->key[0]]; *at != p;) at = &(*at)->same;
    *at = p->same;
    __atomic_sub_fetch(&later.n, 1, __ATOMIC_RELAXED);
    __atomic_sub_fetch(&later.bytes, p->size, __ATOMIC_RELAXED);
}
_Bool __real_mesa_cache_db_multipart_entry_write(void *cache, const uint8_t *key, const void *blob, size_t size);
static void *later_main(void *unused) {
    (void)unused;
    for (;;) {
        pthread_mutex_lock(&later_mu);
        while (!later.first) pthread_cond_wait(&later_cv, &later_mu);
        pthread_mutex_unlock(&later_mu);
        while (now_ns() - __atomic_load_n(&looked_ns, __ATOMIC_RELAXED) < CALM_NS &&
               __atomic_load_n(&later.bytes, __ATOMIC_RELAXED) < LATER_MOST / 2)
            usleep(100000);
        pthread_mutex_lock(&write_mu);
        pthread_mutex_lock(&later_mu);
        struct put *const p = later.first;   /* (still there for a look until it is on the disk) */
        pthread_mutex_unlock(&later_mu);
        if (p) {
            __real_mesa_cache_db_multipart_entry_write(p->cache, p->key, p + 1, p->size);
            pthread_mutex_lock(&later_mu);
            take_out(p);
            pthread_mutex_unlock(&later_mu);
        }
        pthread_mutex_unlock(&write_mu);
        free(p);
    }
    return NULL;
}
static int later_thread(void) {   /* (later_mu held) */
    if (!later.thread) {
        pthread_t t;
        pthread_attr_t a;
        pthread_attr_init(&a);
        pthread_attr_setstacksize(&a, 512 << 10);
        pthread_attr_setdetachstate(&a, PTHREAD_CREATE_DETACHED);
        later.thread = pthread_create(&t, &a, later_main, NULL) ? -1 : 1;
        pthread_attr_destroy(&a);
#ifdef __PROSPERO__
        if (later.thread > 0) hos_ps5_set_name((void *)t, "hookshot shader cache");
#endif
        if (later.thread < 0) hos_ps5_trail("shader cache: no thread to write it later: written at once");
    }
    return later.thread > 0;
}
/* mesa_cache_db_multipart.c, called by disk_cache_os.c: bool mesa_cache_db_multipart_entry_write(struct mesa_cache_db_multipart *,
   const uint8_t *cache_key, const void *blob, size_t blob_size) */
_Bool __wrap_mesa_cache_db_multipart_entry_write(void *cache, const uint8_t *key, const void *blob, size_t size) {
    if (!written_later()) return __real_mesa_cache_db_multipart_entry_write(cache, key, blob, size);
    struct put *p = size <= LATER_MOST ? malloc(sizeof *p + size) : NULL;
    if (p) {
        p->next = NULL, p->cache = cache, p->size = size;
        memcpy(p->key, key, KEY_BYTES);
        memcpy(p + 1, blob, size);
        pthread_mutex_lock(&later_mu);
        const int there = waiting(cache, key) != NULL;
        const int room = !there && later.bytes + size <= LATER_MOST && later_thread();
        if (room) {
            p->same = later.by[key[0]], later.by[key[0]] = p;
            *later.end = p, later.end = &p->next;
            __atomic_add_fetch(&later.n, 1, __ATOMIC_RELAXED);
            __atomic_add_fetch(&later.put_off, 1, __ATOMIC_RELAXED);
            if (__atomic_add_fetch(&later.bytes, size, __ATOMIC_RELAXED) > later.peak) __atomic_store_n(&later.peak, later.bytes, __ATOMIC_RELAXED);
            pthread_cond_signal(&later_cv);
        }
        pthread_mutex_unlock(&later_mu);
        if (!room) free(p);
        if (room || there) return 1;
    }
    pthread_mutex_lock(&write_mu);
    const _Bool r = __real_mesa_cache_db_multipart_entry_write(cache, key, blob, size);
    pthread_mutex_unlock(&write_mu);
    return r;
}
/* the same file's: void *mesa_cache_db_multipart_read_entry(struct mesa_cache_db_multipart *, const uint8_t *cache_key, size_t *size) */
void *__real_mesa_cache_db_multipart_read_entry(void *cache, const uint8_t *key, size_t *size);
void *__wrap_mesa_cache_db_multipart_read_entry(void *cache, const uint8_t *key, size_t *size) {
    if (written_later()) {
        void *r = NULL;
        __atomic_store_n(&looked_ns, now_ns(), __ATOMIC_RELAXED);
        pthread_mutex_lock(&later_mu);
        const struct put *const p = waiting(cache, key);
        if (p && (r = malloc(p->size ? p->size : 1))) memcpy(r, p + 1, *size = p->size);
        pthread_mutex_unlock(&later_mu);
        if (r) {
            __atomic_add_fetch(&later.answered, 1, __ATOMIC_RELAXED);
            return r;
        }
    }
    return __real_mesa_cache_db_multipart_read_entry(cache, key, size);
}
/* and void mesa_cache_db_multipart_close(struct mesa_cache_db_multipart *): the write under way ends first, and what waits for a
   cache that is closed goes with it */
void __real_mesa_cache_db_multipart_close(void *cache);
void __wrap_mesa_cache_db_multipart_close(void *cache) {
    struct put *gone = NULL;
    pthread_mutex_lock(&write_mu);
    pthread_mutex_lock(&later_mu);
    for (struct put *p = later.first, *next; p; p = next) {
        next = p->next;
        if (p->cache == cache) take_out(p), p->next = gone, gone = p;
    }
    pthread_mutex_unlock(&later_mu);
    pthread_mutex_unlock(&write_mu);
    while (gone) {
        struct put *const p = gone;
        gone = p->next;
        free(p);
    }
    __real_mesa_cache_db_multipart_close(cache);
}
#endif /* __PROSPERO__ || HOOKSHOT_PS5_HOST_MODEL */
