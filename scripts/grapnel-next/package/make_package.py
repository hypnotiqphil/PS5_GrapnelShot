#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next's builder for Windows as one download: a folder in a zip, nothing to install, no administrator. Made on Linux.

    python3 -I make_package.py --version 0.1 --generated T --builder F --prepare D --kit D --rust F --ffmpeg D --llvm D --headers D \\
                               --python D --mingw D --out D

    <out>/GrapnelNext-<version>-windows-x64.zip, its one folder GrapnelNext\\:
      GrapnelNext.exe   the start (window/launcher.c): the window, next_window.py
      README.txt        how to use it; NOTICE.txt and LICENSES\\ what is in it, whose, and under which licence
      PACKAGE.json      the version, the commit, and every file's size (next_build.py checks them: an antivirus takes files away)
      app\\              this repository at HEAD, with the shaders' headers it needs made already (--generated: a tree where
                        `gen-shaders all --pinned` ran), without the web site, CI, tests and pictures of the documentation
      builder\\          grapnel-next-builder.exe (builder/crates/ps5-builder)
      tools\\            llvm\\ (llvm-mingw's clang, lld and llvm-ar: only what a PS5 build runs), headers\\ (Vulkan, SPIR-V, VMA)
      kit\\              the PS5 toolchain (Grapnel's kit 0.3.3) with Next's own Rust part and FFmpeg
      prepare\\          the shader preparation (make_prepare_tool.py)
      python\\           CPython 3.13 with Tkinter and zstandard (python-build-standalone's), less what this does not use

Nothing in it comes from the game: it is refused when a file looks like a game file, or names this PC, its user or a private network
address. Nothing is downloaded here, and nothing is published: the zip stays on this PC.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
TOP = "GrapnelNext"
LEFT_OUT = ("website/", ".forgejo/", ".circleci/", ".claude/", ".github/", "tests/", "docs/", ".mise", "assets/screenshots/", "assets/saves/", "assets/routes/")
GENERATED = re.compile(r"^(gen/shaders(/.*|\.lock)|gpu/vk/(host_shaders|shaders)/[A-Za-z0-9_]+_spv\.h)$")
LLVM = ("clang.exe", "clang++.exe", "clang-23.exe", "ld.lld.exe", "llvm-ar.exe", "libLLVM-23.dll", "libclang-cpp.dll", "libc++.dll", "libunwind.dll")
# (what a PS5 build reads of the kit; not its cpm\, whose headers tools\headers has, nor the parts Next has its own of)
KIT = ("NOTICE.md", "ps5_recipe.json", "dav1d", "ftpsrv", "llvm-rt", "ps5_vulkan", "radv", "sdk")
PYTHON_OUT = re.compile(r"^(include|libs|Scripts|tcl/(nmake|tix[^/]*|dde[^/]*|reg[^/]*|tcl8/8\.[0-9]/tdbc)|tcl/[^/]*\.(lib|sh)|tcl/tk8\.6/demos|"
                        r"tcl/tcl8\.6/tzdata|Lib/(test|idlelib|ensurepip|lib2to3|turtledemo|pydoc_data|venv|unittest|tkinter/test|site-packages)|"
                        r"DLLs/(_test|_ctypes_test|sqlite3|_sqlite3)[^/]*)(/|$)|(^|/)__pycache__(/|$)")
SITE = ("zstandard",)
GAME_NAMES = re.compile(r"(^|/)(eboot\.bin|image\.bin|main|main\.npdm|rtld|sdk|subsdk\d+|[^/]*\.(nup|nso|nca|xci|nsp|nsz|xcz|sav)|lifted_[^/]*|"
                        r"longshot_(shaders|programs|pipelines|romfs)[^/]*\.(bin|idx)|hookshot_[^/]*\.bin|mesa_cache[^/]*)$", re.I)
GAME_FOLDERS = ("kit/sdk",)   # (a folder named sdk, which GAME_NAMES' module of that name is not)
PRIVATE_NET = re.compile(rb"(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])")
EXAMPLES = (b"192.168.1.20", b"192.168.1.10", b"192.168.1.50", b"192.168.1.23")   # (what the pages and the options show as an example)
OURS = ("app/scripts/grapnel-next/", "app/ps5/", "app/gpu/vk/vk_", "app/host/posix/", "app/builder/crates/ps5-builder/", "README", "NOTICE", "PACKAGE")
LONGEST = 158          # (a path inside the zip: Windows' limit is 260, and the player's folder comes before it: next_build.py's LONGEST_TOP)


def die(text):
    sys.exit("make_package: " + text)


def say(text):
    print("package: " + text, flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def git(root, *args, binary=False):
    r = subprocess.run(["git", "-c", "safe.directory=*", "-C", root, *args], capture_output=True, check=True)
    return r.stdout if binary else r.stdout.decode().strip()


def put(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)


def without_places(path):
    """A library's own record of where it was made (FFmpeg keeps its configure line) without this PC's folders: the same number of letters, dashes"""
    with open(path, "rb") as f:
        data = f.read()
    new = re.sub(rb"/(?:home|root|Users|mnt/[a-z])/[^\s'\"\0]*(?=/)", lambda m: b"-" * len(m.group(0)), data)
    if new != data:
        with open(path, "wb") as f:
            f.write(new)


def put_tree(src, dst, leave=lambda rel: False):
    for d, dirs, files in os.walk(src):
        rel_d = os.path.relpath(d, src).replace(os.sep, "/")
        rel_d = "" if rel_d == "." else rel_d + "/"
        dirs[:] = sorted(x for x in dirs if not leave(rel_d + x))
        for f in sorted(files):
            if not leave(rel_d + f):
                put(os.path.join(d, f), os.path.join(dst, rel_d, f))


# ---- the parts ----

def app(a, top):
    if git(a.root, "status", "--porcelain", "--untracked-files=no") and not a.allow_dirty:
        die("the checkout has changes: commit them first (the package is HEAD, and says which)")
    dst = os.path.join(top, "app")
    with tarfile.open(fileobj=io.BytesIO(git(a.root, "archive", "--format=tar", "HEAD", binary=True))) as t:
        t.extractall(dst, members=[m for m in t.getmembers() if not (m.name + "/").startswith(LEFT_OUT) and (m.isfile() or m.isdir())], filter="data")
    for name in ("CLAUDE.md", "AGENTS.md"):
        if os.path.exists(os.path.join(dst, name)):
            os.remove(os.path.join(dst, name))
    if a.allow_dirty:   # (a trial of the package itself: its own scripts as they lie here)
        for f in git(a.root, "ls-files", "-mo", "--exclude-standard").splitlines():
            if not f.startswith(LEFT_OUT) and os.path.isfile(os.path.join(a.root, f)):
                put(os.path.join(a.root, f), os.path.join(dst, f))
    n = 0
    for d, _, files in os.walk(a.generated):
        rel_d = os.path.relpath(d, a.generated).replace(os.sep, "/")
        if rel_d != "." and not (rel_d + "/").startswith(("gen/", "gpu/")):
            continue
        for f in files:
            rel = f if rel_d == "." else rel_d + "/" + f
            if GENERATED.match(rel):
                put(os.path.join(d, f), os.path.join(dst, rel))
                n += 1
    if n < 100 or not os.path.isfile(os.path.join(dst, "gen", "shaders", "STAMP")):
        die("%s has not the generated shaders (%d files): run gen-shaders all --pinned there" % (a.generated, n))
    # (each input STAMP names must be the file that is packed: headers of other shaders would be a build of other shaders)
    with open(os.path.join(dst, "gen", "shaders", "STAMP"), encoding="utf-8") as f:
        for line in f:
            m = re.match(r"([0-9a-f]{64})  (\S.*)", line.rstrip("\n"))
            if m:
                p = os.path.join(dst, m.group(2))
                if not os.path.isfile(p) or hashlib.sha256(open(p, "rb").read()).hexdigest() != m.group(1):
                    die("the generated shaders are not of this source: %s" % m.group(2))
    say("app: %s, %d generated files" % (git(a.root, "log", "-1", "--format=%h %s"), n))


def res_entry(kind, name, data, lang=0x409):
    head = struct.pack("<HHHH", 0xFFFF, kind, 0xFFFF, name) + struct.pack("<IHHII", 0, 0x1030, lang, 0, 0)
    return struct.pack("<II", len(data), 8 + len(head)) + head + data + bytes(-len(data) % 4)


def version_info(version, strings):
    """VS_VERSIONINFO: the numbers, and the words Windows' Properties shows"""
    def block(key, value, kids=b"", text=True, length=None):
        k = key.encode("utf-16le") + b"\0\0"
        head = k + bytes(-(6 + len(k)) % 4)
        body = value + bytes(-len(value) % 4 if kids else 0)
        n = 6 + len(head) + len(body) + len(kids)
        return struct.pack("<HHH", n, length if length is not None else len(value), int(text)) + head + body + kids

    def join(blocks):
        return b"".join(b + bytes(-len(b) % 4) for b in blocks)
    nums = ([int(x) for x in re.findall(r"\d+", version)] + [0] * 4)[:4]
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, nums[0] << 16 | nums[1], nums[2] << 16 | nums[3], nums[0] << 16 | nums[1], nums[2] << 16 | nums[3],
                        0x3F, 0, 0x40004, 1, 0, 0, 0)
    words = join(block(k, (v + "\0").encode("utf-16le"), length=len(v) + 1) for k, v in strings.items())
    table = block("040904B0", b"", words)
    return block("VS_VERSION_INFO", fixed, join([block("StringFileInfo", b"", table),
                                                 block("VarFileInfo", b"", block("Translation", struct.pack("<HH", 0x409, 1200), text=False))]), text=False)


def launcher(a, top):
    w = os.path.join(HERE, "window")
    ico = open(os.path.join(w, "next.ico"), "rb").read()
    count = struct.unpack_from("<H", ico, 4)[0]
    res, group = struct.pack("<II", 0, 32) + struct.pack("<HHHH", 0xFFFF, 0, 0xFFFF, 0) + bytes(16), struct.pack("<HHH", 0, 1, count)
    for i in range(count):
        e = ico[6 + 16 * i:22 + 16 * i]
        size, at = struct.unpack_from("<II", e, 8)
        res += res_entry(3, i + 1, ico[at:at + size])
        group += e[:12] + struct.pack("<H", i + 1)
    res += res_entry(14, 1, group)
    res += res_entry(24, 1, open(os.path.join(w, "launcher.manifest"), "rb").read())
    res += res_entry(16, 1, version_info(a.version, {
        "CompanyName": "Grapnel Shot Next (GPL-3.0)", "FileDescription": "Grapnel Shot Next: the PS5 game from your own copy", "FileVersion": a.version,
        "InternalName": "GrapnelNext", "LegalCopyright": "GPL-3.0-or-later", "OriginalFilename": "GrapnelNext.exe", "ProductName": "Grapnel Shot Next",
        "ProductVersion": a.version}))
    work = os.path.join(a.out, "launcher.res")
    with open(work, "wb") as f:
        f.write(res)
    exe = os.path.join(top, "GrapnelNext.exe")
    run([os.path.join(a.mingw, "bin", "x86_64-w64-mingw32-clang"), "-O2", "-municode", "-mwindows", "-Wall", "-Werror", "-fuse-ld=lld", "-Wl,-s",
         "-Wl,--no-insert-timestamp", "-ffile-prefix-map=%s=." % HERE, os.path.join(w, "launcher.c"), work, "-o", exe])
    os.remove(work)


def python(a, top):
    dst = os.path.join(top, "python")
    put_tree(a.python, dst, leave=lambda rel: bool(PYTHON_OUT.search(rel)))
    site = os.path.join(a.python, "Lib", "site-packages")
    for name in os.listdir(site):
        if name.split("-")[0].lower() in SITE:
            put_tree(os.path.join(site, name), os.path.join(dst, "Lib", "site-packages", name), leave=lambda rel: "__pycache__" in rel)
    for need in ("pythonw.exe", "python.exe", "python313.dll", "DLLs/_tkinter.pyd", "DLLs/tk86t.dll", "tcl/tk8.6/tk.tcl", "Lib/tkinter/ttk.py",
                 "Lib/site-packages/zstandard/__init__.py", "LICENSE.txt"):
        if not os.path.isfile(os.path.join(dst, need)):
            die("the Python lacks %s" % need)


def words(a, top):
    """README.txt, NOTICE.txt, LICENSES\\"""
    def text(name, body):
        with open(os.path.join(top, name), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(body)
    for name in ("README.txt", "NOTICE.txt"):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            text(name, f.read().replace("@VERSION@", a.version).replace("@COMMIT@", git(a.root, "rev-parse", "HEAD")))
    lic = os.path.join(top, "LICENSES")
    common = "/usr/share/common-licenses/"
    for src, name in ((os.path.join(ROOT, "LICENSE"), "GPL-3.0.txt"), (common + "LGPL-2.1", "LGPL-2.1.txt"), (common + "Apache-2.0", "Apache-2.0.txt"),
                      (os.path.join(a.llvm, "LICENSE.TXT"), "LLVM.txt"), (os.path.join(a.python, "LICENSE.txt"), "Python.txt"),
                      (os.path.join(a.prepare, "LICENSES", "COPYING.MinGW-w64-runtime.txt"), "MinGW-w64-runtime.txt"),
                      (os.path.join(a.prepare, "LICENSES", "COPYING.winpthreads.txt"), "winpthreads.txt"),
                      (os.path.join(a.prepare, "LICENSES", "mesa-license.rst"), "Mesa.txt"), (os.path.join(a.kit, "dav1d", "COPYING"), "dav1d.txt"),
                      (a.crates, "Rust-crates.txt")):
        if not os.path.isfile(src):
            die("no licence text at %s" % src)
        put(src, os.path.join(lic, name))


# ---- the checks and the zip ----

def tree(top):
    out = {}
    for d, _, files in os.walk(top):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, top).replace(os.sep, "/")] = p
    return dict(sorted(out.items()))


def refuse(files, names):
    """What must not be in a download: the game's, this PC's names, a private address, a link, a path too long for Windows"""
    bad = []
    names = [n.encode(e) for n in names if len(n) > 3 for e in ("utf-8", "utf-16-le")]
    lower = {}
    for rel, p in files.items():
        if os.path.islink(p):
            bad.append("%s: a link" % rel)
            continue
        if GAME_NAMES.search(rel):
            bad.append("%s: a game file by its name" % rel)
        if len(rel) + len(TOP) > LONGEST:
            bad.append("%s: %d letters, too long a path" % (rel, len(rel)))
        if lower.setdefault(rel.lower(), rel) != rel:
            bad.append("%s and %s: one name on Windows" % (rel, lower[rel.lower()]))
        with open(p, "rb") as f:
            data = f.read()
        if data[:4] in (b"NUP\x01", b"NSO0", b"PFS0", b"HFS0"):
            bad.append("%s: a game file by its first bytes" % rel)
        low = data.lower()
        for n in names:
            if n.lower() in low:
                at = low.index(n.lower())
                bad.append("%s names this PC (%r)" % (rel, data[max(0, at - 24):at + len(n) + 40]))
        if rel.startswith(OURS):
            for m in PRIVATE_NET.finditer(data):
                if m.group(0) not in EXAMPLES:
                    bad.append("%s: the address %s" % (rel, m.group(0).decode()))
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for n in ("version", "generated", "builder", "crates", "prepare", "kit", "rust", "ffmpeg", "llvm", "headers", "python", "mingw", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--root", default=ROOT, help="the checkout whose HEAD is packed")
    ap.add_argument("--name", action="append", default=[], help="a further name no file may hold (this PC's user, its folders)")
    ap.add_argument("--allow-dirty", action="store_true", help="a trial: the changed and new files of the checkout as they are")
    ap.add_argument("--no-zip", action="store_true")
    a = ap.parse_args()
    for n in ("generated", "builder", "crates", "prepare", "kit", "rust", "ffmpeg", "llvm", "headers", "python", "mingw", "out", "root"):
        setattr(a, n, os.path.abspath(getattr(a, n)))
    if not re.fullmatch(r"\d+\.\d+(\.\d+)?(-[a-z0-9]+)?", a.version):
        die("a version is as 0.1 or 0.1-test2")
    top = os.path.join(a.out, TOP)
    if os.path.exists(top):
        shutil.rmtree(top)
    os.makedirs(top)
    app(a, top)
    put(a.builder, os.path.join(top, "builder", "grapnel-next-builder.exe"))
    for f in LLVM:
        put(os.path.join(a.llvm, "bin", f), os.path.join(top, "tools", "llvm", "bin", f))
    put_tree(os.path.join(a.llvm, "lib", "clang"), os.path.join(top, "tools", "llvm", "lib", "clang"), leave=lambda rel: re.match(r"\d+/(lib|share|bin)", rel))
    put_tree(a.headers, os.path.join(top, "tools", "headers"), leave=lambda rel: "/.git" in rel or re.search(r"/(registry|docs|tools|tests?|media|src)$", rel))
    for n in KIT:
        src = os.path.join(a.kit, n)
        (put_tree if os.path.isdir(src) else put)(src, os.path.join(top, "kit", n))
    put(a.rust, os.path.join(top, "kit", "rust", "liblongshot_rs.a"))
    ff = os.path.join(top, "kit", "ffmpeg")
    put_tree(a.ffmpeg, ff, leave=lambda rel: rel.startswith(("share", "lib/pkgconfig")))
    for n in sorted(os.listdir(os.path.join(ff, "lib"))):
        without_places(os.path.join(ff, "lib", n))
    put_tree(a.prepare, os.path.join(top, "prepare"))
    with open(os.path.join(a.prepare, "prepare.json"), encoding="utf-8") as f:
        facts = json.load(f)
    if not facts.get("program_stamp"):
        die("the shader preparation names no program stamp: make it again (make_prepare_tool.py)")
    for rel, x in facts["files"].items():
        if hashlib.sha256(open(os.path.join(top, "prepare", rel), "rb").read()).hexdigest() != x["sha256"]:
            die("prepare/%s is not the file its list names" % rel)
    python(a, top)
    launcher(a, top)
    words(a, top)
    files = tree(top)
    names = set(a.name) | {os.path.expanduser("~"), os.environ.get("USER", ""), *("/mnt/%s/" % d for d in "cde")}
    bad = refuse(files, sorted(names))
    if bad:
        for b in bad[:60]:
            print("  " + b)
        die("%d things must not be in a download" % len(bad))
    with open(os.path.join(top, "PACKAGE.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"name": "Grapnel Shot Next", "version": a.version, "commit": git(a.root, "rev-parse", "HEAD"), "shader_stamp": facts["shader_stamp"],
                   "files": {rel: os.path.getsize(p) for rel, p in files.items()}}, f, indent=0)
        f.write("\n")
    files = tree(top)
    say("%d files, %.0f MB; the longest path: %d letters" % (len(files), sum(os.path.getsize(p) for p in files.values()) / 1e6, max(map(len, files)) + len(TOP) + 1))
    if a.no_zip:
        return
    out = os.path.join(a.out, "GrapnelNext-%s-windows-x64.zip" % a.version)
    with zipfile.ZipFile(out + ".part", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, p in files.items():
            i = zipfile.ZipInfo(TOP + "/" + rel, (2026, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            with open(p, "rb") as f:
                z.writestr(i, f.read())
    os.replace(out + ".part", out)
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    say("%s: %.0f MB, SHA-256 %s" % (out, os.path.getsize(out) / 1e6, h.hexdigest()))


if __name__ == "__main__":
    main()
