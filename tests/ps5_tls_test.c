/* test_ps5_tls.py's: host/posix/ps5_tls.c on a PC, whose thread_locals are emulated too for this (-femulated-tls), as the console's build has them */
#define _GNU_SOURCE
#include "../host/posix/ps5_tls.c"
#include <sched.h>
#include <stdalign.h>
#include <time.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
void *__real_malloc(size_t n);
void *__real_calloc(size_t n, size_t s);
void *__real_realloc(void *p, size_t n);
void __real_free(void *p);
static long held;   /* (what the file has from the heap; the table pool among it, which never shrinks) */
void *__wrap_malloc(size_t n) { COUNT(held, 1); return __real_malloc(n); }
void *__wrap_calloc(size_t n, size_t s) { COUNT(held, 1); return __real_calloc(n, s); }
void *__wrap_realloc(void *p, size_t n) { if (!p) COUNT(held, 1); return __real_realloc(p, n); }
void __wrap_free(void *p) { if (p) COUNT(held, -1); __real_free(p); }

typedef struct { char text[100]; int n; } Big;
#ifdef BY_HAND   /* (gcc: it has the sanitizers here, and no -femulated-tls. What clang makes of the thread_locals below) */
#define OWN(type, name) (*(type *)__emutls_get_address(&c_##name))
static int i_forty = 42;
static Big i_big = {"a thread's own", 7};
static uint8_t i_one_byte = 9;
static Control c_zero = {sizeof(int), alignof(int), {0}, NULL}, c_forty = {sizeof(int), alignof(int), {0}, &i_forty};
static Control c_big = {sizeof(Big), alignof(Big), {0}, &i_big}, c_line64 = {64, 64, {0}, NULL}, c_one_byte = {1, 1, {0}, &i_one_byte};
#define zero OWN(int, zero)
#define forty OWN(int, forty)
#define big OWN(Big, big)
#define line64 ((char *)__emutls_get_address(&c_line64))
#define one_byte OWN(uint8_t, one_byte)
#define V(n) static int i_v##n = 100 + n; static Control c_v##n = {sizeof(int), alignof(int), {0}, &i_v##n};
#define VAL(n) OWN(int, v##n)
#else
static __thread int zero;
static __thread int forty = 42;
static __thread Big big = {"a thread's own", 7};
static __thread alignas(64) char line64[64];
static __thread uint8_t one_byte = 9;
#define V(n) static __thread int v##n = 100 + n;
#define VAL(n) v##n
#endif
#define ALL(X) X(0) X(1) X(2) X(3) X(4) X(5) X(6) X(7) X(8) X(9) X(10) X(11) X(12) X(13) X(14) X(15) X(16) X(17) X(18) X(19) \
    X(20) X(21) X(22) X(23) X(24) X(25) X(26) X(27) X(28) X(29) X(30) X(31) X(32) X(33) X(34) X(35) X(36) X(37) X(38) X(39)
ALL(V)

static void fresh(void) {   /* a thread that has asked for nothing yet: the initial values */
    CHECK(zero == 0 && forty == 42 && big.n == 7 && !strcmp(big.text, "a thread's own") && one_byte == 9);
    CHECK(!((uintptr_t)line64 & 63));
    for (int i = 0; i < 64; i++) CHECK(!line64[i]);
#define F(n) CHECK(VAL(n) == 100 + n);
    ALL(F)
}
static void own(int k) {   /* its own values, kept while the others write theirs */
    zero = k, forty = k * 3, big.n = -k, one_byte = (uint8_t)k;
    memset(line64, k, 64);
#define S(n) VAL(n) = k * 1000 + n;
    ALL(S)
}
static void still(int k) {
    CHECK(zero == k && forty == k * 3 && big.n == -k && one_byte == (uint8_t)k && line64[63] == (char)k);
#define G(n) CHECK(VAL(n) == k * 1000 + n);
    ALL(G)
}

static pthread_barrier_t gate;
static int rounds = 200;
static void *worker(void *p) {
    const int k = (int)(intptr_t)p;
    fresh();
    own(k);
    pthread_barrier_wait(&gate);
    for (int i = 0; i < rounds; i++) {
        still(k);
        if (!(i & 15)) sched_yield();
    }
    return NULL;
}
static void many(int n) {
    pthread_t t[256];
    CHECK(!pthread_barrier_init(&gate, NULL, (unsigned)n));
    for (int i = 0; i < n; i++) CHECK(!pthread_create(&t[i], NULL, worker, (void *)(intptr_t)(i + 1)));
    for (int i = 0; i < n; i++) CHECK(!pthread_join(t[i], NULL));
    pthread_barrier_destroy(&gate);
}
static void *brief(void *p) { fresh(), own((int)(intptr_t)p), still((int)(intptr_t)p); return NULL; }

/* a destructor that asks for thread_locals in three rounds: each time new ones, as compiler-rt has it. LATE=6: in every one the thread library
   gives, so that the last ones stay: they must not be the next thread's */
static pthread_key_t late;
static int late_rounds, late_each = 3;   /* (LATE=2 under gcc's thread sanitizer: it ends a thread in the 4th round itself, and crashes over any
                                             instrumented destructor that still runs then) */
static void at_end(void *p) {
    const intptr_t left = (intptr_t)p - 1;
    COUNT(late_rounds, 1);
    zero += 1, big.n += 1;
    if (left) pthread_setspecific(late, (void *)left);
}
static void *ends_late(void *p) { (void)p; fresh(); own(5); pthread_setspecific(late, (void *)(intptr_t)late_each); return NULL; }

