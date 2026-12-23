#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next's shader preparation for a player's Windows PC, made once in WSL and put in the builder's package (prepare/).

    python3 -I scripts/grapnel-next/package/make_prepare_tool.py --build <the Windows game's build folder> --ps5-commands <the PS5
        build's compile_commands.json> --sdk-cxx <kit>/sdk/target/include/c++/v1 --rust <liblongshot_rs.a for Windows>
        --ffmpeg <FFmpeg for Windows> --driver <kit>/prepare --out <folder> [--work W] [--jobs N]

    <out>/longshot-game.exe    the game's own host and Rust with **none of the game's code**: the lifted units, the lift's function
                               table, imports and image are left out, and what the host still names of them is an empty stand-in, as
                               the builder's own preparation program for Linux (builder/crates/build-compile/src/lib.rs link_prepare)
    <out>/longshot_vk.dll      the renderer with the console build's C++ library layout (the PS5 kit's libc++ 18.1 headers) and its
                               shader stamp: the same translation, so the same records, as the console's (vk_libcxx.py is Linux's)
    <out>/vulkan_radeon.dll    the console's driver built for Windows (Grapnel's toolchain, the same build ID as the eboot's), icd.json
    <out>/prepare.json         what it is: the shader stamp, the program file's stamp, the driver's build ID, each file's size and SHA-256
    <out>/LICENSES/

The package's builder runs `longshot-game.exe --prepare-shaders` with RX_VK_CONSOLE_PREPARE_RUN=1 beside the data folder of the game it
has just built: the console then neither translates nor compiles at its first start. Nothing here comes from the game, and no file may
name this PC's folders or user.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

CXX_EXT = (".cpp", ".cc", ".cxx", ".c++")
# (the lift's own files that are made from the game: its images, imports and function table, and the module's table that names them)
LIFT_OUT = ("lift_image.o", "lift_imports.o", "lift_table.o", "lift_a64_module.o")
# (the stamp in the head of the console's own hookshot_programs.bin, by shader stamp: vk_progcache.cpp program_cache_stamp makes it of the shader stamp and
# of what the console's driver answers. The console takes the file by it, so a new shader stamp needs a run on the console before a package)
PROGRAM_STAMPS = {"210b33c2506bbfc5": "7b440fb64cf319e7"}
HOST_LIBS = ["-lwinhttp", "-luser32", "-lwinmm", "-ladvapi32", "-lole32", "-lshell32", "-lgdi32", "-ldbghelp", "-lsetupapi", "-lwinusb",
             "-lhid"]                                                                     # (build-compile lib.rs host_libs)
FFMPEG = ["avcodec", "swscale", "swresample", "avutil", "dav1d"]
FFMPEG_LIBS = ["-lbcrypt", "-lmfuuid", "-lstrmiids", "-lole32"]
# (Windows' "N" editions have no mfplat.dll, and a program that imports it does not start there: its functions, which only the game's
# movies ask, answer "not here" instead)
NO_MF = ("MFStartup", "MFCreateMediaType", "MFCreateMemoryBuffer", "MFCreateSample", "MFTEnumEx")


def die(msg):
    sys.exit("make_prepare_tool: " + msg)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def objects(rsp):
    with open(rsp) as f:
        return [os.path.normpath(o) for o in shlex.split(f.read())]


def commands(path):
    out = {}
    for e in json.load(open(path)):
        args = e.get("arguments") or shlex.split(e["command"])
        if "-o" in args:
            o = os.path.normpath(os.path.join(e.get("directory", ""), args[args.index("-o") + 1]))
            out[o] = (e.get("directory") or ".", e["file"], args)
    return out


def ps5_stamp(path):
    found = set(re.findall(r"LONGSHOT_SHADER_STAMP=0x([0-9a-f]{16})", open(path).read()))
    if len(found) != 1:
        die("%s has %d shader stamps, not one" % (path, len(found)))
    return found.pop()


