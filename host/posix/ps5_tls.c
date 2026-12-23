/* (ps5, Grapnel Shot Next, 2026-12-22) A thread's own variables (thread_local, __thread), found in a dozen instructions.

   The title is built with emulated thread-locals (the kit's -femulated-tls), so every use of one is a call of
   __emutls_get_address. compiler-rt's asks the thread library for the thread's table each time (pthread_getspecific, an import):
   five registers saved, two calls, some 55 instructions, for an address. The renderer's thread asks for them at every draw, in
   727 places of its code: Castle Town's ~2,900 draws a frame are limited by that thread.

   Here the table is found by who asks: the thread pointer where the processor has it at hand (%fs:0, the ABI's: a thread's
   control block begins with its own address), else pthread_self(), a call but a small one. The PS5 is the second case: %fs:0
   did not hold a thread pointer there on the run of 23/12/2026. Both name one live thread and no other. A hashed list of slots names
   the tables; a table says whose it is, so a slot that names another thread's, or a dead one's, is only a miss, and the thread
   library is asked as before. Tables come from a pool that is never given back, so a slot always names readable memory. What the
   variables hold, when they are made and when they go is as with compiler-rt's: made at the first use with the initial value,
   freed by the key's destructor, and a variable asked for after that is a new one, freed in the next round.

   Until hos_ps5_tls_start (hos_main.c, stage 4, the settings read) every ask goes by the thread library. hos_ps5_tls_probe, first
   thing in main, has looked under a guard whether %fs:0 is the thread pointer; when it is not, or could not be tried, a thread
   is named by pthread_self(). HOOKSHOT_PS5_TLS_FAST=0: nothing changes, every ask goes by the thread library.

   No table may be left in a slot for the next thread at the same address. A thread's own goes with its destructors; the new
   ones that later destructors ask for are never put in a slot (is_ending: the thread library stops after 4 rounds, whatever is
   left). Should one be left all the same, by a thread that ended without its destructors, the host's threads look for it first of
   all (hos_ps5_tls_thread_starts, win32_posix.c), and any other finds out at the first variable that is not in it (mine).
   Not by a wrap of pthread_create: the kit has its own (libps5platform.a's threads.o: the threads' stacks and their end), and
   there can be only one.

   tests/test_ps5_tls.py builds this file on a PC (PS5_TLS_TEST) under -femulated-tls: values, threads coming and going, the
   destructors' rounds, full slots, more variables than a table holds, the switch while threads run, and what a call costs. */
#if defined(__PROSPERO__) || defined(PS5_TLS_TEST)
#include <errno.h>
#include <pthread.h>
#include <setjmp.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __PROSPERO__
#include <pthread_np.h>
#else
#include <sys/syscall.h>
#include <unistd.h>
#endif

#ifndef TLS_VARS
#define TLS_VARS 1024    /* (the title has some 550; the rest, should there be more, by the slow way) */
#endif
#ifndef TLS_SLOTS
#define TLS_SLOTS 4096   /* (a power of two; the title has some 150 threads) */
#endif
#define PROBES 4

/* what the compiler makes of a thread_local (LLVM's lib/CodeGen/LowerEmuTLS.cpp) */
typedef struct {
    size_t size, align;
    union {
        uintptr_t index;   /* 0: not asked for yet */
        void *address;
    } object;
    void *value;   /* the initial value, NULL for zeros */
} Control;

typedef struct Table {
    uintptr_t tp;   /* whose: its thread pointer; 0: nobody's, or found by the thread library alone */
    struct Table *next;
    void **more;   /* the variables past TLS_VARS */
    uintptr_t more_n;
    void *data[TLS_VARS];
} Table;

static Table *slots[TLS_SLOTS];
static int on;     /* the thread pointer is used */
static int good;   /* hos_ps5_tls_probe: it is what the ABI says */
static int by_self = 1;   /* a thread is named by pthread_self(): %fs:0 not known to be its pointer (until the probe says) */
static char seen[128] = "not tried";   /* what the probe saw, for the start's line */
static uintptr_t variables;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_once_t once = PTHREAD_ONCE_INIT;
static pthread_key_t key;
static Table *pool;
static long tables_now, tables_most, asked, no_slot, left_behind;   /* (for the report) */

