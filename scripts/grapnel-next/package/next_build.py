#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next (GRPN00002): the PS5 title made on the player's PC from their own copy of the game (the .nup).

    python -I next_build.py --check --nup <file.nup> --out <folder>
    python -I next_build.py --nup <file.nup> --out <folder> [--jobs N] [--events text|json]

It runs inside the package make_package.py puts together (<package>/app/scripts/grapnel-next/package/), whose window (next_window.py)
starts it with --events json. Its parts, each going on where it was stopped:

  a flat copy   only of a game file its dumper stored compressed, which the console cannot read in place (flat.py): <out>/game.nup, which
                is then the game file for everything after it
  the title     builder/grapnel-next-builder.exe (builder/crates/ps5-builder: longshot-builder's own build with RX_TARGET=ps5), with the
                package's compiler, headers and PS5 kit: <out>/title/GRPN00002 and <out>/title/data. (A folder of its own: the builder
                refuses one that holds its work folder, or the game file, since its clean-up of the one would take the other)
  its shaders   prepare/longshot-game.exe --prepare-shaders (make_prepare_tool.py: Next's renderer over the console's own driver, both
                built for Windows; it draws nothing and needs no graphics card): every shader the title knows of, translated and compiled
                for the console, under the settings the title gets (ps5/hookshot_env.next.txt). Into title/data: hookshot_programs.bin
                and .idx, hookshot_pipelines.bin, radv-shader-cache/

<out>/work is what a stopped or a later build goes on from; it may be deleted once the game is on the console. <out>/build-log.txt is
the whole log, <out>/next-build.json what was made.

Nothing is downloaded and nothing leaves the PC. What it makes comes from the player's game: it is theirs alone.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))   # (the source tree: app\ in the package)
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import send_next  # noqa: E402  (check_nup: what the console's reader can open)

WINDOWS = os.name == "nt"
TITLE_ID = "GRPN00002"
SETTINGS = os.path.join(ROOT, "ps5", "hookshot_env.next.txt")
ENV_FILE = "hookshot_env.txt"
RECORD = "next-build.json"
# (a first build's room, with a third to spare: the title 1.5 GB, what it was made with 4.2, its shaders 8.3; of a build that is there already
# those are not asked for again; a disk without hard links holds the shaders twice)
NEED_GB, TITLE_GB, SHADERS_GB, FLAT_GB = 20, 5.5, 8.5, 26
MEMORY_GB = 7.5
LONGEST_OUT = 90          # (characters: the deepest file a build makes is about 130 below it, and Windows' limit is 260)
LONGEST_TOP = 100         # (the same for this program's own folder: its deepest file is 140 below it, make_package.py)
COMPILED = 2   # (what of the programs is compiled for the PS5's driver: raised when the preparation compiles more, so that a PS5 that has the same
               # programs gets the driver's files again. 2: the pipelines the list names, the mesh programs' own, every compute program's)
GAME_S, SHADERS_S, FLAT_S, THREADS = 780.0, 800.0, 500.0, 12   # (each part's seconds on the PC this was written on, and its threads: their shares of the bar)
# (the settings that are about a run on the console, or about the preparation itself, which chooses them: build-next.sh's list)
NOT_FOR_PREPARE = {"RX_VK_SHOTS", "RX_VK_SHOT_EVERY", "RX_VK_SKIP_FILE", "RX_VK_PRECOMPILE", "RX_VK_PCACHE_FILE", "RX_VK_LOAD"}
PREPARE_DATA = ("longshot_shaders.bin", "longshot_pipeline_states_shipped.bin", "longshot_romfs.idx", ".longshot_romfs.json", "image.bin")


def made(out):
    """The folder in the build folder with what goes to the console: GRPN00002 and data (send_next.py's --build)"""
    return os.path.join(out, "title")


class Stop(Exception):
    """What ends a build: a code, and the sentence the player reads"""

    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


def parts(top=None):
    """The package's own parts"""
    top = top or os.environ.get("GRAPNEL_NEXT_PARTS") or os.path.dirname(ROOT)
    j = lambda *p: os.path.join(top, *p)  # noqa: E731
    return {"top": top, "builder": j("builder", "grapnel-next-builder.exe"), "llvm": j("tools", "llvm"), "headers": j("tools", "headers"),
            "kit": j("kit"), "rust": j("kit", "rust", "liblongshot_rs.a"), "prepare": j("prepare")}


