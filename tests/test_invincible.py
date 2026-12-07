"""(grapnel v13) The Debug tab's Invincible row (Longshot #3255): host/hos_main.c oot_invincible, as Longshot's
game_core::invincible tests it.

Takes oot_invincible and its helpers out of hos_main.c as they are and runs them on a fake Link: his life component's
no-reaction ring, and the game's function (f_808f75e0) as it keeps the ring (on: a name not in it is added at its end; off, a
name in it empties it). Checks: off, nothing is asked; on, our name ("LSIV") goes in once through the game's function, its
hash passed through a pointer below the stack and the stack put back; each later update only reads; a map load (a new list)
puts it back; off takes it out through the game's function when it is the last name, and by hand when the game's own names
are there too (theirs kept in their order, the game's function not asked); a component of another class, or a list of a
size the game never makes, is left alone. Then the wiring: the menu row (for the run, never saved, hidden and off with the
tools off), the option id, and the call at Link's update. No game.

    python -I -B tests/test_invincible.py [--cc cc]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = []   # (the system C compiler: cc)

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "host" / "hos_main.c").read_text(encoding="utf-8")

FIXTURE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)
typedef struct Ctx { uint64_t x[32]; } Ctx;
typedef void (*A64Fn)(Ctx *);
static uint8_t mem[0x40000];   /* (guest 0x9000_0000 .. +0x40000) */
#define BASE 0x90000000ULL
static uint8_t *at(uint64_t a) { CHECK(a >= BASE && a + 8 <= BASE + sizeof mem); return mem + (a - BASE); }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { (void)c; uint64_t v; memcpy(&v, at(a), 8); return v; }
static uint32_t recomp_load32(Ctx *c, uint64_t a) { (void)c; uint32_t v; memcpy(&v, at(a), 4); return v; }
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) { (void)c; uint32_t t = (uint32_t)v; memcpy(at(a), &t, 4); }
static void recomp_store32_sp(Ctx *c, uint64_t a, uint64_t v) { recomp_store32(c, a, v); }
static void w64(uint64_t a, uint64_t v) { memcpy(at(a), &v, 8); }
static void w32(uint64_t a, uint32_t v) { memcpy(at(a), &v, 4); }
static uint32_t r32(uint64_t a) { uint32_t v; memcpy(&v, at(a), 4); return v; }
enum { HOS_OPT_CHEAT_INVINCIBLE = 62 };
static int row = 0, calls = 0;
int rx_option(int id, int otherwise) { return id == HOS_OPT_CHEAT_INVINCIBLE ? row : otherwise; }
static void hos_log(const char *f, ...) { (void)f; }
#define COMPONENTS (BASE + 0x1000)
#define LIFE (BASE + 0x8000)
#define NAMES (BASE + 0x20000)
#define STACK (BASE + 0x30000)
#define SIZE 4
static void list(int start, const uint32_t *names, int n) {
    w64(LIFE + 0x1c60, NAMES), w32(LIFE + 0x1c68, SIZE), w32(LIFE + 0x1c6c, (uint32_t)start), w32(LIFE + 0x1c70, (uint32_t)n);
    for (int i = 0; i < n; i++) w32(NAMES + (uint64_t)((start + i) % SIZE) * 4, names[i]);
}
static int holds(uint32_t name) {
    const int start = (int)r32(LIFE + 0x1c6c), n = (int)r32(LIFE + 0x1c70);
    for (int i = 0; i < n; i++) if (r32(NAMES + (uint64_t)((start + i) % SIZE) * 4) == name) return 1;
    return 0;
}
static void game_set(Ctx *c) {   /* (f_808f75e0 as the game keeps the ring) */
    calls++;
    CHECK(c->x[0] == LIFE);
    CHECK(c->x[2] < STACK && c->x[2] >= STACK - 0x100 && (c->x[2] & 0xf) == 0);   /* (below the caller's stack) */
    CHECK(c->x[31] < c->x[2]);                                                     /* (the callee's frames below the hash) */
    const uint32_t name = r32(c->x[2]);
    const int has = holds(name), start = (int)r32(LIFE + 0x1c6c), n = (int)r32(LIFE + 0x1c70);
    if (c->x[1] == 1 && !has) w32(NAMES + (uint64_t)((start + n) % SIZE) * 4, name), w32(LIFE + 0x1c70, (uint32_t)(n + 1));
    else if (c->x[1] == 0 && has) w32(LIFE + 0x1c70, 0);
    c->x[0] = 0xdead, c->x[31] = 0x1234;   /* (clobbered: the caller's context must come back) */
}
static A64Fn a64_lookup(uint64_t a) { return a == 0x808f75e0ULL ? game_set : NULL; }
@CODE@
static void update(void) {
    Ctx c = {{0}};
    c.x[31] = STACK, c.x[19] = 77;
    oot_invincible(&c, COMPONENTS);
    CHECK(c.x[31] == STACK && c.x[19] == 77);
}
int main(void) {
    w64(COMPONENTS + 0x2b8, LIFE), w64(LIFE, 0x84b6c460ULL);
    list(0, NULL, 0);
    const uint32_t ME = 0x5649534cu;   /* "LSIV" */
    CHECK(!memcmp("LSIV", &ME, 4));
    update(); CHECK(calls == 0);                              /* off: nothing asked */
    row = 1; update(); CHECK(calls == 1 && holds(ME));        /* on: put in by the game's function */
    update(); update(); CHECK(calls == 1);                    /* in already: only read */
    list(0, NULL, 0); update(); CHECK(calls == 2 && holds(ME)); /* a map load: a new list, put back */
    row = 0; update(); CHECK(calls == 3 && !holds(ME));       /* off: taken out by the game's function */
    update(); CHECK(calls == 3);                              /* out: nothing more */
    const uint32_t GAME[2] = {0x12345678u, 0x9abcdef0u};
    row = 1; list(3, GAME, 1); update(); CHECK(calls == 4 && holds(ME));
    w32(NAMES + 4, GAME[1]), w32(LIFE + 0x1c70, 3);           /* the game adds one more after ours: the ring wraps */
    row = 0; update();
    CHECK(calls == 4 && !holds(ME) && r32(LIFE + 0x1c70) == 2); /* ours alone out, by hand */
    CHECK(r32(NAMES + 3 * 4) == GAME[0] && r32(NAMES + 0) == GAME[1]);   /* the game's kept, in their order */
    update(); CHECK(calls == 4);
    w64(LIFE, 0x84b60000ULL); row = 1; update(); CHECK(calls == 4); /* not a life component: left alone */
    w64(LIFE, 0x84b6c460ULL); w32(LIFE + 0x1c70, 9); update(); CHECK(calls == 4); /* more than it holds: no list */
    puts("ok");
    return 0;
}
'''


def wiring():
    menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
    header = (ROOT / "gpu" / "vk" / "vk_menu.h").read_text(encoding="utf-8")
    api = (ROOT / "gpu" / "vk" / "vk_api.h").read_text(encoding="utf-8")
    replay = (ROOT / "gpu" / "vk" / "vk_replay.cpp").read_text(encoding="utf-8")
    assert "enum { HOS_OPT_CHEAT_INVINCIBLE = 62 };" in api
    assert "int invincible = 0;" in header and "int menu_invincible();" in header
    assert '{TAB_DEBUG, "Invincible", &opts.invincible, 0, 1, 1, tx_onoff,' in menu
    assert "int menu_invincible() { return cheats_on() ? opts.invincible : 0; }" in menu
    assert "r.value != &opts.invincible) { // The device is saved by ID below." in menu, "Invincible would be saved"
    assert "|| r.value == &opts.invincible) return cheats_env;" in menu, "the console would list it without HOS_OOT_CHEATS"
    assert "v != &opts.invincible) || cheats_on())" in menu, "shown with the tools off"
    assert "if (id == HOS_OPT_CHEAT_INVINCIBLE) return menu_invincible();" in replay
    assert "    oot_invincible(c, components);" in MAIN, "not called at Link's update"
    # (inside the debug tools' block, which the console compiles since v11)
    head = MAIN.rfind("#if defined(_WIN32) || defined(__linux__) || defined(__PROSPERO__)", 0, MAIN.index("static void oot_invincible("))
    assert head >= 0 and MAIN.find("#endif", head) > MAIN.index("static void oot_invincible(")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="cc")
    a = ap.parse_args()
    wiring()
    code = MAIN[MAIN.index("#define OOT_INV_LIFE "):MAIN.index("/* Whether the game moved Link since the flight")]
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d) / "t.c", Path(d) / "t"
        c.write_text(FIXTURE.replace("@CODE@", code), encoding="utf-8")
        subprocess.run([a.cc, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", str(c), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("PASS: Invincible puts our name in Link's list through the game's own function, keeps it there across map loads, "
          "takes it out without the game's own names, and the row is wired for the run only")


if __name__ == "__main__":
    main()
