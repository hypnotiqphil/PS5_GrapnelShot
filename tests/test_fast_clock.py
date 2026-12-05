"""(grapnel) HOS_PS5_FAST_CLOCK: clock_gettime's monotonic clocks on the time stamp counter (host/posix/fast_clock.h, from
heydemoura's #101 by way of PS5 Longshot Plus).

Compiles fast_clock.h and runs its clock against a system clock of its own: started a few parts per million off the system's
rate (as lot 62's measured rate can be), tuned every 5 s for two simulated hours. It must never go back, within a tune or
across one; come within 20 us of the system's clock in the first minute and stay there; take back a 3 ms jump of the system's
clock at no more than 500 ppm; read -1 (the system's) before its start and once stopped; and a reader racing the tune always
reads one clock or the other, not a mix. Then reads the code for where it is used: the console link's --wrap=clock_gettime,
the wrapper's three monotonic clocks and the system's for the rest, the tune's pair from __real_clock_gettime, the start after
lot 62's clock and HOS_PS5_FAST_CLOCK=0 off, the tune every 5 s on the memory watch, the settings file's line. No console.

    python -I -B tests/test_fast_clock.py [--cc cc]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = []   # (the system C compiler: cc)

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include "fast_clock.h"
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)

static const double HZ = 3.2e9;
static double sys_ppm = 4.0;      /* the system's clock against the counter's nominal rate */
static int64_t sys_jump;          /* a step of the system's clock (ns) */
static int64_t sys_at(uint64_t t) { return 1000000000LL + (int64_t)((double)t / HZ * 1e9 * (1.0 + sys_ppm * 1e-6)) + sys_jump; }

static FastClock clk;
static volatile int stop;
static volatile uint64_t cur_t;   /* (the counter now, as the main thread has it) */
static void *reader(void *p) {
    (void)p;
    while (!stop) {   /* (a torn read, one word of the tune's and two of the clock before it, would be far off) */
        const uint64_t t = __atomic_load_n(&cur_t, __ATOMIC_ACQUIRE);
        const int64_t v = fast_clock_read(&clk, t), at = sys_at(t);
        const int64_t later = sys_at(__atomic_load_n(&cur_t, __ATOMIC_ACQUIRE));
        /* (its t can be behind a tune the main thread made since: the clock then reads the tune's instant, a time between the
           read's t and its return, as a read preempted between its rdtsc and its words would on the console) */
        CHECK(v > at - 10000000LL && v < later + 10000000LL);
    }
    return NULL;
}

int main(void) {
    CHECK(fast_clock_read(&clk, 123) == -1);                              /* not started: the system's */
    const uint64_t t0 = (uint64_t)(0.2 * HZ);
    const uint64_t mult = (uint64_t)(1e9 / HZ * 4294967296.0);           /* the nominal rate: 4 ppm off the system's */
    fast_clock_start(&clk, t0, sys_at(t0), mult);
    cur_t = t0;
    CHECK(fast_clock_read(&clk, t0) == sys_at(t0));
    CHECK(fast_clock_read(&clk, t0 - 50) == sys_at(t0));                  /* another core a little behind: the start */
    pthread_t th;
    pthread_create(&th, NULL, reader, NULL);
    const uint64_t step = (uint64_t)(5.0 * HZ), probe = step / 64;
    int64_t prev = fast_clock_read(&clk, t0), worst_late = 0;
    for (int i = 1; i <= 1440; i++) {                                     /* two hours of tunes */
        const uint64_t base = t0 + (uint64_t)(i - 1) * step;
        for (uint64_t t = base; t < base + step; t += probe) {
            __atomic_store_n(&cur_t, t, __ATOMIC_RELEASE);
            const int64_t v = fast_clock_read(&clk, t);
            CHECK(v >= prev);                                             /* never back */
            prev = v;
        }
        const uint64_t t = base + step;
        __atomic_store_n(&cur_t, t, __ATOMIC_RELEASE);
        if (i == 720) sys_jump = 3000000;                                 /* the system's clock steps 3 ms on */
        const int64_t before = fast_clock_read(&clk, t);
        double ppm = 0;
        const int64_t ahead = fast_clock_tune(&clk, t, sys_at(t), &ppm);
        CHECK(ahead == before - sys_at(t));
        CHECK(fast_clock_read(&clk, t) == before);                        /* a tune goes on from the clock's own value */
        const double r = (double)clk.mult / (double)mult;
        CHECK(r > 1.0 - 600e-6 && r < 1.0 + 600e-6);                      /* at most 500 ppm of slew, on the measured rate */
        if (i >= 12 && i < 720) {                                         /* from the first minute */
            if (llabs(ahead) > worst_late) worst_late = llabs(ahead);
            CHECK(llabs(ahead) < 20000);
        }
        if (i == 720) CHECK(ahead < -2900000 && ahead > -3100000);       /* the jump, seen */
        if (i == 721) CHECK(ahead < -400000 && ahead > -600000);          /* taken back at 500 ppm: 2.5 ms a tune */
        if (i >= 740) CHECK(llabs(ahead) < 20000);
    }
    stop = 1;
    pthread_join(th, NULL);
    fast_clock_set(&clk, clk.tsc0, clk.ns0, clk.mult, 0);
    CHECK(fast_clock_read(&clk, t0 + 10) == -1);                          /* stopped: the system's */
    printf("ok: worst %.1f us off in the first hour\n", worst_late / 1000.0);
    return 0;
}
'''


def code_checks():
    tool = (ROOT / "nx2" / "toolchain_ps5.py").read_text(encoding="utf-8")
    assert '"--wrap=clock_gettime"' in tool, "the console link does not wrap clock_gettime"
    plat = (ROOT / "host" / "posix" / "ps5_platform.c").read_text(encoding="utf-8")
    w = plat[plat.index("int __wrap_clock_gettime(clockid_t id, struct timespec *ts) {"):]
    w = w[:w.index("\n}\n")]
    assert "id == CLOCK_MONOTONIC" in w and "return __real_clock_gettime(id, ts);" in w
    assert "fast_clock_read(&fast_clock, __builtin_ia32_rdtsc())" in w
    pair = plat[plat.index("static void fast_clock_pair("):]
    pair = pair[:pair.index("\n}\n")]
    assert "__real_clock_gettime(CLOCK_MONOTONIC, &t)" in pair, "the tune's pair reads the wrapped clock"
    start = plat[plat.index("void hos_ps5_fast_clock_start("):]
    start = start[:start.index("\n}\n")]
    assert 'getenv("HOS_PS5_FAST_CLOCK")' in start and "e[0] == '0'" in start and "hos_tsc_qpc" in start
    main = (ROOT / "host" / "hos_main.c").read_text(encoding="utf-8")
    assert main.index("hos_ps5_tsc_clock_start(clock_line") < main.index("hos_ps5_fast_clock_start(clock_line"), \
        "the counter's clock starts after clock_gettime's"
    thread = (ROOT / "host" / "hos_thread.c").read_text(encoding="utf-8")
    watch = thread[thread.index("static DWORD WINAPI memory_watch_main(void *p) {"):]
    watch = watch[:watch.index("\n}\n")]
    assert "hos_ps5_fast_clock_tune();" in watch and "5000000000LL" in watch
    for env in (ROOT / "ps5" / "hookshot_env.default.txt", ROOT / "scripts" / "grapnel-builder" / "data" / "hookshot_env.txt"):
        assert "HOS_PS5_FAST_CLOCK=1" in env.read_text(encoding="utf-8"), env.name + " lacks HOS_PS5_FAST_CLOCK=1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="cc")
    a = ap.parse_args()
    code_checks()
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / "t.c", Path(d) / "t"
        c.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([a.cc, "-std=gnu11", "-O2", "-Wall", "-Werror", "-I", str(ROOT / "host" / "posix"), str(c), "-o", str(exe),
                        "-lpthread", "-lm"], check=True)
        subprocess.run([str(exe)], check=True)
    print("PASS: the counter's clock never goes back, keeps to the system's within 20 us, and the console uses it for every caller")


if __name__ == "__main__":
    main()
