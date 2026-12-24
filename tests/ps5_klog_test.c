/* Standard error's reader and klog's writer (host/posix/ps5_platform.c) and the log's batches (host/hos_thread.c), both cut out by
   tests/test_ps5_klog.py, with a klog that takes its lines slowly. The case is argv[1]. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "../host/posix/ps5_trail_queue.h"

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}
/* the driver's lines the trail had, and when */
enum { SAID = 30 };
static double trail_at[SAID];
static int trail_n;
static pthread_mutex_t trail_lock = PTHREAD_MUTEX_INITIALIZER;
void hos_ps5_trail(const char *fmt, ...) {
    va_list ap;
    char line[1200];
    int i = -1, end = 0;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    assert(sscanf(line, "radv/ps5 submissions: window count=%d kwords=35956 claim_ms=10.2%n", &i, &end) == 1 && end == (int)strlen(line));
    pthread_mutex_lock(&trail_lock);
    assert(i == trail_n && i < SAID);
    trail_at[trail_n++] = now();
    pthread_mutex_unlock(&trail_lock);
}
static int trail_count(void) {
    pthread_mutex_lock(&trail_lock);
    const int n = trail_n;
    pthread_mutex_unlock(&trail_lock);
    return n;
}

/* ACTUAL_STDERR */

/* ---- the log's batches ---- */
enum { HB_MAX_PATH = 1024 };
static int hb_ready(void) { return 0; }
static int64_t hb_write(const char *path, uint64_t at, const void *p, uint32_t n) { (void)path, (void)at, (void)p, (void)n; return -1; }
/* ACTUAL_LOG */

/* ---- klog: a pipe read at `rate` bytes a second (0: at once) ---- */
static int klog_fd;
static long rate;
static char *got;
static size_t got_n;
static pthread_mutex_t got_lock = PTHREAD_MUTEX_INITIALIZER;
static void *klog_reader(void *unused) {
    (void)unused;
    char b[512];
    for (ssize_t n; (n = read(klog_fd, b, sizeof b)) > 0;) {
        pthread_mutex_lock(&got_lock);
        memcpy(got + got_n, b, (size_t)n), got_n += (size_t)n, got[got_n] = 0;
        pthread_mutex_unlock(&got_lock);
        if (rate) usleep((useconds_t)(n * 1000000 / rate));
    }
    return NULL;
}
static size_t klog_has(void) {
    pthread_mutex_lock(&got_lock);
    const size_t n = got_n;
    pthread_mutex_unlock(&got_lock);
    return n;
}
/* until klog has had nothing new for `quiet` seconds */
static void klog_settles(double quiet) {
    size_t was = klog_has();
    for (double at = now(); now() - at < quiet; usleep(10000))
        if (klog_has() != was) was = klog_has(), at = now();
}
static void begin(long bytes_a_second) {
    int ends[2];
    pthread_t t;
    got = calloc(1, 32 << 20);
    rate = bytes_a_second;
    assert(got && !pipe(ends));
    klog_fd = ends[0];
    FILE *const f = fdopen(ends[1], "w");
    assert(f && !pthread_create(&t, NULL, klog_reader, NULL));
    pthread_detach(t);
    stderr = f;   /* (as ps5_klog_capture_stderr leaves it) */
    err_capture();
    assert(stderr != f);
}

/* the log's writer (host/hos_thread.c log_main) while 200 KB a second are logged: what has come since its last batch, in one write */
static int flooding = 1;
static void *flood(void *unused) {
    (void)unused;
    static char batch[1 << 20];
    size_t all = 0;
    for (int i = 0; all + 200 < sizeof batch; i++)
        all += (size_t)sprintf(batch + all, "[  60.%03d] [hos host] vk: handle table: program %016x: 21 of its 64 elements are the game's\n", i % 1000, (unsigned)i);
    for (double last = now(); __atomic_load_n(&flooding, __ATOMIC_ACQUIRE);) {
        usleep(250000);
        const double at = now();
        size_t n = (size_t)((at - last) * 200000);
        last = at;
        if (n > all) n = all;
        while (n && batch[n - 1] != '\n') n--;
        fwrite(batch, 1, n, stderr);
        fflush(stderr);
    }
    return NULL;
}
/* the thread that submits prints the driver's line every 100 ms meanwhile, klog taking 110 KB a second (ten times the console's):
   how long it stood, and how much later the trail had the line */
