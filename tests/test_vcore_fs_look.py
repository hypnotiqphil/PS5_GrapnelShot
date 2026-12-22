"""The nn::fs calls that only look at a file or a folder give their virtual core up while the host does (host/nn_fs.c), as those that
read and write do (tests/test_vcore_fs_open.py). On the PS5 a look at a save that is being written comes back on the disk's ~0.96 s
tick only. The autosave's thread asks between its writes; it kept its core meanwhile, and what the frame needed there went on
without one after 0.25 s, three times over: freezes of 0.5 and 0.75 s at an autosave (22/12/2026).

The actual GetEntryType, OpenDirectory, ReadDirectory, GetDirectoryEntryCount, CloseDirectory, save_path_call and RenameFile are
compiled with stand-ins that record whether the thread holds its core in each host call:

- the host's file and folder calls run without the core, host_path for a save's path among them (its checks look at the disk: root,
  folders and file), and it is held again on every way out, taken once;
- no thread waits for a core with the folders' lock or the saves' lock held;
- a thread that holds no core takes none;
- a look into the RomFS (its index is in memory) keeps the core;
- a file of the temporary storage, written in place, is made, renamed and deleted without the core too.

python -I -B tests/test_vcore_fs_look.py [--cc gcc]
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compiler_command import parse_compiler
from srccut import between, block

RUN_ALL_ARGS = ["--cc", "{cc}"]

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void *HANDLE;
typedef unsigned long DWORD;
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define INVALID_FILE_ATTRIBUTES ((DWORD)-1)
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define FILE_ATTRIBUTE_NORMAL 0x80
#define MOVEFILE_REPLACE_EXISTING 1
typedef struct { DWORD dwFileAttributes, nFileSizeHigh, nFileSizeLow; char cFileName[260]; } WIN32_FIND_DATAA;
typedef struct { uint64_t x[32]; } Ctx;
#define HLE(sym) void imp_##sym(Ctx *c)
#define ARG(n) (c->x[n])
#define RET(v) (c->x[0] = (uint64_t)(v))
#define GP(a) ((void *)(uintptr_t)(a))
#define G64(a) (*(uint64_t *)GP(a))
#define G32(a) (*(uint32_t *)GP(a))
#define HOS_FS_PATH 1024
#define R_PATH_NOT_FOUND 0x202
static int fs_trace(void) { return 0; }
static void hos_log(const char *f, ...) { (void)f; }
static const char *gstr(uint64_t a) { return (const char *)(uintptr_t)a; }
static int bad;
static void check(int ok, const char *what) { if (!ok) { printf("FAIL: %%s\n", what); bad = 1; } }
/* the locks, and the thread's virtual core as hos_vcore_away / hos_vcore_back keep it (host/hos_thread.c) */
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
static int locked, held = 1, takes, core_awaited_locked;
static void AcquireSRWLockExclusive(SRWLOCK *l) { (void)l; locked++; }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { (void)l; locked--; }
static int hos_vcore_away(void) { if (!held) return 0; held = 0; return 1; }
static void hos_vcore_back(void) { if (!held) held = 1, takes++; if (locked) core_awaited_locked = 1; }
/* the host's calls: how many, and how many of them with the core held */
static int looks, looks_held;
static void look(void) { looks++, looks_held += held; }
static DWORD attributes = FILE_ATTRIBUTE_NORMAL;
static DWORD GetFileAttributesA(const char *p) { (void)p; look(); return attributes; }
static int entries = 3, at_entry, folder_there = 1;
static void entry(WIN32_FIND_DATAA *fd) {
    memset(fd, 0, sizeof *fd);
    snprintf(fd->cFileName, sizeof fd->cFileName, "slot_%%02d", at_entry);
    fd->dwFileAttributes = at_entry %% 2 ? FILE_ATTRIBUTE_NORMAL : FILE_ATTRIBUTE_DIRECTORY;
    fd->nFileSizeLow = (DWORD)(100 + at_entry);
}
static HANDLE FindFirstFileA(const char *p, WIN32_FIND_DATAA *fd) {
    (void)p;
    look();
    if (!folder_there) return INVALID_HANDLE_VALUE;
    at_entry = 0;
    entry(fd);
    return (HANDLE)(intptr_t)0x55;
}
static int FindNextFileA(HANDLE h, WIN32_FIND_DATAA *fd) { (void)h; look(); if (++at_entry >= entries) return 0; entry(fd); return 1; }
static int FindClose(HANDLE h) { (void)h; look(); return 1; }
static int MoveFileExA(const char *a, const char *b, DWORD f) { (void)a, (void)b, (void)f; look(); return 1; }
/* the mounts: "rom:" the RomFS, "savt:" written in place, "save:" staged, "none:" unknown; "modded" is a mod's file in the RomFS's place */
static SRWLOCK mount_lock;
typedef struct { char name[32]; char root[HOS_FS_PATH]; int writable; } Mount;
static Mount mounts[16] = {{"rom", "rom:", 0}, {"savt", "savt:", 1}, {"save", "save:", 1}};
static int nmounts = 3;
static int index_open;
static void *hos_romfs_index = &index_open;
static const char *hos_romfs_dir = "rom:";
static void AcquireSRWLockShared(SRWLOCK *l) { (void)l; locked++; }
static void ReleaseSRWLockShared(SRWLOCK *l) { (void)l; locked--; }
static int path_looks, path_looks_held;   /* (host_path's own looks at the disk: a save's path) */
static int host_path(const char *g, char *out, size_t cap, int *writable) {
    if (!strncmp(g, "save:", 5)) path_looks++, path_looks_held += held;
    snprintf(out, cap, "%%s%%s", strstr(g, "modded") ? "mods/" : "", g);
    if (writable) *writable = strncmp(g, "rom:", 4) != 0;
    return !strncmp(g, "none:", 5) ? 0 : !strncmp(g, "save:", 5) ? 2 : 1;
}
static const char *romfs_rel(const char *path) { return !strncmp(path, "rom:/", 5) ? path + 5 : NULL; }
static const char *rom_rel(const char *guest) { return romfs_rel(guest); }
static int hos_romfs_stat(const char *rel, uint64_t *size) { (void)size; return !strcmp(rel, "UI") ? 2 : 1; }
static int hos_blank_cached_icon(const char *g, const char *h) { (void)g, (void)h; return 0; }
static int is_mod_dir(const char *g) { (void)g; return 0; }
static void hos_mods_dir_extras(const char *rel, int only, void (*fn)(void *, const char *, int, uint64_t), void *arg) {
    (void)rel, (void)only, (void)fn, (void)arg;
}
static int hos_romfs_list(const char *rel, void (*fn)(void *, const char *, int, uint64_t), void *arg) {
    (void)rel;
    fn(arg, "Common.bntx.zs", 0, 7);
    return 1;
}
typedef struct { char name[0x301]; int is_dir; uint64_t size; } ExtraEntry;
typedef struct {
    int is_dir, find_done, nextras, extra_pos;
    HANDLE find;
    WIN32_FIND_DATAA fd;
    char path[HOS_FS_PATH];
    ExtraEntry *extras;
} Handle;
static Handle *open_one;
static uint64_t new_handle(Handle *h) { open_one = h; return 7; }
static Handle *get_handle(Ctx *c, uint64_t h) { (void)c, (void)h; return open_one; }
static void free_handle(uint64_t h) { (void)h; open_one = NULL; }
/* the saves */
typedef struct { char work[HOS_FS_PATH]; } Save;
static Save staged;
static SRWLOCK save_lock;
static Save *save_for_path(const char *p, char *r) { (void)p; strcpy(r, "slot_02/progress.sav"); return &staged; }
static int save_relative(const char *p) { (void)p; return 1; }
static int save_path(char *o, const char *r, const char *p) { (void)o, (void)r, (void)p; return 1; }
static void fs_rename_file(Ctx *c, const char *a, const char *b, Save *sa, Save *sb, const char *ra, const char *rb) {
    (void)sa, (void)sb, (void)ra, (void)rb;
    RET(MoveFileExA(a, b, MOVEFILE_REPLACE_EXISTING) ? 0 : R_PATH_NOT_FOUND);
}
%(cut)s
static void made(Ctx *c, const char *path, Save *save, const char *relative) { (void)path, (void)save, (void)relative; look(); RET(0); }

static uint8_t names[8 * 0x310];
static uint64_t count, handle;
static uint32_t kind;
static uint64_t call(void (*fn)(Ctx *), int core, uint64_t a, uint64_t b, uint64_t d, uint64_t e) {
    Ctx c;
    memset(&c, 0, sizeof c);
    c.x[0] = a, c.x[1] = b, c.x[2] = d, c.x[3] = e;
    held = core, takes = looks = looks_held = core_awaited_locked = path_looks_held = 0;
    fn(&c);
    check(path_looks_held == 0, "a save's path is checked on the disk with the core held");
    check(locked == 0, "a lock is still held after the call");
    check(!core_awaited_locked, "a core is waited for with a lock held");
    check(held == core, core ? "the core is not held again after the call" : "a thread that held no core took one");
    check(takes <= 1, "the core is taken more than once");
    return c.x[0];
}
static void path_call(Ctx *c) { save_path_call(c, made); }
#define P(s) ((uint64_t)(uintptr_t)(s))
int main(void) {
    for (int core = 1; core >= 0; core--) {
        uint64_t r = call(imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc, core, P(&kind), P("save:/slot_02/progress.sav"), 0, 0);
        check(r == 0 && kind == 1 && looks == 1 && looks_held == 0, "GetEntryType of a save's file looks without the core");
        attributes = INVALID_FILE_ATTRIBUTES;
        r = call(imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc, core, P(&kind), P("save:/slot_09"), 0, 0);
        check(r == R_PATH_NOT_FOUND && looks == 1 && looks_held == 0, "GetEntryType of what is not there");
        attributes = FILE_ATTRIBUTE_NORMAL;
        r = call(imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc, core, P(&kind), P("rom:/UI"), 0, 0);
        check(r == 0 && kind == 0 && looks == 0 && takes == 0, "GetEntryType in the RomFS keeps the core");
        r = call(imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc, core, P(&kind), P("rom:/modded.bin"), 0, 0);
        check(r == 0 && kind == 1 && looks == 1 && looks_held == 0, "GetEntryType of a mod's file in the RomFS's place looks without the core");
        r = call(imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc, core, P(&kind), P("none:/x"), 0, 0);
        check(r == R_PATH_NOT_FOUND && looks == 0, "GetEntryType on an unknown mount");

        r = call(imp__ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci, core, P(&handle), P("save:/"), 3, 0);
        check(r == 0 && open_one && looks == 1 && looks_held == 0, "OpenDirectory looks without the core");
        r = call(imp__ZN2nn2fs22GetDirectoryEntryCountEPlNS0_15DirectoryHandleE, core, P(&count), 7, 0, 0);
        check(r == 0 && count == 3 && looks == 5 && looks_held == 0, "GetDirectoryEntryCount counts without the core");
        r = call(imp__ZN2nn2fs13ReadDirectoryEPlPNS0_14DirectoryEntryENS0_15DirectoryHandleEl, core, P(&count), P(names), 7, 8);
        /* (the listing goes on where OpenDirectory left it: the count above had one of its own) */
        check(r == 0 && count >= 1 && !strcmp((char *)names, "slot_00") && looks >= 1 && looks_held == 0, "ReadDirectory reads without the core");
        call(imp__ZN2nn2fs14CloseDirectoryENS0_15DirectoryHandleE, core, 7, 0, 0, 0);
        check(!open_one && looks == 1 && looks_held == 0, "CloseDirectory closes without the core");
        folder_there = 0;
        r = call(imp__ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci, core, P(&handle), P("save:/none"), 3, 0);
        check(r == R_PATH_NOT_FOUND && looks == 1 && looks_held == 0, "OpenDirectory of a folder that is not there");
        folder_there = 1;
        r = call(imp__ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci, core, P(&handle), P("rom:/UI"), 3, 0);
        check(r == 0 && looks == 0 && takes == 0, "OpenDirectory in the RomFS keeps the core");
        call(imp__ZN2nn2fs14CloseDirectoryENS0_15DirectoryHandleE, core, 7, 0, 0, 0);

        static const char *const places[] = {"savt:/work.bin", "save:/slot_02/progress.sav"};
        for (int i = 0; i < 2; i++) {
            r = call(path_call, core, P(places[i]), 0, 0, 0);
            check(r == 0 && looks == 1 && looks_held == 0, "a file is made or deleted without the core, in place and staged");
            r = call(imp__ZN2nn2fs10RenameFileEPKcS2_, core, P(places[i]), P(places[i]), 0, 0);
            check(r == 0 && looks == 1 && looks_held == 0, "a file is renamed without the core, in place and staged");
        }
        r = call(path_call, core, P("rom:/x"), 0, 0, 0);
        check(r == R_PATH_NOT_FOUND && looks == 0, "no file is made in the RomFS");
    }
    check(path_looks > 0, "no save's path was checked");
    if (!bad) puts("ok");
    return bad;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    p.add_argument("--source", type=Path, default=ROOT / "host/nn_fs.c")   # (an unchanged nn_fs.c, for the regression proof)
    a = p.parse_args()
    c = a.source.read_text(encoding="utf-8")
    cut = "\n".join([
        block(c, "static int on_disk(const char *guest) {") if "static int on_disk(" in c else "",
        block(c, "HLE(_ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc) {"),
        block(c, "static void add_extra(void *arg, const char *name, int is_dir, uint64_t size) {"),
        block(c, "HLE(_ZN2nn2fs13OpenDirectoryEPNS0_15DirectoryHandleEPKci) {"),
        between(c, "static SRWLOCK dir_lock = SRWLOCK_INIT;", "\n"),
        block(c, "HLE(_ZN2nn2fs13ReadDirectoryEPlPNS0_14DirectoryEntryENS0_15DirectoryHandleEl) {"),
        block(c, "HLE(_ZN2nn2fs22GetDirectoryEntryCountEPlNS0_15DirectoryHandleE) {"),
        block(c, "HLE(_ZN2nn2fs14CloseDirectoryENS0_15DirectoryHandleE) {"),
        between(c, "typedef void (*SavePathFn)(", "\n"),
        block(c, "static void save_path_call(Ctx *c, SavePathFn fn) {"),
        block(c, "HLE(_ZN2nn2fs10RenameFileEPKcS2_) {"),
    ])
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "look.c", Path(tmp) / "look"
        src.write_text(HARNESS % {"cut": cut}, encoding="utf-8")
        subprocess.run([*parse_compiler(a.cc), "-std=gnu11", "-D_GNU_SOURCE", "-O1", "-w", str(src), "-o", str(exe)], check=True,
                       timeout=120)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        print(r.stdout, end="")
        if r.returncode or not r.stdout.endswith("ok\n"):
            raise SystemExit("the file calls above keep their virtual core while the host looks (or lose it): %d%s" %
                             (r.returncode, r.stderr))


if __name__ == "__main__":
    main()
