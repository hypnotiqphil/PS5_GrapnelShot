#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""(builder 0.2.7) What the builder update adds, with no game:

- the player's own settings (grapnel_settings): NAME=value sets or adds, -NAME leaves out, the last line of a name counts, the
  build's comments and order kept, a name the build sets twice kept once, lines not understood said; the file made with its
  notes once and never written over; laid over the settings file each send gives the console (grapnel_send, against
  tests/ftp_fake.py), its changes said in the send's log, read back by the send's check;
- "Get logs" (grapnel_send.fetch_logs): the data folder's own .txt/.json/.log files brought back and zipped, never the saves'
  folder, the image, the caches or a file over 64 MB; a console with none says so;
- the shader preparation that cannot serve this checkout (another shader stamp, none for this system) turns into the console's
  own preparation instead of stopping the build (Builder._prepare_tool_or_console), GRAPNEL_STRICT_PREPARE=1 stops as before;
  the window's prepare_why says "stamp" for it;
- build_info.json and the skip list's note at the title's lay-out, and the version.

    python -I -B tests/test_grapnel_builder_027.py
"""
import json
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "scripts", "grapnel-builder")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "nx2"))
os.environ["GRAPNEL_GAME_FILES_REFERENCE"] = os.path.join(ROOT, "tests", "no-such-reference.ref.xz")
import ftp_fake  # noqa: E402
import grapnel_core as core  # noqa: E402
import grapnel_send as gs  # noqa: E402
import grapnel_settings as st  # noqa: E402

RUN_ALL_MODULES = ["zstandard"]

BASE = "# the build's\nA=1\nB=2\n# a note\nC=3\nB=9\n"


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class Settings(unittest.TestCase):
    def test_merge(self):
        text, changes, bad = st.merge(BASE, "")
        self.assertEqual((text, changes, bad), (BASE, [], []), "nothing of the player's: the build's file as it is")
        mine = "# mine\nB=5\n-C\nD=new\nnot a setting\n  A = 1 \nE=x\nE=y\n-Z\n"
        text, changes, bad = st.merge(BASE, mine)
        lines = text.splitlines()
        self.assertEqual(lines[:4], ["# the build's", "A=1", "B=5", "# a note"], "order and comments kept, B set at its place")
        self.assertNotIn("C=3", lines, "-C leaves the build's line out")
        self.assertEqual(sum(l.startswith("B=") for l in lines), 1, "a name the build sets twice: once, the player's value")
        self.assertEqual(lines[-3:], [st.HEADER, "D=new", "E=y"], "new names added at the end, the last of a name counts")
        self.assertIn("B: 2 -> 5", changes)
        self.assertIn("C: left out", changes)
        self.assertIn("D: added (new)", changes)
        self.assertIn("Z: left out (the build has no such line)", changes)
        self.assertFalse(any(c.startswith("A:") for c in changes), "the same value: no change said")
        self.assertEqual(bad, ["not a setting"])
        again = st.merge(BASE, "-B\n")[0]
        self.assertNotIn("B=", again, "-B: every line of B out")

    def test_template_once(self):
        with tempfile.TemporaryDirectory() as out:
            p, made = st.ensure(out)
            self.assertTrue(made and os.path.isfile(p))
            self.assertEqual(st.parse(open(p, encoding="utf-8").read())[:2], ({}, set()), "the notes set nothing")
            with open(p, "w", encoding="utf-8") as f:
                f.write("X=1\n")
            self.assertEqual(st.ensure(out), (p, False))
            self.assertEqual(open(p, encoding="utf-8").read(), "X=1\n", "never written over")


class Console(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.jail = os.path.realpath(os.path.join(t, "console"))
        os.makedirs(os.path.join(self.jail, "data"))
        self.out = os.path.join(t, "out")
        title = os.path.join(self.out, "homebrew", "GRPN00001")
        write(os.path.join(title, "eboot.bin"), os.urandom(1 << 20))
        write(os.path.join(title, "sce_sys", "param.json"), b'{"titleId": "GRPN00001"}')
        write(os.path.join(self.out, "data", "grapnel", "hookshot_env.txt"), BASE.encode())
        write(os.path.join(self.out, "data", "grapnel", "build_info.json"), b'{"builder": "0.2.7"}\n')
        self.server = ftp_fake.Server(self.jail)
        self.port = self.server.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def console(self):
        return gs.Console("127.0.0.1", self.port, root=self.jail)

    def test_my_settings_sent(self):
        with open(st.path(self.out), "w", encoding="utf-8") as f:
            f.write("B=5\n-C\nHOS_OOT_CHEATS=1\n")
        c = self.console()
        try:
            log = []
            gs.send(c, self.out, log=log.append)
            sent = open(os.path.join(self.jail, "data", "grapnel", "hookshot_env.txt"), encoding="utf-8").read()
            self.assertIn("B=5", sent)
            self.assertNotIn("C=3", sent)
            self.assertTrue(sent.rstrip().endswith("HOS_OOT_CHEATS=1"))
            self.assertIn("send: my_settings.txt: B: 2 -> 5", log)
            self.assertIn("send: my_settings.txt: HOS_OOT_CHEATS: added (1)", log)
            self.assertEqual(open(os.path.join(self.out, "data", "grapnel", "hookshot_env.txt")).read(), BASE,
                             "the build's own file is left as it was")
            bad, _ = gs.verify(c, self.out)
            self.assertEqual(bad, [], "the check reads back the settings file as sent")
            self.assertTrue(os.path.isfile(os.path.join(self.jail, "data", "grapnel", "build_info.json")))
        finally:
            c.close()

    def test_logs(self):
        d = os.path.join(self.jail, "data", "grapnel")
        write(os.path.join(d, "hookshot_log.txt"), b"log now\n")
        write(os.path.join(d, "hookshot_log.1.txt"), b"log before\n")
        write(os.path.join(d, "hookshot_stages.txt"), b"stages\n")
        write(os.path.join(d, "build_info.json"), b"{}\n")
        write(os.path.join(d, "image.bin"), b"\0" * 1000)
        write(os.path.join(d, "game.nup"), b"NUP\x01")
        write(os.path.join(d, "user", "save", "notes.txt"), b"a save's")
        c = self.console()
        try:
            zpath, names = gs.fetch_logs(c, self.out, stamp="t1")
        finally:
            c.close()
        self.assertEqual(sorted(names), ["build_info.json", "hookshot_log.1.txt", "hookshot_log.txt", "hookshot_stages.txt"])
        self.assertEqual(zpath, os.path.join(self.out, "console-logs", "t1.zip"))
        with zipfile.ZipFile(zpath) as z:
            self.assertEqual(sorted(z.namelist()), sorted(names))
            self.assertEqual(z.read("hookshot_log.txt"), b"log now\n")
        for n in os.listdir(d):
            if n.endswith((".txt", ".json")):
                os.remove(os.path.join(d, n))
        c = self.console()
        try:
            with self.assertRaises(gs.SendError):
                gs.fetch_logs(c, self.out, stamp="t2")
        finally:
            c.close()


class Prepare(unittest.TestCase):
    def builder(self):
        b = core.Builder(core.Options(nup="", out="", toolchain=""))
        b.tool_notes = {}
        b.console_why = None
        return b

    def test_fallback(self):
        import translator_files
        with tempfile.TemporaryDirectory() as kit:
            b = self.builder()
            self.assertIsNone(b._prepare_tool_or_console({"prepare": kit}), "no prepare.json: the console prepares")
            self.assertEqual(b.console_why, "tool")
            if sys.platform.startswith("linux"):
                with open(os.path.join(kit, "prepare.json"), "w") as f:
                    json.dump({"name": "grapnel-prepare", "version": "0.4", "made": "x", "shader_stamp": "0" * 16,
                               "driver_build_id": core.CONSOLE_DRIVER_BUILD_ID, "system": "linux-x64", "files": {}}, f)
                b = self.builder()
                self.assertIsNone(b._prepare_tool_or_console({"prepare": kit}), "another shader stamp: the console prepares")
                self.assertEqual((b.console_why, b.prep_tool), ("stamp", None))
                os.environ["GRAPNEL_STRICT_PREPARE"] = "1"
                try:
                    with self.assertRaises(core.BuildError) as e:
                        self.builder()._prepare_tool_or_console({"prepare": kit})
                    self.assertEqual(e.exception.code, "prepare-stale")
                finally:
                    del os.environ["GRAPNEL_STRICT_PREPARE"]
                # (the window's prepare_why, run without Tk: this PC may have no tkinter)
                gui = open(os.path.join(HERE, "grapnel_gui.py"), encoding="utf-8").read()
                code = gui[gui.index("def prepare_why(toolchain):"):gui.index("\ndef this_cpu():")]
                ns = {"os": os, "json": json, "sys": sys, "WINDOWS": False, "ROOT": ROOT, "NX2_DIR": os.path.join(ROOT, "nx2")}
                exec(code, ns)

                class grapnel_gui:
                    prepare_why = staticmethod(ns["prepare_why"])
                self.assertEqual(grapnel_gui.prepare_why(os.path.dirname(kit) + "/no-such"), "tool")
                os.makedirs(os.path.join(kit, "t", "prepare"))
                info = {"system": "linux-x64", "shader_stamp": "0" * 16}
                with open(os.path.join(kit, "t", "prepare", "prepare.json"), "w") as f:
                    json.dump(info, f)
                self.assertEqual(grapnel_gui.prepare_why(os.path.join(kit, "t")), "stamp")
                info["shader_stamp"] = translator_files.stamp(os.path.join(ROOT, "gpu", "vk"))
                with open(os.path.join(kit, "t", "prepare", "prepare.json"), "w") as f:
                    json.dump(info, f)
                self.assertIsNone(grapnel_gui.prepare_why(os.path.join(kit, "t")))
        self.assertEqual(core.PREPARE_FALLBACK_CODES, {"prepare-stale": "stamp", "prepare-tool": "tool", "prepare-platform": "tool"})

    def test_lay_out_and_version(self):
        src = open(os.path.join(HERE, "grapnel_core.py"), encoding="utf-8").read()
        self.assertEqual(core.VERSION, "0.2.7")
        lay = src[src.index("    def _lay_out(self):"):src.index("    # ---- 5. the button icons ----")]
        for need in ('"eboot_sha256": sha256(os.path.join(title, "eboot.bin"))', '"build_info.json"', "grapnel_settings.ensure(out)",
                     "the skip list leaves out %d of the game's shaders"):
            self.assertIn(need, lay)
        check = src[src.index("    def check(self):"):src.index("    def _prepare_tool_or_console(self, t):")]
        self.assertIn("info = self._prepare_tool_or_console(t)", check)
        self.assertNotIn("self.prep_tool, info = prepare_tool(t)", check)


if __name__ == "__main__":
    unittest.main()
