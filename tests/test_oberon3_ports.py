"""(grapnel v13) What came from Longshot Oberon 3.0 (rimidalv333, GPL-3.0) outside the game's lifted code (the PG1b/PG1c guards
have tests/test_oot_proc_guard.py):

- MX_IX_GUARD (host/nn_os_sync.c): the mutex index reads the game's MutexType only for a key in the guest space past its
  first megabyte (mx_ix_valid, run here at its edges: 0x10 was the NuCachedSource2 crash), in obj() and FinalizeMutex, which
  takes the index's number out of the game's word;
- NP1 (host/hos_thread.c): on the console the game's online library's threads (nn.npln*) are not started unless HOS_NPLN=1,
  marked started with no host thread, which hos_thread_join answers at once;
- FS_WAIT2 and PIPE_BRIEF_WAIT (gpu/vk/vk_draw.cpp): a screen-sized pass is never left out while its shader or pipeline is
  made (RX_VK_FS_PIPE_SKIP=1: as before), and the console's pipeline wait is 6 ms when unset.

    python -I -B tests/test_oberon3_ports.py [--cc cc]
"""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

RUN_ALL_ARGS = []   # (the system C compiler: cc)

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="cc")
    a = ap.parse_args()
    sync = (ROOT / "host" / "nn_os_sync.c").read_text(encoding="utf-8")
    valid = re.search(r"static inline int mx_ix_valid\(uint64_t key\) \{[^}]*\}", sync).group()
    assert "if (kind == K_MUTEX && mx_ix_valid(key) && mx_ix_on()) return obj_mutex_ix(key);" in sync
    fin = sync[sync.index("HLE(_ZN2nn2os13FinalizeMutexEPNS0_9MutexTypeE) {"):]
    fin = fin[:fin.index("\n}\n")]
    assert "if (mx_ix_valid(ARG(0)) && mx_ix_on()) __atomic_store_n((uint32_t *)GP(ARG(0) + MX_IX_OFFSET), 0u" in fin
    assert fin.index("mx_ix_valid") < fin.index("drop(ARG(0));")
    src = ("#include <stdint.h>\n#include <stdio.h>\n#define HOS_GUEST_SPACE (1ULL << 39)\n" + valid + "\n"
           "int main(void) {\n"
           "  if (mx_ix_valid(0) || mx_ix_valid(0x10) || mx_ix_valid(0x18) || mx_ix_valid(0xfffff)) return 1;\n"
           "  if (!mx_ix_valid(0x100000) || !mx_ix_valid(0x84b6c460ULL) || !mx_ix_valid((1ULL << 39) - 0x101)) return 2;\n"
           "  if (mx_ix_valid((1ULL << 39) - 0x100) || mx_ix_valid(1ULL << 39) || mx_ix_valid(~0ULL)) return 3;\n"
           "  puts(\"ok\"); return 0;\n}\n")
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / "t.c", Path(d) / "t"
        c.write_text(src, encoding="utf-8")
        subprocess.run([a.cc, "-std=gnu11", "-Wall", "-Werror", str(c), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

    thread = (ROOT / "host" / "hos_thread.c").read_text(encoding="utf-8")
    start = thread[thread.index("void hos_thread_start(HosThread *t) {"):]
    start = start[:start.index("\n}\n")]
    np1 = start.index('if (!strncmp(t->name, "nn.npln", 7) && !env_on("HOS_NPLN")) {')
    assert start.index("t->started = 1;") < np1 < start.index("CreateThread("), "NP1 not before the host thread is made"
    assert start.rfind("#ifdef __PROSPERO__", 0, np1) >= 0 and start.index("#endif", np1) < start.index("CreateThread(")
    join = thread[thread.index("void hos_thread_join(HosThread *t) {"):]
    assert join[:join.index("\n}\n")].split("\n")[1].strip() == "if (!t->handle) return;", "a join of an unstarted thread waits"

    draw = (ROOT / "gpu" / "vk" / "vk_draw.cpp").read_text(encoding="utf-8")
    assert 'static const bool fs_pipe_skip = env_on("RX_VK_FS_PIPE_SKIP");' in draw
    assert ("const bool fullscreen_pass = !fs_pipe_skip && !d.mesh && !d.indirect && d.count > 0 && d.count <= 6 && at.n >= 1 &&"
            in draw)
    assert "if (!fullscreen_pass && legacy_translation_skip && targets_persistent(at))" in draw
    assert "if (!always_wait && !fullscreen_pass && translate_wait_ms >= 0 && targets_persistent(at)) {" in draw
    assert "const bool may_skip = !always_wait && !fullscreen_pass && targets_persistent(at) && !writes_memory(p);" in draw
    wait = draw[draw.index("double pipe_wait_budget_ms() {"):]
    wait = wait[:wait.index("\n}\n")]
    assert "#ifdef __PROSPERO__\n        const double v = e ? quick_pipe::wait_ms(e, &bad) : 6.0;" in wait
    print("PASS: the mutex index reads only real mutexes, the online library's threads stay unstarted on the console, and "
          "screen-sized passes wait for their pipelines (6 ms on the console when unset)")


if __name__ == "__main__":
    main()
