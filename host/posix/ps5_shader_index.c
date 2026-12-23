/* (Grapnel Shot Next, 2026-12-22) The list of what is in the driver's shader cache, at 16 bytes an entry.

   Why: the console's cache has grown to 5 GB, some 1.9 million entries in 30 parts, and Mesa keeps every one of them in the title's
   heap, as an allocation of its own and a slot of a hash table, ~170 bytes: 304 MiB of direct memory from the first look to the end of
   the title. Castle Town at 1440p left parts of its pictures out, the whole scene among them, for want of 250 (22/12/2026). All a
   look needs to know of an entry is where it is and how long.

   So a part of the cache is opened here (mesa_cache_db_open_exclusive, wrapped in ps5_shader_cache.c), its list goes into one array,
   in the order of the hashes' first 12 bits, and the looks and the writes in it are made here. The files stay as Mesa has them
   (mesa_cache_db.c, version 1; the kit's one driver archive, build id 1599cbb5b1a0, read from its code):

     mesa_cache.db    a head: "MESA_DB\0", version (4 bytes), uuid (8); then the entries: key (32), CRC32 of the bytes (4), how many (4), the bytes
     mesa_cache.idx   the same head; then 28 bytes an entry: the key's first 8 bytes, how many (4), when it was last read (8), where it is (8)

   What is not as Mesa does it:
   - An entry counts for its whole key. Mesa asks for the first 8 bytes of it, and what is there under those is all there is: the
     build 82873453 wrote entries whose keys were cut after 20 bytes, and Mesa would neither find them nor ever write the right ones.
   - A look holds the part's lock for the list alone, not for the disk: no look waits for another, or for a write.
   - A full part takes no more, and nothing in it goes (Mesa would write the part again without its oldest half, 170 MB of disk).
   - What the driver throws out is out of the list only, until the next start: it is written anew after it, and the newest counts.
   - The time of a read is not written (ps5_shader_cache.c says what that cost).
   A part that is not there yet, or not as said above, stays Mesa's. HOOKSHOT_PS5_CACHE_LIST=0: every part does, as before.

   tests/test_ps5_shader_index.py; against the driver's own code: pc-try/shader-index-trial.sh (the kit's archive linked on a PC). */
#if defined(__PROSPERO__) || defined(HOOKSHOT_PS5_HOST_MODEL)
#include "ps5_shader_index.h"

#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define HEAD 20
#define RECORD 28
#define BEFORE 40   /* an entry's bytes come after its key, their CRC32 and how many they are */
#define KEY 32
#define BITS 12
#define PARTS 128   /* (Mesa's own number: 50) */
#define MORE 1024   /* the list grows by so many entries */

struct at { uint64_t hash; uint32_t where, size; };
struct part {
    void *db;                 /* the driver's struct for it: the name it is known by here */
    int data, list;           /* the two files */
    uint64_t data_end, list_end, most;
    struct at *v;
    uint32_t n, room;
    uint32_t from[(1 << BITS) + 1];   /* where the entries whose hash begins with these bits are in v */
    pthread_mutex_t mu;       /* all of the above but the files */
    pthread_mutex_t writing;  /* one write at a time, held across the disk's */
};
static struct part *parts[PARTS];
static pthread_mutex_t parts_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t others;   /* (parts that stay Mesa's) */

uint32_t util_hash_crc32(const void *data, size_t size);   /* (the driver's) */

static struct part *part_of(const void *db) {
    for (int i = 0; i < PARTS; i++) {
        struct part *const p = __atomic_load_n(&parts[i], __ATOMIC_ACQUIRE);
        if (p && p->db == db) return p;
    }
    return NULL;
}
static size_t read_at(int fd, void *to, size_t n, uint64_t at) {
    size_t got = 0;
    while (got < n) {
        const ssize_t r = pread(fd, (char *)to + got, n - got, (off_t)(at + got));
        if (r <= 0) break;
        got += (size_t)r;
    }
    return got;
}
static int write_at(int fd, const void *from, size_t n, uint64_t at) {
    size_t put = 0;
    while (put < n) {
        const ssize_t r = pwrite(fd, (const char *)from + put, n - put, (off_t)(at + put));
        if (r <= 0) return 0;
        put += (size_t)r;
    }
    return 1;
}
static uint64_t hash_of(const uint8_t *key) {
    uint64_t h;
    memcpy(&h, key, sizeof h);
    return h;
}
static unsigned bits_of(uint64_t hash) { return (unsigned)(hash >> (64 - BITS)); }

