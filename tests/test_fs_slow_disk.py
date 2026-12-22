"""One slow file call holds up no other file's (host/nn_fs.c): the actual nn::fs HLEs over the Linux Win32 file layer, a host call made slow
in one thread while another uses other files. On the PS5 what touches a file being written comes back on the disk's ~0.96 s tick.

- a CloseFile that is slow: another thread reads another file at once (one lock for all files was held by each close to its end);
- a ReadFile that is slow: another thread closes another file at once;
- the same file read and closed at once: the close waits for the read, which gets all its bytes;
- a look at a save's path that is slow (host_path's checks of it): another thread mounts a storage, opens a file and lets the storage
  go at once (the mounts' lock was held through those checks);
- whose saves are played (hos_fs_save_folder: the mods' stores ask some twenty times in the frame after a save, on the game's main
  thread): answered at once while a save is being written, and with no look at the disk at all;
- many threads opening, reading and closing at once: every read right, no handle lost;
- a slow call is told to hos_file_call_note with its name, its time and its path, and a quick one with its own.

python -I -B tests/test_fs_slow_disk.py [--cc gcc]
"""
import argparse
import ctypes
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_fs_save_commit import A64, ROMFS, ROOT, STUBS, Fs

RUN_ALL_ARGS = ["--cc", "{cc}"]
SLOW, QUICK = 0.40, 0.20   # (seconds: a slow host call, and what a call beside it must stay under)

WRAPS = r'''
#include "hos.h"
#include <windows.h>
#include <string.h>
#include <time.h>
/* (slow in the thread that asked for it, and only for the kind it named) */
static _Thread_local int slow_kind;
static _Thread_local double slow_s;
void test_slow(int kind, double s) { slow_kind = kind, slow_s = s; }
static void slow(int kind) {
    if (kind != slow_kind) return;
    struct timespec t = {(time_t)slow_s, (long)((slow_s - (double)(time_t)slow_s) * 1e9)};
    nanosleep(&t, NULL);
}
BOOL __real_CloseHandle(HANDLE h);
BOOL __wrap_CloseHandle(HANDLE h) { slow(1); return __real_CloseHandle(h); }
BOOL __real_ReadFile(HANDLE h, void *b, DWORD n, DWORD *got, OVERLAPPED *o);
BOOL __wrap_ReadFile(HANDLE h, void *b, DWORD n, DWORD *got, OVERLAPPED *o) { slow(2); return __real_ReadFile(h, b, n, got, o); }
DWORD __real_hos_posix_save_attributes(LPCSTR p);
DWORD __wrap_hos_posix_save_attributes(LPCSTR p) { slow(3); return __real_hos_posix_save_attributes(p); }
_Thread_local char test_name[128], test_path[128];
_Thread_local double test_took;
void hos_file_call_note(const char *name, int64_t took, const char *path) {
    strncpy(test_name, name, sizeof test_name - 1), strncpy(test_path, path, sizeof test_path - 1), test_took = (double)took / 1e9;
}
void test_note(char *name, char *path, double *took) { strcpy(name, test_name), strcpy(path, test_path), *took = test_took; }
'''


class Caller:
    """one thread's calls: guest memory of its own for the paths, the handles and what is read"""

    def __init__(self, fs, n):
        self.fs, self.at = fs, 0x100000 + n * 0x4000

    def text(self, s, off=0):
        return self.fs.put(self.at + off, s.encode() + b"\0")

    def open(self, path, mode=1):
        r = self.fs.call("open", self.at + 1024, self.text(path), mode)
        assert r == 0, (path, hex(r))
        return ctypes.c_uint64.from_buffer(self.fs.guest, self.at + 1024).value

    def read(self, h, n):
        assert self.fs.call("read", h, 0, self.at + 4096, n) == 0
        return bytes(self.fs.guest[self.at + 4096:self.at + 4096 + n])

    def close(self, h):
        self.fs.call("close", h)


