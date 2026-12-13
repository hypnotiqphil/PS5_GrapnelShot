#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next: the Linux build's renderer made again with the console's C++ library layout, for the PC's preparation of
the console's caches (scripts/grapnel-next's build-next.sh on E:\\GrapnelNext).

    python3 vk_libcxx.py --build <the Linux build's folder: compile_commands.json, vk_objs.rsp>
                         --sdk-cxx <the PS5 kit's libc++ 18.1 headers: kit/sdk/target/include/c++/v1>
                         --libcxx <a Linux libc++ at run time: libc++.so.1, libc++abi.so.1, libunwind.so.1>
                         --root <the tree> --out <folder> [--jobs N]

Why: the program cache's stamp (gpu/vk/vk_shader.cpp translator_stamp) holds the C++ library's name, version and the size of
Shader::Info as it lies in memory, because the records keep it that way. The eboot is built against the kit's libc++ 18.1
(_LIBCPP_VERSION 180100), the builder's Linux renderer against libstdc++ (linked in): the same programs, but the PC's file is
no use to the console. As Grapnel Shot's make_prepare_tool.py does for its own: every renderer object compiled again with the
same command but the kit's libc++ headers (-nostdinc++), no LTO nor profile, and linked against a Linux libc++ (19: the same
ABI version 1). Nothing of the game or the builder's own folder is changed: <out>/longshot_vk.so is the result.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

CXX_EXT = (".cpp", ".cc", ".cxx", ".c++")


def die(msg):
    sys.exit("vk_libcxx: " + msg)


def renderer_objects(build):
    rsp = os.path.join(build, "vk_objs.rsp")
    if not os.path.isfile(rsp):
        die("no %s (the Linux build has not linked its renderer)" % rsp)
    with open(rsp) as f:
        text = f.read()
    return [os.path.normpath(o) for o in shlex.split(text)]


def commands(build):
    path = os.path.join(build, "compile_commands.json")
    if not os.path.isfile(path):
        die("no %s" % path)
    with open(path) as f:
        entries = json.load(f)
    out = {}
    for e in entries:
        args = e.get("arguments") or shlex.split(e["command"])
        o = e.get("output")
        if not o and "-o" in args:
            o = args[args.index("-o") + 1]
        if o:
            o = os.path.normpath(os.path.join(e.get("directory", build), o))
            out[o] = (e.get("directory", build), e["file"], args)
    return out


def file_wraps(root):
    with open(os.path.join(root, "builder", "crates", "build-compile", "src", "lib.rs")) as f:
        src = f.read()
    m = re.search(r"pub const LINUX_FILE_WRAPS: \[&str; (\d+)\] = \[(.*?)\];", src, re.S)
    if not m:
        die("no LINUX_FILE_WRAPS in builder/crates/build-compile/src/lib.rs")
    names = re.findall(r'"([^"]+)"', m.group(2))
    if len(names) != int(m.group(1)):
        die("LINUX_FILE_WRAPS: %d names read, %s declared" % (len(names), m.group(1)))
    return ["-Wl,--wrap=%s" % n for n in names]


def deps_newer(obj):
    """Whether a file the object was made from (its depfile's list: the source and every header) changed after it, or the
    list is not there: the command alone does not say that a source changed"""
    try:
        made = os.path.getmtime(obj)
        with open(obj + ".d") as f:
            text = f.read().replace("\\\n", " ")
    except OSError:
        return True
    head, _, rest = text.partition(": ")
    if not rest:
        return True
    names = re.findall(r"(?:\\ |[^\s])+", rest)
    for n in names:
        n = n.replace("\\ ", " ")
        try:
            if os.path.getmtime(n) > made:
                return True
        except OSError:
            return True
    return False


