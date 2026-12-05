"""(grapnel) Exact texture staleness, the blocks hash memo and zero depth clears (Longshot #2343, by way of PS5 Longshot Plus).

Takes gone_note and texture_still_resolved out of gpu/vk/vk_texture.cpp as they are, compiles them with a destroy generation of
their own and runs them: a handle resolved to a texture stands while other textures go, not once its own went or a placeholder
retirement made every view stale, nor past what the log holds, nor for nothing resolved (id 0); a texture with no creation number
going makes every view stale. Then reads vk_texture.cpp and vk_draw.cpp: every bump of the destroy generation goes through
gone_note (destroy_later, each texture the compaction moves, the placeholder retirement as all); the handle cache keeps the
texture's creation number and stands a hit only when the switch is on and the slot's version is the same; the three switches are
off at =0; the memo takes the generation before it hashes; the depth clear does what upload_all_zero's clear does. No Vulkan,
no game.

    python -I -B tests/test_exact_stale.py [--cxx g++]
"""
import argparse
import re
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
TEX = (ROOT / "gpu" / "vk" / "vk_texture.cpp").read_text(encoding="utf-8")
DRAW = (ROOT / "gpu" / "vk" / "vk_draw.cpp").read_text(encoding="utf-8")


def cut(text, start, end_marker="\n}\n"):
    i = text.index(start)
    return text[i:text.index(end_marker, i) + len(end_marker)]


FIXTURE = r'''
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)
uint64_t destroy_gen = 1;
@GONE@
@STILL@
int main() {
    const uint64_t a = destroy_gen;           // texture 7 resolved here
    gone_note(3), gone_note(9);               // others go
    CHECK(destroy_gen == a + 2);
    CHECK(texture_still_resolved(7, a, destroy_gen));
    gone_note(7);                             // its own goes
    CHECK(!texture_still_resolved(7, a, destroy_gen));
    const uint64_t b = destroy_gen;           // texture 7 again (a new one has a new number; the old number stays gone)
    CHECK(texture_still_resolved(5, b, destroy_gen));
    gone_note(kGoneAll);                      // a placeholder retirement: every view
    CHECK(!texture_still_resolved(5, b, destroy_gen));
    const uint64_t c = destroy_gen;
    gone_note(0);                             // a texture with no number: as every view
    CHECK(!texture_still_resolved(5, c, destroy_gen));
    CHECK(!texture_still_resolved(0, destroy_gen, destroy_gen));   // nothing resolved
    const uint64_t d = destroy_gen;
    for (uint32_t i = 0; i < kGoneLog / 2; i++) gone_note(100);    // further back than the log holds
    CHECK(!texture_still_resolved(5, d, destroy_gen));
    const uint64_t e = destroy_gen;
    CHECK(texture_still_resolved(5, e, destroy_gen));               // nothing went since
    std::puts("ok");
    return 0;
}
'''


def code_checks():
    bumps = [m.start() for m in re.finditer(r"destroy_gen\+\+", TEX)]
    gone = cut(TEX, "void gone_note(uint32_t id) {")
    assert len(bumps) == 1 and "destroy_gen++" in gone, "a bump of destroy_gen outside gone_note"
    later = cut(TEX, "void destroy_later(Texture& tex) {")
    assert "gone_note(tex.id);" in later, "destroy_later does not name its texture"
    compact = cut(TEX, "void compact_step(uint64_t completed) {")
    assert "gone_note(t->id);" in compact, "the compaction does not name each texture it moves"
    assert "gone_note(kGoneAll);" in TEX, "the placeholder retirement does not make every view stale"
    assert "uint32_t tex_id;" in DRAW and "tex && view ? tex->id : 0}" in DRAW, "the handle cache does not keep the texture's number"
    m = re.search(r"if \(exact && it != handle_hits\(\)\.end\(\) && it->second\.version == version && "
                  r"it->second\.destroy_gen != dgen &&\s+texture_still_resolved\(it->second\.tex_id, it->second\.destroy_gen, dgen\)\)",
                  DRAW)
    assert m, "the handle cache stands a hit without the switch, the slot's version or the going log"
    for name, text in (("RX_VK_EXACT_STALE", DRAW), ("RX_VK_HASH_MEMO", TEX), ("RX_VK_DEPTH_ZERO", TEX)):
        assert re.search(r'getenv\("%s"\); return !\(e && env_value_off\(e\)\)' % name, text), name + " is not off at =0"
    memo = cut(TEX, "uint64_t blocks_hash_memoized(const Texture& tex, uint64_t total) {")
    assert memo.index("gen0 = memory_generation();") < memo.index("astc_reuse::Hasher h;"), "the memo's generation after the hash"
    assert "memory_written_since(guest, total, it->second.gen)" in memo
    assert "ScratchBytes scratch;" in memo, "the memo's hash does not use the console's scratch type"
    assert "tex.blocks_hash = blocks_hash_memoized(tex, total);" in cut(TEX, "bool reuse_upload(Texture& tex, uint64_t total) {")
    inner = cut(TEX, "bool upload_inner(Texture& tex, const Ranges* dirty) {")
    dz = inner[inner.index("(RX_VK_DEPTH_ZERO)"):]
    dz = dz[:dz.index("dz_not++;")]
    for need in ("!large_zero_checked", "!dirty", "VK_IMAGE_ASPECT_DEPTH_BIT", "ScratchBytes zs;", "texture_resident_flush(&tex);",
                 "gt_note_tex(gt::UP_ZERO_DS, tex);", "vkCmdClearDepthStencilImage(upload_cmd(), tex.image, VK_IMAGE_LAYOUT_GENERAL"):
        assert need in dz, "the zero depth clear lacks " + need


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    code_checks()
    gone = TEX[TEX.index("constexpr uint32_t kGoneLog"):]
    gone = gone[:gone.index("\n}\n") + 3]
    still = cut(TEX, "bool texture_still_resolved(uint32_t id, uint64_t since, uint64_t now) {")
    src = FIXTURE.replace("@GONE@", gone).replace("@STILL@", still)
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / "t.cpp", Path(d) / "t"
        c.write_text(src, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-O1", "-Wall", "-Werror", str(c), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("PASS: a handle stands while other textures go, and only then; every going is logged; the three switches are off at =0")


if __name__ == "__main__":
    main()