/* ---- the list ---- */
/* v in the order of the hashes' first bits, in place */
static int in_order(struct part *p) {
    uint32_t *const next = malloc(sizeof(uint32_t) << BITS);
    if (!next) return 0;
    memset(p->from, 0, sizeof p->from);
    for (uint32_t i = 0; i < p->n; i++) p->from[bits_of(p->v[i].hash) + 1]++;
    for (unsigned b = 0; b < 1u << BITS; b++) next[b] = p->from[b], p->from[b + 1] += p->from[b];
    for (unsigned b = 0; b < 1u << BITS; b++)
        while (next[b] < p->from[b + 1]) {
            const struct at x = p->v[next[b]];
            const unsigned to = bits_of(x.hash);
            if (to == b) next[b]++;
            else p->v[next[b]] = p->v[next[to]], p->v[next[to]++] = x;
        }
    free(next);
    return 1;
}
/* The records of the index file. One that says nothing, or points past the data, is passed over (Mesa would throw the whole part away) */
static int list_read(struct part *p, uint64_t bytes) {
    const uint64_t all = (bytes - HEAD) / RECORD;
    const size_t piece = 4096;
    if (all > UINT32_MAX / 2) return 0;
    unsigned char *const b = malloc(piece * RECORD);
    p->room = (uint32_t)all + MORE;
    p->v = malloc(p->room * sizeof *p->v);
    int ok = b && p->v;
    for (uint64_t i = 0; ok && i < all;) {
        const size_t want = all - i < piece ? (size_t)(all - i) : piece;
        if (read_at(p->list, b, want * RECORD, HEAD + i * RECORD) != want * RECORD) ok = 0;
        for (size_t k = 0; ok && k < want; k++) {
            uint64_t hash, where;
            uint32_t size;
            memcpy(&hash, b + k * RECORD, 8), memcpy(&size, b + k * RECORD + 8, 4), memcpy(&where, b + k * RECORD + 20, 8);
            if (hash && size && where >= HEAD && where <= p->data_end && BEFORE + (uint64_t)size <= p->data_end - where)
                p->v[p->n++] = (struct at){hash, (uint32_t)where, size};
        }
        i += want;
    }
    free(b);
    p->list_end = HEAD + all * RECORD;
    return ok && in_order(p);
}
/* The newest entry of that hash that is before `before` in the file (mu held) */
static int find(const struct part *p, uint64_t hash, uint32_t before, struct at *e) {
    int got = 0;
    for (uint32_t i = p->from[bits_of(hash)], end = p->from[bits_of(hash) + 1]; i < end; i++)
        if (p->v[i].hash == hash && p->v[i].where < before && (!got || p->v[i].where > e->where)) *e = p->v[i], got = 1;
    return got;
}
static int add(struct part *p, struct at e) {   /* (mu held) */
    if (p->n == p->room) {
        struct at *const v = realloc(p->v, (p->room + (size_t)MORE) * sizeof *v);
        if (!v) return 0;
        p->v = v, p->room += MORE;
    }
    const uint32_t i = p->from[bits_of(e.hash) + 1];
    memmove(p->v + i + 1, p->v + i, (p->n - i) * sizeof *p->v);
    p->v[i] = e, p->n++;
    for (unsigned b = bits_of(e.hash) + 1; b <= 1u << BITS; b++) p->from[b]++;
    return 1;
}
static void take_away(struct part *p, struct at e) {   /* (mu held) */
    for (uint32_t i = p->from[bits_of(e.hash)], end = p->from[bits_of(e.hash) + 1]; i < end; i++)
        if (p->v[i].hash == e.hash && p->v[i].where == e.where) {
            memmove(p->v + i, p->v + i + 1, (p->n - i - 1) * sizeof *p->v);
            p->n--;
            for (unsigned b = bits_of(e.hash) + 1; b <= 1u << BITS; b++) p->from[b]--;
            return;
        }
}

