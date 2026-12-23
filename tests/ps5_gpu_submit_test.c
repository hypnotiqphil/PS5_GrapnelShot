/* host/posix/ps5_gpu_submit.c with stand-ins for the console's two calls (tests/test_ps5_gpu_submit.py). The case is argv[1]. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <unistd.h>
#include "../host/posix/ps5_gpu_submit.c"

#define MOST 100000
static struct { char kind; uint64_t tag; pthread_t by; } event[MOST];   /* 'S' a submit made, 'K' a suspend point */
static int events;
static pthread_mutex_t ev_lock = PTHREAD_MUTEX_INITIALIZER;
static uint64_t handed, made;   /* (by the producers; by the stand-in) */
static int sleep_us, refuse_at = -1;

static void note(char kind, uint64_t tag) {
    pthread_mutex_lock(&ev_lock);
    assert(events < MOST);
    event[events].kind = kind, event[events].tag = tag, event[events].by = pthread_self();
    events++;
    pthread_mutex_unlock(&ev_lock);
}
int32_t __real_sceAgcDriverSubmitDcb(const struct ps5_dcb *d) {
    const uint64_t n = __atomic_add_fetch(&made, 1, __ATOMIC_SEQ_CST);
    /* (never further behind what was handed over than the ring holds: one more may be in a producer's hand) */
    assert(__atomic_load_n(&handed, __ATOMIC_SEQ_CST) <= n + ROOM + 8);
    if (sleep_us) usleep((useconds_t)(n % 7 ? sleep_us : 3 * sleep_us));
    assert(d->dwords == (uint32_t)(uintptr_t)d->words + 1 && d->flags == 0);   /* (the record came through whole) */
    note('S', (uint64_t)(uintptr_t)d->words);
    return (int)n == refuse_at ? 0x1234 : 0;
}
int32_t __real_sceAgcSuspendPoint(void) {
    note('K', 0);
    return 0;
}
void hos_ps5_trail(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
}

static int32_t hand(uint64_t tag) {
    const struct ps5_dcb d = {(const uint32_t *)(uintptr_t)tag, (uint32_t)tag + 1, 0};
    const int32_t r = __wrap_sceAgcDriverSubmitDcb(&d);
    if (!r) __atomic_add_fetch(&handed, 1, __ATOMIC_SEQ_CST);
    return r;
}
static int count(char kind) {
    pthread_mutex_lock(&ev_lock);
    int n = 0;
    for (int i = 0; i < events; i++) n += event[i].kind == kind;
    pthread_mutex_unlock(&ev_lock);
    return n;
}
static void settle(int submits) {   /* (all made, and a suspend point after the last) */
    for (int i = 0; i < 2000; i++) {
        pthread_mutex_lock(&ev_lock);
        const int done = events && event[events - 1].kind == 'K';
        pthread_mutex_unlock(&ev_lock);
        if (done && count('S') == submits) return;
        usleep(1000);
    }
    assert(!"the submit thread did not finish");
}
/* never more than KICK_EVERY submits without a suspend point, and one after the last */
static void check_kicks(void) {
    int run = 0;
    for (int i = 0; i < events; i++) {
        run = event[i].kind == 'S' ? run + 1 : 0;
        assert(run <= KICK_EVERY);
    }
    assert(event[events - 1].kind == 'K');
}

enum { PRODUCERS = 3, EACH = 700 };
static void *producer(void *p) {
    const uint64_t who = (uint64_t)(uintptr_t)p;
    for (uint64_t i = 0; i < EACH; i++) {
        assert(!hand(who << 24 | i << 4));
        assert(!__wrap_sceAgcSuspendPoint());   /* (the driver's: swallowed) */
        if (i % 97 == 0) usleep(300);
    }
    return NULL;
}

int main(int argc, char **argv) {
    const char *t = argc > 1 ? argv[1] : "order";
    if (!strcmp(t, "off")) {
        assert(!hand(16));
        assert(count('S') == 1 && pthread_equal(event[0].by, pthread_self()));   /* (made by the caller, at once) */
        assert(!__wrap_sceAgcSuspendPoint() && count('K') == 1);
        puts("off: the driver's own calls");
        return 0;
    }
    if (!strcmp(t, "order") || !strcmp(t, "room")) {
        sleep_us = !strcmp(t, "room") ? 400 : 20;
        pthread_t p[PRODUCERS];
        for (int i = 0; i < PRODUCERS; i++) assert(!pthread_create(&p[i], NULL, producer, (void *)(uintptr_t)(i + 1)));
        for (int i = 0; i < PRODUCERS; i++) pthread_join(p[i], NULL);
        settle(PRODUCERS * EACH);
        uint64_t next[PRODUCERS + 1] = {0};
        for (int i = 0; i < events; i++) {
            if (event[i].kind != 'S') continue;
            assert(!pthread_equal(event[i].by, p[0]) && !pthread_equal(event[i].by, p[1]) && !pthread_equal(event[i].by, p[2]));
            const uint64_t who = event[i].tag >> 24, at = (event[i].tag >> 4) & 0xfffff;
            assert(who >= 1 && who <= PRODUCERS && at == next[who]);   /* (each producer's in its order, none lost) */
            next[who]++;
        }
        check_kicks();
        const int kicks = count('K');
        printf("%s: %d submits in order, %d suspend points, at most %u waiting\n", t, PRODUCERS * EACH, kicks, st.deepest);
        assert(st.deepest <= ROOM);
        if (!strcmp(t, "room")) assert(st.wait_ns > 0 && kicks < PRODUCERS * EACH);   /* (waited for room; coalesced) */
        return 0;
    }
    if (!strcmp(t, "one")) {   /* (a lone submit gets its suspend point at once) */
        for (uint64_t i = 0; i < 20; i++) {
            assert(!hand((i + 1) << 4));
            settle((int)i + 1);
        }
        assert(count('K') == 20);
        check_kicks();
        puts("one: each lone submit had its suspend point");
        return 0;
    }
    if (!strcmp(t, "refused")) {
        refuse_at = 3;
        for (uint64_t i = 0; i < 3; i++) assert(!hand((i + 1) << 4));
        settle(3);
        assert(hand(4 << 4) == 0x1234);   /* (told at the next one, which is not handed over) */
        assert(count('S') == 3);
        assert(!hand(5 << 4));
        settle(4);
        assert(event[events - 2].tag == 5 << 4);
        puts("refused: told at the next submit");
        return 0;
    }
    return 2;
}
