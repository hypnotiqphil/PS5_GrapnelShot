#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sending Grapnel Shot Next to a console (scripts/grapnel-next/send_next.py, as the package's window uses it), against tests/ftp_fake.py: ftpsrv's ways
on a folder of this PC. The fake console has another title, Grapnel Shot and its data beside Next's: never written, read or listed.

  - a first send: every file there whole, eboot.bin last, the package's settings in hookshot_env.txt, the game file sent;
  - a send over an install that was played: the saves copied to the PC first and left as they are, the shader files the console has added to
    kept (the same preparation), or replaced (another one), files the title no longer has removed;
  - an interrupted send goes on, and what arrived is not sent again; after a send from another PC, all is sent again;
  - the settings: a value the player changed and a line of their own stay, the rest follows the package;
  - a console whose disk stands still for a while is waited for;
  - a name outside Next's folders is refused.

    python3 tests/test_next_send.py
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts", "grapnel-next"), os.path.dirname(os.path.abspath(__file__))]
import ftp_fake  # noqa: E402
import send_next as sn  # noqa: E402

SETTINGS = "# Next's\nA=1\nB=2\n\n# more\nC=3\n"
DB = "radv-shader-cache/mesa_shader_cache_db/part0/mesa_cache.db"


def read(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


def write(data, *p):
    p = os.path.join(*p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


class Send(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = os.path.realpath(self.tmp.name)
        self.jail, self.out, self.state = (os.path.join(self.top, n) for n in ("console", "out", os.path.join("out", "ps5")))
        # the console: its folders, another title, Grapnel Shot with its data
        self.others = {"data/homebrew/GRPN00001/eboot.bin": b"theirs", "data/grapnel/game.nup": b"their game", "data/grapnel/user/save/a": b"their save",
                       "data/homebrew/ABCD12345/eboot.bin": b"another", "data/hookshot/x": b"x"}
        for rel, d in self.others.items():
            write(d, self.jail, rel)
        # a build
        t, d = os.path.join(self.out, "GRPN00002"), os.path.join(self.out, "data")
        write(os.urandom(3 << 20), t, "eboot.bin")
        write(b"{}", t, "sce_sys", "param.json")
        write(b"prx", t, "sce_module", "libc.prx")
        for n in ("image.bin", "hookshot_programs.bin", "hookshot_programs.idx", "hookshot_pipelines.bin", "texts/usen.zs", DB):
            write(os.urandom(200000), d, *n.split("/"))
        write(b"{\"stamp\": 1}\n", d, sn.PREPARED)
        write(SETTINGS.encode(), d, sn.ENV_FILE)
        self.nup = os.path.join(self.top, "game.nup")
        write(os.urandom(2 << 20), self.nup)
        self.server = ftp_fake.Server(self.jail)
        self.port = self.server.start()
        self.said, self.settings = [], SETTINGS
        sn.Progress.hook = lambda *a: None

    def tearDown(self):
        sn.Progress.hook = None
        for rel, d in self.others.items():
            self.assertEqual(read(self.jail, rel), d, rel)
        named = [line for line in self.server.log if any(n in line.replace("\\", "/") + "/" for n in ("GRPN00001/", "data/grapnel/", "data/hookshot/", "ABCD12345"))]
        self.assertEqual(named, [], "another title's folder was named to the console")
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def go(self, place=sn.INTERNAL, cut=None):
        c = sn.Console("127.0.0.1", self.port, root=self.jail)
        try:
            p = sn.plan(c, self.out, place, self.nup, None, settings=self.settings, sent=sn.last_settings(self.state, "ps5"))
            sn.backup_saves(c, self.state, p["saves"], self.said.append)
            self.server.log.clear()
            self.server.cut_after = cut
            sent = sn.send(c, self.out, self.state, "ps5", p, self.said.append)
            self.assertEqual(sn.verify(c, self.out, p, sent)[0], [])
            return [line.split("console", 1)[1].replace("\\", "/") for line in self.server.log if line.startswith("STOR ")]
        finally:
            c.close()

    def there(self, rel):
        return read(self.jail, *rel.split("/"))

    def here(self, rel):
        return read(self.out, *rel.split("/"))

    def test_first_send(self):
        stored = self.go()
        self.assertEqual(stored[-1], "/data/homebrew/GRPN00002/eboot.bin")
        self.assertEqual(self.there("data/homebrew/GRPN00002/eboot.bin"), self.here("GRPN00002/eboot.bin"))
        for n in ("image.bin", "texts/usen.zs", DB, sn.PREPARED):
            self.assertEqual(self.there("data/grapnel-next/" + n), self.here("data/" + n))
        self.assertEqual(self.there("data/grapnel-next/game.nup"), read(self.nup))
        env = sn.settings_of(self.there("data/grapnel-next/hookshot_env.txt").decode())
        self.assertEqual({k: env.get(k) for k in "ABC"}, {"A": "1", "B": "2", "C": "3"})
        self.assertEqual(self.go(), [], "a second send of the same build sends nothing")

    def played(self):
        """The console after an evening: saves, and more in its shader files"""
        write(b"my save", self.jail, "data", "grapnel-next", "user", "save", "0001", "game_data.sav")
        for n in ("hookshot_programs.bin", DB):
            write(self.there("data/grapnel-next/" + n) + b"what the console added", self.jail, "data", "grapnel-next", *n.split("/"))
        write(b"new", self.jail, "data", "grapnel-next", "radv-shader-cache", "mesa_shader_cache_db", "part1", "mesa_cache.db")

    def test_over_a_played_one(self):
        self.go()
        self.played()
        write(os.urandom(3 << 20), self.out, "GRPN00002", "eboot.bin")       # (a new version of the title, the same shaders)
        write(b"old", self.jail, "data", "homebrew", "GRPN00002", "old.bin")
        stored = self.go()
        self.assertEqual(stored, ["/data/homebrew/GRPN00002/eboot.bin"])
        for n in ("hookshot_programs.bin", DB):
            self.assertTrue(self.there("data/grapnel-next/" + n).endswith(b"what the console added"), n)
        self.assertEqual(self.there("data/grapnel-next/user/save/0001/game_data.sav"), b"my save")
        self.assertFalse(os.path.exists(os.path.join(self.jail, "data", "homebrew", "GRPN00002", "old.bin")))
        copies = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(self.state, "console-saves")) for f in fs]
        self.assertEqual([read(p) for p in copies], [b"my save"])
        # the same shaders made again on the PC, a little larger: the console keeps its own. Its file started over: it gets the PC's
        mine = self.here("data/hookshot_programs.bin")
        write(mine + bytes(len(mine) // 20), self.out, "data", "hookshot_programs.bin")
        write(mine, self.jail, "data", "grapnel-next", "hookshot_programs.bin")
        self.assertEqual(self.go(), [])
        write(mine[:1000], self.jail, "data", "grapnel-next", "hookshot_programs.bin")
        self.assertIn("/data/grapnel-next/hookshot_programs.bin", self.go())
        self.assertEqual(self.there("data/grapnel-next/hookshot_programs.bin"), self.here("data/hookshot_programs.bin"))
        # other shaders: the console's are replaced, and the list of what they are comes after all of them
        write(b"{\"stamp\": 2}\n", self.out, "data", sn.PREPARED)
        write(os.urandom(200000), self.out, "data", "hookshot_programs.bin")
        stored = self.go()
        self.assertEqual(self.there("data/grapnel-next/hookshot_programs.bin"), self.here("data/hookshot_programs.bin"))
        self.assertEqual(self.there("data/grapnel-next/" + DB), self.here("data/" + DB))
        self.assertEqual(stored[-1], "/data/grapnel-next/" + sn.PREPARED)
        self.assertEqual(self.there("data/grapnel-next/user/save/0001/game_data.sav"), b"my save")

    def test_interrupted(self):
        with self.assertRaises((OSError, EOFError, sn.ftplib.Error)):
            self.go(cut=100000)
        first = sn.Journal(self.state, "ps5").files
        self.assertTrue(any(v.get("begun") for v in first.values()))
        whole = {k for k, v in first.items() if not v.get("begun")}
        stored = self.go()
        self.assertFalse(whole & set(stored), "a file that had arrived was sent again")
        self.assertEqual(self.there("data/homebrew/GRPN00002/eboot.bin"), self.here("GRPN00002/eboot.bin"))

    def test_a_slow_disk(self):
        """The console says nothing for a while after an upload: waited for, longer than for anything else; and one that is gone is told in words"""
        c, patience = sn.Console("127.0.0.1", self.port, root=self.jail, timeout=0.5), sn.PATIENCE
        c.mkdirs("/data/grapnel-next")
        self.server.slow_disk = 1.2
        c.upload(self.nup, "/data/grapnel-next/a")
        self.assertEqual(self.there("data/grapnel-next/a"), read(self.nup))
        self.assertEqual((c.ftp.timeout, c.ftp.sock.gettimeout()), (0.5, 0.5))
        sn.PATIENCE = 0.5
        try:
            with self.assertRaises(TimeoutError) as e:
                c.upload(self.nup, "/data/grapnel-next/b")
        finally:
            sn.PATIENCE, self.server.slow_disk = patience, 0
        self.assertIn("stopped answering", sn.in_words(e.exception))
        self.assertEqual(sn.in_words(sn.SendError("no room")), "no room")

    def test_two_pcs(self):
        """Another PC's send in between: a file of the same size need not be this PC's any more"""
        self.go()
        first, mine = self.state, self.here("GRPN00002/eboot.bin")
        self.state = os.path.join(self.top, "other PC")   # (a journal of its own)
        write(os.urandom(len(mine)), self.out, "GRPN00002", "eboot.bin")
        write(b"other text", self.out, "data", "texts", "usen.zs")
        self.assertGreater(len(self.go()), 5, "a PC that never sent there knows nothing of what is there")
        self.assertEqual(self.go(), [])
        theirs, self.state = self.state, first
        write(mine, self.out, "GRPN00002", "eboot.bin")
        self.assertIn("/data/homebrew/GRPN00002/eboot.bin", self.go())
        self.assertEqual(self.there("data/homebrew/GRPN00002/eboot.bin"), mine)
        self.assertTrue(any("another PC" in s for s in self.said))
        self.said.clear()
        self.assertEqual(self.go(), [])
        self.assertEqual(self.said[-1].split(";")[1], " 0.00 GB to send")
        self.assertNotEqual(sn.Journal(first, "ps5").id, sn.Journal(theirs, "ps5").id)

    def test_extension_disk(self):
        os.makedirs(os.path.join(self.jail, "mnt", "ext1", "homebrew"))
        c = sn.Console("127.0.0.1", self.port, root=self.jail)
        disks = sn.volumes(c)
        self.assertEqual((disks, sn.title_places(c, disks)), (["/mnt/ext1"], []))
        c.close()
        self.go("/mnt/ext1")
        self.assertEqual(self.there("mnt/ext1/grapnel-next/game.nup"), read(self.nup))
        self.assertIn("HOOKSHOT_PS5_NUP=/mnt/ext1/grapnel-next/game.nup", self.there("data/grapnel-next/hookshot_env.txt").decode())
        c = sn.Console("127.0.0.1", self.port, root=self.jail)
        self.assertEqual(sn.title_places(c, disks), ["/mnt/ext1"])
        c.close()

    def test_settings(self):
        new = "# Next's\nA=5\nB=2\nD=4\n"
        self.assertEqual(sn.merged_env(None, new, None), new)
        self.assertEqual(sn.merged_env(SETTINGS, new, SETTINGS), new)                                   # (none changed there: the package's)
        got = sn.settings_of(sn.merged_env(SETTINGS.replace("B=2", "B=9") + "MINE=1\n", new, SETTINGS))
        self.assertEqual(got, {"A": "5", "B": "9", "D": "4", "MINE": "1"})
        got = sn.settings_of(sn.merged_env(SETTINGS, new, None))                                        # (what was sent is not known: theirs stay)
        self.assertEqual(got, {"A": "1", "B": "2", "D": "4", "C": "3"})

    def test_own_settings_stay(self):
        """What the player set stays through every later send, and what they did not set follows each package"""
        env = lambda: sn.settings_of(self.there("data/grapnel-next/hookshot_env.txt").decode())
        write((SETTINGS.replace("B=2", "B=9") + "MINE=1\n").encode(), self.jail, "data", "grapnel-next", sn.ENV_FILE)
        self.go()                                                                 # (a PS5 this PC never sent to: all there is theirs)
        self.assertEqual(env(), {"A": "1", "B": "9", "C": "3", "MINE": "1"})
        for a in ("5", "6", "6"):
            self.settings = "# Next's\nA=%s\nB=2\nC=3\nD=4\n" % a
            write(os.urandom(3 << 20), self.out, "GRPN00002", "eboot.bin")
            self.go()
            self.assertEqual(env(), {"A": a, "B": "9", "C": "3", "D": "4", "MINE": "1"})
        write(self.there("data/grapnel-next/hookshot_env.txt").replace(b"C=3", b"C=8"), self.jail, "data", "grapnel-next", sn.ENV_FILE)
        self.go()                                                                 # (a choice made after a send)
        self.go()
        self.assertEqual(env(), {"A": "6", "B": "9", "C": "8", "D": "4", "MINE": "1"})

    def test_refusals(self):
        c = sn.Console("127.0.0.1", self.port, root=self.jail)
        for p in ("/data/grapnel/user", "/data/homebrew/GRPN00001", "/mnt/ext1/grapnel", "/data/hookshot"):
            with self.assertRaises(sn.SendError):
                c.tree(p)
        for p in ("/data/x", "/data/homebrew/ABCD12345/eboot.bin", "/data/grapnel-next/../grapnel/x", "/user/app/x"):
            with self.assertRaises(sn.SendError):
                c.delete(p)
        c.close()


if __name__ == "__main__":
    unittest.main()