def fresh(obj, key):
    """Whether the object was made by this command from files that have not changed since"""
    try:
        if open(obj + ".cmd").read() != key:
            return False
        made = os.path.getmtime(obj)
        deps = open(obj + ".d").read().replace("\\\n", " ").partition(": ")[2]
        return bool(deps) and all(os.path.getmtime(n.replace("\\ ", " ")) <= made for n in re.findall(r"(?:\\ |[^\s])+", deps))
    except OSError:
        return False


def rewrite(args, src, obj, a, stamp):
    """The builder's own command, with the kit's libc++ 18.1 in place of llvm-mingw's, no profile, no LTO, the eboot's stamp, into obj"""
    vk = os.path.join(a.root, "gpu", "vk")
    out, skip = [args[0]], False
    for x in args[1:]:
        if skip:
            skip = False
            continue
        if x in ("-o", "-MF", "-MT", "-MQ"):
            skip = True
            continue
        if x in ("-MD", "-MMD", "-c") or x.startswith(("-flto", "-fprofile-instr-use", "-fprofile-use")) or os.path.normpath(x) == src:
            continue
        if x.startswith("-DLONGSHOT_SHADER_STAMP="):
            x = "-DLONGSHOT_SHADER_STAMP=0x%sull" % stamp
        out.append(x)
    extra = ["-DHOOKSHOT_CACHE_BUILD"] + ["-ffile-prefix-map=%s/=" % d for d in (os.path.expanduser("~"), a.root, a.build, a.work)]
    if src.endswith(CXX_EXT):
        extra += ["-nostdinc++", "-isystem", a.sdk_cxx]
        if os.path.dirname(src) == vk:      # (vk_internal.h names std::thread, which libc++ 18's headers do not bring in by themselves)
            extra += ["-include", "thread"]
    out[1:1] = extra
    return out + ["-MMD", "-MF", obj + ".d", "-c", src, "-o", obj]


def renderer(a, stamp):
    cmds, obj_dir = commands(os.path.join(a.build, "compile_commands.json")), os.path.join(a.work, "obj")
    os.makedirs(obj_dir, exist_ok=True)
    jobs = []
    for o in objects(os.path.join(a.build, "vk_objs.rsp")):
        if o not in cmds:
            die("%s has no compile command" % o)
        directory, src, args = cmds[o]
        src = os.path.normpath(os.path.join(directory, src))
        mine = os.path.join(obj_dir, os.path.basename(o))
        jobs.append((mine, directory, rewrite(args, src, mine, a, stamp)))
    if not any("-DLONGSHOT_SHADER_STAMP=0x%sull" % stamp in j[2] for j in jobs):
        die("no renderer file takes the shader stamp")

    def one(job):
        obj, directory, cmd = job
        key = "\0".join(cmd)
        if fresh(obj, key):
            return 0, ""
        r = subprocess.run(["nice", "-n", "10"] + cmd, cwd=directory, capture_output=True, text=True)
        if r.returncode:
            return 1, "%s:\n%s" % (os.path.basename(obj), r.stderr[-2500:])
        with open(obj + ".cmd", "w") as f:
            f.write(key)
        return 1, ""
    made, bad = 0, []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for n, err in pool.map(one, jobs):
            made += n
            if err:
                bad.append(err)
    if bad:
        die("%d of the renderer's %d files did not compile; the first:\n%s" % (len(bad), len(jobs), bad[0]))
    print("renderer: %d files, %d compiled now" % (len(jobs), made), flush=True)
    rsp, dll = os.path.join(a.work, "vk.rsp"), os.path.join(a.out, "longshot_vk.dll")
    with open(rsp, "w") as f:
        f.write("\n".join(shlex.quote(j[0]) for j in jobs) + "\n")
    cxx = os.path.join(os.path.dirname(jobs[0][2][0]), "clang++")
    link = [cxx, "--target=x86_64-w64-mingw32", "-fuse-ld=lld", "-static", "-shared", "-o", dll, "-Wl,--gc-sections",
            "-Wl,--no-insert-timestamp", "-Wl,--no-demangle", "@" + rsp, "-luser32", "-lc++", "-lunwind", "-s"]
    r = subprocess.run(link, capture_output=True, text=True)
    if r.returncode:
        # (two kinds of double are the same thing twice, and the first of each serves: the default of an inline thread_local's weak init
        # function, which clang names after a function of its object, and std::bad_function_call, which libc++ 18's headers define in place
        # and llvm-mingw's libc++.a as well. Nothing else may be defined twice)
        dup = re.findall(r"duplicate symbol: (\S+)", r.stderr)
        if not dup or any(not d.startswith(".weak._ZTH") and "17bad_function_call" not in d for d in dup):
            die("the renderer did not link:\n" + r.stderr[-3500:])
        r = subprocess.run(link + ["-Wl,--allow-multiple-definition"], capture_output=True, text=True)
        if r.returncode:
            die("the renderer did not link:\n" + r.stderr[-3500:])
    return dll