static uintptr_t tp_seen;
static int value_seen, byte_seen;
static void *tells(void *p) {
    if (p) hos_ps5_tls_thread_starts();   /* (as the host's threads do) */
    tp_seen = who(), value_seen = forty, byte_seen = one_byte;
    forty = 1, one_byte = 1;
    return NULL;
}
static void dead_at(uintptr_t tp, const void *but) {   /* a table with everything in it (all but this one of main's) that a thread left at tp */
    static struct { void *base; int v; } theirs = {NULL, 666};
    static Table two[2];
    static int n;
    Table *const left = &two[n++], *const own_one = mine();
    for (int i = 0; i < TLS_VARS; i++)
        if (!but || own_one->data[i] != but) left->data[i] = &theirs.v;
    left->tp = tp;
    slot_take(left, tp);
    CHECK(slot_with(tp));
}

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e9 + t.tv_nsec; }
static __attribute__((noinline)) int four(int k) { zero += k; __asm__ volatile("" ::: "memory"); return zero + forty + VAL(3) + VAL(7); }
static double cost(void) {
    int s = 0;
    const int n = 20000000;
    four(1);
    double best = 1e18;
    for (int r = 0; r < 3; r++) {
        const double t = now();
        for (int i = 0; i < n / 4; i++) s += four(i);
        const double d = (now() - t) / n;
        if (d < best) best = d;
    }
    __asm__ volatile("" : : "r"(s));
    return best;
}

static char said[400];
static void start(const char *fast) { setenv("HOOKSHOT_PS5_TLS_FAST", fast, 1), hos_ps5_tls_start(said, sizeof said); }
static int stop;
static void *switches(void *p) { (void)p; for (int i = 0; !__atomic_load_n(&stop, __ATOMIC_ACQUIRE); i++) start(i & 1 ? "1" : "0"), sched_yield(); return NULL; }

int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "values";
    own(1000);   /* (before the start: by the thread library) */
    hos_ps5_tls_probe();
    CHECK(good && !on);
    if (getenv("BY_SELF")) by_self = 1;   /* (the PS5's way: %fs:0 is not its thread pointer) */
    still(1000);
    start(getenv("BEFORE") ? "0" : "1");
    puts(said);
    CHECK(on == !getenv("BEFORE"));
    still(1000);   /* (what was there stays, found the other way) */
    if (!strcmp(what, "values")) {
        many(64), many(200);
    } else if (!strcmp(what, "churn")) {
        many(32);
        long before = 0;
        for (int r = 0; r < 120; r++) {
            pthread_t t[32];
            for (int i = 0; i < 32; i++) CHECK(!pthread_create(&t[i], NULL, brief, (void *)(intptr_t)(r + i + 1)));
            for (int i = 0; i < 32; i++) CHECK(!pthread_join(t[i], NULL));
            if (r == 20) before = held;
        }
        CHECK(tables_now == 1);   /* (main's) */
        CHECK(held <= before + 32);   /* (nothing kept but tables: a few more when more of them were alive at once) */
    } else if (!strcmp(what, "rounds")) {
        CHECK(!pthread_key_create(&late, at_end));
        if (getenv("LATE")) late_each = atoi(getenv("LATE"));
        for (int i = 0; i < 50; i++) {
            pthread_t t;
            CHECK(!pthread_create(&t, NULL, ends_late, NULL) && !pthread_join(t, NULL));
            CHECK(!pthread_create(&t, NULL, brief, (void *)7) && !pthread_join(t, NULL));
        }
        CHECK(late_rounds == 50 * (late_each < 4 ? late_each : 4));
        for (int i = 0; i < TLS_SLOTS; i++) CHECK(!slots[i] || slots[i]->tp == who());   /* (nobody's but main's) */
    } else if (!strcmp(what, "left")) {
        /* a table a dead thread left in the slots under its address; the next thread there must not take it for its own: one of the
           host's looks first of all, another finds out at the first variable that is not in it */
        pthread_t t;
        CHECK(!pthread_create(&t, NULL, tells, NULL) && !pthread_join(t, NULL));
        CHECK(value_seen == 42 && byte_seen == 9);
        for (int k = 0, found = 0; k < 2; k++) {
            const uintptr_t dead = tp_seen;
            dead_at(dead, k ? NULL : (const void *)&forty);
            CHECK(!pthread_create(&t, NULL, tells, k ? &t : NULL) && !pthread_join(t, NULL));
            printf("the next thread %s\n", tp_seen == dead ? "is at the same address" : "is elsewhere: nothing shown");
            CHECK(value_seen == 42 && byte_seen == 9);
            found += tp_seen == dead;
            CHECK(left_behind == found);
        }
    } else if (!strcmp(what, "switch")) {
        pthread_t s;
        CHECK(!pthread_create(&s, NULL, switches, NULL));
        for (int i = 0; i < 20; i++) many(48);
        __atomic_store_n(&stop, 1, __ATOMIC_RELEASE);
        CHECK(!pthread_join(s, NULL));
    } else if (!strcmp(what, "cost")) {
        start("0");
        const double lib = cost();
        start("1");
        const double fast = cost();
        printf("a lookup: %.2f ns by the thread library, %.2f ns by %s\n", lib, fast, by_self ? "pthread_self()" : "the thread pointer");
        CHECK(fast < lib);
        own(1000);   /* (it counted in one of them) */
    }
    still(1000);
    hos_ps5_tls_report(said, sizeof said);
    puts(said);
    if (getenv("WANT_NO_SLOT")) CHECK(no_slot > 0);
    if (TLS_SLOTS > 1000) CHECK(!no_slot);   /* (never so many threads that one finds none) */
    int named = 0;
    for (int i = 0; i < TLS_SLOTS; i++) named += slots[i] != NULL;
    CHECK(named <= tables_now + (int)left_behind);   /* (no slot is held by a thread that is gone) */
    return 0;
}
