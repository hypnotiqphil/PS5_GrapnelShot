"""(grapnel) Save backups (host/nn_fs.c save_backup): the first mount of a profile's save folder in a run copies it to
<user>/save_backup/<uid>/1, the one before moving to 2 and 3, the oldest let go; once a run; a new (empty) profile is not
backed up; HOOKSHOT_SAVE_BACKUPS=0 makes none; the save folder itself is only read. Compiles the two functions with the
few Win32 calls they make done over POSIX in a temporary folder. No game.

    python -I -B tests/test_save_backups.py [--cc cc]
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = []   # (the system C compiler: cc)
ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


HARNESS = r'''
#define _GNU_SOURCE
#include <dirent.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <time.h>
#define HOS_FS_PATH 1024
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define INVALID_FILE_ATTRIBUTES 0xffffffffu
#define INVALID_HANDLE_VALUE ((HANDLE)0)
typedef void *HANDLE;
typedef int BOOL;
#define FALSE 0
typedef struct { unsigned dwFileAttributes, nFileSizeHigh, nFileSizeLow; char cFileName[260]; } WIN32_FIND_DATAA;
const char *hos_user_dir;
static char *unix_path(const char *p) { static char b[4][HOS_FS_PATH]; static int i; char *o = b[i++ & 3];
    snprintf(o, HOS_FS_PATH, "%s", p); for (char *c = o; *c; c++) if (*c == '\\') *c = '/'; return o; }
typedef struct { DIR *d; char dir[HOS_FS_PATH]; } Find;
static int fill(Find *f, WIN32_FIND_DATAA *fd) {
    struct dirent *e = readdir(f->d); if (!e) return 0;
    char full[HOS_FS_PATH * 2]; snprintf(full, sizeof full, "%s/%s", f->dir, e->d_name);
    struct stat st; stat(full, &st);
    snprintf(fd->cFileName, sizeof fd->cFileName, "%s", e->d_name);
    fd->dwFileAttributes = S_ISDIR(st.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : 0;
    fd->nFileSizeHigh = 0, fd->nFileSizeLow = (unsigned)st.st_size; return 1; }
static HANDLE FindFirstFileA(const char *pat, WIN32_FIND_DATAA *fd) {
    Find *f = calloc(1, sizeof *f); snprintf(f->dir, sizeof f->dir, "%s", unix_path(pat));
    char *star = strrchr(f->dir, '/'); if (star) *star = 0;
    f->d = opendir(f->dir); if (!f->d || !fill(f, fd)) { if (f->d) closedir(f->d); free(f); return INVALID_HANDLE_VALUE; }
    return f; }
static BOOL FindNextFileA(HANDLE h, WIN32_FIND_DATAA *fd) { return fill((Find *)h, fd); }
static void FindClose(HANDLE h) { closedir(((Find *)h)->d); free(h); }
static BOOL CreateDirectoryA(const char *p, void *sa) { (void)sa; return mkdir(unix_path(p), 0755) == 0; }
static BOOL DeleteFileA(const char *p) { return unlink(unix_path(p)) == 0; }
static BOOL RemoveDirectoryA(const char *p) { return rmdir(unix_path(p)) == 0; }
static BOOL MoveFileExA(const char *a, const char *b, unsigned f) { (void)f; return rename(unix_path(a), unix_path(b)) == 0; }
static unsigned GetFileAttributesA(const char *p) { struct stat st; if (stat(unix_path(p), &st)) return INVALID_FILE_ATTRIBUTES;
    return S_ISDIR(st.st_mode) ? FILE_ATTRIBUTE_DIRECTORY : 0; }
static int copies;
static BOOL CopyFileA(const char *a, const char *b, BOOL fail) { (void)fail; FILE *i = fopen(unix_path(a), "rb");
    FILE *o = fopen(unix_path(b), "wb"); if (!i || !o) return 0; char buf[4096]; size_t n;
    while ((n = fread(buf, 1, sizeof buf, i))) { fwrite(buf, 1, n, o); }
    fclose(i); fclose(o); copies++; return 1; }
static int64_t hos_now_ns(void) { return 0; }
static void hos_log(const char *fmt, ...) { va_list a; va_start(a, fmt); vfprintf(stderr, fmt, a); va_end(a); fputc('\n', stderr); }
static void make_dirs(const char *path) { char tmp[HOS_FS_PATH]; snprintf(tmp, sizeof tmp, "%s", path);
    for (char *p = tmp + 1; *p; p++) if (*p == '\\') { *p = 0; CreateDirectoryA(tmp, NULL); *p = '\\'; } }
// FUNCTIONS
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)
static void put(const char *p, const char *text) { FILE *f = fopen(unix_path(p), "wb"); fputs(text, f); fclose(f); }
static int has(const char *p, const char *text) { char b[64] = {0}; FILE *f = fopen(unix_path(p), "rb"); if (!f) return 0;
    fread(b, 1, sizeof b - 1, f); fclose(f); return !strcmp(b, text); }
int main(int argc, char **argv) {
    (void)argc;
    hos_user_dir = argv[1];
    char root[HOS_FS_PATH], p[HOS_FS_PATH], q[HOS_FS_PATH];
    snprintf(root, sizeof root, "%s\\save\\5a3c9e1f0b7d24680000000000000001", hos_user_dir);
    make_dirs(root); CreateDirectoryA(root, NULL);
    snprintf(p, sizeof p, "%s\\progress.sav", root);
    snprintf(q, sizeof q, "%s\\sub", root); CreateDirectoryA(q, NULL);
    snprintf(q, sizeof q, "%s\\sub\\option.sav", root); put(q, "opt");
    const char *sub = "save\\5a3c9e1f0b7d24680000000000000001";
    char b1[HOS_FS_PATH], b2[HOS_FS_PATH], b3[HOS_FS_PATH], b4[HOS_FS_PATH];
    snprintf(b1, sizeof b1, "%s\\save_backup\\5a3c9e1f0b7d24680000000000000001\\1\\progress.sav", hos_user_dir);
    snprintf(b2, sizeof b2, "%s\\save_backup\\5a3c9e1f0b7d24680000000000000001\\2\\progress.sav", hos_user_dir);
    snprintf(b3, sizeof b3, "%s\\save_backup\\5a3c9e1f0b7d24680000000000000001\\3\\progress.sav", hos_user_dir);
    snprintf(b4, sizeof b4, "%s\\save_backup\\5a3c9e1f0b7d24680000000000000001\\4", hos_user_dir);
    /* a new profile: nothing to back up, and that run's later mounts back up nothing either */
    char empty[HOS_FS_PATH]; snprintf(empty, sizeof empty, "%s\\save\\empty", hos_user_dir); CreateDirectoryA(empty, NULL);
    save_backup(empty, "save\\empty");
    snprintf(q, sizeof q, "%s\\save_backup\\empty", hos_user_dir); CHECK(GetFileAttributesA(q) == INVALID_FILE_ATTRIBUTES);
    /* four runs: v1..v4; three kept, the newest in 1 */
    const char *v[] = {"v1", "v2", "v3", "v4"};
    for (int run = 0; run < 4; run++) {
        put(p, v[run]);
        save_backup(root, sub);
        CHECK(has(b1, v[run]));
        save_backup(root, sub);   /* (a second mount in the same run: nothing) */
        CHECK(has(b1, v[run]));
        save_backup_forget();
    }
    CHECK(has(b1, "v4") && has(b2, "v3") && has(b3, "v2") && GetFileAttributesA(b4) == INVALID_FILE_ATTRIBUTES);
    snprintf(q, sizeof q, "%s\\save_backup\\5a3c9e1f0b7d24680000000000000001\\1\\sub\\option.sav", hos_user_dir);
    CHECK(has(q, "opt"));                 /* (folders inside the save too) */
    CHECK(has(p, "v4"));                  /* (the save itself only read) */
    setenv("HOOKSHOT_SAVE_BACKUPS", "0", 1);
    put(p, "v5");
    save_backup(root, sub);
    CHECK(has(b1, "v4"));
    puts("PASS: three runs' saves kept, newest first, once a run, folders too, the save only read, none for a new profile or with 0");
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    src = (ROOT / "host/nn_fs.c").read_text(encoding="utf-8")
    fns = function(src, "static int backup_tree(") + "\n" + function(src, "static void save_backup(")
    # (the test runs four "runs" in one process: the once-a-run list is reset between them)
    fns = fns.replace("    static char done[8][64];\n    static int ndone;\n",
                      "")
    fns = "static char done[8][64];\nstatic int ndone;\nstatic void save_backup_forget(void) { ndone = 0; }\n" + fns
    with tempfile.TemporaryDirectory(prefix="save-backups-") as tmp:
        c, exe, user = Path(tmp) / "t.c", Path(tmp) / "t", Path(tmp) / "user"
        user.mkdir()
        c.write_text(HARNESS.replace("// FUNCTIONS", fns), encoding="utf-8")
        subprocess.run([args.cc, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-result", "-Wno-format-truncation", str(c), "-o",
                        str(exe)], check=True)
        r = subprocess.run([str(exe), str(user)], capture_output=True, text=True, env=dict(os.environ, HOOKSHOT_SAVE_BACKUPS="3"))
        print(r.stdout.strip() or r.stderr.strip())
        return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