def host(a):
    objs = [o for o in objects(os.path.join(a.build, "objs.rsp"))
            if not os.path.basename(o).startswith("lifted_") and os.path.basename(o) not in LIFT_OUT]
    if len(objs) < 100:
        die("%s/objs.rsp names only %d files of the host" % (a.build, len(objs)))
    cc = commands(os.path.join(a.build, "compile_commands.json"))[next(o for o in objs if os.path.basename(o) == "lift_a64_rt.o")][2][0]
    cc = os.path.join(os.path.dirname(cc), "clang")
    exe, rsp = os.path.join(a.out, "longshot-game.exe"), os.path.join(a.work, "host.rsp")
    target = ["--target=x86_64-w64-mingw32"]
    stand_c, stand_o = os.path.join(a.work, "stand_ins.c"), os.path.join(a.work, "stand_ins.o")
    mf_c, mf_o = os.path.join(a.work, "no_mf.c"), os.path.join(a.work, "no_mf.o")
    with open(mf_c, "w") as f:
        f.writelines("long %s(void) { return (long)0x80004001; }\nvoid *__imp_%s = (void *)%s;\n" % (n, n, n) for n in NO_MF)
    subprocess.run([cc] + target + ["-O2", "-c", mf_c, "-o", mf_o], check=True)
    objs.append(mf_o)

    def link(more):
        with open(rsp, "w") as f:
            f.write("\n".join(shlex.quote(o) for o in objs + more) + "\n")
        return subprocess.run([cc] + target + ["-fuse-ld=lld", "-static", "-o", exe, "-Wl,--gc-sections", "-Wl,--no-insert-timestamp",
                                               "-Wl,--stack,8388608", "-Wl,--error-limit=0", "@" + rsp, a.rust] + HOST_LIBS
                              + [os.path.join(a.build, "longshot_manifest.res")]
                              + [os.path.join(a.ffmpeg, "lib", "lib%s.a" % n) for n in FFMPEG] + FFMPEG_LIBS
                              + ["-lc++", "-lunwind", "-lntdll", "-lws2_32", "-luserenv", "-ldbghelp", "-lsynchronization", "-s"],
                              capture_output=True, text=True)
    r = link([])
    if r.returncode:
        names = sorted({n for n in re.findall(r"undefined symbol: ([A-Za-z_0-9]+)", r.stderr) if not n.startswith("__imp_")})
        lost = sorted(set(re.findall(r"undefined symbol: (__declspec\(dllimport\) \S+|__imp_\S+)", r.stderr)))
        if lost or not names:
            die("the host did not link:\n%s\n%s" % (", ".join(lost), r.stderr[-3000:]))
        with open(stand_c, "w") as f:
            f.write("/* the lifted game's symbols the host names, empty: --prepare-shaders reaches none of them */\n")
            f.writelines("__attribute__((weak, aligned(16))) char %s[256];\n" % n for n in names)
        subprocess.run([cc] + target + ["-O2", "-c", stand_c, "-o", stand_o], check=True)
        r = link([stand_o])
        if r.returncode:
            die("the host did not link with its stand-ins:\n" + r.stderr[-3500:])
        print("host: %d files, %d of the game's names stood in for: %s" % (len(objs), len(names), " ".join(names[:12])), flush=True)
    return exe


