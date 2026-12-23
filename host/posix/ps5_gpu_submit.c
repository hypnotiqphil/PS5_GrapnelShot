/* (Grapnel Shot Next, 23/12/2026) The driver's submits and suspend points on a thread of their own, on the console.

   PS5 RADV hands each command buffer to the system with sceAgcDriverSubmitDcb, from whoever submits, and then has a thread
   call sceAgcSuspendPoint, without which the console starts a submission up to a refresh late (ps5platform/agc.h). With
   the GPU busy the two calls held each other up: in Castle Town about 8 ms of submits and 10 ms of suspend points a frame,
   and the render thread stood in its present's one submit for 6 ms (udp-log-20261223-1307.txt). Mesa's own submit thread
   cannot be had: the driver runs Mesa's emulated timelines, where MESA_VK_ENABLE_SUBMIT_THREAD is never read.

   Here both calls are made by one thread, in the order the driver made them. The wrapper of the submit copies the call's
   16 bytes and returns; the thread submits, and makes the suspend point when nothing more waits, or every fourth submit of
   a run of them. The driver's own suspend points do nothing then. The driver's memory for a submission stays its own until
   the GPU has run it (it waits for the number the GPU writes there), so it is still there when the thread gets to it.

   HOOKSHOT_PS5_SUBMIT_THREAD=0: the driver's calls as it makes them. Linked with --wrap=sceAgcDriverSubmitDcb and
   --wrap=sceAgcSuspendPoint (builder/crates/build-compile/src/ps5.rs). tests/test_ps5_gpu_submit.py. */
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef __PROSPERO__
#include <pthread_np.h>
#include <sys/cpuset.h>
#include <ps5platform/libc.h>   /* ps5_pthread_setaffinity_np */
extern volatile uint64_t hos_ps5_replay_cpus;   /* host/posix/win32_posix.c: the render thread's core, once it has taken it */
uint64_t hos_ps5_title_cpus(void);              /* host/hos_thread.c */
void hos_ps5_tls_thread_starts(void);           /* host/posix/ps5_tls.c: a host thread's first act */
#endif
void hos_ps5_trail(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* sceAgcDriverSubmitDcb's argument as the driver builds it (the PS5 winsys's radv_ps5_submit) */
struct ps5_dcb {
    const uint32_t *words;
    uint32_t dwords, flags;
};
_Static_assert(sizeof(struct ps5_dcb) == 16, "the driver's record is 16 bytes");

int32_t __real_sceAgcDriverSubmitDcb(const struct ps5_dcb *dcb);
int32_t __real_sceAgcSuspendPoint(void);
int32_t __wrap_sceAgcDriverSubmitDcb(const struct ps5_dcb *dcb);
int32_t __wrap_sceAgcSuspendPoint(void);

enum { ROOM = 64, KICK_EVERY = 4 };

static struct ps5_dcb ring[ROOM];
static uint64_t queued, sent;   /* (submissions handed over, and made; under lock) */
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t work = PTHREAD_COND_INITIALIZER, room = PTHREAD_COND_INITIALIZER;
static pthread_once_t once = PTHREAD_ONCE_INIT;
static int state;        /* 0 not started, 1 the thread, -1 the driver's own calls */
static int32_t failed;   /* (a submit the system refused: told to the driver at its next one; under lock) */
/* what happened since the last line (under lock) */
static struct {
    uint64_t submits, kicks, refused;
    int64_t submit_ns, kick_ns, wait_ns;
    unsigned deepest;
} st;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}

/* off the render thread's one core: it is pinned there, and a thread made on it starts there */
static void place(void) {
#ifdef __PROSPERO__
    static int placed;
    if (placed) return;
    const uint64_t replay = __atomic_load_n(&hos_ps5_replay_cpus, __ATOMIC_ACQUIRE);
    if (!replay) return;
    placed = 1;
    const uint64_t want = hos_ps5_title_cpus() & ~replay;
    if (!want) return;
    cpuset_t w;
    CPU_ZERO(&w);
    for (int i = 0; i < 64; i++)
        if (want >> i & 1) CPU_SET(i, &w);
    const int r = ps5_pthread_setaffinity_np(pthread_self(), sizeof w, &w);
    hos_ps5_trail("ps5: gpu submits: their thread %s CPUs %#llx (the render thread's are %#llx)", r ? "NOT moved to" : "moved to",
                  (unsigned long long)want, (unsigned long long)replay);
#endif
}

