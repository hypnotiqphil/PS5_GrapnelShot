/* (mesa_cache_db.c's own: a part, its lock held through each look and through a write until the disk has it) */
#include "ps5_shader_cache_fake.h"
#include <assert.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
struct entry { struct entry *next; size_t size; uint8_t key[20]; uint8_t blob[]; };
struct part {
    char head[0x69];
    char exclusive;           /* (where ps5_shader_cache.c looks for them) */
    uint32_t pad[2], times;
    pthread_mutex_t mu;
    struct entry *first;
    unsigned n;
};
_Static_assert(offsetof(struct part, exclusive) == 0x69 && offsetof(struct part, times) == 0x74, "the kit's driver archive");
atomic_int fake_disk_ms, fake_written, fake_twice, fake_writing, fake_most_at_once, fake_found, fake_closed;
int fake_busy_seen(void) { return fake_written > 0; }   /* (a write was made: a part may have been passed over) */
static struct entry *find(struct part *p, const uint8_t *key) {
    struct entry *e = p->first;
    while (e && memcmp(e->key, key, 20)) e = e->next;
    return e;
}
static void add(struct part *p, const uint8_t *key, const void *blob, size_t size) {
    struct entry *e = malloc(sizeof *e + size);
    memcpy(e->key, key, 20), memcpy(e->blob, blob, size);
    e->size = size, e->next = p->first, p->first = e, p->n++;
}
void fake_open(struct multipart *c) {
    for (int i = 0; i < FAKE_PARTS; i++) {
        c->parts[i] = calloc(1, sizeof(struct part));
        c->parts[i]->exclusive = 1;
        pthread_mutex_init(&c->parts[i]->mu, NULL);
    }
    c->last_read = c->last_written = 0;
    uint8_t k[20] = {0}, b[1000];
    const unsigned old = FAKE_OLD;   /* (key_of and blob_of) */
    const size_t n = 100 + old * 13 % 900;
    k[0] = (uint8_t)(old % 7), memcpy(k + 4, &old, 4);
    for (size_t j = 0; j < n; j++) b[j] = (uint8_t)(old * 31 + j);
    add(c->parts[3], k, b, n);
}
void *mesa_cache_db_read_entry(struct part *p, const uint8_t *key, size_t *size) {
    pthread_mutex_lock(&p->mu);
    __atomic_store_n(&p->times, 7, __ATOMIC_RELAXED);   /* (ps5_shader_cache.c puts it back to 0, without the lock: any order will do) */
    void *r = NULL;
    const struct entry *e = find(p, key);
    if (e) r = malloc(e->size), memcpy(r, e->blob, e->size), *size = e->size, fake_found++;
    pthread_mutex_unlock(&p->mu);
    return r;
}
_Bool mesa_cache_db_entry_write(struct part *p, const uint8_t *key, const void *blob, size_t size) {
    assert(!fake_closed);
    pthread_mutex_lock(&p->mu);
    const int now = ++fake_writing;
    if (now > fake_most_at_once) fake_most_at_once = now;
    if (find(p, key)) fake_twice++;
    else {
        if (fake_disk_ms) usleep((useconds_t)fake_disk_ms * 1000);   /* (its fflush) */
        add(p, key, blob, size);
        fake_written++;
    }
    fake_writing--;
    pthread_mutex_unlock(&p->mu);
    return 1;
}
_Bool mesa_cache_db_has_space(struct part *p, size_t size) {
    (void)size;
    pthread_mutex_lock(&p->mu);
    const _Bool r = p->n < 400;
    pthread_mutex_unlock(&p->mu);
    return r;
}
void mesa_cache_db_multipart_close(struct multipart *c) {
    (void)c;
    fake_closed = 1;
}