def without_home(path):
    """The program with this PC's home folder written over, letter for letter: Rust's library and a few asserts name the files they were compiled from,
    for messages alone, and the same length moves nothing in the file"""
    home = os.path.expanduser("~").encode()
    data = open(path, "rb").read()
    if len(home) > 4 and home in data:
        with open(path, "wb") as f:
            f.write(data.replace(home, b"/" + b"-" * (len(home) - 1)))


def names_of_this_pc(path):
    """This PC's names found in a file: its user's, its home folder's, its Windows user's folder"""
    data = open(path, "rb").read()
    words = {os.path.expanduser("~"), os.environ.get("USER", ""), *("/mnt/%s/" % d for d in "cde")}
    return sorted(w for w in words if len(w) > 3 and w.encode() in data)


def main():
    ap = argparse.ArgumentParser()
    for n in ("build", "ps5-commands", "sdk-cxx", "rust", "ffmpeg", "driver", "out"):
        ap.add_argument("--" + n, required=True)
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                    help="the tree the Windows game was built from")
    ap.add_argument("--work")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--only", choices=("host", "renderer"))
    a = ap.parse_args()
    a.work = a.work or a.out + ".work"
    for n in ("build", "ps5_commands", "sdk_cxx", "rust", "ffmpeg", "driver", "out", "root", "work"):
        setattr(a, n, os.path.abspath(getattr(a, n)))
    if "define _LIBCPP_VERSION 180100" not in open(os.path.join(a.sdk_cxx, "__config")).read():
        die("no libc++ 18.1 headers in %s (the eboot's)" % a.sdk_cxx)
    for d in (a.out, a.work):
        os.makedirs(d, exist_ok=True)
    stamp = ps5_stamp(a.ps5_commands)
    if a.only != "renderer":
        host(a)
    if a.only != "host":
        renderer(a, stamp)
    drv = json.load(open(os.path.join(a.driver, "prepare.json")))
    for n in ("vulkan_radeon.dll", "icd.json"):
        if sha256(os.path.join(a.driver, n)) != drv["files"][n]["sha256"]:
            die("%s is not as its prepare.json says" % os.path.join(a.driver, n))
        shutil.copyfile(os.path.join(a.driver, n), os.path.join(a.out, n))
    shutil.copytree(os.path.join(a.driver, "LICENSES"), os.path.join(a.out, "LICENSES"), dirs_exist_ok=True)
    files = {}
    for d, _, fs in os.walk(a.out):
        for f in fs:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, a.out).replace(os.sep, "/")
            if rel == "prepare.json":
                continue
            if f.endswith((".exe", ".dll")):
                without_home(p)
            bad = names_of_this_pc(p)
            if bad:
                die("%s names %s" % (rel, ", ".join(bad)))
            files[rel] = {"bytes": os.path.getsize(p), "sha256": sha256(p)}
    with open(os.path.join(a.out, "prepare.json"), "w", newline="\n") as f:
        json.dump({"format": 1, "name": "grapnel-next-prepare", "system": "windows-x64", "shader_stamp": stamp, "program_stamp": PROGRAM_STAMPS[stamp],
                   "driver_build_id": drv["driver_build_id"], "mesa": drv.get("mesa"), "files": dict(sorted(files.items()))}, f, indent=1)
        f.write("\n")
    print("prepare tool: %s (%d MB), shader stamp %s, driver %s" % (a.out, sum(x["bytes"] for x in files.values()) >> 20, stamp,
                                                                   drv["driver_build_id"][:8]), flush=True)


if __name__ == "__main__":
    main()
