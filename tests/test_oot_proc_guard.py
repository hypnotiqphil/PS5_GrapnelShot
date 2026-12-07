"""(grapnel) Null guards in the actor jobs' loops (nx2/oot_patches.py patch_proc_guard, from rimidalv333's Longshot Oberon's PG1).

Builds lifted text shaped as the lift writes the six functions at the twelve places (PG1, and PG1b/PG1c from Oberon 3.0), and checks: each place gets its guard
once (a null entry skips to that loop's next one, through host/oot_heap_retry.c hos_oot_proc_guard), the declaration once, a
second run changes nothing, other text is left alone, patch_file counts them for report(), and the host's hook exists. No game.

    python -I -B tests/test_oot_proc_guard.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import oot_patches  # noqa: E402

LIFTED = '''#include "a64.h"
void f_800f9cb0(Ctx *__restrict A64_NOESC c) {
    c->x[23]=recomp_load64(c,c->x[20] + 160);
L_800fa11c:;
if (!((c->n == c->v) && !c->z)) { { A64_POLL(c); goto L_800fa004; } }
    c->x[8]=recomp_load64(c,c->x[23] + 256);
L_800fa16c:;
    c->x[9]=recomp_load64(c,c->x[23] + 264);
L_800fa198:;
    c->x[0]=c->x[23];
    c->x[8] = recomp_load64(c,(c->x[8] + c->x[9]));
    c->x[10]=recomp_load64(c,c->x[8] + 264);
L_800fa10c:;
L_800fa3d8:;
    return;
}
void f_800fb340(Ctx *__restrict A64_NOESC c) {
L_800fc0ac:;
    c->x[22]=recomp_load64(c,c->x[24] + 0);
    c->x[19]=recomp_load64(c,c->x[22] + 208);
L_800fc0a0:;
L_800fc4f0:;
    recomp_store64(c,c->x[24] + 16,c->x[8]);
L_800fc5c8:;
    return;
}
void f_836e4b00(Ctx *__restrict A64_NOESC c) {
    c->x[8]=recomp_load64(c,c->x[2] + 0);
    c->x[11]=g_module_base + 0x836e4000ULL + (int64_t)23027712;
L_836e4b2c:;
    c->x[10]=recomp_load64(c,c->x[2] + 0);
    c->x[11]=g_module_base + 0x836e4000ULL + (int64_t)23027712;
L_836e4c18:;
    return;
}
void f_83226b50(Ctx *__restrict A64_NOESC c) {
L_83226ba4:;
    recomp_store64(c,c->x[22] + 16,c->x[21]);
L_83226c90:;
    return;
}
void f_83228c90(Ctx *__restrict A64_NOESC c) {
L_83228e68:;
    recomp_store64(c,c->x[27] + 16,c->x[20]);
L_83228f80:;
    return;
}
void f_800fad00(Ctx *__restrict A64_NOESC c) {
L_800fad9c:;
    recomp_store64(c,c->x[27] + 16,c->x[20]);
    return;
}
void f_80dfe000(Ctx *__restrict A64_NOESC c) {
L_800fa16c:;
    return;
}
'''


def main():
    out, found = oot_patches.patch_proc_guard(LIFTED)
    # (f_800fad00 has no L_800fae68 here: its site 11 is left out, as a lift without that label would not compile)
    assert oot_patches.PG_PLACES == 12 and found == 11, found
    for site, label in ((1, "L_800fa10c"), (2, "L_800fa10c"), (3, "L_800fa10c"), (4, "L_800fc0a0"), (5, "L_800fc0a0"),
                        (6, "L_800fa3d8"), (7, "L_836e4c18"), (8, "L_836e4b2c"), (12, "L_800fc5c8")):
        assert out.count("hos_oot_proc_guard(%d); goto %s;" % (site, label)) == 1, site
    assert out.count("hos_oot_proc_guard(9); c->x[20] = c->x[21]; goto L_83226c90;") == 1
    assert out.count("hos_oot_proc_guard(10); c->x[20] = 0; goto L_83228f80;") == 1
    assert "hos_oot_proc_guard(11)" not in out, "a guard to a label its function lacks"
    assert out.count(oot_patches.PG_DECL) == 1
    assert "void f_80dfe000(Ctx *__restrict A64_NOESC c) {\nL_800fa16c:;\n    return;" in out, "another function was changed"
    # (the entry tested before the read through it, its +208 before it is used; site 6 right after its load)
    fb = out[out.index("void f_800fb340"):]
    assert fb.index("hos_oot_proc_guard(4)") < fb.index("c->x[19]=recomp_load64(c,c->x[22] + 208);") < fb.index("hos_oot_proc_guard(5)")
    f9 = out[out.index("void f_800f9cb0"):]
    assert f9.index("c->x[8] = recomp_load64(c,(c->x[8] + c->x[9]));") < f9.index("hos_oot_proc_guard(6)") < \
        f9.index("c->x[10]=recomp_load64(c,c->x[8] + 264);")
    assert oot_patches.patch_proc_guard(out) == (out, 11), "a second run changed the text"
    assert oot_patches.patch_proc_guard("#include \"a64.h\"\nvoid f_1(Ctx *c) {\n}\n")[1] == 0
    text, counts, lines = oot_patches.patch_file(LIFTED, "chunk_test.c", protect_hearts=True)
    assert counts["proc guards"] == 11 and any("PG1" in l for l in lines), counts
    host = (ROOT / "host" / "oot_heap_retry.c").read_text(encoding="utf-8")
    assert "void hos_oot_proc_guard(int site) {" in host and "static volatile long n[16];" in host and "site > 15" in host
    print("PASS: the null guards at the 12 places (PG1, PG1b, PG1c), once, only to a label in their function, counted for the "
          "report, the host's hook there with room for every site")

if __name__ == "__main__":
    main()