def beside(slow_kind, lib, slow_call, other):
    """`slow_call` in a thread whose host calls of `slow_kind` are slow, `other` here meanwhile: how long each took"""
    began, took = threading.Event(), {}

    def run():
        lib.test_slow(slow_kind, SLOW)
        began.set()
        t = time.monotonic()
        slow_call()
        took["slow"] = time.monotonic() - t

    th = threading.Thread(target=run)
    th.start()
    began.wait()
    time.sleep(0.08)   # (inside the slow call by now)
    t = time.monotonic()
    other()
    took["other"] = time.monotonic() - t
    th.join()
    assert took["slow"] >= SLOW * 0.95, took
    return took["slow"], took["other"]


def cases(lib, tmp):
    fs = Fs(lib, tmp / "user")
    look = lib.imp__ZN2nn2fs12GetEntryTypeEPNS0_18DirectoryEntryTypeEPKc
    look.argtypes, look.restype = [ctypes.POINTER(ctypes.c_uint64)], None
    lib.test_slow.argtypes = [ctypes.c_int, ctypes.c_double]
    a, b = Caller(fs, 0), Caller(fs, 1)
    fs.mount()
    assert fs.call("temp", a.text("temp")) == 0
    temp = tmp / "user" / "temp"
    for i in range(8):
        (temp / ("%d.bin" % i)).write_bytes(bytes([i + 1]) * 512)
    (fs.w / "option.sav").write_bytes(b"x" * 64)
    bad = []

    def check(ok, what):
        if not ok:
            bad.append(what)
            print("FAIL:", what, flush=True)

    one, two = a.open("temp:/1.bin"), b.open("temp:/2.bin")
    _, t = beside(1, lib, lambda: a.close(one), lambda: check(b.read(two, 512) == b"\3" * 512, "the other file's bytes"))
    check(t < QUICK, "a read waited %.0f ms for another file's close" % (t * 1000))

    one = a.open("temp:/1.bin")
    got = {}
    _, t = beside(2, lib, lambda: got.update(r=a.read(one, 512)), lambda: b.close(two))
    check(t < QUICK, "a close waited %.0f ms for another file's read" % (t * 1000))
    check(got["r"] == b"\2" * 512, "the slow read's bytes")

    _, t = beside(2, lib, lambda: got.update(r=a.read(one, 512)), lambda: b.close(one))
    check(t >= SLOW - 0.12, "a close did not wait for the read of the same file (%.0f ms)" % (t * 1000))
    check(got["r"] == b"\2" * 512, "the bytes of a file closed meanwhile")

    def slow_look():
        kind, path = a.at + 2048, a.text("save:/option.sav")
        ctx = (ctypes.c_uint64 * 32)(kind, path)
        look(ctx)
        got["look"] = (ctx[0], ctypes.c_uint32.from_buffer(fs.guest, kind).value)

    def mounts():
        assert fs.call("cache", b.text("cach"), 0) == 0
        h = b.open("temp:/3.bin")
        got["r"] = b.read(h, 512)
        b.close(h)
        fs.call("unmount", b.text("cach"))

    _, t = beside(3, lib, slow_look, mounts)
    check(t < QUICK, "a mount and an open waited %.0f ms for the checks of a save's path" % (t * 1000))
    check(got["look"] == (0, 1) and got["r"] == b"\4" * 512, "what the look and the open found: %s" % (got["look"],))

    folder, root = lib.hos_fs_save_folder, lib.hos_fs_save_root
    for f in (folder, root):
        f.argtypes, f.restype = [ctypes.c_char_p, ctypes.c_size_t], ctypes.c_int
    out = ctypes.create_string_buffer(1024)

    def who(f):
        lib.test_slow(3, SLOW)   # (a look at the disk from here would be slow too)
        out.value = b""
        got["who"] = (f(out, 1024), out.value.decode().replace("\\", "/"))
        lib.test_slow(0, 0.0)

    for f, may_wait in ((folder, False), (root, True)):
        fs.replace("option.sav", b"y" * 65)
        _, t = beside(3, lib, lambda: got.update(c=fs.commit()), lambda: who(f))
        if may_wait:
            lib.hos_fs_save_end()   # (the one that holds the folder: it waits for the save and looks for its journal)
        check((t >= QUICK) == may_wait, "whose saves are played: %.0f ms beside a save being written" % (t * 1000))
        check(got["c"] == 0 and got["who"] == (1, str(fs.c)), "the save, and whose it is: %s" % ((got["c"], got["who"]),))
    check((fs.c / "option.sav").read_bytes() == b"y" * 65, "the save written meanwhile")

    wrong = []

    def many(n):
        me = Caller(fs, 2 + n)
        for i in range(400):
            k = (n * 7 + i) % 8
            h = me.open("temp:/%d.bin" % k)
            if me.read(h, 512) != bytes([k + 1]) * 512:
                wrong.append((n, i))
            me.close(h)

    ts = [threading.Thread(target=many, args=(n,)) for n in range(8)]
    for th in ts:
        th.start()
    for th in ts:
        th.join(60)
    check(not any(th.is_alive() for th in ts) and not wrong, "8 threads at once: %s" % (wrong[:3] or "stuck"))
    check(a.open("temp:/0.bin") == 1, "every handle was given back")   # (the first free number)

    name, path, took = ctypes.create_string_buffer(128), ctypes.create_string_buffer(128), ctypes.c_double()

    def told():
        lib.test_note(name, path, ctypes.byref(took))
        return name.value.decode(), path.value.decode(), took.value

    h = a.open("temp:/5.bin")
    check("8OpenFileE" in told()[0] and told()[1] == "temp:/5.bin" and told()[2] < QUICK, "what was told of a quick open: %s" % (told(),))
    lib.test_slow(2, SLOW)
    a.read(h, 512)
    lib.test_slow(0, 0.0)
    check("8ReadFileE" in told()[0] and told()[1] == "temp:/5.bin" and told()[2] >= SLOW * 0.95, "what was told of a slow read: %s" % (told(),))
    return bad


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    p.add_argument("--source", type=Path, default=ROOT / "host/nn_fs.c")   # (an unchanged nn_fs.c, for the regression proof)
    a = p.parse_args()
    if sys.platform != "linux":
        print("SKIP: requires the Linux file layer")
        return
    with tempfile.TemporaryDirectory(prefix="fs-slow-") as temporary:
        tmp = Path(temporary)
        (tmp / "a64.h").write_text(A64)
        note = "void hos_file_call_note(const char *name, int64_t took, const char *path) { (void)name; (void)took; (void)path; }"
        assert note in STUBS
        (tmp / "stubs.c").write_text(STUBS.replace(note, ""))   # (the one below records what it is told)
        (tmp / "wraps.c").write_text(WRAPS)
        flags = [a.cc, "-std=gnu11", "-D_GNU_SOURCE", "-fPIC", "-O1", "-w", "-I", str(tmp), "-I", str(ROOT / "host/posix"),
                 "-I", str(ROOT / "host"), "-include", str(ROOT / "gpu/vk/compat/longshot_env.h")]
        parts = [str(a.source.resolve()), str(tmp / "stubs.c"), str(tmp / "wraps.c"), *ROMFS, str(ROOT / "host/posix/win32_posix.c")]
        objects = [str(tmp / ("%d.o" % i)) for i in range(len(parts))]
        jobs = [subprocess.Popen(flags + ["-c", src, "-o", o]) for src, o in zip(parts, objects)]
        assert not any([j.wait() for j in jobs]), "the file layer does not compile"
        wraps = ["-Wl,--wrap=" + n for n in ("MoveFileExA", "DeleteFileA", "pthread_rwlock_wrlock", "pthread_rwlock_rdlock", "CloseHandle",
                                             "ReadFile", "hos_posix_save_attributes")]
        lib = tmp / "fs.so"
        subprocess.run([a.cc, "-shared", *objects, *wraps, "-Wl,-Bsymbolic", "-lpthread", "-ldl", "-o", str(lib)], check=True)
        bad = cases(ctypes.CDLL(str(lib)), tmp)
    if bad:
        raise SystemExit("%d checks failed" % len(bad))
    print("ok")


if __name__ == "__main__":
    main()