def rewrite(args, src, obj, sdk_cxx, vk_dir, shader_stamp=None):
    """The builder's command with the kit's libc++ headers in place of libstdc++'s, no LTO, no profile, into obj; with
    shader_stamp, LONGSHOT_SHADER_STAMP the eboot's"""
    cxx = src.endswith(CXX_EXT)
    out = [args[0]]
    skip = False
    for i, a in enumerate(args[1:], 1):
        if skip:
            skip = False
            continue
        if a in ("-o", "-MF", "-MT", "-MQ"):
            skip = True
            continue
        if a in ("-MD", "-MMD", "-c") or a.startswith("-flto") or a.startswith("-fprofile-instr-use") \
                or a.startswith("-fprofile-use") or a == src or os.path.normpath(a) == os.path.normpath(src):
            continue
        if shader_stamp and a.startswith("-DLONGSHOT_SHADER_STAMP="):
            a = "-DLONGSHOT_SHADER_STAMP=0x%sull" % shader_stamp
        out.append(a)
    if cxx:
        extra = ["-nostdinc++", "-isystem", sdk_cxx]
        # (vk_internal.h names std::thread on Linux, which libc++ 18 does not bring in by itself: make_prepare_tool.py)
        if os.path.dirname(os.path.normpath(src)) == vk_dir:
            extra += ["-include", "thread"]
        out[1:1] = extra
    return out + ["-MMD", "-MF", obj + ".d", "-c", src, "-o", obj]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--sdk-cxx", required=True)
    ap.add_argument("--libcxx", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--shader-stamp", help="LONGSHOT_SHADER_STAMP's 16 hex digits, the eboot's (the PS5 build's own command): the "
                    "Linux build's was another, though of the same sources")
    a = ap.parse_args()
    with open(os.path.join(a.sdk_cxx, "__config")) as f:
        if "define _LIBCPP_VERSION 180100" not in f.read():
            die("no libc++ 18.1 headers in %s (the eboot's)" % a.sdk_cxx)
    for n in ("libc++.so.1", "libc++abi.so.1", "libunwind.so.1"):
        if not os.path.isfile(os.path.join(a.libcxx, n)):
            die("no %s in %s" % (n, a.libcxx))
    objs = renderer_objects(a.build)
    cmds = commands(a.build)
    vk_dir = os.path.normpath(os.path.join(a.root, "gpu", "vk"))
    obj_dir = os.path.join(a.out, "obj")
    os.makedirs(obj_dir, exist_ok=True)
    jobs = []
    missing = [o for o in objs if o not in cmds]
    if missing:
        die("%d of the renderer's %d objects have no command in compile_commands.json (first: %s)"
            % (len(missing), len(objs), missing[0]))
    for o in objs:
        directory, src, args = cmds[o]
        src = os.path.normpath(os.path.join(directory, src))
        mine = os.path.join(obj_dir, os.path.basename(o))
        jobs.append((mine, directory, rewrite(args, src, mine, a.sdk_cxx, vk_dir, a.shader_stamp)))
    if a.shader_stamp:
        if not re.fullmatch(r"[0-9a-f]{16}", a.shader_stamp):
            die("--shader-stamp: 16 hex digits, not %r" % a.shader_stamp)
        if not any("-DLONGSHOT_SHADER_STAMP=0x%sull" % a.shader_stamp in j[2] for j in jobs):
            die("no renderer object takes LONGSHOT_SHADER_STAMP (vk_shader.cpp's command has none)")
    if len({j[0] for j in jobs}) != len(jobs):
        die("two renderer objects have the same name")

    def one(job):
        obj, directory, cmd = job
        key = hashlib.sha256("\0".join(cmd).encode()).hexdigest()
        stamp = obj + ".cmd"
        try:
            with open(stamp) as f:
                same = f.read() == key
        except OSError:
            same = False
        if same and os.path.isfile(obj) and not deps_newer(obj):
            return obj, "", False
        r = subprocess.run(["nice", "-n", "10"] + cmd, cwd=directory, capture_output=True, text=True)
        if r.returncode:
            return obj, (r.stderr or r.stdout)[-3000:] or "failed", True
        with open(stamp, "w") as f:
            f.write(key)
        return obj, "", True

    made = again = 0
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for obj, err, did in pool.map(one, jobs):
            if err:
                die("%s:\n%s" % (obj, err))
            made += 1
            again += did
            if again and again % 50 == 0 and did:
                print("vk_libcxx: %d of %d compiled" % (again, len(jobs)), flush=True)
    print("vk_libcxx: %d renderer objects, %d compiled now (the kit's libc++ 18.1 headers)" % (made, again), flush=True)

    first = jobs[0][2][0]
    clangxx = os.path.join(os.path.dirname(first), "clang++")
    if not os.path.exists(clangxx):
        clangxx = first
    sysroot = [x for x in jobs[0][2] if x.startswith("--sysroot")]
    rsp = os.path.join(a.out, "vk_objs.rsp")
    with open(rsp, "w") as f:
        f.write("\n".join(shlex.quote(j[0]) for j in jobs) + "\n")
    so = os.path.join(a.out, "longshot_vk.so")
    link = [clangxx] + sysroot + ["-fuse-ld=lld", "-shared", "-o", so + ".tmp", "-Wl,-Bsymbolic", "-Wl,--gc-sections"] + \
        file_wraps(a.root) + ["@" + rsp, "-nostdlib++", "-L" + a.libcxx, "-Wl,-rpath," + os.path.abspath(a.libcxx),
                              "-Wl,-rpath-link," + os.path.abspath(a.libcxx), "-l:libc++.so.1", "-l:libc++abi.so.1",
                              "-l:libunwind.so.1", "-ldl", "-lpthread", "-lm"]
    r = subprocess.run(link, capture_output=True, text=True)
    if r.returncode:
        die("the link failed:\n%s\n%s" % (" ".join(link[:12]) + " ...", (r.stderr or r.stdout)[-4000:]))
    os.replace(so + ".tmp", so)
    print("vk_libcxx: %s (%d KB), libc++ from %s" % (so, os.path.getsize(so) >> 10, a.libcxx), flush=True)


if __name__ == "__main__":
    main()
