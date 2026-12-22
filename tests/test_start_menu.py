"""The C side of Grapnel Shot Next's start menu: who plays, their name and a few settings, before the game's first
instruction. What the menu does and shows is Rust's, with its own tests (game/crates/longshot-game: start_menu, people,
screens/launcher.rs, console.rs; game/crates/api: people, save_start, title_skip).

Compiled as they are, cut out of their files, with stand-ins for what they call:
- host/nn_applet.c's active_uid: the first person is the user there always was (whose saves stay where they are), the
  others the ids after it, anything else the first; asked once a run. No account call uses the fixed id by itself;
- host/nn_hid.c's hos_pad_raw_early: the left stick is the D-pad past its half way, up is up;
- host/rx_backend.c's host_start_menu: the game side's answer is the renderer's, a quit closes the title, and where that
  cannot begin the game goes on;
- host/options_path.c's hos_options_choose on the console: settings/settings.toml in the title's data folder, which is
  made; a builder's word goes before it.
And in the text: the renderer shows the menu once it has started, on a display and in a window, never without one; the
member it asks is the version's.

python -I -B tests/test_start_menu.py [--cc gcc]
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from srccut import block  # noqa: E402
from vk_host_members import api_version, host_members, host_table  # noqa: E402

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]

COMMON = r"""#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef long LONG;
static LONG InterlockedCompareExchange(volatile LONG *at, LONG v, LONG when) { const LONG was = *at; if (was == when) *at = v; return was; }
static LONG InterlockedExchange(volatile LONG *at, LONG v) { const LONG was = *at; *at = v; return was; }
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int slept;
static void Sleep(unsigned ms) { (void)ms; if (++slept > 3) { printf("waits\n"); exit(0); } }
"""


def run(cc, tmp, name, source, args=(), flags=()):
    src, exe = Path(tmp, name + ".c"), Path(tmp, name)
    src.write_text(source, encoding="utf-8")
    subprocess.run([cc, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", *flags, str(src), "-o", str(exe)], check=True)
    return subprocess.run([str(exe), *map(str, args)], check=True, capture_output=True, text=True).stdout.split("\n")[:-1]


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--cc", default="gcc")
    cc = p.parse_args().cc
    text = {f: (ROOT / f).read_text(encoding="utf-8") for f in (
        "host/nn_applet.c", "host/nn_hid.c", "host/rx_backend.c", "host/options_path.c", "gpu/vk/vk_api.h", "gpu/vk/vk_main.cpp")}
    bad = []

    def same(what, got, want):
        if got != want:
            bad.append("%s: %r, not %r" % (what, got, want))

    applet = text["host/nn_applet.c"]
    uid_line = re.search(r"^static const uint64_t user_uid\[2\] = \{.*\};$", applet, re.M).group(0)
    active = block(applet, "static const uint64_t *active_uid(void) {")
    same("host/nn_applet.c: the fixed id outside active_uid", applet.replace(uid_line, "").replace(active, "").count("user_uid["), 0)
    same("host/nn_applet.c: the account calls that ask who plays", applet.count("active_uid();"), 4)
    hid = text["host/nn_hid.c"]
    pads = re.search(r"enum \{ HOS_PAD_SOUTH.*?\};", text["gpu/vk/vk_api.h"], re.S).group(0)
    backend = text["host/rx_backend.c"]
    options = text["host/options_path.c"]
    with tempfile.TemporaryDirectory(prefix="longshot-start-menu-") as tmp:
        uid = COMMON + "static int who;\nstatic int game_person(void) { static int asked; if (asked++) printf(\"asked again\\n\"); return who; }\n" + \
            uid_line + "\n" + active + r"""
int main(int argc, char **argv) {
    who = atoi(argv[1]);
    const uint64_t *u = active_uid();
    who = 2;
    printf("%016llx%016llx %d\n", (unsigned long long)u[1], (unsigned long long)u[0], active_uid() == u);
    return argc - 2;
}
"""
        for person, last in ((1, 1), (2, 2), (3, 3), (4, 4), (0, 1), (5, 1), (-1, 1)):
            same("active_uid, person %d" % person, run(cc, tmp, "uid", uid, [person]), ["5a3c9e1f0b7d2468%016x 1" % last])

        early = COMMON + pads + r"""
