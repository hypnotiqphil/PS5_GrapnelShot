"""(grapnel) Null guards in the actor jobs' loops (nx2/oot_patches.py patch_proc_guard, from rimidalv333's Longshot Oberon's PG1).

Builds lifted text shaped as the lift writes f_800f9cb0 and f_800fb340 at the five places, and checks: each place gets its guard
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
L_800fa10c:;
    return;
}
void f_800fb340(Ctx *__restrict A64_NOESC c) {
L_800fc0ac:;
    c->x[22]=recomp_load64(c,c->x[24] + 0);
    c->x[19]=recomp_load64(c,c->x[22] + 208);
L_800fc0a0:;
    return;
}
void f_80dfe000(Ctx *__restrict A64_NOESC c) {
L_800fa16c:;
    return;
}
'''


def main():
    out, found = oot_patches.patch_proc_guard(LIFTED)
    assert found == 5, found
    for site, label in ((1, "L_800fa10c"), (2, "L_800fa10c"), (3, "L_800fa10c"), (4, "L_800fc0a0"), (5, "L_800fc0a0")):
        assert out.count("hos_oot_proc_guard(%d); goto %s;" % (site, label)) == 1, site
    assert out.count(oot_patches.PG_DECL) == 1
    assert "void f_80dfe000(Ctx *__restrict A64_NOESC c) {\nL_800fa16c:;\n    return;" in out, "another function was changed"
    # (the entry tested before the read through it, its +208 before it is used)
    fb = out[out.index("void f_800fb340"):]
    assert fb.index("hos_oot_proc_guard(4)") < fb.index("c->x[19]=recomp_load64(c,c->x[22] + 208);") < fb.index("hos_oot_proc_guard(5)")
    assert oot_patches.patch_proc_guard(out) == (out, 5), "a second run changed the text"
    assert oot_patches.patch_proc_guard("#include \"a64.h\"\nvoid f_1(Ctx *c) {\n}\n")[1] == 0
    text, counts, lines = oot_patches.patch_file(LIFTED, "chunk_test.c", protect_hearts=True)
    assert counts["proc guards"] == 5 and any("PG1" in l for l in lines), counts
    host = (ROOT / "host" / "oot_heap_retry.c").read_text(encoding="utf-8")
    assert "void hos_oot_proc_guard(int site) {" in host
    print("PASS: the actor jobs' null guards at the 5 places, once, counted for the report, the host's hook there")


if __name__ == "__main__":
    main()
