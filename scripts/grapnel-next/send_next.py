#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next (GRPN00002): the title sent to the console over FTP, as Grapnel Shot's builder's step 6 sends its own
(scripts/grapnel-builder/grapnel_send.py on main), for Next's places alone.

    python3 send_next.py --host <console address> [--build B] [--state S] [--kit K]
                         [--nup F | --nup-at P] [--place internal|/mnt/ext0|/mnt/ext1] [--yes] [--probe] [--logs]

The way: FTP. If an FTP server answers on the console (ftpsrv's port 2121) it is used; else ftpsrv (the kit's
ftpsrv/ftpsrv-ps5.elf, ps5-payload-dev/ftpsrv, GPL-3.0-or-later) is sent to the console's ELF loader (port 9021) first.

What it writes on the console, and nothing else (Console._check_write; every other path is refused before a command is sent):
  /data/homebrew/GRPN00002       the title folder (--build's GRPN00002/), eboot.bin last, so that ShadowMountPlus (which
                                 registers what it finds in a homebrew folder once it has stopped changing) never sees half
                                 a title; its files the build no longer has are removed (a radv-shader-cache/ the console
                                 made itself is kept)
  /data/grapnel-next             the data folder (--build's data/); nothing there is removed (the saves, settings, logs)
  /data/grapnel-next/game.nup    with --nup: the game file, sent only when the console does not have it with its size
  /mnt/extN/homebrew/GRPN00002,  the same with --place /mnt/extN (an extension disk): the title and the game file there,
  /mnt/extN/grapnel-next         the data folder still /data/grapnel-next, whose hookshot_env.txt then names the game file
and /data/homebrew (or /mnt/extN/homebrew) made when missing, nothing written in it. Grapnel Shot's GRPN00001, /data/grapnel
and /data/hookshot are never written, read or listed: refused outright (FORBIDDEN), whatever the place.

The game file: --nup sends it (checked first: a package whose files are stored compressed is refused, as the console's
reader, host/nup_fs.c, would refuse it at the start). --nup-at names one already on the console (another title's, an
extension disk's): only hookshot_env.txt's HOOKSHOT_PS5_NUP line says where, nothing is sent or read there. Neither: the
console's /data/grapnel-next/game.nup (or the place's) is used if it is there, else the send says the game will not start.
hookshot_env.txt on the console is kept as it is apart from its HOOKSHOT_PS5_NUP line.

Before anything there is replaced, /data/grapnel-next/user (the saves) is copied to <state>/console-saves/<date>/, and the
send stops if that fails. What was sent is known from a journal, <state>/console-sent.json (per console address: size and
CRC32 of each file sent whole): a file the journal and the console both have as on the PC is kept, one begun with the same
content goes on from where it stopped, the rest is sent whole. /data/grapnel-next/next-sent.txt names the PC that sent last
(a random number of its journal's): after a send from another PC the journal tells nothing, and all is sent. At the end every file's
size is read back, and eboot.bin's CRC32 whole. --logs brings the console's logs (the data folder's .txt, .json and .log files) back into
<state>/console-logs/<date>/.

(--root: a folder of this PC standing for the console's /, for tests against a local FTP server.)
"""
import argparse
import datetime
import ftplib
import json
import os
import secrets
import socket
import struct
import sys
import time
import zlib

FTP_PORT = 2121
ELFLDR_PORT = 9021
TITLE_ID = "GRPN00002"
DATA_NAME = "grapnel-next"
REMOTE_DATA = "/data/" + DATA_NAME
REMOTE_SAVES = (REMOTE_DATA + "/user",)
INTERNAL = "internal"
EXT_VOLUMES = ("/mnt/ext0", "/mnt/ext1")
PLACES = (INTERNAL,) + EXT_VOLUMES
NUP_ENV = "HOOKSHOT_PS5_NUP"
ENV_FILE = "hookshot_env.txt"
ENV_NOTE = "# (send_next.py) where the game file is"
CONSOLE_CACHE = "radv-shader-cache"
PREPARED = "next-shaders.json"   # (the package's build: which preparation the shader files beside it are of, next_build.py)
SENT_BY = "next-sent.txt"
GROWS = ("hookshot_programs.bin", "hookshot_programs.idx", "hookshot_pipelines.bin", CONSOLE_CACHE + "/")   # (what the console adds to as it plays)
BLOCK = 1 << 20
PATIENCE = 180.0   # (seconds without a word in an upload: a disk that has gigabytes to write stands still at times, an extension disk above all)

HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))   # (the folder the checkout is in, as src/)
DEFAULT_BUILD = os.path.join(E, "work", "builds", "default")
DEFAULT_STATE = os.path.join(E, "work", "console")
DEFAULT_KIT = os.path.join(E, "kit")


def place_paths(place):
    """(the title's folder, the game file's folder) at a place"""
    if place in (INTERNAL, None, ""):
        return "/data/homebrew/" + TITLE_ID, REMOTE_DATA
    if place not in EXT_VOLUMES:
        raise SendError("no such place: %s" % place)
    return place + "/homebrew/" + TITLE_ID, place + "/" + DATA_NAME


WRITABLE = (("/data/homebrew/" + TITLE_ID, REMOTE_DATA)
            + tuple(v + d for v in EXT_VOLUMES for d in ("/homebrew/" + TITLE_ID, "/" + DATA_NAME)))
PARENTS = ("/data/homebrew",) + tuple(v + "/homebrew" for v in EXT_VOLUMES)
# (Grapnel Shot's: never written, read or listed, at any place)
FORBIDDEN = ("/data/grapnel", "/data/hookshot") + tuple(v + d for v in ("/data",) + EXT_VOLUMES
                                                        for d in ("/homebrew/GRPN00001", "/grapnel"))


class SendError(Exception):
    pass


def _under(p, top):
    return p == top or p.startswith(top + "/")


def check_path(p, write):
    """p, refused when it is Grapnel Shot's, malformed, or (write) outside Next's folders"""
    if not p.startswith("/") or "/../" in p + "/" or "/./" in p + "/" or "//" in p:
        raise SendError("refused: %s is not a plain absolute path" % p)
    if any(_under(p, f) for f in FORBIDDEN):
        raise SendError("refused: %s is Grapnel Shot's" % p)
    if write and not any(_under(p, w) for w in WRITABLE):
        raise SendError("refused: %s is outside %s" % (p, ", ".join(WRITABLE)))
    return p


# ---- the game file, checked as the console's reader checks it (host/nup_fs.c nup_open) ----

def _frame_content_size(h):
    if h[:4] != b"\x28\xb5\x2f\xfd":
        return -1
    fhd = h[4]
    single = (fhd >> 5) & 1
    at = 5 + (0 if single else 1) + (0, 1, 2, 4)[fhd & 3]
    n = (single if fhd >> 6 == 0 else 2 if fhd >> 6 == 1 else 4 if fhd >> 6 == 2 else 8)
    if not n:
        return -1
    v = int.from_bytes(h[at:at + n], "little")
    return v + 256 if n == 2 else v


def check_nup(path):
    """None when the console can read the package in place, else why not: the header, every file's codec, and a sample of
    64 files spread over the package, as host/nup_fs.c refuses them (stored zstd-compressed, codec 1; or a newer dumper's,
    every file a zstd frame of itself)"""
    with open(path, "rb") as f:
        head = f.read(0x48)
        if head[:4] != b"NUP\x01":
            return "%s is not a .nup package" % path
        toc_off, toc_size = struct.unpack_from("<QQ", head, 0x08)
        f.seek(toc_off)
        toc = f.read(toc_size)
        if toc[:4] != b"TOC\x01":
            return "%s: its index is not where its header says" % path
        titles = struct.unpack_from("<I", toc, 4)[0]
        ndirs, nfiles, s_off, s_size = struct.unpack_from("<QQQQ", toc, 8)
        files_at = 0x30 + 0x40 * titles + 24 * ndirs
        names = toc[s_off:s_off + s_size]
        coded = 0
        plain = []
        for i in range(nfiles):
            r = files_at + 80 * i
            name_off, name_len, size, at, stored = struct.unpack_from("<IIQQQ", toc, r)
            codec = toc[r + 64]
            if codec == 1:
                coded += 1
            elif codec == 0 and size >= 18 and not names[name_off:name_off + name_len].endswith(b".zs"):
                plain.append((at, size))
        if nfiles and coded:
            return "%d of %d files are stored zstd-compressed (codec 1): the console cannot read it in place" % (coded, nfiles)
        step = max(len(plain) // 64, 1)
        framed = sampled = 0
        for at, size in plain[::step][:64]:
            f.seek(at)
            sampled += 1
            framed += _frame_content_size(f.read(18)) == size
        if framed:
            return ("%d of %d files sampled are zstd frames of themselves (a newer dumper's package): the console cannot read "
                    "it in place" % (framed, sampled))
    return None


# ---- the console ----

def probe(host, port=FTP_PORT, timeout=3.0):
    found = {"ftp": None, "elfldr": False}
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            greeting = s.recv(256).decode("utf-8", "replace").strip()
            found["ftp"] = greeting if greeting.startswith("220") else None
    except OSError:
        pass
    try:
        with socket.create_connection((host, ELFLDR_PORT), timeout=timeout):
            found["elfldr"] = True
    except OSError:
        pass
    return found


def start_ftp(host, port, kit, log):
    """An FTP server on the console: the one answering, else the kit's ftpsrv sent to the ELF loader"""
    found = probe(host, port)
    if found["ftp"]:
        log("console: FTP server on port %d (%s)" % (port, found["ftp"]))
        return
    if not found["elfldr"]:
        raise SendError("nothing answers at %s (FTP port %d, ELF loader port %d): is the console on, jailbroken, on this "
                        "network?" % (host, port, ELFLDR_PORT))
    elf = os.path.join(kit, "ftpsrv", "ftpsrv-ps5.elf")
    with open(elf, "rb") as f:
        data = f.read()
    if data[:4] != b"\x7fELF":
        raise SendError("%s is not an ELF file" % elf)
    log("console: no FTP server; sending ftpsrv to the ELF loader (port %d)" % ELFLDR_PORT)
    with socket.create_connection((host, ELFLDR_PORT), timeout=10) as s:
        s.sendall(data)
        s.shutdown(socket.SHUT_WR)
    end = time.time() + 20
    while time.time() < end:
        if probe(host, port, 1.5)["ftp"]:
            log("console: ftpsrv answers on port %d" % port)
            return
        time.sleep(1)
    raise SendError("the ftpsrv sent does not answer on port %d" % port)


class Console:
    def __init__(self, host, port=FTP_PORT, root="", timeout=30.0):
        self.root = root.rstrip("/")
        self.ftp = ftplib.FTP()
        self.ftp.connect(host, port, timeout=timeout)
        r = self.ftp.sendcmd("USER grapnel")
        if r.startswith("331"):
            self.ftp.sendcmd("PASS grapnel@")
        self.ftp.voidcmd("TYPE I")
        try:   # (ftpsrv: SELF decryption off, the files as they are; another server: no such command, nothing to do)
            r = self.ftp.sendcmd("SELF")
            if "enabled" in r.lower():
                self.ftp.sendcmd("SELF")
        except ftplib.Error:
            pass

    def close(self):
        try:
            self.ftp.quit()
        except (OSError, ftplib.Error, EOFError):
            self.ftp.close()

    def path(self, p):
        return self.root + p

    def isdir(self, p):
        check_path(p, False)
        try:
            self.ftp.cwd(self.path(p))
            return True
        except ftplib.error_perm:
            return False

    def entries(self, p):
        if not self.isdir(p):
            return {}
        out = {}

        def line(text):
            facts, _, name = text.partition("; ")
            if name in (".", "..") or not name:
                return
            f = dict(x.split("=", 1) for x in facts.split(";") if "=" in x)
            out[name] = (f.get("type", "file").lower(), int(f.get("size", "0") or 0))
        self.ftp.retrlines("MLSD", line)
        return out

    def tree(self, p):
        out = {}
        for name, (kind, size) in self.entries(p).items():
            if kind == "dir":
                for rel, s in self.tree(p + "/" + name).items():
                    out[name + "/" + rel] = s
            elif kind == "file":
                out[name] = size
        return out

    def folders(self, p):
        out = []
        for name, (kind, _) in self.entries(p).items():
            if kind == "dir":
                out.append(name)
                out += [name + "/" + d for d in self.folders(p + "/" + name)]
        return out

    def size(self, p):
        check_path(p, False)
        try:
            self.ftp.voidcmd("TYPE I")   # (ftplib's listings leave the connection in ASCII, where SIZE may be refused)
            return int(self.ftp.sendcmd("SIZE " + self.path(p)).split()[1])
        except (ftplib.error_perm, IndexError, ValueError):
            return None

    def mkdirs(self, p):
        check_path(p, True)
        parts = p.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            q = "/" + "/".join(parts[:i])
            if q in ("/data", "/mnt") or q in EXT_VOLUMES:
                continue   # (never made: the console's own)
            if not self.isdir(q):
                if q not in PARENTS:
                    check_path(q, True)
                self.ftp.mkd(self.path(q))

    def read(self, p):
        check_path(p, False)
        chunks = []
        self.ftp.retrbinary("RETR " + self.path(p), chunks.append, blocksize=BLOCK)
        return b"".join(chunks)

    def download(self, p, local):
        check_path(p, False)
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, "wb") as f:
            self.ftp.retrbinary("RETR " + self.path(p), f.write, blocksize=BLOCK)

    def upload(self, local, p, offset=0, progress=None):
        check_path(p, True)
        usual, self.ftp.timeout = self.ftp.timeout, PATIENCE   # (the data's connection takes it from here, the answer's has its own)
        self.ftp.sock.settimeout(PATIENCE)
        try:
            with open(local, "rb") as f:
                f.seek(offset)
                self.ftp.storbinary("STOR " + self.path(p), f, blocksize=BLOCK, callback=progress, rest=offset or None)
        finally:
            self.ftp.timeout = usual
            if self.ftp.sock:
                self.ftp.sock.settimeout(usual)

    def delete(self, p):
        check_path(p, True)
        self.ftp.voidcmd("DELE " + self.path(p))

    def rmdir(self, p):
        check_path(p, True)
        self.ftp.rmd(self.path(p))

    def alive(self):
        """A word to the server while this PC reads its own files: some hang up on a client that is silent for a minute"""
        try:
            self.ftp.voidcmd("NOOP")
        except ftplib.Error:
            pass

    def crc32(self, p):
        check_path(p, False)
        c = [0]

        def take(block):
            c[0] = zlib.crc32(block, c[0])
        self.ftp.retrbinary("RETR " + self.path(p), take, blocksize=BLOCK)
        return c[0]


def in_words(e):
    """What went wrong with a console, for one who does not know what a socket is"""
    if isinstance(e, (TimeoutError, ConnectionError, EOFError)):
        return "The PS5 stopped answering. Is it still on, and is it still on your network?"
    return str(e) or e.__class__.__name__


# ---- the PC's side ----

def crc32_file(path, console=None):
    """console: kept awake meanwhile"""
    c, last = 0, time.time()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(BLOCK), b""):
            c = zlib.crc32(block, c)
            if console and time.time() - last > 15:
                last = time.time()
                console.alive()
    return c


def local_tree(top):
    out = {}
    for d, dirs, files in os.walk(top):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(d, n)
            out[os.path.relpath(p, top).replace(os.sep, "/")] = os.path.getsize(p)
    return out


class Journal:
    def __init__(self, state, host):
        self.path, self.host = os.path.join(state, "console-sent.json"), host
        try:
            with open(self.path, encoding="utf-8") as f:
                self.all = json.load(f)
        except (OSError, ValueError):
            self.all = {}
        self.files, self.id = self.all.setdefault(host, {}), self.all.setdefault("id", secrets.token_hex(8))
        self.settings = self.all.setdefault("settings", {})   # (by console: the package's settings it was brought to last)

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.all, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    def mark(self, remote, size, crc, begun=False):
        self.files[remote] = {"size": size, "crc": crc, "begun": True} if begun else {"size": size, "crc": crc}
        self.save()


class Progress:
    hook = None   # (the package's window: called with done, total, bytes a second, seconds left, the file; what it raises stops the send)

    def __init__(self, total):
        self.total, self.done, self.t0, self.last = total, 0, time.time(), 0.0
        self.name = ""

    def add(self, block):
        self.done += len(block)
        now = time.time()
        if now - self.last >= 1 or self.done >= self.total:
            self.last = now
            rate = self.done / max(now - self.t0, 1e-6)
            left = (self.total - self.done) / rate if rate > 0 else 0
            if Progress.hook:
                Progress.hook(self.done, self.total, rate, left, self.name)
                return
            sys.stdout.write("\r  %5.1f%%  %7.1f MB/s  %3d min left  %-60s" % (
                100.0 * self.done / max(self.total, 1), rate / 1e6, left / 60, self.name[-60:]))
            sys.stdout.flush()


def settings_of(text):
    """{name: value} of a settings file's lines"""
    lines = [l.strip() for l in (text or "").splitlines()]
    return dict(l.split("=", 1) for l in lines if l and not l.startswith("#") and "=" in l)


def merged_env(old, new, sent):
    """A console's settings file brought to a new package's (new), the player's own choices kept: a line of theirs that the package does not have, and
    a value that is not the package's of the last send (sent: that package's own settings, last_settings; None when there was no send: every value
    is then theirs). Not the file as it was sent: their choices are in that, and the next send would take them for the package's"""
    mine, before = settings_of(old), settings_of(sent)
    own = {k: v for k, v in mine.items() if k != NUP_ENV and before.get(k) != v}
    if not mine or not own:
        return new
    out, seen = [], set()
    for line in new.splitlines():
        k = line.split("=", 1)[0].strip()
        if "=" in line and not line.startswith("#") and k in own:
            line = "%s=%s" % (k, own[k])
            seen.add(k)
        out.append(line)
    more = ["%s=%s" % (k, v) for k, v in own.items() if k not in seen]
    return "\n".join(out + (["", "# (kept from before)"] + more if more else [])) + "\n"


def last_settings(state, host):
    """The settings of the package this PC sent to this console last, or None"""
    return Journal(state, host).settings.get(host)


def grown(console, build, there):
    """The shader files that stay as the console has them: it has this very preparation's already and has added to them since. there: its data folder"""
    top = os.path.join(build, "data")
    try:
        with open(os.path.join(top, PREPARED), "rb") as f:
            mine = f.read()
    except OSError:
        return set()
    if there.get(PREPARED) != len(mine) or console.read(REMOTE_DATA + "/" + PREPARED) != mine:
        return set()
    files = {rel: size for rel, size in local_tree(top).items() if rel.startswith(GROWS)}
    # (made again on the PC the same preparation is a little larger: some programs are in it twice. A file that is far smaller there is one the console
    # started over, as it does for a title of another stamp)
    return set(files) if all(there.get(rel, -1) >= size * 0.9 for rel, size in files.items()) else set()


def env_text(old, nup_at, log_udp=None, sets=()):
    """hookshot_env.txt with its HOOKSHOT_PS5_NUP line made for nup_at (none when the game file is the data folder's own)"""
    lines = [l for l in (old or "").splitlines() if not l.strip().startswith(NUP_ENV + "=") and l.strip() != ENV_NOTE]
    if not any(l.strip() and not l.strip().startswith("#") for l in lines):   # (no settings there yet: Next's own, ps5/hookshot_env.next.txt)
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ps5", "hookshot_env.next.txt"),
                      encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            pass
    text = "\n".join(lines).rstrip("\n") + "\n" if any(l.strip() for l in lines) else ""
    if log_udp is not None:   # (--log-udp: every log line also goes to the PC as a UDP datagram; "" takes it out)
        text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("HOOKSHOT_PS5_LOG_UDP=")).rstrip("\n")
        text = (text + "\n" if text else "") + ("HOOKSHOT_PS5_LOG_UDP=%s\n" % log_udp if log_udp else "")
    for item in sets:   # (--set NAME=VALUE: that line made in the settings, an old one of the name taken out; NAME= alone takes it out)
        name = item.split("=", 1)[0].strip()
        text = "\n".join(l for l in text.splitlines() if not l.strip().startswith(name + "=")).rstrip("\n")
        if "=" in item and item.split("=", 1)[1].strip():
            text = (text + "\n" if text else "") + item.strip() + "\n"
        elif text:
            text += "\n"
    if nup_at and nup_at != REMOTE_DATA + "/game.nup":
        text += ("\n" if text else "") + "%s\n%s=%s\n" % (ENV_NOTE, NUP_ENV, nup_at)
    return text


def volumes(console):
    """The extension disks the console has"""
    return [v for v in EXT_VOLUMES if console.isdir(v) and console.entries(v)]


def title_places(console, there):
    """Where the title is now: the internal storage, an extension disk (there: volumes())"""
    return [q for q in [INTERNAL] + list(there) if console.size(place_paths(q)[0] + "/eboot.bin") is not None]


def plan(console, build, place, nup, nup_at, log_udp=None, sets=(), settings=None, sent=None):
    """settings: the package's own settings file, brought to the console's (merged_env); without it the console's are kept as they are"""
    title, game_dir = place_paths(place)
    if place != INTERNAL and not (console.isdir(place) and console.entries(place)):
        raise SendError("no extension disk at %s on the console" % place)
    p = {"place": place, "title": title, "title_there": console.isdir(title), "data_there": console.isdir(REMOTE_DATA),
         "saves": [s for s in REMOTE_SAVES if console.isdir(s)]}
    if nup:
        remote = game_dir + "/game.nup"
        there = console.size(remote)
        p["nup"] = {"local": nup, "remote": remote, "there": there, "send": there != os.path.getsize(nup)}
        p["nup_at"] = remote
    elif nup_at:
        p["nup"], p["nup_at"] = None, nup_at
    else:
        remote = game_dir + "/game.nup"
        p["nup"], p["nup_at"] = None, remote if console.size(remote) is not None else None
    old_env = console.read(REMOTE_DATA + "/" + ENV_FILE) if console.size(REMOTE_DATA + "/" + ENV_FILE) is not None else None
    p["env_old"], p["settings"] = old_env.decode("utf-8", "replace") if old_env is not None else None, settings
    p["env"] = env_text(merged_env(p["env_old"], settings, sent) if settings else p["env_old"], p["nup_at"], log_udp, sets)
    return p


def backup_saves(console, state, saves, log):
    if not saves:
        return
    dest = os.path.join(state, "console-saves", datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    n = 0
    for s in saves:
        for rel, size in console.tree(s).items():
            local = os.path.join(dest, s.strip("/").replace("/", os.sep), *rel.split("/"))
            console.download(s + "/" + rel, local)
            if os.path.getsize(local) != size:
                raise SendError("the save %s/%s came back with %d bytes of %d" % (s, rel, os.path.getsize(local), size))
            n += 1
    log("saves: %d files copied to %s" % (n, dest))


def send(console, build, state, host, p, log, resend=()):
    journal = Journal(state, host)
    title_local, data_local = os.path.join(build, TITLE_ID), os.path.join(build, "data")
    data = {rel: os.path.join(data_local, *rel.split("/")) for rel in local_tree(data_local)}
    data.pop(ENV_FILE, None)   # (the package's build puts Next's settings there for a copy by hand: here the console's own are kept, plan)
    if p["env"] != (p["env_old"] or ""):
        env = os.path.join(state, "console-send", ENV_FILE)
        os.makedirs(os.path.dirname(env), exist_ok=True)
        with open(env, "w", encoding="utf-8", newline="\n") as f:
            f.write(p["env"])
        data[ENV_FILE] = env
    title_files = local_tree(title_local)
    there = {REMOTE_DATA: console.tree(REMOTE_DATA), p["title"]: console.tree(p["title"])}
    mark = REMOTE_DATA + "/" + SENT_BY
    by = console.read(mark).decode("ascii", "replace").strip() if SENT_BY in there[REMOTE_DATA] else None
    if by not in (None, journal.id) and journal.files:   # (a file of the same size need not be the one this PC sent)
        log("another PC has sent to this console since: what was sent from here says nothing any more")
        journal.files.clear()
    p["kept"] = grown(console, build, there[REMOTE_DATA])
    if p["kept"]:
        log("the console has these shaders already, with what it added as it played: they stay")
    elif PREPARED in data and PREPARED in there[REMOTE_DATA]:   # (other shaders come: until all of them are there the console has none whole)
        console.delete(REMOTE_DATA + "/" + PREPARED)
        journal.files.pop(REMOTE_DATA + "/" + PREPARED, None)
        del there[REMOTE_DATA][PREPARED]
    jobs = [(data[rel], REMOTE_DATA + "/" + rel, os.path.getsize(data[rel]), there[REMOTE_DATA].get(rel))
            for rel in sorted(data, key=lambda r: (r == PREPARED, r)) if rel not in p["kept"]]
    if p["nup"] and p["nup"]["send"]:
        jobs.append((p["nup"]["local"], p["nup"]["remote"], os.path.getsize(p["nup"]["local"]), p["nup"]["there"]))
    for rel in sorted(title_files, key=lambda r: (r == "eboot.bin", r)):
        jobs.append((os.path.join(title_local, *rel.split("/")), p["title"] + "/" + rel, title_files[rel],
                     there[p["title"]].get(rel)))
    todo = []
    for local, remote, size, t in jobs:
        if p["nup"] and remote == p["nup"]["remote"]:   # (the game file by its size alone: 26 GB are not read for a CRC)
            todo.append((local, remote, size, t if t is not None and t < size else 0, None))
            continue
        crc = crc32_file(local, console)
        known = journal.files.get(remote, {})
        if any(remote.endswith("/" + n) for n in resend):   # (--resend: sent whole again, whatever the journal says)
            todo.append((local, remote, size, 0, crc))
            continue
        if known.get("size") == size and known.get("crc") == crc and t == size and not known.get("begun"):
            continue
        # (a cut upload goes on from where it stopped only for a big file: eboot.bin, resumed after a refused send, came out
        # with another CRC than its source (verify, 14/12): a file under 2 GB is sent whole)
        offset = t if known.get("begun") and known.get("crc") == crc and t is not None and t < size and size > (2 << 30) else 0
        todo.append((local, remote, size, offset, crc))
    total = sum(s - o for _, _, s, o, _ in todo)
    log("send: %d files, %d already there; %.2f GB to send" % (len(jobs), len(jobs) - len(todo), total / 1e9))
    if todo and by != journal.id:   # (before anything changes there, and with this PC's journal kept: a send that is cut goes on)
        journal.save()
        mine = os.path.join(state, "console-send", SENT_BY)
        os.makedirs(os.path.dirname(mine), exist_ok=True)
        with open(mine, "w", encoding="ascii") as f:
            f.write(journal.id + "\n")
        console.mkdirs(REMOTE_DATA)
        console.upload(mine, mark)
    prog = Progress(total)
    made = set()
    for local, remote, size, offset, crc in todo:
        folder = remote.rsplit("/", 1)[0]
        if folder not in made:
            console.mkdirs(folder)
            made.add(folder)
        prog.name = remote
        if crc is not None:
            journal.mark(remote, size, crc, begun=True)
        console.upload(local, remote, offset, prog.add)
        if remote == REMOTE_DATA + "/" + ENV_FILE and p.get("settings"):
            journal.settings[host] = p["settings"]
        if crc is not None:
            journal.mark(remote, size, crc)
    if todo and not Progress.hook:
        sys.stdout.write("\n")
    # (the title's files and folders the build no longer has; a driver's cache the console made itself is kept when the build
    # has none of its own)
    own_cache = any(r.split("/", 1)[0] == CONSOLE_CACHE for r in title_files)

    def keep(rel):
        return not own_cache and (rel == CONSOLE_CACHE or rel.startswith(CONSOLE_CACHE + "/"))
    for rel in sorted(set(there[p["title"]]) - set(title_files)):
        if not keep(rel):
            console.delete(p["title"] + "/" + rel)
            journal.files.pop(p["title"] + "/" + rel, None)
            log("removed: %s/%s (not in this build)" % (p["title"], rel))
    mine = {os.path.relpath(d, title_local).replace(os.sep, "/") for d, _, _ in os.walk(title_local)} - {"."}
    for rel in sorted(set(console.folders(p["title"])) - mine, key=lambda r: (-r.count("/"), r)):
        if not keep(rel):
            console.rmdir(p["title"] + "/" + rel)
    if p.get("settings"):
        journal.settings[host] = p["settings"]
    journal.save()
    return {remote for _, remote, _, _, _ in todo}   # (what this run actually uploaded: verify's CRC reads eboot.bin back
                                                     #  over FTP, minutes of transfer, so a settings-only send skips it)


def verify(console, build, p, sent=None):
    bad = []
    title_local = os.path.join(build, TITLE_ID)
    data = local_tree(os.path.join(build, "data"))
    for rel in {ENV_FILE} | p.get("kept", set()):
        data.pop(rel, None)
    for remote_top, files in ((REMOTE_DATA, data), (p["title"], local_tree(title_local))):
        there = console.tree(remote_top)
        for rel, size in files.items():
            if there.get(rel) != size:
                bad.append("%s/%s: %s bytes there, %d here" % (remote_top, rel, there.get(rel), size))
    if p["nup"] and console.size(p["nup"]["remote"]) != os.path.getsize(p["nup"]["local"]):
        bad.append("%s: %s bytes there, %d here" % (p["nup"]["remote"], console.size(p["nup"]["remote"]),
                                                    os.path.getsize(p["nup"]["local"])))
    # (every file's size is checked above. The CRC reads the whole eboot.bin back over FTP: it is worth it when this run sent
    #  it, and not when only the settings changed - on 18/12 that read ended in EOFError with the title running and holding
    #  the file, after the settings had gone over fine)
    if sent is not None and (p["title"] + "/eboot.bin") not in sent:
        return bad, None
    mine, theirs = crc32_file(os.path.join(title_local, "eboot.bin")), console.crc32(p["title"] + "/eboot.bin")
    if mine != theirs:
        bad.append("eboot.bin: CRC32 %08x there, %08x here" % (theirs, mine))
    return bad, mine


def fetch_logs(console, state, log):
    dest = os.path.join(state, "console-logs", datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    names = []
    for rel, size in sorted(console.tree(REMOTE_DATA).items()):
        if "/" in rel or not rel.lower().endswith((".txt", ".json", ".log")) or size > 64 << 20:
            continue
        console.download(REMOTE_DATA + "/" + rel, os.path.join(dest, rel))
        names.append(rel)
    if not names:
        raise SendError("no logs in %s on the console: start the game once first" % REMOTE_DATA)
    log("logs: %d files in %s: %s" % (len(names), dest, " ".join(names)))
    return dest


def ask(question, yes):
    if yes:
        return True
    try:
        return input(question + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def main():
    ap = argparse.ArgumentParser(description="Grapnel Shot Next (GRPN00002) sent to the console over FTP")
    ap.add_argument("--host", required=True, help="the console's address")
    ap.add_argument("--port", type=int, default=FTP_PORT)
    ap.add_argument("--build", default=DEFAULT_BUILD, help="the build's game folder: GRPN00002/ and data/ (default %(default)s)")
    ap.add_argument("--state", default=DEFAULT_STATE, help="the journal, the saves' copies, the logs (default %(default)s)")
    ap.add_argument("--kit", default=DEFAULT_KIT, help="the PS5 kit, for its ftpsrv (default %(default)s)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--nup", help="the game file, sent as the place's game.nup when the console does not have it with its size")
    g.add_argument("--nup-at", help="the game file already on the console (its path there): named in hookshot_env.txt, "
                   "nothing sent or read there")
    ap.add_argument("--place", default=INTERNAL, choices=PLACES, help="where the title and the game file go (default internal)")
    ap.add_argument("--log-udp", default=None, metavar="IP:PORT", help="every log line also goes to this PC address as a UDP datagram "
                    "(HOOKSHOT_PS5_LOG_UDP in hookshot_env.txt; listen with udp-log.py); '' takes it out again")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="a line made in hookshot_env.txt (repeat it for more); "
                    "NAME= alone takes the setting out")
    ap.add_argument("--ls", metavar="PATH", help="(only) list a folder on the console, with the files' sizes")
    ap.add_argument("--get", action="append", default=[], metavar="REMOTE",
                    help="(only) copy a file off the console into <state>/console-files/ (repeat it for more)")
    ap.add_argument("--rm", action="append", default=[], metavar="REMOTE",
                    help="(only) remove a file from the console (repeat it for more); never a forbidden path")
    ap.add_argument("--resend", action="append", default=[], metavar="FILE", help="a file sent whole again even if the journal says it is there (its name, e.g. eboot.bin)")
    ap.add_argument("--yes", action="store_true", help="no question before sending")
    ap.add_argument("--probe", action="store_true", help="only say what answers on the console")
    ap.add_argument("--logs", action="store_true", help="only bring the console's logs back into <state>/console-logs/")
    ap.add_argument("--root", default="", help="(tests) a local folder standing for the console's /")
    a = ap.parse_args()
    log = print

    if a.probe:
        print(probe(a.host, a.port))
        return 0
    if a.ls or a.get or a.rm:
        c = Console(a.host, a.port, a.root)
        try:
            if a.ls:
                there = c.tree(a.ls)
                if not there:
                    log("%s: nothing there (or not a folder)" % a.ls)
                for rel in sorted(there):
                    log("  %10d  %s/%s" % (there[rel], a.ls.rstrip("/"), rel))
            into = os.path.join(a.state, "console-files")
            for remote in a.get:
                size = c.size(remote)
                if size is None:
                    log("get: %s is not on the console" % remote)
                    continue
                local = os.path.join(into, os.path.basename(remote))
                c.download(remote, local)
                log("get: %s -> %s (%d bytes)" % (remote, local, os.path.getsize(local)))
            for remote in a.rm:
                size = c.size(remote)
                if size is None:
                    log("rm: %s is not on the console" % remote)
                    continue
                c.delete(remote)
                log("rm: %s removed (%d bytes)" % (remote, size))
        finally:
            c.close()
        return 0
    if a.nup_at:   # (only named in hookshot_env.txt: never read, listed or written, so Grapnel Shot's own copy may be named)
        if not a.nup_at.startswith("/") or not a.nup_at.endswith(".nup") or "/../" in a.nup_at:
            raise SendError("--nup-at takes the game file's path on the console (/…/game.nup)")
    if not a.logs:
        for d in (os.path.join(a.build, TITLE_ID), os.path.join(a.build, "data")):
            if not os.path.isdir(d):
                raise SendError("%s is not there: build the game first (build-next.sh)" % d)
        if not os.path.isfile(os.path.join(a.build, TITLE_ID, "eboot.bin")):
            raise SendError("the build has no eboot.bin")
    if a.nup:
        log("game file: checking %s ..." % a.nup)
        why = check_nup(a.nup)
        if why:
            raise SendError(why)
        log("game file: the console can read it in place (%.1f GB)" % (os.path.getsize(a.nup) / 1e9))

    if not a.root:
        start_ftp(a.host, a.port, a.kit, log)
    c = Console(a.host, a.port, a.root)
    try:
        if a.logs:
            fetch_logs(c, a.state, log)
            return 0
        p = plan(c, a.build, a.place, a.nup, a.nup_at, a.log_udp, a.set)
        log("")
        log("title:      %s (%s)" % (p["title"], "replaced" if p["title_there"] else "new"))
        log("data:       %s (%s)" % (REMOTE_DATA, "updated, nothing removed" if p["data_there"] else "new"))
        if p["nup"]:
            n = p["nup"]
            log("game file:  %s (%s)" % (n["remote"], "sent, %.1f GB" % (os.path.getsize(n["local"]) / 1e9) if n["send"]
                                        else "already there with its size: not sent"))
        elif p["nup_at"]:
            log("game file:  %s (already on the console, not sent)" % p["nup_at"])
        else:
            log("game file:  NONE on the console: the game will not start until %s/game.nup is there (--nup) or "
                "--nup-at names one" % place_paths(a.place)[1])
        if p["env"] != (p["env_old"] or ""):
            log("settings:   %s/%s %s" % (REMOTE_DATA, ENV_FILE, "written:" if p["env"] else "emptied"))
            for line in p["env"].splitlines():
                log("              " + line)
        log("saves:      %s" % (", ".join(p["saves"]) + " copied to the PC first" if p["saves"] else "none on the console yet"))
        log("")
        if not ask("Send it?", a.yes):
            log("nothing sent")
            return 1
        backup_saves(c, a.state, p["saves"], log)
        sent = send(c, a.build, a.state, a.host, p, log, a.resend)
        bad, crc = verify(c, a.build, p, sent)
        if bad:
            log("verify: differs:\n  " + "\n  ".join(bad))
            return 1
        log("verify: every file there with its size" + ("; eboot.bin CRC32 %08x read back" % crc if crc is not None
                                                          else " (eboot.bin not sent this run: not read back)"))
        log("done: ShadowMountPlus registers %s; start Grapnel Shot Next from the home screen" % TITLE_ID)
        return 0
    finally:
        c.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SendError as e:
        print("send_next: " + str(e), file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\nsend_next: stopped; running it again goes on where it stopped", file=sys.stderr)
        sys.exit(130)
