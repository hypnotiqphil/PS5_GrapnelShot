"""Game-free: the button prompts' textures and layouts on the console (host/prompts.c files_written). When the controls or the
icons are others than the last start's, no file is written for them there: the game is given its own two files, and what this
face and these controls change is written where the game keeps them once it has loaded them, by the way a change while it runs
takes (hos_prompts_live). Before, the start after a change waited for 244 MB written at 0.4 MB/s: ten minutes of black screen
(22/12/2026). Also: files of an earlier start that are still the right ones are served; a write cut short is taken away; the
game's own layouts not found do not hold the textures up; a PC still writes its files.

host/prompts.c's functions are compiled as they are, the rest of it and the game's side given by stand-ins that count.

python -I -B tests/test_prompt_no_files.py [--cc gcc]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compiler_command import parse_compiler
from srccut import between, block

RUN_ALL_ARGS = ["--cc", "{cc}"]
RUN_ALL_SKIP = {"windows": "the environment and the file calls are stood in for over POSIX's"}

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "host/prompts_parts.h"
#define FONT_PATH "font"
#define TEXTURES_PATH "textures"
#define LAYOUTS_PATH "layouts"
#define SIZES_PATH "system/resource/resourcesizetable."
#define TEXTURES_ROMFS "T"
#define LAYOUTS_ROMFS "L"
static const char *const *const faces = hos_prompt_faces;
void hos_log(const char *fmt, ...) { va_list ap; va_start(ap, fmt); vprintf(fmt, ap); va_end(ap); printf("\n"); }
/* ---- the rest of the host and the game's side */
void Sleep(DWORD ms) { (void)ms; }
int hos_xinput_pads(void) { return 0; }
static int there, writes, cut, served_runs = -1, base_known = 1;   /* there: the files of the last start that are the right ones: 1 the
    textures', 2 the layouts' */
int hos_prompts_patched_there(const char *out, const char *keypath, uint64_t h) {
    (void)keypath, (void)h;
    return (there & (strstr(out, "blarc") ? 2 : 1)) != 0;
}
int hos_prompts_write_patched(const char *rel, const void *base, const char *out, const char *keypath, uint64_t h, Run *runs,
                              size_t n) {
    (void)rel, (void)base, (void)runs, (void)n;
    if (!hos_prompts_patched_there(out, keypath, h)) writes++;
    return 1;
}
DWORD GetFileAttributesA(LPCSTR p) { return cut && strstr(p, ".zs.tmp") ? 0 : INVALID_FILE_ATTRIBUTES; }
BOOL DeleteFileA(LPCSTR p) { if (!strstr(p, ".zs.tmp")) abort(); cut--; return TRUE; }
static int game_prompts_textures_served_(const void *base, const Run *runs, size_t n) { (void)base, (void)runs; served_runs = (int)n; return base_known; }
#define game_prompts_textures_served game_prompts_textures_served_
static int game_prompts_base_at_(const void *b, uint64_t off, void *dst, uint64_t n) { (void)b, (void)off; memset(dst, 7, (size_t)n); return 1; }
#define game_prompts_base_at game_prompts_base_at_
#define game_prompts_base_size(b) ((void)(b), (uint64_t)4096)
static int setup(char *dir, size_t cap, int *face) { snprintf(dir, cap, "/g/"); *face = HOS_PROMPT_PS5; return 1; }
static uint8_t *read_all(const char *path, const char *magic, long *n) { (void)path, (void)magic; *n = 8; return (uint8_t *)calloc(1, 8); }
static int game_base(const char *dir, const char *name, const char *rel, const void **b) { (void)dir, (void)name, (void)rel; *b = "b"; return 1; }
void hos_prompts_current_binds(int *bind) { for (int i = 0; i < BINDS; i++) bind[i] = i; }
static int ocarina_n64(void) { return 0; }
static int texture_face(int face) { return face; }
static const int *texture_bind(int face, const int *bind, int *own) { (void)face, (void)own; return bind; }
static uint64_t fnv(uint64_t h, const void *p, size_t n) { (void)p; return h + n; }
static Run *texture_runs(const uint8_t *t, long tn, const int *bind, int n64, size_t *nruns) {
    (void)t, (void)tn, (void)bind, (void)n64;
    *nruns = 5;
    return (Run *)calloc(5, sizeof(Run));
}
static int made_dir(char *out, size_t cap) { snprintf(out, cap, "/g/cache/prompts/"); return 1; }
static int in_runs(uint64_t a, uint64_t n, const Run *runs, size_t nruns) { (void)a, (void)n, (void)runs, (void)nruns; return 0; }
%(layout)s
static int layout_runs(const char *dir, int face, const int *bind, Layout *o) {
    (void)dir, (void)face, (void)bind;
    memset(o, 0, sizeof *o);
    o->runs = (Run *)calloc(3, sizeof(Run)), o->n = 3;
    return 1;
}
%(layout_free)s
static size_t read_layout_tail(const void *base, const Run *runs, size_t n, uint8_t *tail) { (void)base, (void)runs, (void)n, (void)tail; return 64; }
static int build(char *out, size_t cap);
static int own_sizes(const char *key, char *out, size_t cap) { (void)key, (void)out, (void)cap; return 0; }
static int sizes(const char *key, const char *mod, char *out, size_t cap) { (void)key, (void)mod, (void)out, (void)cap; return 0; }
static char opened_table[MAX_PATH];
/* ---- the live side: what the game has loaded, and what is written there */
static int pool, layouts, font, lay_searched;
static int live_t, live_l, live_f, face_t = -1, face_l = -1, face_f = -1;   /* (how often each part was written, and for which face) */
static int chosen = HOS_PROMPT_PS5;   /* (the Button prompts row) */
static int game_prompts_textures_found_(uint32_t *n) { if (n) *n = (uint32_t)pool; return pool != 0; }
#define game_prompts_textures_found game_prompts_textures_found_
#define game_prompts_layouts_at() ((uint64_t)layouts)
#define game_prompts_font_at() ((uint64_t)font)
static int64_t clock_ns = 1000000000;
#define hos_now_ns() (clock_ns += 200000000)
/* ---- host/prompts.c */
%(own)s
%(parts)s
static int build_textures(char *out, size_t cap);
%(tex)s
%(live_state)s
%(build_textures)s
static const void *lay_src;
%(lay_state)s
%(build_layouts)s
static int build(char *out, size_t cap) {
    int bind[BINDS];
    hos_prompts_current_binds(bind);
    snprintf(out, cap, "font.zs");
    part_served(PART_FONT, HOS_PROMPT_PS5, bind);
    return SERVED;
}
static int texture_bin(const char *dir, int face) { (void)dir, (void)face; return 1; }
static int live_textures(const char *dir, int face, const int *bind, int n64) { (void)dir, (void)bind, (void)n64; face_t = face; return ++live_t; }
static int live_layouts(const char *dir, int face, const int *bind) { (void)dir, (void)bind; face_l = face; return ++live_l; }
static int live_font(const char *dir, int face, const int *bind) { (void)dir, (void)bind; face_f = face; return ++live_f; }
static void find_layouts(void) { if (lay_searched) lay_n = 0; }
static int live_face(void) { return chosen; }
int hos_prompts_live_parts(void);
%(states)s
%(live)s
%(live_parts)s
%(romfs)s
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%%d %%s\n", __LINE__, #x); return 1; } } while (0)
int main(int argc, char **argv) {
    char out[MAX_PATH];
    if (argc != 2) return 2;
    const char *what = argv[1];
    if (!strcmp(what, "changed") || !strcmp(what, "no-layouts")) {
        /* the console, other controls than the last start's: the game's own two files, nothing written, the cut write gone */
        cut = 1;
        CHECK(!hos_prompts_romfs(LAYOUTS_PATH, NULL, out, sizeof out) && romfs_state[2] == 4);
        CHECK(!hos_prompts_romfs(TEXTURES_PATH, NULL, out, sizeof out) && romfs_state[1] == 4);
        CHECK(hos_prompts_romfs(FONT_PATH, NULL, out, sizeof out) && !strcmp(out, "font.zs"));
        CHECK(writes == 0 && cut == 0);
        CHECK(served_runs == 0);   /* (the pool looked for is the game's own file's: no run is in it) */
        CHECK(lay_n == 4096 && lay_start.n == 0 && lay_src);
        CHECK(live_face_now == HOS_PROMPT_PS5);
        hos_prompts_live();
        CHECK(!live_t && !live_l);   /* (nothing loaded yet) */
        if (!strcmp(what, "no-layouts")) {   /* the layouts looked for and not found: the textures are written all the same */
            pool = 1, font = 1;
            hos_prompts_live();
            CHECK(live_t == 1 && face_t == HOS_PROMPT_PS5 && romfs_state[2] == 4);   /* (still looked for) */
            chosen = HOS_PROMPT_XBOX;
            hos_prompts_live();
            CHECK(live_t == 1);   /* (a change waits for them) */
            lay_searched = 1;
            hos_prompts_live();
            CHECK(romfs_state[2] == 3 && live_t == 2 && face_t == HOS_PROMPT_XBOX && !live_l && live_f == 1);
            printf("ok\n");
            return 0;
        }
        pool = 1;
        hos_prompts_live();
        CHECK(live_t == 1 && face_t == HOS_PROMPT_PS5 && !live_l);   /* (each part as soon as it is found) */
        layouts = 1;
        hos_prompts_live();
        CHECK(live_t == 1 && live_l == 1 && face_l == HOS_PROMPT_PS5);
        chosen = HOS_PROMPT_SWITCH;
        hos_prompts_live();
        CHECK(live_t == 1 && live_l == 1 && !live_f);   /* (the font is not found yet: a change waits, no part on another face) */
        chosen = HOS_PROMPT_PS5, font = 1;
        hos_prompts_live();
        hos_prompts_live();
        CHECK(live_t == 1 && live_l == 1 && live_f == 0);   /* (once) */
        pool = 2;   /* the game made the pool again: its own file once more */
        hos_prompts_live();
        CHECK(live_t == 2 && live_l == 1 && live_f == 0);
        chosen = HOS_PROMPT_SWITCH;   /* a change while it runs */
        hos_prompts_live();
        CHECK(live_t == 3 && live_l == 2 && live_f == 1);
        CHECK(face_t == HOS_PROMPT_SWITCH && face_l == HOS_PROMPT_SWITCH && face_f == HOS_PROMPT_SWITCH);
    } else if (!strcmp(what, "same")) {
        /* the console, the last start's files are the right ones: served, nothing written then or later */
        there = 3;
        CHECK(hos_prompts_romfs(LAYOUTS_PATH, NULL, out, sizeof out) && strstr(out, "Common.blarc.zs") && romfs_state[2] == 2);
        CHECK(hos_prompts_romfs(TEXTURES_PATH, NULL, out, sizeof out) && strstr(out, "Common.bntx.zs") && romfs_state[1] == 2);
        CHECK(hos_prompts_romfs(FONT_PATH, NULL, out, sizeof out));
        CHECK(writes == 0 && served_runs == 5 && lay_start.n == 3);
        pool = layouts = 1, chosen = HOS_PROMPT_SWITCH;
        hos_prompts_live();
        CHECK(!live_t && !live_l && !live_f);   /* (a change waits for the font here too) */
        chosen = HOS_PROMPT_PS5, font = 1;
        hos_prompts_live();
        CHECK(!live_t && !live_l && !live_f);
    } else if (!strcmp(what, "cut")) {
        /* the console after the start that was ended at the black screen: the layouts' file was written, the textures' cut short.
           The layouts are served, the textures are the game's own and written as soon as they are found, the cut write is gone */
        there = 2, cut = 1;
        CHECK(hos_prompts_romfs(LAYOUTS_PATH, NULL, out, sizeof out) && strstr(out, "Common.blarc.zs") && romfs_state[2] == 2);
        CHECK(!hos_prompts_romfs(TEXTURES_PATH, NULL, out, sizeof out) && romfs_state[1] == 4 && cut == 0 && writes == 0);
        CHECK(hos_prompts_romfs(FONT_PATH, NULL, out, sizeof out));
        pool = 1;
        hos_prompts_live();
        CHECK(live_t == 1 && face_t == HOS_PROMPT_PS5 && !live_l && !live_f);
        layouts = font = 1;
        hos_prompts_live();
        hos_prompts_live();
        CHECK(live_t == 1 && !live_l && !live_f);
    } else if (!strcmp(what, "unknown")) {
        /* a texture file the game's side does not know: the game's own for good, and nothing waits for it */
        base_known = 0;
        CHECK(!hos_prompts_romfs(TEXTURES_PATH, NULL, out, sizeof out) && romfs_state[1] == 3 && writes == 0);
    } else if (!strcmp(what, "pc")) {
        CHECK(hos_prompts_romfs(LAYOUTS_PATH, NULL, out, sizeof out) && romfs_state[2] == 2);
        CHECK(hos_prompts_romfs(TEXTURES_PATH, NULL, out, sizeof out) && romfs_state[1] == 2);
        CHECK(writes == 2 && served_runs == 5);
    } else {
        return 2;
    }
    printf("ok\n");
    return 0;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    cc = parse_compiler(p.parse_args().cc)
    c = (ROOT / "host/prompts.c").read_text(encoding="utf-8")
    parts = {
        "layout": between(c, "typedef struct {\n    Run *runs;", "static int layout_runs("),
        "layout_free": block(c, "static void layout_free(Layout *o) {"),
        "own": block(c, "static int files_written(void) {") + "\n" + block(c, "static void drop_cut_write(const char *out) {") + "\n" +
               between(c, "enum { OWN = 0", "\n"),
        "parts": between(c, "static void live_textures_start(const void *base, const Run *runs, size_t nruns);\n",
                         "/* what the build kept of a game file") + "static const void *tex_base, *lay_base;",
        "tex": between(c, "static struct {\n    int known;", "/* what the game is to show now"),
        "live_state": between(c, "static int live_face_now = -1", "/* the face's textures.bin, read once"),
        "build_textures": block(c, "static int build_textures(char *out, size_t cap) {"),
        "lay_state": between(c, "static Layout lay_start;", "/* where the game keeps the layouts"),
        "build_layouts": block(c, "static int build_layouts(char *out, size_t cap) {"),
        "states": "static volatile LONG romfs_state[3];",
        "live": block(c, "void hos_prompts_live(void) {"),
        "live_parts": block(c, "int hos_prompts_live_parts(void) {"),
        "romfs": block(c, "int hos_prompts_romfs(const char *key, const char *mod, char *out, size_t cap) {"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "no_files.c", Path(tmp) / "no_files"
        src.write_text(HARNESS % parts, encoding="utf-8")
        subprocess.run([*cc, "-std=gnu11", "-D_GNU_SOURCE", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable", "-Wno-format-truncation", "-I", str(ROOT),
                        "-I", str(ROOT / "host/posix"), str(src),
                        str(ROOT / "host/prompts_face.c"), "-o", str(exe)], check=True)
        for what, files in (("changed", "0"), ("no-layouts", "0"), ("same", "0"), ("cut", "0"),
                            ("unknown", "0"), ("pc", None)):
            env = {k: v for k, v in os.environ.items() if k != "HOS_PROMPTS_FILES"}
            if files is not None:
                env["HOS_PROMPTS_FILES"] = files
            r = subprocess.run([str(exe), what], capture_output=True, text=True, env=env, timeout=30)
            if r.returncode or not r.stdout.endswith("ok\n"):
                raise SystemExit("FAIL: %s: %s%s" % (what, r.stdout, r.stderr))
            print("ok  ", what)
    # (on the console no setting is needed for it: the switch's own default there)
    console = between(block(c, "static int files_written(void) {"), "#ifdef __PROSPERO__", "#else")
    if "on = e && *e == '1';" not in console:
        raise SystemExit("FAIL: the console writes the prompts' files by default: %s" % console)
    print("ok   the console's default")


if __name__ == "__main__":
    main()
