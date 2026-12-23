/* The list of what is in the driver's shader cache, kept small (ps5_shader_index.c), for ps5_shader_cache.c's wraps. db: the driver's struct of
   a part. Each says 1 when the part is opened here and the answer is its own, 0 when it is Mesa's: then Mesa's own function is to be asked */
#ifndef HOS_PS5_SHADER_INDEX_H
#define HOS_PS5_SHADER_INDEX_H
#include <stddef.h>
#include <stdint.h>
int hos_ps5_shader_index_open(void *db, const char *path);
int hos_ps5_shader_index_close(void *db);
void hos_ps5_shader_index_limit(void *db, uint64_t bytes);
int hos_ps5_shader_index_room(void *db, size_t size, int *room);
int hos_ps5_shader_index_read(void *db, const uint8_t *key, size_t *size, void **bytes);   /* (*bytes: malloc'd, or NULL for none) */
int hos_ps5_shader_index_write(void *db, const uint8_t *key, const void *bytes, size_t size, int *written);
int hos_ps5_shader_index_remove(void *db, const uint8_t *key, int *removed);
void hos_ps5_shader_index_note(char *to, size_t cap);
#endif
