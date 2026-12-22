/* (tests/ps5_shader_cache_test.c) a stand-in for Mesa's cache in parts, by the names and the ways of the real one */
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#define FAKE_PARTS 5
#define FAKE_OLD 500   /* (an entry there from the start, in a part of its own) */
struct part;
struct multipart { struct part *parts[FAKE_PARTS]; unsigned last_read, last_written; };
extern atomic_int fake_disk_ms, fake_written, fake_twice, fake_writing, fake_most_at_once, fake_found, fake_closed;
void fake_open(struct multipart *c);
int fake_busy_seen(void);
void *mesa_cache_db_multipart_read_entry(struct multipart *c, const uint8_t *key, size_t *size);
_Bool mesa_cache_db_multipart_entry_write(struct multipart *c, const uint8_t *key, const void *blob, size_t size);
void mesa_cache_db_multipart_close(struct multipart *c);
void *mesa_cache_db_read_entry(struct part *p, const uint8_t *key, size_t *size);
_Bool mesa_cache_db_entry_write(struct part *p, const uint8_t *key, const void *blob, size_t size);
_Bool mesa_cache_db_has_space(struct part *p, size_t size);
