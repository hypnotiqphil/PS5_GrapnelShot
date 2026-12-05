/* (grapnel, from heydemoura's #101 by way of PS5 Longshot Plus) HOS_PS5_FAST_CLOCK: clock_gettime's monotonic clocks read from
   the time stamp counter for the whole title, not by a system call.

   On the console a clock_gettime is a system call (0.886 us a read here: host/posix/tsc_clock.h; ~3.4 us on a PS5 Pro in
   heydemoura's measures). Lot 59 (gpu/vk/cheap_clock.h) and lot 62 (tsc_clock.h) moved the renderer's own timers and
   QueryPerformanceCounter to the counter; what was left on the system call is everything else that reads the clock: the
   renderer's ~250 std::chrono::steady_clock::now sites (four a skinned draw in vk_temporal.cpp's timing alone) and RADV's
   os_time_get_nano under vkGetQueryPoolResults, once a query read. In heydemoura's Kokiri Forest measures the replay thread
   spent 23% of its busy time in those two, and the replay went from 31.9 to 28 ms a frame with the counter.

   How (nx2/toolchain_ps5.py): the eboot's link wraps clock_gettime (--wrap=clock_gettime), so every call the linked code
   makes (host/, the renderer, RADV, libc++'s steady_clock) comes to __wrap_clock_gettime (host/posix/ps5_platform.c); the
   system's is __real_clock_gettime. heydemoura's defines clock_gettime in the executable and keeps it local in the link's
   map; a wrap needs no map, and the name stays the system's import.

   The clock: CLOCK_MONOTONIC's own time, from the counter. It starts at the settings (host/hos_main.c, stage 4), from lot 62's
   QueryPerformanceCounter clock (its rate measured against CLOCK_MONOTONIC from the eboot's first code, ~0.2 s: a few parts
   per million off), and before that, or off, every read is the system's. A rate a few ppm off drifts some ms an hour from
   the system's clock, which the waits handed an absolute CLOCK_MONOTONIC deadline (RADV's, the platform's) are measured on:
   so the memory watch (host/hos_thread.c, every 5 s) tunes it, fast_clock_tune below: the rate from the start's pair to a
   pair taken now (a baseline that grows, so an error that shrinks), and what the two clocks differ by now taken back over
   the next 5 s (at most 500 ppm of the rate: 2.5 ms each 5 s). The clock only ever goes on from where it is (each tune
   starts at the clock's own value then, with a rate that is never 0), so it never goes back.

   One writer (the tune, on the memory watch's thread), readers anywhere: a sequence count, odd while it writes. */
#ifndef GRAPNEL_FAST_CLOCK_H
#define GRAPNEL_FAST_CLOCK_H
#include <stdint.h>

typedef struct {
    volatile uint32_t seq;               /* (odd: being written) */
    volatile uint64_t tsc0, mult;        /* (ns = ns0 + (tsc - tsc0) * mult >> 32) */
    volatile int64_t ns0;
    volatile int on;                     /* (1: the reads are the counter's) */
    /* (the tune's, its thread alone) the start's pair, for the rate's baseline */
    uint64_t base_tsc;
    int64_t base_ns;
    uint64_t tunes;
} FastClock;

/* the clock's ns at the counter's t, from a copy of its three words: never before tsc0 (another core's read a few cycles
   behind is tsc0) */
static inline int64_t fast_clock_at(uint64_t tsc0, int64_t ns0, uint64_t mult, uint64_t t) {
    const int64_t d = (int64_t)(t - tsc0);
    return ns0 + (int64_t)(((unsigned __int128)(uint64_t)(d > 0 ? d : 0) * mult) >> 32);
}

/* The time at the counter's t, or -1 when the counter's clock is not on (the caller reads the system's) */
static inline int64_t fast_clock_read(const FastClock *c, uint64_t t) {
    for (;;) {
        const uint32_t s = __atomic_load_n(&c->seq, __ATOMIC_ACQUIRE);
        if (s & 1) continue;
        if (!__atomic_load_n(&c->on, __ATOMIC_RELAXED)) return -1;
        const uint64_t tsc0 = __atomic_load_n(&c->tsc0, __ATOMIC_RELAXED), mult = __atomic_load_n(&c->mult, __ATOMIC_RELAXED);
        const int64_t ns0 = __atomic_load_n(&c->ns0, __ATOMIC_RELAXED);
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (__atomic_load_n(&c->seq, __ATOMIC_RELAXED) == s) return fast_clock_at(tsc0, ns0, mult, t);
    }
}

static inline void fast_clock_set(FastClock *c, uint64_t tsc0, int64_t ns0, uint64_t mult, int on) {
    const uint32_t s = c->seq;
    __atomic_store_n(&c->seq, s + 1, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(&c->tsc0, tsc0, __ATOMIC_RELAXED);
    __atomic_store_n(&c->ns0, ns0, __ATOMIC_RELAXED);
    __atomic_store_n(&c->mult, mult, __ATOMIC_RELAXED);
    __atomic_store_n(&c->on, on, __ATOMIC_RELAXED);
    __atomic_store_n(&c->seq, s + 2, __ATOMIC_RELEASE);
}

/* The start: at the counter's tsc0 the system's clock read ns0, mult the rate (ns a tick, * 2^32); base: that pair */
static inline void fast_clock_start(FastClock *c, uint64_t tsc0, int64_t ns0, uint64_t mult) {
    c->base_tsc = tsc0, c->base_ns = ns0, c->tunes = 0;
    fast_clock_set(c, tsc0, ns0, mult, mult != 0);
}

#define FAST_CLOCK_SLEW_NS 5000000000LL   /* (the difference taken back over the next 5 s) */
#define FAST_CLOCK_SLEW_MAX_PPM 500

/* A tune: at the counter's t the system's clock read sys_ns. The clock goes on from its own value at t, at the rate from the
   start's pair to this one, corrected to take back what it is ahead (or behind) of the system's over the next 5 s. Returns
   what it was ahead by (ns: < 0 behind); *ppm_out: the new rate against the start's, in ppm */
static inline int64_t fast_clock_tune(FastClock *c, uint64_t t, int64_t sys_ns, double *ppm_out) {
    if (!c->on) return 0;
    const uint64_t tsc0 = c->tsc0, mult0 = c->mult;
    const int64_t ns0 = c->ns0;
    const int64_t mine = fast_clock_at(tsc0, ns0, mult0, t), ahead = mine - sys_ns;
    double rate = (double)mult0;   /* (ns a tick * 2^32) */
    if (t > c->base_tsc && sys_ns > c->base_ns)
        rate = (double)(sys_ns - c->base_ns) * 4294967296.0 / (double)(t - c->base_tsc);
    const double first = rate;
    double k = 1.0 - (double)ahead / (double)FAST_CLOCK_SLEW_NS;
    const double lim = FAST_CLOCK_SLEW_MAX_PPM * 1e-6;
    if (k < 1.0 - lim) k = 1.0 - lim;
    if (k > 1.0 + lim) k = 1.0 + lim;
    rate *= k;
    if (!(rate >= 1.0)) rate = (double)mult0;   /* (never 0, never what a bad pair says) */
    if (ppm_out) *ppm_out = (first / (double)mult0 - 1.0) * 1e6;
    c->tunes++;
    fast_clock_set(c, t, mine, (uint64_t)(rate + 0.5), 1);
    return ahead;
}

#endif
