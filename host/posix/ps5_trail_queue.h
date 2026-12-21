/* (ps5, Grapnel Shot Next) The stage trail's lines queued for a thread that writes them (ps5_early.c).

   A trail line was written and synced (fsync) by the thread that said it. On the console a sync ends on a tick of about
   0.96 s, so the thread that presents stood still for about half a second every 30 frames of the first 3000 of a 3D scene,
   and the renderer up to a whole one at each memory import told: nearly every hitch over 300 ms of 20 logged runs. Now a
   line is copied here and the writer's thread writes and syncs it. The lines a title dies after (tq_urgent) are still written
   by their own thread, after everything queued.

   No mutex and no allocation: lines are said from signal handlers too. The lock is held for one copy, never across a system
   call. A full queue refuses the line (counted): the caller never waits.

   SPDX-License-Identifier: GPL-3.0-or-later (hookshot-ps5) */
#ifndef PS5_TRAIL_QUEUE_H
#define PS5_TRAIL_QUEUE_H
#include <sched.h>
#include <stddef.h>
#include <string.h>

enum { TQ_LINES = 256, TQ_LINE = 1024 };
struct trail_queue {
    volatile int busy;
    unsigned head, count;
    unsigned long refused;   /* (lines a full queue did not take, since they were last told) */
    unsigned short len[TQ_LINES];
    char line[TQ_LINES][TQ_LINE];
};

/* the lock, given up after `tries` yields (0: never). A handler can have interrupted the thread that holds it */
static inline int tq_lock_for(volatile int *busy, unsigned long tries) {
    for (unsigned long i = 0; __atomic_exchange_n(busy, 1, __ATOMIC_ACQUIRE); i++) {
        if (tries && i >= tries) return 0;
        sched_yield();
    }
    return 1;
}
static inline void tq_unlock(volatile int *busy) { __atomic_store_n(busy, 0, __ATOMIC_RELEASE); }

/* 1: queued; 0: refused (full, or its lock not had: the line is on its way to the PC and klog has nothing of it) */
static inline int tq_put(struct trail_queue *q, const char *line, size_t n) {
    if (n > TQ_LINE) n = TQ_LINE;
    if (!tq_lock_for(&q->busy, 100000)) return 0;
    const int room = q->count < TQ_LINES;
    if (room) {
        const unsigned at = (q->head + q->count) % TQ_LINES;
        memcpy(q->line[at], line, n);
        q->len[at] = (unsigned short)n;
        q->count++;
    } else q->refused++;
    tq_unlock(&q->busy);
    return room;
}
/* the oldest line into out (TQ_LINE bytes): its length, 0 with none. One taker at a time keeps the order (ps5_early.c: under
   the trail's own lock) */
static inline size_t tq_take(struct trail_queue *q, char *out, unsigned long *refused) {
    size_t n = 0;
    if (!tq_lock_for(&q->busy, 100000)) return 0;
    if (q->count) {
        n = q->len[q->head];
        memcpy(out, q->line[q->head], n);
        q->head = (q->head + 1) % TQ_LINES;
        q->count--;
    } else if (refused) *refused = q->refused, q->refused = 0;
    tq_unlock(&q->busy);
    return n;
}

/* a line the title may end right after: never left to the writer's thread */
static inline int tq_urgent(const char *said) {
    static const char *const starts[] = {"crash:", "fatal:", "exit:", "memory: STOPPING", "memory: at the stop"};
    for (size_t i = 0; i < sizeof starts / sizeof *starts; i++)
        if (!strncmp(said, starts[i], strlen(starts[i]))) return 1;
    return 0;
}
#endif
