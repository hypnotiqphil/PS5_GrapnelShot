#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Grapnel Shot Next's builder for a player's PC (scripts/grapnel-next/package/next_build.py) against stand-ins of the two programs it starts: small
Python scripts in the place of grapnel-next-builder.exe and longshot-game.exe, with the real ones' rules that matter to it.

  - a first build: the title and its shaders in a folder of their own, apart from the work folder (the build program refuses one that holds
    the other), the record, the settings; a game file lying in the build folder is fine;
  - pressed again: the shaders are not prepared a second time, but for another title the record follows;
  - another tool, or a file gone: they are, and the same programs are the same preparation though some were written twice;
  - a build of the version before is told from one of this version;
  - what the build program says goes to the player as it is; a shader file with another stamp is refused and never put with the title;
  - the passing files of both programs stay in the build folder;
  - the time left, after a part that was kept and in the first minutes.

    python3 tests/test_next_build.py
"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

RUN_ALL_MODULES = ["zstandard"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts", "grapnel-next", "package"), os.path.dirname(os.path.abspath(__file__))]
import next_build as nb  # noqa: E402
import test_next_flat as games  # noqa: E402

STAMP = "7b440fb64cf319e7"
BUILDER = '''#!python
import json, os, sys
a, top = sys.argv[1:], os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
say = lambda **e: print(json.dumps(e), flush=True)
if a[0] == "cpu":
    sys.exit(0)
if a[0] == "check":
    say(type="check", text="ok"); sys.exit(0)
at = lambda n: os.path.abspath(a[a.index(n) + 1])
out, work, game = at("--out"), at("--work"), at("--game")
inside = lambda x, y: (x + os.sep).startswith(y + os.sep)
if inside(work, out) or inside(out, work) or inside(game, out) or inside(game, work):
    say(type="error", code="game_folder_overlaps", text="one inside the other"); sys.exit(1)
if os.path.exists(os.path.join(top, "refuse")):
    say(type="error", code="x", text="The words of the build program."); sys.exit(1)
assert os.environ["RX_TARGET"] == "ps5" and os.environ["LONGSHOT_OWN_TOOLS"] == "1" and os.path.isdir(os.environ["TEMP"])
print(os.environ["TEMP"], file=open(os.path.join(top, "temp"), "a"))
os.makedirs(os.path.join(out, "GRPN00002"), exist_ok=True); os.makedirs(os.path.join(out, "data"), exist_ok=True)
say(type="stage", stage="compile", text=""); say(type="progress", overall=0.5)
open(os.path.join(out, "GRPN00002", "eboot.bin"), "wb").write(open(os.path.join(top, "eboot"), "rb").read())
for n in ("longshot_shaders.bin", "longshot_pipeline_states_shipped.bin", "longshot_romfs.idx", ".longshot_romfs.json", "image.bin"):
    open(os.path.join(out, "data", n), "wb").write(n.encode())
say(type="warning", code="shaders", text="The shaders were not prepared now (--no-prepare-shaders): the game prepares them at its first start.")
'''
TOOL = '''#!python
import os, struct, sys
parts = os.path.dirname(os.path.dirname(os.environ["GRAPNEL_VK_ICD"]))
assert sys.argv[1:] == ["--prepare-shaders"] and os.environ["RX_VK_CONSOLE_PREPARE_RUN"] == "1" and os.path.isfile("data/longshot_shaders.bin")
assert os.environ["RX_VK_PRECOMPILE_COMPUTES"] == "all"
print(os.environ["TEMP"], file=open(os.path.join(parts, "temp"), "a")); print("run", file=open(os.path.join(parts, "runs"), "a"))
print("@@counts programs 1 2"); print("@@counts noted 1 2")
os.makedirs("cache", exist_ok=True); os.makedirs("radv-shader-cache/mesa_shader_cache_db/part0", exist_ok=True)
first = not os.path.exists("cache/longshot_programs.bin")
with open("cache/longshot_programs.bin", "ab") as f:
    if first:
        f.write(b"HSPC" + bytes(4) + bytes.fromhex(open(os.path.join(parts, "stamp")).read()))
        f.truncate((1 << 30) + 5)
with open("cache/longshot_programs.idx", "ab") as f:
    if first:
        f.write(bytes(16))
    for k in ((3, 1, 2) if first else (2,)):   # (a second run writes some program again)
        f.write(struct.pack("<QQI", k, 100, 0))
open("cache/longshot_pipelines.bin", "ab").write(b"notes")
open("radv-shader-cache/mesa_shader_cache_db/part0/mesa_cache.db", "ab").write(b"compiled")
print("@@done shaders")
'''


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = os.path.realpath(self.tmp.name)
        self.parts, self.out = os.path.join(self.top, "GrapnelNext"), os.path.join(self.top, "Build")
        for d in ("tools/llvm", "tools/headers", "kit/rust", "builder", "prepare"):
            os.makedirs(os.path.join(self.parts, *d.split("/")))
        self.put(BUILDER, "builder", "grapnel-next-builder.exe")
        self.put(TOOL, "prepare", "longshot-game.exe")
        for p in (("kit", "rust", "liblongshot_rs.a"), ("prepare", "longshot_vk.dll"), ("prepare", "vulkan_radeon.dll"), ("eboot",)):
            self.put("one", *p)
        self.put(STAMP, "stamp")
        self.tool("1")
        os.makedirs(self.out)
        self.nup = os.path.join(self.out, "game.nup")   # (the hardest place for it: in the build folder)
        games.package(self.nup, "raw")
        os.environ["GRAPNEL_NEXT_PARTS"] = self.parts
        # (the stand-ins are Python scripts: this PC starts them with its Python)
        self.popen = subprocess.Popen

        def popen(cmd, **kw):
            with open(cmd[0], "rb") as f:
                own = f.read(8) == b"#!python"
            return self.popen([sys.executable, "-I", *cmd] if own else cmd, **kw)
        subprocess.Popen = popen

    def tearDown(self):
        subprocess.Popen = self.popen
        del os.environ["GRAPNEL_NEXT_PARTS"]
        self.tmp.cleanup()

    def put(self, text, *p):
        with open(os.path.join(self.parts, *p), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def tool(self, which):
        """prepare.json, of a tool whose files are `which`"""
        self.put(json.dumps({"program_stamp": STAMP, "driver_build_id": "abc", "files": {"longshot_vk.dll": {"sha256": which}}}), "prepare", "prepare.json")

    def runs(self):
        try:
            with open(os.path.join(self.parts, "runs")) as f:
                return len(f.readlines())
        except OSError:
            return 0

    def go(self):
        said, argv = io.StringIO(), sys.argv
        sys.argv = ["next_build.py", "--nup", self.nup, "--out", self.out, "--events", "json"]
        try:
            with contextlib.redirect_stdout(said):
                code = nb.main()
        finally:
            sys.argv = argv
        return code, [json.loads(line) for line in said.getvalue().splitlines()]

    def at(self, *p):
        return os.path.join(self.out, "title", *p)

    def read(self, *p):
        with open(self.at(*p), "rb") as f:
            return f.read()

    def test_first_and_again(self):
        code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual([e["text"] for e in said if e["type"] == "stage"], ["Building the game for the PS5", "Preparing the graphics for the PS5"])
        self.assertEqual(said[-1]["type"], "done")
        self.assertNotIn("first start", json.dumps(said))   # (what is not so is not told)
        for p in ("GRPN00002/eboot.bin", "data/image.bin", "data/hookshot_programs.idx", "data/hookshot_pipelines.bin", "data/hookshot_env.txt",
                  "data/next-shaders.json", "data/radv-shader-cache/mesa_shader_cache_db/part0/mesa_cache.db"):
            self.assertTrue(os.path.isfile(self.at(*p.split("/"))), p)
        self.assertGreater(os.path.getsize(self.at("data", "hookshot_programs.bin")), 1 << 30)
        named, record = json.loads(self.read("data", "next-shaders.json")), nb.read_record(self.out)
        self.assertEqual((named["programs"], named["stamp"]), (3, STAMP))
        self.assertEqual(named["keys"], hashlib.sha256(b"".join(k.to_bytes(8, "little") for k in (1, 2, 3))).hexdigest())
        self.assertEqual(record["shaders"]["title"], record["title"]["crc32"])
        self.assertEqual(record["nup"], self.nup)
        with open(os.path.join(self.parts, "temp")) as f:
            self.assertEqual({line.strip() for line in f}, {os.path.join(self.out, "work", "tmp")})
        # again, with another title: its shaders stay
        self.put("two", "eboot")
        self.assertEqual((self.go()[0], self.runs()), (0, 1))
        again = nb.read_record(self.out)
        self.assertNotEqual(again["title"]["crc32"], record["title"]["crc32"])
        self.assertEqual(again["shaders"]["title"], again["title"]["crc32"])
        # with another tool: made again, and told by its programs, one of which is there twice now
        self.tool("2")
        self.assertEqual((self.go()[0], self.runs()), (0, 2))
        self.assertEqual(os.path.getsize(self.at("data", "hookshot_programs.idx")), 16 + 4 * 20)
        self.assertEqual(json.loads(self.read("data", "next-shaders.json")), named)
        # and when one of its files is gone
        os.remove(self.at("data", "hookshot_pipelines.bin"))
        self.assertEqual((self.go()[0], self.runs()), (0, 3))
        self.assertTrue(self.read("data", "hookshot_pipelines.bin"))

    def test_a_build_of_the_version_before(self):
        # (told apart, so the window offers the update and not to send it)
        self.addCleanup(setattr, nb, "version", nb.version)
        told = lambda: ((nb.finished(self.out) or {"title": {}})["title"].get("version"), nb.made_by_another(self.out))
        nb.version = lambda: "0.1"
        self.assertEqual(told(), (None, None))
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(told(), ("0.1", None))
        nb.version = lambda: "0.2"
        self.assertEqual(told(), ("0.1", "0.1"))
        self.assertEqual((self.go()[0], self.runs()), (0, 1))   # (updated; the shaders stay)
        self.assertEqual(told(), ("0.2", None))
        nb.write_record(self.out, title={"crc32": "00000000", "version": "0.1"})   # (stopped between the title and its shaders: no build)
        self.assertEqual(told(), (None, None))

    def test_what_stops_it(self):
        self.put("", "refuse")
        code, said = self.go()
        self.assertEqual((code, said[-1]["type"], said[-1]["text"]), (1, "error", "The words of the build program."))
        self.assertEqual(self.runs(), 0)
        os.remove(os.path.join(self.parts, "refuse"))
        self.put("0000000000000001", "stamp")   # (a tool whose file the console would not take)
        code, said = self.go()
        self.assertEqual((code, said[-1]["code"]), (1, "shaders"))
        self.assertFalse(os.path.exists(self.at("data", "hookshot_programs.bin")))
        self.assertNotIn("shaders", nb.read_record(self.out))

    def test_time_left(self):
        """A build gone on with, on a PC half as fast as the usual one: the kept part goes by at once, and the time left is told by the rest"""
        now, said = [1000.0], []
        bar = nb.Bar(lambda kind, **what: said.append((now[0], what)), clock=lambda: now[0], threads=nb.THREADS // 2)
        done, total = 0.0, nb.GAME_S + nb.SHADERS_S
        while done < total:
            done = min(total, done + (15.0 if done < 300 else 0.5))   # (300 kept seconds in 20)
            now[0] += 1.0
            bar.at(done)
        end = now[0]
        early = [w for t, w in said if t < 1000 + 20 + 25]
        self.assertTrue(all(w["left"] is None for w in early), early[-1])
        later = [(end - t, w["left"]) for t, w in said if 1000 + 20 + 50 < t < end - 10]
        self.assertTrue(later)
        for true, told in later:
            self.assertIsNotNone(told)
            self.assertLess(abs(told - true), 0.05 * true + 3)

    def test_time_left_at_first(self):
        """The usual PC, whose first two minutes end few files (the longest come first): not told as three times too long, and right in the end"""
        now, said = [0.0], []
        bar = nb.Bar(lambda kind, **what: said.append((now[0], what["left"])), clock=lambda: now[0], threads=nb.THREADS)
        done, total = 0.0, nb.GAME_S + nb.SHADERS_S
        while done < total:
            done = min(total, done + (0.3 if now[0] < 120 else 1.05))
            now[0] += 1.0
            bar.at(done)
        told = [(now[0] - t, left) for t, left in said if left is not None and t < now[0] - 10]
        self.assertLess(max(left / true for true, left in told), 1.7)   # (by its speed alone: 3.2)
        self.assertTrue(all(abs(left - true) < 0.35 * true + 5 for true, left in told if true < now[0] - 400), told[-1])

    def test_time_left_while_little_ends(self):
        """The title's last files take minutes in which the bar stands: the time left may grow by them, not to three times what it is"""
        now, said = [0.0], []
        bar = nb.Bar(lambda kind, **what: said.append((now[0], what["left"])), clock=lambda: now[0], threads=nb.THREADS)
        done, total = 0.0, nb.GAME_S + nb.SHADERS_S
        while done < total:
            stands = 650 <= now[0] < 830
            done = min(total, done + (0.02 if stands else 1.0))
            now[0] += 1.0
            bar.at(done)
        self.assertLess(max(left / (now[0] - t) for t, left in said if left is not None and t < now[0] - 60), 1.4)

    def test_checks(self):
        p = nb.parts()

        def stops(out, parts=p):
            return [r[0] for r in nb.checks(parts, self.nup, out) if r[1] is False and r[0] != "disk"]
        self.assertEqual(stops(self.out), [])
        self.assertEqual(stops(os.path.join(self.top, "Spiel é")), ["folder"])
        self.assertEqual(stops(os.path.join(self.top, "x" * 90)), ["folder"])
        self.assertEqual(stops(self.out, dict(p, top=os.path.join(self.top, "é"))), ["place"])
        self.assertEqual(stops(self.out, dict(p, top=os.path.join(self.top, "x" * 100))), ["place"])
        os.remove(p["rust"])
        self.assertEqual(stops(self.out), ["files"])
        free, nb.free_gb = nb.free_gb, lambda folder: 12.0   # (12 GB free: too little for a first build, enough once its shaders are there)
        try:
            self.assertFalse(dict((r[0], r[1]) for r in nb.checks(p, self.nup, self.out))["disk"])
            nb.write_record(self.out, title={"crc32": "1"}, shaders={"title": "1"})
            self.assertTrue(dict((r[0], r[1]) for r in nb.checks(p, self.nup, self.out))["disk"])
        finally:
            nb.free_gb = free


if __name__ == "__main__":
    unittest.main()