#define LIKELY(x) __builtin_expect(!!(x), 1)
#define COUNT(n, d) __atomic_add_fetch(&(n), (d), __ATOMIC_RELAXED)

static inline uintptr_t thread_pointer(void) {
    uintptr_t tp;
    __asm__("movq %%fs:0, %0" : "=r"(tp));
    return tp;
}
/* who runs: both ways name one live thread and no other */
static inline uintptr_t who(void) {
    return __atomic_load_n(&by_self, __ATOMIC_RELAXED) ? (uintptr_t)pthread_self() : thread_pointer();
}
static inline unsigned slot_of(uintptr_t tp) { return (unsigned)((tp * 0x9E3779B97F4A7C15ULL) >> 40) & (TLS_SLOTS - 1); }

/* the slot that names tp's table, NULL none */
static Table **slot_with(uintptr_t tp) {
    for (unsigned i = 0, h = slot_of(tp); i < PROBES; i++) {
        Table **at = &slots[(h + i) & (TLS_SLOTS - 1)], *t = __atomic_load_n(at, __ATOMIC_ACQUIRE);
        if (t && __atomic_load_n(&t->tp, __ATOMIC_RELAXED) == tp) return at;
    }
    return NULL;
}
/* t into a slot nobody alive has. None free: t is found by the thread library, as before (nothing rests on being in a slot) */
static void slot_take(Table *t, uintptr_t tp) {
    for (unsigned i = 0, h = slot_of(tp); i < PROBES; i++) {
        Table **at = &slots[(h + i) & (TLS_SLOTS - 1)], *had = __atomic_load_n(at, __ATOMIC_ACQUIRE);
        if (had == t) return;
        if (had && __atomic_load_n(&had->tp, __ATOMIC_RELAXED)) continue;
        if (__atomic_compare_exchange_n(at, &had, t, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return;
    }
    COUNT(no_slot, 1);
}

/* The threads whose variables have gone (ends), by their number, for as long as a thread's end can take: the system gives a number
   again, a thousand threads later. What such a thread asks for now is found by the thread library alone */
static struct { long number; uint64_t when; } ended[256];
static long number(void) {
#ifdef __PROSPERO__
    return pthread_getthreadid_np();
#else
    return syscall(SYS_gettid);
#endif
}
static void has_ended(void) {
    const long n = number();
    __atomic_store_n(&ended[n & 255].when, __builtin_ia32_rdtsc(), __ATOMIC_RELAXED);
    __atomic_store_n(&ended[n & 255].number, n, __ATOMIC_RELAXED);
}
static int is_ending(void) {
    const long n = number();
    return __atomic_load_n(&ended[n & 255].number, __ATOMIC_RELAXED) == n &&
           __builtin_ia32_rdtsc() - __atomic_load_n(&ended[n & 255].when, __ATOMIC_RELAXED) < 1ull << 32;   /* (a second or two) */
}

/* t is nobody's, and out of the slot that names it: left there, it would hold the place while other threads have the table */
static void let_go(Table *t) {
    const uintptr_t tp = __atomic_load_n(&t->tp, __ATOMIC_RELAXED);
    __atomic_store_n(&t->tp, 0, __ATOMIC_RELEASE);
    for (unsigned i = 0, h = slot_of(tp); tp && i < PROBES; i++) {
        Table *it = t;
        __atomic_compare_exchange_n(&slots[(h + i) & (TLS_SLOTS - 1)], &it, NULL, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED);
    }
}

/* the key's destructor. The table is nobody's first: what the heap or a later destructor asks for from here is a new table's */
static void ends(void *p) {
    Table *t = (Table *)p;
    has_ended();
    let_go(t);
    uintptr_t n = __atomic_load_n(&variables, __ATOMIC_ACQUIRE);
    if (n > TLS_VARS) n = TLS_VARS;
    for (uintptr_t i = 0; i < n; i++)
        if (t->data[i]) free(((void **)t->data[i])[-1]), t->data[i] = NULL;
    for (uintptr_t i = 0; i < t->more_n; i++)
        if (t->more[i]) free(((void **)t->more[i])[-1]);
    free(t->more);
    t->more = NULL, t->more_n = 0;
    pthread_mutex_lock(&lock);
    t->next = pool, pool = t, tables_now--;
    pthread_mutex_unlock(&lock);
}
static void init(void) {
    if (pthread_key_create(&key, ends)) abort();
}

static Table *mine(void) {
    const int fast = __atomic_load_n(&on, __ATOMIC_ACQUIRE);
    const uintptr_t tp = fast ? who() : 0;
    if (fast) {
        Table **at = slot_with(tp), *const t = at ? __atomic_load_n(at, __ATOMIC_ACQUIRE) : NULL;
        if (t && pthread_getspecific(key) == t) return t;
        if (t) let_go(t), COUNT(left_behind, 1);   /* (a dead thread's, at the same address) */
        COUNT(asked, 1);
    }
    pthread_once(&once, init);
    Table *t = (Table *)pthread_getspecific(key);
    if (!t) {
        pthread_mutex_lock(&lock);
        if ((t = pool)) pool = t->next;
        if (++tables_now > tables_most) tables_most = tables_now;
        pthread_mutex_unlock(&lock);
        if (!t && !(t = (Table *)calloc(1, sizeof *t))) abort();
        if (pthread_setspecific(key, t)) abort();
    }
    if (fast && !is_ending()) {
        __atomic_store_n(&t->tp, tp, __ATOMIC_RELEASE);
        slot_take(t, tp);
    }
    return t;
}

static void **place(Table *t, uintptr_t i) {
    if (i < TLS_VARS) return &t->data[i];
    i -= TLS_VARS;
    if (i >= t->more_n) {
        const uintptr_t n = (i + 64) & ~(uintptr_t)63;
        void **m = (void **)realloc(t->more, n * sizeof *m);
        if (!m) abort();
        memset(m + t->more_n, 0, (n - t->more_n) * sizeof *m);
        t->more = m, t->more_n = n;
    }
    return &t->more[i];
}
/* a variable's storage with its initial value; what malloc gave is kept in the word before it */
static void *made(const Control *c) {
    const size_t align = c->align < sizeof(void *) ? sizeof(void *) : c->align;
    if (align & (align - 1)) abort();
    char *base = (char *)malloc(c->size + align - 1 + sizeof(void *));
    if (!base) abort();
    char *p = (char *)(((uintptr_t)base + align - 1 + sizeof(void *)) & ~(uintptr_t)(align - 1));
    ((void **)p)[-1] = base;
    if (c->value) memcpy(p, c->value, c->size);
    else memset(p, 0, c->size);
    return p;
}
static __attribute__((noinline, cold)) void *slow(Control *c) {
    uintptr_t i = __atomic_load_n(&c->object.index, __ATOMIC_ACQUIRE);
    if (!i) {
        pthread_mutex_lock(&lock);
        i = c->object.index;
        if (!i) {
            i = variables + 1;
            __atomic_store_n(&variables, i, __ATOMIC_RELEASE);   /* (before the index: ends() then frees what is made with it) */
            __atomic_store_n(&c->object.index, i, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&lock);
    }
    Table *t = mine();
    void *p = *place(t, i - 1);
    if (p) return p;
    p = made(c);
    *place(t, i - 1) = p;   /* (looked for again: the heap may have asked for variables of its own meanwhile) */
    return p;
}

__attribute__((hot, aligned(64))) void *__emutls_get_address(Control *c) {
    if (LIKELY(__atomic_load_n(&on, __ATOMIC_RELAXED))) {
        const uintptr_t i = __atomic_load_n(&c->object.index, __ATOMIC_ACQUIRE) - 1;
        if (LIKELY(i < TLS_VARS)) {
            const uintptr_t tp = who();
            Table *const t = __atomic_load_n(&slots[slot_of(tp)], __ATOMIC_ACQUIRE);
            if (LIKELY(t) && LIKELY(__atomic_load_n(&t->tp, __ATOMIC_RELAXED) == tp)) {
                void *const p = t->data[i];
                if (LIKELY(p)) return p;
            }
        }
    }
    return slow(c);
}

/* The start of a thread: a table left at its address by one that ended without its destructors is not its own */
void hos_ps5_tls_thread_starts(void) {
    if (!__atomic_load_n(&on, __ATOMIC_ACQUIRE)) return;
    for (Table **at; (at = slot_with(who()));) {
        let_go(__atomic_load_n(at, __ATOMIC_ACQUIRE));
        COUNT(left_behind, 1);
    }
}

/* ---- the title's start ---- */
static sigjmp_buf out;
static void on_fault(int sig) { (void)sig, siglongjmp(out, 1); }
/* First in main, while no other thread runs: is the word at %fs:0 the address it is read from? A fault here is an answer too */
void hos_ps5_tls_probe(void) {
    struct sigaction s, segv, bus;
    volatile uintptr_t tp = 0, word = 0;   /* (volatile: read after a jump out of the handler) */
    memset(&s, 0, sizeof s);
    s.sa_handler = on_fault;
    sigemptyset(&s.sa_mask);
    if (sigaction(SIGSEGV, &s, &segv)) { snprintf(seen, sizeof seen, "no handler could be set to try it (errno %d)", errno); return; }
    if (sigaction(SIGBUS, &s, &bus)) {
        snprintf(seen, sizeof seen, "no handler could be set to try it (errno %d)", errno);
        sigaction(SIGSEGV, &segv, NULL);
        return;
    }
    if (!sigsetjmp(out, 1)) {
        tp = thread_pointer();
        if (tp && !(tp & 7) && (word = *(const volatile uintptr_t *)tp) == tp) __atomic_store_n(&good, 1, __ATOMIC_RELEASE);
        snprintf(seen, sizeof seen, "%%fs:0 holds %#lx and the word there is %#lx", (unsigned long)tp, (unsigned long)word);
    } else snprintf(seen, sizeof seen, "reading %s faulted (%%fs:0 gave %#lx)", tp ? "the word %fs:0 points at" : "%fs:0", (unsigned long)tp);
    if (good) __atomic_store_n(&by_self, 0, __ATOMIC_RELEASE);
    sigaction(SIGBUS, &bus, NULL);
    sigaction(SIGSEGV, &segv, NULL);
}
/* The settings read: from here the fast way (HOOKSHOT_PS5_TLS_FAST=0: not). What was decided, in a line for the log */
void hos_ps5_tls_start(char *line, size_t cap) {
    const char *e = getenv("HOOKSHOT_PS5_TLS_FAST");
    const int want = !(e && !strcmp(e, "0")), self = __atomic_load_n(&by_self, __ATOMIC_ACQUIRE);
    __atomic_store_n(&on, want, __ATOMIC_RELEASE);
    snprintf(line, cap, "thread_locals: a thread's own are found %s (HOOKSHOT_PS5_TLS_FAST)%s%s",
             !want ? "by the thread library, as before" : self ? "by pthread_self() from here on" : "by its thread pointer from here on",
             self ? "; not by the thread pointer: " : "", self ? seen : "");
}
/* For the scheduling report: how it goes. Asks past the slots are the ones that cost what they always did */
void hos_ps5_tls_report(char *line, size_t cap) {
    snprintf(line, cap, "thread_locals %s: %lu variables, %ld threads have some (%ld at the most), %ld asks of the thread library, %ld of "
             "them for want of a slot, %ld tables left behind", !__atomic_load_n(&on, __ATOMIC_RELAXED) ? "by the thread library"
             : __atomic_load_n(&by_self, __ATOMIC_RELAXED) ? "by pthread_self()" : "by the thread pointer",
             (unsigned long)__atomic_load_n(&variables, __ATOMIC_RELAXED), __atomic_load_n(&tables_now, __ATOMIC_RELAXED),
             __atomic_load_n(&tables_most, __ATOMIC_RELAXED), __atomic_load_n(&asked, __ATOMIC_RELAXED),
             __atomic_load_n(&no_slot, __ATOMIC_RELAXED), __atomic_load_n(&left_behind, __ATOMIC_RELAXED));
}
#endif
