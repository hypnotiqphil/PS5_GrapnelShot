/* (mesa_cache_db_multipart.c's own: a look goes from part to part, from the one that had the last; a write takes the first with room) */
#include "ps5_shader_cache_fake.h"
void *mesa_cache_db_multipart_read_entry(struct multipart *c, const uint8_t *key, size_t *size) {
    const unsigned from = __atomic_load_n(&c->last_read, __ATOMIC_RELAXED);
    for (unsigned i = 0; i < FAKE_PARTS; i++) {
        const unsigned p = (from + i) % FAKE_PARTS;
        void *r = mesa_cache_db_read_entry(c->parts[p], key, size);
        if (r) {
            __atomic_store_n(&c->last_read, p, __ATOMIC_RELAXED);
            return r;
        }
    }
    return NULL;
}
_Bool mesa_cache_db_multipart_entry_write(struct multipart *c, const uint8_t *key, const void *blob, size_t size) {
    unsigned p = __atomic_load_n(&c->last_written, __ATOMIC_RELAXED);
    for (unsigned i = 0; i < FAKE_PARTS && !mesa_cache_db_has_space(c->parts[p], size); i++) p = (p + 1) % FAKE_PARTS;
    __atomic_store_n(&c->last_written, p, __ATOMIC_RELAXED);
    return mesa_cache_db_entry_write(c->parts[p], key, blob, size);
}
