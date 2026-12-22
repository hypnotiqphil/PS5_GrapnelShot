"""The console's rules that hold down the renderer's memory while a scene loads (gpu/vk/load_peak.h; no game, no GPU): the rules
themselves (test_load_peak.cpp, Grapnel's), staging() of vk_texture.cpp cut out and run as the console builds it
(load_peak_staging_test.cpp), and that the eviction pass and the allocator still ask for theirs. All three were lost once, with
their settings still in the console's file (eeab8114, until 2026-12-21)."""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import between, block   # noqa: E402

RUN_ALL_ARGS = ["--cxx", "g++"]   # (tests/run_all.py reads it)

ROOT = Path(__file__).resolve().parents[1]


def check_source(tex, vma):
    frame = block(tex, "void texture_frame(uint64_t completed) {")
    # (the pass takes nothing recorded work may still read; what it lets go is freed after its loop, never before)
    assert "if (tex->last_value > completed" in frame, "the pass takes textures the GPU may still read"
    free_now = frame.index('getenv("RX_VK_EVICT_FREE_NOW")')
    assert frame.index("destroy_later(*tex, completed);") < free_now, "the pass's own freeing is before its eviction"
    freeing = frame[free_now:]
    send = block(tex, "size_t dead_send(uint64_t completed, uint64_t& sent) {")
    assert "load_peak::reapable(d.value, completed, frame_no, 0, 0)" in send, "freed without asking whether the GPU is done"
    assert send.index("d.pool_key ||") < send.index("destroy_image_later("), "a pooled target's image is destroyed"
    assert freeing.index("dead_send(completed, sent)") < freeing.index("reap_now(UINT64_MAX, true)"), "short of memory: sent, then destroyed"
    assert 'getenv("RX_VK_VMA_BLOCK_MB")' in block(vma, "bool vma_init(") if "bool vma_init(" in vma else 'getenv("RX_VK_VMA_BLOCK_MB")' in vma, \
        "the allocator's block size is not read"
    assert vma.index('getenv("RX_VK_VMA_BLOCK_MB")') < vma.index("return vmaCreateAllocator("), "read after the allocator is made"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    check_source(tex, (ROOT / "gpu/vk/vk_vma.cpp").read_text(encoding="utf-8"))
    cut = between(tex, "#ifdef __PROSPERO__\n// (ps5, 2026-11-12) RX_VK_STAGING_RECHECK=1", "Staging staging(uint64_t n, uint64_t align = 256) {")
    cut = block(tex, "struct Arena {") + ";\nstd::vector<Arena> arenas;\nconstexpr uint64_t kArena = 16ull << 20;\n" + \
        block(tex, "struct Staging {") + ";\nuint64_t completed_value = 0;\n" + cut + block(tex, "Staging staging(uint64_t n, uint64_t align = 256) {")
    with tempfile.TemporaryDirectory(prefix="load-peak-") as tmp:
        d = Path(tmp)
        (d / "cut.inc").write_text(cut, encoding="utf-8")
        for src, name, extra in (("test_load_peak.cpp", "rules", []),
                                 ("load_peak_staging_test.cpp", "staging", ["-D__PROSPERO__", '-DCUT="%s"' % (d / "cut.inc")])):
            subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", *extra, str(ROOT / "tests" / src), "-o", str(d / name)], check=True)
        subprocess.run([str(d / "rules")], check=True)
        for on in "10":   # (the setting on, and off: as it was)
            subprocess.run([str(d / "staging"), on], check=True)


if __name__ == "__main__":
    main()