def version():
    """The package's version (make_package.py's PACKAGE.json beside app\\), "" in a checkout"""
    try:
        with open(os.path.join(os.path.dirname(ROOT), "PACKAGE.json"), encoding="utf-8") as f:
            return json.load(f)["version"]
    except (OSError, ValueError, KeyError):
        return ""


class Say:
    """The events, one JSON object a line, or text; every line also in the log"""

    def __init__(self, as_json, log=None):
        self.json, self.log, self.mu, self.last = as_json, log, threading.Lock(), None

    def __call__(self, kind, **what):
        with self.mu:
            if self.log and kind != "progress":
                self.log.write("%s %s %s\n" % (time.strftime("%H:%M:%S"), kind, what.get("text") or json.dumps(what, ensure_ascii=False)))
                self.log.flush()
            if self.json:
                sys.stdout.write(json.dumps(dict(type=kind, **what)) + "\n")
            elif kind == "progress":
                p = int(what["overall"] * 100)
                if p == self.last:
                    return
                self.last = p
                sys.stdout.write("  %3d %%%s\n" % (p, "  about %d min left" % max(1, what["left"] // 60) if what.get("left") else ""))
            elif kind == "row":
                sys.stdout.write("  [%s] %s\n" % ({True: "ok", None: "!!"}.get(what["ok"], "NO"), what["text"]))
            elif kind != "log":
                sys.stdout.write("%s\n" % what.get("text", ""))
            sys.stdout.flush()


# ---- this PC ----

def memory_gb():
    """The PC's memory in GB, or None"""
    if not WINDOWS:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(n, ctypes.c_uint64) for n in
                                                                              ("total", "free", "ptotal", "pfree", "vtotal", "vfree", "ext")]
    s = Status(size=ctypes.sizeof(Status))
    return s.total / 2 ** 30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None


def free_gb(folder):
    """The free room on the disk a folder is (or will be) on, or None"""
    p = os.path.abspath(folder)
    while not os.path.isdir(p):
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return None


LINKS = ("NTFS", "ReFS", None)   # (what has hard links; None: not known, a Linux)


def disk_kind(folder):
    """How the disk a folder is on is formatted ("NTFS", "exFAT", ...), or None"""
    if not WINDOWS:
        return None
    import ctypes
    root, name = os.path.splitdrive(os.path.abspath(folder))[0] + "\\", ctypes.create_unicode_buffer(64)
    return name.value if ctypes.windll.kernel32.GetVolumeInformationW(root, None, 0, None, None, None, name, 64) else None


def runs(p, *args):
    """One of the package's programs run: (its exit code, its text); (None, why) when Windows does not start it"""
    try:
        r = subprocess.run([p["builder"], *args], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           timeout=120, creationflags=0x08000000 if WINDOWS else 0)
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)


def missing(p):
    """The package's files that are not there, or not as they were packed (their sizes, PACKAGE.json's list)"""
    try:
        with open(os.path.join(p["top"], "PACKAGE.json"), encoding="utf-8") as f:
            files = json.load(f)["files"]
    except (OSError, ValueError, KeyError):
        files = {}
    lost = []
    for rel, size in files.items():
        try:
            if os.path.getsize(os.path.join(p["top"], *rel.split("/"))) != size:
                lost.append(rel)
        except OSError:
            lost.append(rel)
    if not files:
        lost = [k for k in ("builder", "llvm", "headers", "kit", "rust", "prepare") if not os.path.exists(p[k])]
    return lost


def check_game(p, nup):
    """(good, what it is, needs a flat copy) of the player's file"""
    if not nup or not os.path.isfile(nup):
        return False, "There is no file at %s." % (nup or "that place"), False
    code, text = runs(p, "check", "--game", nup, "--output", "json")
    said = {}
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") in ("check", "error"):
            said = e
    if code is None:
        return False, "Windows did not start one of this program's files (%s). An antivirus may have blocked it: see README.txt." % text, False
    if code != 0:
        return False, said.get("text") or "This file could not be read as the game.", False
    try:
        flat = send_next.check_nup(nup) is not None
    except (OSError, ValueError, IndexError, send_next.struct.error):
        return False, "This file is damaged: copy it again.", False
    return True, "The right game, with the right update.", flat


def checks(p, nup, out):
    """What a build needs, one row each: (key, True good / None a warning / False a stop, the sentence)"""
    rows = []
    add = lambda *r: rows.append(r)  # noqa: E731
    lost = missing(p)
    if lost:
        add("files", False, "%d of this program's own files are missing or changed (%s). Unzip the download again; if an antivirus took "
            "them away, tell it to allow this folder." % (len(lost), ", ".join(lost[:3])))
    else:
        add("files", True, "This program's files are all here.")
    if not p["top"].isascii():
        add("place", False, "This program's own folder has letters in its name that the PS5 tools cannot read (%s). Move it to one with plain "
            "letters, C:\\GrapnelNext for example." % p["top"])
    elif len(p["top"]) > LONGEST_TOP:
        add("place", False, "This program's own folder has too long a path. Move it to a short one, C:\\GrapnelNext for example.")
    code, text = runs(p, "cpu")
    if code is None:
        add("cpu", False, "Windows did not start one of this program's files (%s). An antivirus may have blocked it: see README.txt." % text)
    elif code == 1:
        add("cpu", False, "This PC's processor is too old for this (it lacks AVX2). A PC from about 2015 or later has it.")
    elif code != 0:
        add("cpu", None, "This PC's processor could not be checked. If the build stops at \"Preparing the graphics\", it is too old.")
    else:
        add("cpu", True, "The processor is fine.")
    gb = memory_gb()
    if gb is not None and gb < MEMORY_GB:
        add("memory", None, "This PC has %.0f GB of memory: it will work, but slowly. Close other programs first." % gb)
    else:
        add("memory", True, "%s of memory." % ("%.0f GB" % gb if gb else "Enough"))
    full = os.path.abspath(out)
    if not full.isascii():
        add("folder", False, "The folder's name has letters the PS5 tools cannot read. Choose one with plain letters, C:\\GrapnelNext for "
            "example.")
    elif len(full) > LONGEST_OUT:
        add("folder", False, "The folder's path is too long. Choose a short one, C:\\GrapnelNext for example.")
    elif "onedrive" in full.lower():
        add("folder", False, "That folder is in OneDrive, which would upload all of it. Choose one outside, C:\\GrapnelNext for example.")
    else:
        try:
            os.makedirs(full, exist_ok=True)
            probe = os.path.join(full, ".write-test")
            with open(probe, "w"):
                pass
            os.remove(probe)
            add("folder", True, "The folder %s can be written." % full)
        except OSError as e:
            add("folder", False, "Windows does not let this program write there (%s). Choose another folder." % (e.strerror or e))
    good, text, flat = check_game(p, nup)
    room, there, kind = free_gb(full), read_record(full), disk_kind(full)
    need = NEED_GB - (TITLE_GB if there.get("title") else 0) - (SHADERS_GB if there.get("shaders") else 0)
    need += (SHADERS_GB if kind not in LINKS else 0) + (FLAT_GB if good and flat and not flat_done(nup, full) else 0)
    if kind in ("FAT", "FAT32"):
        add("disk", False, "That disk cannot hold files over 4 GB (it is formatted as %s). Choose a folder on another disk." % kind)
    elif room is not None and room < need:
        add("disk", False, "Only %.0f GB are free on that disk; %.0f GB are needed. Free some, or choose a folder on another disk." % (room, need))
    else:
        add("disk", True, "Enough free space on that disk%s." % (" (%.0f GB)" % room if room else ""))
    add("game", good, text)
    if good and flat:
        add("flat", None, "Your game file is stored compressed, which the PS5 cannot read. This program first makes a copy that it can "
            "(%d GB more); your own file is not changed." % FLAT_GB)
    return rows


# ---- the two parts ----

def read_record(out):
    try:
        with open(os.path.join(out, RECORD), encoding="utf-8") as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def finished(out):
    """The finished build in the folder, whichever version made it: its record, with the shaders made for this very title; or None"""
    r = read_record(out)
    title, shaders = r.get("title") or {}, r.get("shaders") or {}
    there = title.get("crc32") and shaders.get("title") == title["crc32"] and os.path.isfile(os.path.join(made(out), TITLE_ID, "eboot.bin"))
    return r if there else None


def made_by_another(out):
    """The version that made the finished build in the folder when it is not this one ("" where it names none); None: this one, or no build"""
    r = finished(out)
    return r["title"].get("version", "") if r and r["title"].get("version", "") != version() else None


def write_record(out, **what):
    r = read_record(out)
    r.update(what)
    tmp = os.path.join(out, RECORD + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    os.replace(tmp, os.path.join(out, RECORD))


def crc32_file(path):
    crc = 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            crc = zlib.crc32(block, crc)
    return crc


def clean_env(work):
    """The little of the player's environment a program needs: nothing of theirs changes what is built. Its passing files go under work: the
    player's own folder for them has their name in it, in whatever letters"""
    keep = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE", "HOME", "LANG")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    root = env.get("SYSTEMROOT", r"C:\Windows")
    env["PATH"] = root + r"\System32;" + root if WINDOWS else "/usr/bin:/bin"
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = os.path.join(work, "tmp")
    os.makedirs(env["TEMP"], exist_ok=True)
    return env


class Bar:
    """The one bar over all the parts, and the time left by how fast this PC has been. What a stopped build had done goes by in a moment: that
    is no measure of the PC, and the counting begins after it. The longest files come first and end late, so the first minutes look three times
    slower than they are: until TRUST seconds are seen, the PC is partly taken for what its threads say. The speed of the last minutes alone
    was tried: it said an hour while the last few files of the title were compiled, 16 minutes before the end"""
    TRUST, FIRST, SKIP = 240.0, 30.0, 8.0   # (seconds until its own speed counts alone; before the first word; no PC is this much faster than usual)

    def __init__(self, say, flat=False, clock=time.time, threads=None):
        self.say, self.clock, self.last, self.before = say, clock, 0.0, FLAT_S if flat else 0.0
        self.guess = THREADS / (threads or os.cpu_count() or THREADS)   # (what a usual second takes here)
        self.recent, self.begun, self.hold = [], None, 0.0

    def at(self, seconds):
        """seconds: how far the title and its shaders are, in the parts' usual seconds (below 0: the flat copy before them)"""
        now, total, done = self.clock(), self.before + GAME_S + SHADERS_S, self.before + seconds
        if now - self.last < 0.5 and done < total:
            return
        self.last = now
        self.recent = [m for m in self.recent if now - m[0] <= 10.0] + [(now, done)]
        if done - self.recent[0][1] > self.SKIP * 10.0:
            self.begun, self.hold = None, now + 10.0
        left = None
        if now >= self.hold:
            t, d = self.begun = self.begun or (now, done)
            if now - t >= self.FIRST and done - d >= 5:
                seen = min(1.0, (now - t) / self.TRUST) ** 2
                left = int((total - done) * (seen * (now - t) / (done - d) + (1 - seen) * self.guess))
        self.say("progress", overall=min(1.0, done / total), left=left)


def lines_of(cmd, env, cwd, say):
    """The program's lines as it writes them; its exit code last, as an int"""
    p = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         creationflags=0x08000000 if WINDOWS else 0)
    for raw in p.stdout:
        yield raw.decode("utf-8", "replace").rstrip("\r\n")
    p.stdout.close()
    yield p.wait()


def flat_done(nup, out):
    """Whether out has the flat copy of this game file already"""
    try:
        import flat
        return flat.state(nup, out)["kind"] == "done"
    except (OSError, ImportError):
        return False


def flat_copy(nup, out, say, bar):
    """The flat copy of a compressed game file: its path"""
    import flat
    say("stage", text="Making a copy of your game that the PS5 can read")
    try:
        copy = flat.convert(nup, out, progress=lambda fraction, text: bar.at(-bar.before * (1 - fraction)),
                            info=lambda text: say("log", text=text))
    except flat.FlatError as e:
        raise Stop(e.code, e.message[:1].upper() + e.message[1:] + ".")
    return copy["path"]


def build_title(p, nup, out, jobs, say, bar):
    work = os.path.join(out, "work")
    env = clean_env(work)
    # (LONGSHOT_VERSION and not a VERSION file in the tree: a named version makes a title that reports nothing to anyone on its own,
    # builder/crates/build-driver/src/build.rs)
    env.update(RX_TARGET="ps5", LONGSHOT_OWN_TOOLS="1", LONGSHOT_ROOT=ROOT, LONGSHOT_LLVM=p["llvm"], LONGSHOT_HEADERS=p["headers"],
               LONGSHOT_PS5_KIT=p["kit"], LONGSHOT_PS5_RUST=p["rust"], LONGSHOT_VERSION="next-" + (version() or "dev"),
               LONGSHOT_CACHE=os.path.join(work, "cache"), LONGSHOT_STORE=os.path.join(work, "store"))
    cmd = [p["builder"], "build", "--game", nup, "--out", made(out), "--work", os.path.join(work, "build"), "--output", "json"]
    if jobs:
        cmd += ["--jobs", str(jobs)]
    error, code = None, None
    for line in lines_of(cmd, env, p["top"], say):
        if isinstance(line, int):
            code = line
            break
        try:
            e = json.loads(line)
        except ValueError:
            say("log", text=line)
            continue
        kind = e.get("type")
        if kind == "progress":
            bar.at(GAME_S * min(1.0, float(e.get("overall", 0))))
        elif kind == "stage":
            say("stage", text={"read": "Reading your game", "lift": "Translating the game", "compile": "Building the game for the PS5",
                               "finish": "Putting the PS5 title together"}.get(e.get("stage"), e.get("text", "")))
        elif kind == "error":
            error = e
        elif kind == "warning":
            if "--no-prepare-shaders" in e.get("text", ""):
                continue   # ("the game prepares them at its first start": no, prepare_shaders does, next)
            if e.get("code") != "slow_disk":
                say("note", text=e.get("text", ""))
            say("log", text="warning: " + e.get("text", ""))
        elif kind == "log":
            say("log", text=e.get("text", ""))
        elif kind == "unit" and e.get("result") in ("failed", "retried"):
            say("log", text="%s: %s" % (e.get("name"), e.get("result")))
    if code != 0:
        if error:
            raise Stop(error.get("code", "build"), error.get("text", ""))
        raise Stop("build", "The build ended unexpectedly (code %s). An antivirus or too little memory can do that: start it again, it goes on "
                   "where it stopped." % (hex(code & 0xFFFFFFFF) if code else code))
    eboot = os.path.join(made(out), TITLE_ID, "eboot.bin")
    if not os.path.isfile(eboot):
        raise Stop("no_title", "The build ended, but its PS5 title is not there. An antivirus may have taken it away.")
    crc = crc32_file(eboot)
    write_record(out, title={"bytes": os.path.getsize(eboot), "crc32": "%08x" % crc, "version": version()}, nup=nup)
    say("log", text="eboot.bin: %d bytes, CRC32 %08x" % (os.path.getsize(eboot), crc))
    bar.at(GAME_S)


def same_file(src, dst):
    """dst is src's file under another name (a hard link: no room taken), or a copy where the disk has no links"""
    if os.path.exists(dst):
        if os.path.samefile(src, dst):
            return
        os.remove(dst)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def settings(path=SETTINGS):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
    return out


def tool_facts(p):
    with open(os.path.join(p["prepare"], "prepare.json"), encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def prepared_from(facts, env, data):
    """What a preparation is made from: the tool, the settings it gets, the game's own shaders and the list of pipelines. The same again is
    the same shaders again"""
    h = hashlib.sha256(json.dumps([facts["program_stamp"], sorted((k, x["sha256"]) for k, x in facts["files"].items()),
                                   sorted((k, v) for k, v in env.items() if k.startswith(("RX_VK_", "RADV_", "HOS_", "LONGSHOT_")))]).encode())
    for n in PREPARE_DATA[:2]:
        h.update(sha256_file(os.path.join(data, n)).encode())
    return h.hexdigest()


def prepared_there(data, was):
    """Whether what the record tells of (its shaders' part) still lies in data, whole"""
    sizes = {"hookshot_programs.bin": was.get("programs_bytes"), "hookshot_programs.idx": was.get("index_bytes"),
             "hookshot_pipelines.bin": was.get("notes_bytes")}
    try:
        db = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(os.path.join(data, "radv-shader-cache")) for f in fs if f == "mesa_cache.db")
        return all(v and os.path.getsize(os.path.join(data, k)) == v for k, v in sizes.items()) and db > 0 and db == was.get("driver_bytes") and \
            os.path.isfile(os.path.join(data, send_next.PREPARED))
    except OSError:
        return False


def prepare_shaders(p, out, say, bar):
    """The console's shaders. The tool's folder is <out>/work/shaders: the tool itself beside data/ (the title's lists), what it makes in
    cache/ and radv-shader-cache/. Relative names only: the driver opens files by names in this PC's own letters"""
    facts, data, run = tool_facts(p), os.path.join(made(out), "data"), os.path.join(out, "work", "shaders")
    os.makedirs(os.path.join(run, "data"), exist_ok=True)
    os.makedirs(os.path.join(run, "radv-shader-cache"), exist_ok=True)
    for n in ("longshot-game.exe", "longshot_vk.dll"):
        shutil.copyfile(os.path.join(p["prepare"], n), os.path.join(run, n))
    for n in PREPARE_DATA:
        if not os.path.isfile(os.path.join(data, n)):
            raise Stop("no_lists", "The title's data folder lacks %s: build the game again." % n)
        same_file(os.path.join(data, n), os.path.join(run, "data", n))
    env = clean_env(os.path.join(out, "work"))
    env.update({k: v for k, v in settings().items() if k.startswith(("RX_VK_", "RADV_PS5_")) and k not in NOT_FOR_PREPARE})
    env.update(GRAPNEL_VK_ICD=os.path.join(p["prepare"], "vulkan_radeon.dll"), VK_DRIVER_FILES=os.path.join(p["prepare"], "icd.json"),
               VK_LOADER_LAYERS_DISABLE="~implicit~", XDG_CACHE_HOME=os.path.join(run, "xdg"), MESA_SHADER_CACHE_DIR="radv-shader-cache",
               MESA_SHADER_CACHE_MAX_SIZE="10G", MESA_DISK_CACHE_DATABASE="1", MESA_DISK_CACHE_DATABASE_EXCLUSIVE="1",
               RX_VK_CONSOLE_PREPARE_RUN="1", HOS_HEADLESS="1", HOS_SANDBOX="0", LONGSHOT_SHADER_STORE="0",
               RX_VK_PRECOMPILE_COMPUTES="all")   # (also the compute programs no list names: 12 of them in one evening on a PS5, each left out until compiled)
    say("stage", text="Preparing the graphics for the PS5")
    title_crc = read_record(out).get("title", {}).get("crc32")
    source, was = prepared_from(facts, env, data), read_record(out).get("shaders") or {}
    if was.get("from") == source and prepared_there(data, was):
        say("log", text="the graphics are prepared already, from the same shaders with the same tool")
        write_record(out, shaders=dict(was, title=title_crc))
        bar.at(GAME_S + SHADERS_S)
        return
    done, error, code = False, None, None
    # (its two long counts: the programs translated, then the pipelines compiled; between them the lists are read again)
    first, second = 0.36, 0.45
    for line in lines_of([os.path.join(run, "longshot-game.exe"), "--prepare-shaders"], env, run, say):
        if isinstance(line, int):
            code = line
            break
        if line.startswith("@@counts "):
            m = re.match(r"@@counts (\w+) (\d+) (\d+)", line)
            if m and int(m.group(3)):
                n = min(1.0, int(m.group(2)) / int(m.group(3)))
                bar.at(GAME_S + SHADERS_S * (first * n if m.group(1) == "programs" else second + (1 - second) * n))
        elif line.startswith("@@done"):
            done = True
        elif line.startswith("@@error"):
            error = line[7:].strip()
        elif line.startswith("@@"):
            say("log", text=line[2:]) if line.startswith("@@phase") else None
        elif "compute pipeline of" not in line and line:
            say("log", text=line)
    if code != 0 or not done:
        say("log", text="the preparation ended with %s (%s)" % (code, error))
        raise Stop("shaders", "Preparing the graphics stopped early%s. Start the build again: it goes on where it stopped." %
                   (" (%s)" % error if error else ""))
    programs, index, notes = (os.path.join(run, "cache", n) for n in ("longshot_programs.bin", "longshot_programs.idx", "longshot_pipelines.bin"))
    try:
        with open(programs, "rb") as f:
            head = f.read(16)
        size, index_size, notes_size = os.path.getsize(programs), os.path.getsize(index), os.path.getsize(notes)
    except OSError:
        head, size, index_size, notes_size = b"", 0, 0, 0
    # (the console takes the file only when its head names the console's own stamp: else it would translate every shader itself, for hours)
    if head[4:16].hex() != "00000000" + facts["program_stamp"] or size < 1 << 30 or not index_size or not notes_size:
        raise Stop("shaders", "The graphics files made are not what the PS5 needs (head %s, %d bytes). Please report this with the log." %
                   (head.hex(), size))
    db = os.path.join(run, "radv-shader-cache")
    if not any(f == "mesa_cache.db" for _, _, fs in os.walk(db) for f in fs):
        raise Stop("shaders", "The PS5's graphics driver kept nothing of what it compiled. Please report this with the log.")
    same_file(programs, os.path.join(data, "hookshot_programs.bin"))
    same_file(index, os.path.join(data, "hookshot_programs.idx"))
    same_file(notes, os.path.join(data, "hookshot_pipelines.bin"))
    to, count = os.path.join(data, "radv-shader-cache"), 0
    shutil.rmtree(to, ignore_errors=True)
    for d, _, fs in os.walk(db):
        here = os.path.join(to, os.path.relpath(d, db))
        os.makedirs(here, exist_ok=True)
        for f in fs:
            same_file(os.path.join(d, f), os.path.join(here, f))
            count += os.path.getsize(os.path.join(d, f)) if f == "mesa_cache.db" else 0
    # (which preparation this is, by the programs in it and not by its bytes: the threads that make the file write it in another order each time, and a
    # second run adds some programs once more. The sender leaves a console that has it already with its own files, to which it has added since)
    with open(index, "rb") as f:
        records = f.read()[16:]
    keys = sorted({records[i:i + 8] for i in range(0, len(records) - 19, 20)})
    with open(os.path.join(data, send_next.PREPARED), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"stamp": facts["program_stamp"], "driver": facts["driver_build_id"], "compiled": COMPILED, "programs": len(keys),
                   "keys": hashlib.sha256(b"".join(keys)).hexdigest()}, f)
        f.write("\n")
    write_record(out, shaders={"programs_bytes": size, "index_bytes": index_size, "notes_bytes": notes_size, "driver_bytes": count,
                               "stamp": facts["program_stamp"], "title": title_crc, "from": source})
    bar.at(GAME_S + SHADERS_S)