static uint64_t raw_in;
static int32_t x_in, y_in;
int hos_sdl_pads(uint64_t *buttons, int32_t stick[4], int *deck) { (void)deck; *buttons = raw_in; stick[0] = x_in; stick[1] = y_in; return 1; }
""" + block(hid, "uint32_t hos_pad_raw_early(void) {") + r"""
#define ONE(x, y, b) (x_in = (x), y_in = (y), raw_in = (b), printf("%u\n", (unsigned)hos_pad_raw_early()))
int main(void) {
    ONE(0, 0, 1u << HOS_PAD_SOUTH); ONE(32767, 0, 0); ONE(-32768, 0, 0); ONE(0, 32767, 0); ONE(0, -32768, 0); ONE(15000, -15000, 0);
    printf("%u %u %u %u %u\n", 1u << HOS_PAD_SOUTH, 1u << HOS_PAD_RIGHT, 1u << HOS_PAD_LEFT, 1u << HOS_PAD_UP, 1u << HOS_PAD_DOWN);
    return 0;
}
"""
        got = run(cc, tmp, "early", early)
        same("hos_pad_raw_early", got[:6], got[6].split() + ["0"])

        menu = COMMON + r"""
static int answer, can;
static uint32_t hos_pad_raw_early(void) { return 7; }
static int64_t hos_now_ns(void) { return 9; }
static int game_start_menu(uint32_t b, int64_t t) { if (b != 7 || t != 9) printf("other values\n"); return answer; }
static int hos_ps5_quit(void) { printf("quit\n"); return can; }
""" + block(backend, "static int host_start_menu(void) {").replace("uint32_t hos_pad_raw_early(void);", "").replace("int hos_ps5_quit(void);", "") + r"""
int main(int argc, char **argv) { answer = atoi(argv[1]), can = atoi(argv[2]); printf("%d\n", host_start_menu()); return argc - 3; }
"""
        for args, want in (((0, 1), ["0"]), ((1, 1), ["1"]), ((2, 1), ["quit", "waits"]), ((2, 0), ["quit", "0"])):
            same("host_start_menu, the game's answer %d, a quit that %s" % (args[0], "begins" if args[1] else "cannot begin"),
                 run(cc, tmp, "menu", menu, args, ["-D__PROSPERO__"]), want)

        choose = COMMON + r"""
#include <sys/stat.h>
#define HOS_PATH_CAP 512
#define CreateDirectoryA(p, s) mkdir(p, 0777)
static char file[HOS_PATH_CAP];
static int chosen;
static const char *root, *said;
static int game_builder_said(const char *k, char *out, size_t cap) { (void)k; if (!*said) return -1; snprintf(out, cap, "%s", said); return 1; }
const char *hos_ps5_data_root(void) { return root; }
""" + block(options, "void hos_options_choose(void) {") + r"""
int main(int argc, char **argv) { root = argv[1], said = argv[2]; hos_options_choose(); printf("%s\n", file); return argc - 3; }
"""
        for flags, said, want in ((["-D__PROSPERO__"], "", tmp + "/settings/settings.toml"), (["-D__PROSPERO__"], "/its/own.toml", "/its/own.toml"),
                                  ([], "", "")):
            same("hos_options_choose %s, the builder said %r" % (" ".join(flags) or "on a PC", said),
                 run(cc, tmp, "choose", choose, [tmp, said], flags + ["-Wno-unused-value"]), [want])
            same("its folder", Path(tmp, "settings").is_dir(), True)
        long_root = "/x" * 250
        same("hos_options_choose with a folder too long", run(cc, tmp, "choose", choose, [long_root, ""], ["-D__PROSPERO__"])[0].endswith(".toml"), False)

    api, main_cpp = text["gpu/vk/vk_api.h"], text["gpu/vk/vk_main.cpp"]
    same("gpu/vk/vk_api.h: MKWVK_API_VERSION is 102 or later", api_version(api) >= 102, True)
    members = host_members(api)
    same("gpu/vk/vk_api.h: start_menu right after ui_hits", members[members.index("ui_hits") + 1], "start_menu")
    same("host/rx_backend.c: .start_menu", host_table(backend).get("start_menu"), "host_start_menu")
    start = block(main_cpp, "int start(void* hwnd) {")
    offscreen = start[start.index("if (!hwnd) {"):start.index("#ifdef _WIN32", start.index("if (!hwnd) {"))]
    same("gpu/vk/vk_main.cpp: the menu without a window", offscreen.count("start_menu_shown"), 0)
    shown = [m.start() for m in re.finditer(r"start_menu_shown\(\);", start)]
    same("gpu/vk/vk_main.cpp: the menu shown after a start on a display and one in a window", len(shown), 2)
    for at in shown:
        before = start[:at].rstrip()
        same("gpu/vk/vk_main.cpp: the menu right after the start that worked", bool(re.search(r"if \(!started_up\(\)\) \{[^{}]*\}$", before)), True)
    for b in bad:
        print("FAIL: " + b)
    print("test_start_menu: %s" % ("%d failed" % len(bad) if bad else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