/* ---- a part ---- */
static void part_free(struct part *p) {
    if (p->data >= 0) close(p->data);
    if (p->list >= 0) close(p->list);
    pthread_mutex_destroy(&p->mu), pthread_mutex_destroy(&p->writing);
    free(p->v);
    free(p);
}
/* One of the part's files, locked as Mesa's exclusive way locks it: its descriptor, its size and its uuid. -1: not there, or not as expected */
static int file_open(const char *path, const char *name, uint64_t *size, uint64_t *uuid) {
    char at[1024];
    if (snprintf(at, sizeof at, "%s/%s", path, name) >= (int)sizeof at) return -1;
    const int fd = open(at, O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    unsigned char h[HEAD];
    uint32_t version;
    struct stat st;
    if (!flock(fd, LOCK_EX | LOCK_NB) && !fstat(fd, &st) && read_at(fd, h, HEAD, 0) == HEAD && !memcmp(h, "MESA_DB", 8)) {
        memcpy(&version, h + 8, 4), memcpy(uuid, h + 12, 8);
        *size = (uint64_t)st.st_size;
        if (version == 1 && *uuid) return fd;
    }
    close(fd);
    return -1;
}
int hos_ps5_shader_index_open(void *db, const char *path) {
    static int state;   /* 0 not read, 1 Mesa's lists, 2 this one */
    int s = __atomic_load_n(&state, __ATOMIC_RELAXED);
    if (!s) {
        const char *const e = getenv("HOOKSHOT_PS5_CACHE_LIST");
        __atomic_store_n(&state, s = e && *e && atoi(e) == 0 ? 1 : 2, __ATOMIC_RELAXED);
    }
    struct part *const p = s == 2 ? calloc(1, sizeof *p) : NULL;
    uint64_t uuid = 0, other = 0, bytes = 0;
    int ok = 0;
    if (p) {
        p->db = db, p->data = p->list = -1, p->most = UINT64_MAX;
        pthread_mutex_init(&p->mu, NULL), pthread_mutex_init(&p->writing, NULL);
        p->data = file_open(path, "mesa_cache.db", &p->data_end, &uuid);
        if (p->data >= 0) p->list = file_open(path, "mesa_cache.idx", &bytes, &other);
        ok = p->list >= 0 && uuid == other && p->data_end <= UINT32_MAX && list_read(p, bytes);
    }
    if (ok) {
        ok = 0;
        pthread_mutex_lock(&parts_mu);
        for (int i = 0; i < PARTS && !ok; i++)
            if (!parts[i]) __atomic_store_n(&parts[i], p, __ATOMIC_RELEASE), ok = 1;
        pthread_mutex_unlock(&parts_mu);
    }
    if (p && !ok) part_free(p);
    if (!ok) __atomic_add_fetch(&others, 1, __ATOMIC_RELAXED);
    return ok;
}
int hos_ps5_shader_index_close(void *db) {
    struct part *const p = part_of(db);
    if (!p) return 0;
    pthread_mutex_lock(&p->writing);   /* (the write under way ends first) */
    pthread_mutex_unlock(&p->writing);
    pthread_mutex_lock(&parts_mu);
    for (int i = 0; i < PARTS; i++)
        if (parts[i] == p) __atomic_store_n(&parts[i], NULL, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&parts_mu);
    part_free(p);
    return 1;
}
void hos_ps5_shader_index_limit(void *db, uint64_t bytes) {
    struct part *const p = part_of(db);
    if (p) __atomic_store_n(&p->most, bytes, __ATOMIC_RELAXED);
}
static int has_room(struct part *p, size_t size) {   /* (as Mesa counts it) */
    return __atomic_load_n(&p->data_end, __ATOMIC_RELAXED) - HEAD + size + BEFORE <= __atomic_load_n(&p->most, __ATOMIC_RELAXED);
}
int hos_ps5_shader_index_room(void *db, size_t size, int *room) {
    struct part *const p = part_of(db);
    if (p) *room = has_room(p, size);
    return p != NULL;
}
/* The entry of the whole key, the newest: its bytes (malloc'd) and where it was; NULL: none */
static void *entry_read(struct part *p, const uint8_t *key, size_t *size, struct at *e) {
    for (uint32_t before = UINT32_MAX;; before = e->where) {
        pthread_mutex_lock(&p->mu);
        const int got = find(p, hash_of(key), before, e);
        pthread_mutex_unlock(&p->mu);
        unsigned char *const b = got ? malloc(BEFORE + (size_t)e->size) : NULL;
        if (!b) return NULL;
        if (read_at(p->data, b, BEFORE + (size_t)e->size, e->where) == BEFORE + (size_t)e->size && !memcmp(b, key, KEY)) {
            uint32_t crc, n;
            memcpy(&crc, b + KEY, 4), memcpy(&n, b + KEY + 4, 4);
            if (n == e->size && util_hash_crc32(b + BEFORE, n) == crc) {
                memmove(b, b + BEFORE, n);
                *size = n;
                return b;
            }
        }
        free(b);   /* (another key's, or damaged: an older one may be it) */
    }
}
int hos_ps5_shader_index_read(void *db, const uint8_t *key, size_t *size, void **bytes) {
    struct part *const p = part_of(db);
    struct at e;
    if (p) *bytes = entry_read(p, key, size, &e);
    return p != NULL;
}
int hos_ps5_shader_index_write(void *db, const uint8_t *key, const void *bytes, size_t size, int *written) {
    struct part *const p = part_of(db);
    if (!p) return 0;
    *written = 0;
    pthread_mutex_lock(&p->writing);
    const uint64_t where = p->data_end, end = where + BEFORE + size;
    struct at e;
    size_t n;
    void *const there = size && size < UINT32_MAX / 2 && hash_of(key) && has_room(p, size) && end <= UINT32_MAX ? entry_read(p, key, &n, &e) : p;
    unsigned char *const b = there ? NULL : malloc(BEFORE + size);
    if (b) {
        const uint32_t len = (uint32_t)size, crc = util_hash_crc32(bytes, size);
        memcpy(b, key, KEY), memcpy(b + KEY, &crc, 4), memcpy(b + KEY + 4, &len, 4), memcpy(b + BEFORE, bytes, size);
        unsigned char r[RECORD];
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        const uint64_t hash = hash_of(key), when = (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
        memcpy(r, &hash, 8), memcpy(r + 8, &len, 4), memcpy(r + 12, &when, 8), memcpy(r + 20, &where, 8);
        /* (in that order; one that fails is written over. A CRC32 of 0 is no entry to Mesa: not written) */
        if (crc && write_at(p->data, b, BEFORE + size, where) && write_at(p->list, r, RECORD, p->list_end)) {
            pthread_mutex_lock(&p->mu);
            *written = add(p, (struct at){hash, (uint32_t)where, len});
            pthread_mutex_unlock(&p->mu);
            __atomic_store_n(&p->data_end, end, __ATOMIC_RELAXED), p->list_end += RECORD;
        }
        free(b);
    }
    if (there != p) free(there);
    pthread_mutex_unlock(&p->writing);
    return 1;
}
int hos_ps5_shader_index_remove(void *db, const uint8_t *key, int *removed) {
    struct part *const p = part_of(db);
    if (!p) return 0;
    struct at e;
    size_t n;
    void *const b = entry_read(p, key, &n, &e);
    if ((*removed = b != NULL)) {
        pthread_mutex_lock(&p->mu);
        take_away(p, e);
        pthread_mutex_unlock(&p->mu);
    }
    free(b);
    return 1;
}
void hos_ps5_shader_index_note(char *to, size_t cap) {
    uint64_t entries = 0, bytes = 0;
    unsigned n = 0;
    pthread_mutex_lock(&parts_mu);
    for (int i = 0; i < PARTS; i++)
        if (parts[i]) n++, entries += __atomic_load_n(&parts[i]->n, __ATOMIC_RELAXED), bytes += sizeof *parts[i] + (uint64_t)parts[i]->room * sizeof(struct at);
    pthread_mutex_unlock(&parts_mu);
    snprintf(to, cap, "its list: %llu entries of %u parts in %llu KB, %llu parts in Mesa's own way (HOOKSHOT_PS5_CACHE_LIST)",
             (unsigned long long)entries, n, (unsigned long long)bytes >> 10, (unsigned long long)__atomic_load_n(&others, __ATOMIC_RELAXED));
}
#endif /* __PROSPERO__ || HOOKSHOT_PS5_HOST_MODEL */
