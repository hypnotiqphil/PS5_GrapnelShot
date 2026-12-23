/* (tests/test_ps5_shader_index.py) host/posix/ps5_shader_index.c over files made by the test, as Mesa writes them:
     ps5_shader_index_test <part's folder> <what> [n]
   "read <n>": entries 0 to n - 1 are there with their own bytes, n + 7 is not; "write <from> <to>"; "many": looks from four threads while one
   writes; "stays": the part is not opened here. Entries are made from their number, here and in the .py alike (entry()). */
#include "ps5_shader_index.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* (Mesa's util_hash_crc32: no last inversion) */
uint32_t util_hash_crc32(const void *data, size_t size) {
    uint32_t c = 0xffffffffu;
    for (const unsigned char *p = data; size--; p++) {
        c ^= *p;
        for (int i = 0; i < 8; i++) c = c >> 1 ^ (c & 1 ? 0xedb88320u : 0);
    }
    return c;
}
static uint64_t mix(uint64_t x) {
    x ^= x >> 30, x *= 0xbf58476d1ce4e5b9ull, x ^= x >> 27, x *= 0x94d049bb133111ebull;
    return x ^ x >> 31;
}
static size_t entry(uint32_t i, uint8_t key[32], uint8_t *bytes) {
    for (uint64_t k = 0; k < 4; k++) {
        const uint64_t v = mix((uint64_t)i * 4 + k + 1);
        memcpy(key + k * 8, &v, 8);
    }
    const size_t n = 1 + mix(i + 77) % 900;
    for (size_t k = 0; k < n; k++) bytes[k] = (uint8_t)(i * 31 + k);
    return n;
}
static char db[0x78];   /* (the driver's struct: only its address counts here) */
static int there(uint32_t i) {
    uint8_t key[32], want[1000];
    const size_t n = entry(i, key, want);
    size_t got = 0;
    void *b = NULL;
    assert(hos_ps5_shader_index_read(db, key, &got, &b));
    if (!b) return 0;
    assert(got == n && !memcmp(b, want, n));
    free(b);
    return 1;
}
static int put(uint32_t i) {
    uint8_t key[32], bytes[1000];
    const size_t n = entry(i, key, bytes);
    int written = -1;
    assert(hos_ps5_shader_index_write(db, key, bytes, n, &written));
    return written;
}
static int upto;
static void *looks(void *arg) {
    for (uint32_t k = 0, i = (uint32_t)(uintptr_t)arg; k < 6000; k++, i = i * 48271u % 2147483647u) {
        const uint32_t e = i % 1200;
        const int must = e < 1000 || (int)e < __atomic_load_n(&upto, __ATOMIC_ACQUIRE);
        if (!there(e)) assert(!must);
    }
    return NULL;
}
int main(int c, char **v) {
    assert(c > 2);
    int room = 0, r = 0;
    uint8_t key[32], bytes[1000];
    if (!strcmp(v[2], "stays")) {
        assert(!hos_ps5_shader_index_open(db, v[1]) && !hos_ps5_shader_index_room(db, 1, &room) && !hos_ps5_shader_index_close(db));
        puts("stays Mesa's");
        return 0;
    }
    if (!hos_ps5_shader_index_open(db, v[1])) return puts("NOT OPENED"), 2;
    if (!strcmp(v[2], "read")) {
        const uint32_t n = (uint32_t)atoi(v[3]);
        for (uint32_t i = 0; i < n; i++) if (!there(i)) return printf("entry %u is missing\n", i), 1;
        assert(!there(n + 7));
    } else if (!strcmp(v[2], "write")) {
        for (uint32_t i = (uint32_t)atoi(v[3]); i < (uint32_t)atoi(v[4]); i++) assert(!there(i) && put(i) && there(i) && !put(i));
        /* room: as Mesa counts it, and a full part takes no more */
        assert(hos_ps5_shader_index_room(db, 1000, &room) && room);
        hos_ps5_shader_index_limit(db, 20000);
        assert(hos_ps5_shader_index_room(db, 1, &room) && !room && !put(900000) && !there(900000));
        hos_ps5_shader_index_limit(db, 200u << 20);
        /* thrown out, and written again: both under the same key, the newest counts */
        assert(entry(3, key, bytes) && hos_ps5_shader_index_remove(db, key, &r) && r && !there(3) && hos_ps5_shader_index_remove(db, key, &r) && !r);
        assert(put(3) && there(3));
        /* nothing, and a key that is no hash, are not entries */
        assert(hos_ps5_shader_index_write(db, key, bytes, 0, &r) && !r);
        memset(key, 0, 32);
        assert(hos_ps5_shader_index_write(db, key, bytes, 10, &r) && !r);
    } else {   /* "many": 0 to 999 are there, 1000 to 1199 come while others look */
        pthread_t t[4];
        upto = 1000;
        for (uintptr_t i = 0; i < 4; i++) pthread_create(&t[i], NULL, looks, (void *)(i + 1));
        for (uint32_t i = 1000; i < 1200; i++) {
            assert(put(i));
            __atomic_store_n(&upto, (int)i + 1, __ATOMIC_RELEASE);
        }
        for (int i = 0; i < 4; i++) pthread_join(t[i], NULL);
    }
    char note[200];
    hos_ps5_shader_index_note(note, sizeof note);
    puts(note);
    assert(hos_ps5_shader_index_close(db) && !hos_ps5_shader_index_close(db));
    return 0;
}