def finish(out):
    """The settings the title starts with, beside its data: for a player who copies the folders by hand (the sender keeps the console's)"""
    shutil.copyfile(SETTINGS, os.path.join(made(out), "data", ENV_FILE))


def main():
    ap = argparse.ArgumentParser(description="Grapnel Shot Next: the PS5 title from your own copy of the game")
    ap.add_argument("--nup", required=True, help="your copy of the game, the .nup your dumper wrote")
    ap.add_argument("--out", required=True, help="the folder it is built in")
    ap.add_argument("--jobs", type=int, default=0, help="how many files are compiled at once (0: by the PC's memory and processor)")
    ap.add_argument("--check", action="store_true", help="only check this PC and the game file")
    ap.add_argument("--events", choices=("text", "json"), default="text")
    a = ap.parse_args()
    nup, out, p = os.path.abspath(a.nup), os.path.abspath(a.out), parts()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if a.check:
        say, rows = Say(a.events == "json"), checks(p, nup, out)
        for key, ok, text in rows:
            say("row", key=key, ok=ok, text=text)
        good = all(ok is not False for _, ok, _ in rows)
        say("checked", ok=good, text="Everything is ready." if good else "One thing needs a look first.")
        return 0 if good else 1
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "build-log.txt"), "a", encoding="utf-8", errors="replace") as log:
        say = Say(a.events == "json", log)
        t0 = time.time()
        say("log", text="Grapnel Shot Next %s, %s" % (version() or "(a checkout)", datetime.datetime.now().strftime("%d/%m/%Y %H:%M")))
        try:
            rows = checks(p, nup, out)
            bad = [r for r in rows if r[1] is False]
            if bad:
                raise Stop(bad[0][0], bad[0][2])
            compressed = any(r[0] == "flat" for r in rows)
            bar = Bar(say, flat=compressed)
            if compressed:
                nup = flat_copy(nup, out, say, bar)
            build_title(p, nup, out, a.jobs, say, bar)
            prepare_shaders(p, out, say, bar)
            finish(out)
            title = read_record(out)["title"]
            say("done", text="Your PS5 title is ready, after %d minutes." % max(1, round((time.time() - t0) / 60)), out=out,
                bytes=title["bytes"], crc32=title["crc32"], seconds=round(time.time() - t0))
            return 0
        except Stop as e:
            say("error", code=e.code, text=e.text)
        except OSError as e:
            full = getattr(e, "winerror", None) in (112, 39) or e.errno == 28
            say("error", code="disk_full" if full else "io", text="The disk is full: free some space and start again." if full else
                "Windows refused a file (%s). Start again: it goes on where it stopped." % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