static int case_wait(void) {
    begin(110000);
    pthread_t t;
    assert(!pthread_create(&t, NULL, flood, NULL));
    double said[SAID], most = 0, late = 0;
    for (int i = 0; i < SAID; i++) {
        usleep(100000);
        const double a = now();
        fprintf(stderr, "radv/ps5 submissions: window count=%d kwords=35956 claim_ms=10.2\n", i);
        said[i] = now();
        if (said[i] - a > most) most = said[i] - a;
    }
    __atomic_store_n(&flooding, 0, __ATOMIC_RELEASE);
    pthread_join(t, NULL);
    for (const double a = now(); trail_count() < SAID && now() - a < 20;) usleep(1000);
    if (trail_count() < SAID) return printf("wait: the trail never had %d of the lines\n", SAID - trail_count()), 1;
    for (int i = 0; i < SAID; i++)
        if (trail_at[i] - said[i] > late) late = trail_at[i] - said[i];
    printf("wait: the submitting thread stood %.0f ms at most for its line, the trail had it %.0f ms later at most\n", most * 1e3, late * 1e3);
    return !(most < 0.06 && late < 0.06);
}
/* a klog that keeps up has every line, in order */
static int case_order(void) {
    begin(0);
    static char want[64000];
    size_t n = 0;
    for (int i = 0; i < 1000; i++) {
        const int k = sprintf(want + n, "ps5: line %d\n", i);
        fputs(want + n, stderr);
        n += (size_t)k;
        if (i % 100 == 99) usleep(60000);
    }
    klog_settles(0.2);
    pthread_mutex_lock(&got_lock);
    const int same = !strcmp(got, want);
    pthread_mutex_unlock(&got_lock);
    printf("order: %zu bytes, %s\n", n, same ? "all there" : "NOT the same");
    return !same;
}
/* one that does not says how many it has not */
static int case_left(void) {
    begin(110000);
    for (int i = 0; i < 5000; i++) fprintf(stderr, "ps5: a line of the usual length, about a hundred characters with its number at its end: %6d\n", i);
    klog_settles(0.5);
    long lines = 0, left = 0, last = -1, back = 0;
    pthread_mutex_lock(&got_lock);
    for (char *p = got, *e; (e = strchr(p, '\n')); p = e + 1) {
        long k;
        *e = 0;
        if (sscanf(p, "ps5: %ld lines of standard error are not in klog", &k) == 1) { left += k; continue; }
        const char *at = strstr(p, "end: ");
        assert(at);
        if (atol(at + 5) <= last) back++;
        last = atol(at + 5), lines++;
    }
    pthread_mutex_unlock(&got_lock);
    printf("left: %ld lines in klog, %ld told as left out, %ld out of order\n", lines, left, back);
    return !(lines + left == 5000 && left > 0 && !back);
}
/* a line longer than the queue's, and the last lines for a crash's report */
static int case_long(void) {
    begin(0);
    char big[3001];
    memset(big, 'x', 3000), big[3000] = 0;
    fprintf(stderr, "%s\nps5: the last words\n", big);
    klog_settles(0.2);
    char tail[200];
    hos_ps5_stderr_tail(tail, sizeof tail);
    pthread_mutex_lock(&got_lock);
    long most = 0;
    for (char *p = got, *e; (e = strchr(p, '\n')); p = e + 1)
        if (e - p > most) most = e - p;
    const int ends = got_n > 20 && !strcmp(got + got_n - 20, "ps5: the last words\n") && got[got_n - 21] == '\n';
    pthread_mutex_unlock(&got_lock);
    printf("long: the longest line in klog %ld bytes, the last %s, the tail \"%s\"\n", most, ends ? "whole" : "NOT whole", tail + (strlen(tail) > 30 ? strlen(tail) - 30 : 0));
    return !(most < 1024 && ends && strstr(tail, "ps5: the last words"));
}
/* the log's own lines: before its file is open to klog; then to the file alone; with HOOKSHOT_PS5_KLOG=1 to both */
static size_t batch_of(const char *word, int n) {
    char *lines[8];
    for (int i = 0; i < n; i++) assert(asprintf(&lines[i], "[   1.000] [hos host] %s %d\n", word, i) > 0);
    log_write(lines, n);
    return (size_t)n;
}
static int count(const char *text, const char *word) {
    int n = 0;
    for (const char *p = text; (p = strstr(p, word)); p++) n++;
    return n;
}
static int case_log(void) {
    begin(0);
    batch_of("early", 3), batch_of("early", 1);
    char path[] = "/tmp/ps5-klog-XXXXXX", file[4096] = "";
    const int fd = mkstemp(path);
    assert(fd >= 0 && (hos_log_tee = fdopen(fd, "w")));
    setvbuf(hos_log_tee, NULL, _IONBF, 0);
    batch_of("alone", 3), batch_of("alone", 1);
    hos_log_klog = 1;
    batch_of("both", 3), batch_of("both", 1);
    klog_settles(0.2);
    FILE *const f = fopen(path, "r");
    assert(f);
    file[fread(file, 1, sizeof file - 1, f)] = 0;
    fclose(f), unlink(path);
    pthread_mutex_lock(&got_lock);
    const int k[3] = {count(got, "early"), count(got, "alone"), count(got, "both")};
    pthread_mutex_unlock(&got_lock);
    const int l[3] = {count(file, "early"), count(file, "alone"), count(file, "both")};
    printf("log: klog has %d %d %d of 4 early, alone and both; the file %d %d %d\n", k[0], k[1], k[2], l[0], l[1], l[2]);
    return !(k[0] == 4 && k[1] == 0 && k[2] == 4 && l[0] == 0 && l[1] == 4 && l[2] == 4);
}

int main(int argc, char **argv) {
    static const struct { const char *name; int (*run)(void); } cases[] = {
        {"wait", case_wait}, {"order", case_order}, {"left", case_left}, {"long", case_long}, {"log", case_log}};
    for (size_t i = 0; argc > 1 && i < sizeof cases / sizeof *cases; i++)
        if (!strcmp(argv[1], cases[i].name)) return cases[i].run();
    return 2;
}
