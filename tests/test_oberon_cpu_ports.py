"""(grapnel) Longshot's CPU savings ported through rimidalv333's Longshot Oberon: the recordings handed off (#1780, host/nvn_native.c),
the replay's progress from the timeline as last read (#1994, gpu/vk/vk_replay.cpp), the per-thread object cache (HOS_OBJ_CACHE) and
the mutex index (HOS_MUTEX_IX, host/nn_os_sync.c). Reads the sources for each piece where it belongs and its switch. No game.

    python -I -B tests/test_oberon_cpu_ports.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def main():
    nvn = (ROOT / "host/nvn_native.c").read_text(encoding="utf-8")
    on = between(nvn, "static int rec_handoff_on(void) {", "\n}\n")
    assert 'getenv("HOS_NVN_REC_HANDOFF")' in on and "v = !e || !*e || *e != '0';" in on, "the hand-off's switch: on unless 0"
    begin = between(nvn, "NV(nvnCommandBufferBeginRecording) {", "\n}\n")
    assert "rec_begin(r);" in begin and "r->cur = r->seg;" not in begin
    end = between(nvn, "NV(nvnCommandBufferEndRecording) {", "\n}\n")
    assert "uint8_t *copy = rec_end(cmd_host(o));" in end and "flatten(r->seg" not in end
    re_ = between(nvn, "static uint8_t *rec_end(cmd_rec *r) {", "\n}\n")
    assert "(REC_PREFIX + n) * 2 < cap) return flatten(" in re_, "under half full: copied as before"
    assert "pre->magic = COPY_MAGIC;" in re_ and "r->seg = fresh, r->cur = fresh, r->end = fresh + cap;" in re_
    assert "if (!fresh) die(" in re_

    rep = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    assert "const bool on = !e || atoi(e) != 0;" in between(rep, "bool replayed_cache_on() {", "\n}\n")
    assert "completed_seen.compare_exchange_weak" in between(rep, "uint64_t completed() {", "\n}\n")
    gr = between(rep, "uint64_t get_replayed() {", "\n}\n")
    assert "& 63) return completed_seen.load" in gr and "if (!hold && replayed_cache.load" in gr, "a held answer is never cached"
    start = between(rep, "bool replay_start() {", "VkSemaphoreTypeCreateInfo ti")
    assert "replayed_cache_on();" in start, "the switch read before the timeline is made"

    sync = (ROOT / "host/nn_os_sync.c").read_text(encoding="utf-8")
    assert "uint32_t ix;" in between(sync, "typedef struct Obj {", "SRWLOCK lk;"), "the index kept before owner (not cleared on reuse)"
    ob = between(sync, "static Obj *obj(uint64_t key, int kind) {", "\n}\n")
    assert "if (kind == K_MUTEX && mx_ix_valid(key) && mx_ix_on()) return obj_mutex_ix(key);" in ob   # (v13: MX_IX_GUARD)
    ix = between(sync, "static Obj *obj_mutex_ix(uint64_t key) {", "\n}\n")
    assert "__atomic_load_n(&o->key, __ATOMIC_RELAXED) == key && __atomic_load_n(&o->kind, __ATOMIC_ACQUIRE) == K_MUTEX" in ix
    nock = between(sync, "static Obj *obj_nockpt(uint64_t key, int kind) {", "\n}\n")
    assert 'entries = obj_cache_entries(getenv("HOS_OBJ_CACHE"));' in nock and "return obj_lookup_cached(key, kind, entries);" in nock
    assert "enum { OBJ_CACHE_DEFAULT = 8192 };" in sync, "the console's 8192 entries a thread"
    print("PASS: recordings handed off (#1780), the replay's progress cached (#1994), the object cache and the mutex index, "
          "each with its switch")


if __name__ == "__main__":
    main()
