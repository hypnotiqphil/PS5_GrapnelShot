/* (tests/test_ps5_shader_cache.py) host/posix/ps5_shader_cache.c in front of a stand-in for Mesa's cache: parts with a lock each,
   whose writes hold it for as long as the console's disk takes. What is put in it is written later, found meanwhile, and no look
   waits for a write. argv[1]: "later", "at-once" (HOOKSHOT_PS5_CACHE_LATER=0) or "many" (threads at once, for the sanitizer). */
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "ps5_shader_cache_fake.h"

void hos_ps5_trail(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    vprintf(fmt, a);
    va_end(a);
    putchar('\n');
}
static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
static void key_of(uint8_t *k, unsigned i) {
    memset(k, 0, 32);
    k[0] = (uint8_t)(i % 7);   /* (many share the first byte) */
    memcpy(k + 4, &i, 4);
    memcpy(k + 28, &i, 4);   /* (all 32 bytes are the key: one kept shorter would be another's) */
}
static size_t blob_of(uint8_t *b, unsigned i) {
    const size_t n = 100 + i * 13 % 900;
    for (size_t j = 0; j < n; j++) b[j] = (uint8_t)(i * 31 + j);
    return n;
}
static int put(struct multipart *c, unsigned i) {
    uint8_t k[32], b[1000];
    const size_t n = blob_of(b, i);
    key_of(k, i);
    const int r = mesa_cache_db_multipart_entry_write(c, k, b, n);
    memset(b, 0xdd, sizeof b);   /* (the driver frees its own at once) */
    return r;
}
/* 1 found and its own bytes, 0 not found */
static int get(struct multipart *c, unsigned i) {
    uint8_t k[32], b[1000];
    size_t got = 0;
    const size_t n = blob_of(b, i);
    key_of(k, i);
    uint8_t *r = mesa_cache_db_multipart_read_entry(c, k, &got);
    if (!r) return 0;
    assert(got == n && !memcmp(r, b, n));
    free(r);
    return 1;
}
#define LEAST(what, x, most) do { const double t_ = now(); x; const double d_ = now() - t_; \
    printf("%-52s %.1f ms\n", what, d_ * 1e3); assert(d_ < (most)); } while (0)

static struct multipart cache;
static void *hammer(void *p) {
    const unsigned me = (unsigned)(uintptr_t)p;
    for (unsigned i = 0; i < 300; i++) {
        const unsigned mine = me * 1000 + i;
        assert(!get(&cache, mine));
        assert(put(&cache, mine));
        assert(put(&cache, mine));                /* (twice: once is enough) */
        if (!get(&cache, mine)) assert(fake_busy_seen());   /* (missed only for a part being written) */
        if (i % 50 == 0) usleep(1000);
    }
    return NULL;
}

int main(int argc, char **argv) {
    const char *how = argc > 1 ? argv[1] : "later";
    fake_open(&cache);
    if (!strcmp(how, "at-once")) {
        fake_disk_ms = 100;
        const double t = now();
        assert(put(&cache, 1));
        assert(now() - t >= 0.1 && fake_written == 1 && get(&cache, 1));
        puts("shader cache (at once): ok");
        return 0;
    }
    if (!strcmp(how, "many")) {
        fake_disk_ms = 0;
        pthread_t t[4];
        for (uintptr_t i = 0; i < 4; i++) pthread_create(&t[i], NULL, hammer, (void *)(i + 1));
        for (int i = 0; i < 4; i++) pthread_join(t[i], NULL);
        for (double end = now() + 20; fake_written < 1200 && now() < end;) usleep(20000);
        /* (one handed over again after it was written comes to the cache twice: Mesa's own write passes over it, as the stand-in's) */
        printf("%d written, %d more were there already\n", (int)fake_written, (int)fake_twice);
        assert(fake_written >= 1200 && fake_most_at_once == 1);
        for (unsigned m = 1; m <= 4; m++)
            for (unsigned i = 0; i < 300; i++) assert(get(&cache, m * 1000 + i));
        puts("shader cache (many threads): ok");
        return 0;
    }
    fake_disk_ms = 400;
    LEAST("three handed over", assert(put(&cache, 1) && put(&cache, 2) && put(&cache, 3)), 0.05);
    LEAST("found while they wait, their own bytes", assert(get(&cache, 1) && get(&cache, 2) && get(&cache, 3)), 0.05);
    LEAST("one that is nowhere", assert(!get(&cache, 99)), 0.05);
    /* looks go on: nothing is written */
    for (int i = 0; i < 14; i++) assert(get(&cache, 2)), usleep(100000);
    assert(fake_written == 0 && !fake_writing);
    /* a second without one: written, one at a time; a look meanwhile stops at nothing */
    for (double end = now() + 3; !fake_writing && now() < end;) usleep(1000);
    assert(fake_writing);
    LEAST("the one being written", assert(get(&cache, 1)), 0.05);
    LEAST("one in another part", assert(get(&cache, FAKE_OLD)), 0.05);
    LEAST("one that is nowhere, while one is written", assert(!get(&cache, 99)), 0.05);
    assert(fake_writing);
    LEAST("one more handed over, while one is written", assert(put(&cache, 4)), 0.05);
    for (double end = now() + 12; fake_written < 4 && now() < end;) usleep(10000);
    usleep(50000);
    assert(fake_written == 4 && fake_most_at_once == 1);
    for (unsigned i = 1; i <= 4; i++) assert(get(&cache, i));
    assert(fake_found >= 4);   /* (from the parts now) */
    /* much waits: written though looks go on */
    const int before = fake_written;
    fake_disk_ms = 5;
    for (unsigned i = 100; i < 100 + TEST_MANY; i++) assert(put(&cache, i));
    for (double end = now() + 5; fake_written < before + 8 && now() < end;) assert(get(&cache, 2)), usleep(5000);
    assert(fake_written >= before + 8);
    /* more than may wait: written on the caller's thread, none lost */
    for (unsigned i = 100; i < 100 + TEST_MANY; i++) assert(get(&cache, i) || fake_busy_seen());
    /* closed: the write under way is over, what waits goes, nothing touches the cache after */
    fake_disk_ms = 100;
    for (unsigned i = 900; i < 910; i++) assert(put(&cache, i));
    mesa_cache_db_multipart_close(&cache);
    assert(fake_closed && !fake_writing);
    const int then = fake_written;
    usleep(1500000);
    assert(fake_written == then);
    puts("shader cache (later): ok");
    return 0;
}