static void *submit_main(void *unused) {
    (void)unused;
#ifdef __PROSPERO__
    hos_ps5_tls_thread_starts();
#endif
    unsigned unkicked = 0;
    int64_t said_at = now_ns();
    pthread_mutex_lock(&lock);
    for (;;) {
        while (sent == queued) pthread_cond_wait(&work, &lock);
        const struct ps5_dcb d = ring[sent % ROOM];
        pthread_mutex_unlock(&lock);
        place();
        const int64_t t0 = now_ns();
        const int32_t r = __real_sceAgcDriverSubmitDcb(&d);
        const int64_t t1 = now_ns();
        static unsigned told;
        if (r && told++ < 8) hos_ps5_trail("ps5: gpu submits: a submit was REFUSED: %#x", (unsigned)r);
        pthread_mutex_lock(&lock);
        sent++;
        st.submits++, st.submit_ns += t1 - t0;
        if (r) {
            st.refused++;
            if (!failed) failed = r;
        }
        pthread_cond_broadcast(&room);
        if (++unkicked < KICK_EVERY && sent != queued) continue;   /* (more waits: one suspend point for the run) */
        unkicked = 0;
        pthread_mutex_unlock(&lock);
        const int64_t k0 = now_ns();
        const int32_t k = __real_sceAgcSuspendPoint();
        const int64_t k1 = now_ns();
        static unsigned kick_told;
        if (k && kick_told++ < 8) hos_ps5_trail("ps5: gpu submits: sceAgcSuspendPoint failed: %#x", (unsigned)k);
        pthread_mutex_lock(&lock);
        st.kicks++, st.kick_ns += k1 - k0;
        if (k1 - said_at >= 10000000000ll) {
            const double s = (double)(k1 - said_at) / 1e9;
            said_at = k1;
            const uint64_t submits = st.submits, kicks = st.kicks, refused = st.refused;
            const double in_submit = (double)st.submit_ns / 1e6, in_kick = (double)st.kick_ns / 1e6, waited = (double)st.wait_ns / 1e6;
            const unsigned deepest = st.deepest;
            memset(&st, 0, sizeof st);
            pthread_mutex_unlock(&lock);
            hos_ps5_trail("ps5: gpu submit thread (%.1f s): %llu submits %.1f ms, %llu suspend points %.1f ms; callers waited %.1f ms "
                          "for room, at most %u waiting; %llu refused", s, (unsigned long long)submits, in_submit,
                          (unsigned long long)kicks, in_kick, waited, deepest, (unsigned long long)refused);
            pthread_mutex_lock(&lock);
        }
    }
    return NULL;
}

static void start(void) {
    const char *e = getenv("HOOKSHOT_PS5_SUBMIT_THREAD");
    int s = -1;
    pthread_t t;
    int err = 0;
    if (e && *e && atoi(e) == 0) {
        hos_ps5_trail("ps5: gpu submits: the driver's own calls (HOOKSHOT_PS5_SUBMIT_THREAD=0)");
    } else if ((err = pthread_create(&t, NULL, submit_main, NULL)) != 0) {
        hos_ps5_trail("ps5: gpu submits: no thread (%s): the driver's own calls", strerror(err));
    } else {
        pthread_detach(t);
        s = 1;
        hos_ps5_trail("ps5: gpu submits: made by a thread of their own, with their suspend points (HOOKSHOT_PS5_SUBMIT_THREAD)");
    }
    __atomic_store_n(&state, s, __ATOMIC_RELEASE);
}

int32_t __wrap_sceAgcDriverSubmitDcb(const struct ps5_dcb *dcb) {
    pthread_once(&once, start);
    if (__atomic_load_n(&state, __ATOMIC_ACQUIRE) != 1) return __real_sceAgcDriverSubmitDcb(dcb);
    pthread_mutex_lock(&lock);
    const int32_t refused = failed;
    if (refused) {   /* (an earlier one the system refused: this one is not handed over, the driver is told) */
        failed = 0;
        pthread_mutex_unlock(&lock);
        return refused;
    }
    if (queued - sent >= ROOM) {
        const int64_t t0 = now_ns();
        while (queued - sent >= ROOM) pthread_cond_wait(&room, &lock);
        st.wait_ns += now_ns() - t0;
    }
    ring[queued % ROOM] = *dcb;
    queued++;
    if (queued - sent > st.deepest) st.deepest = (unsigned)(queued - sent);
    pthread_cond_signal(&work);
    pthread_mutex_unlock(&lock);
    return 0;
}

int32_t __wrap_sceAgcSuspendPoint(void) {
    /* (the driver's, after each submit: the submit thread makes its own after it has made them) */
    if (__atomic_load_n(&state, __ATOMIC_ACQUIRE) == 1) return 0;
    return __real_sceAgcSuspendPoint();
}
