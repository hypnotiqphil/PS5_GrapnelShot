"""The small list of the driver's shader cache on the console (host/posix/ps5_shader_index.c; no game, no console), over files this test writes
the way Mesa's mesa_cache_db.c does: every entry is found by its whole key, one whose key was cut after 20 bytes (the build 82873453 wrote such)
does not stand in the right one's place, what is written is in Mesa's format (read back here by itself), records that say nothing are passed
over, a part that is not as expected is left to Mesa, and looks from four threads stand beside a write (thread sanitizer)."""
import argparse
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "gcc"]   # (tests/run_all.py reads it)
ROOT = Path(__file__).resolve().parent.parent
M = (1 << 64) - 1
HEAD = struct.Struct("<8sIQ")
RECORD = struct.Struct("<QIQQ")
BEFORE = struct.Struct("<32sII")


def mix(x):
    x &= M
    x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9 & M
    x = (x ^ x >> 27) * 0x94D049BB133111EB & M
    return x ^ x >> 31


def entry(i):   # (the .c's)
    return b"".join(struct.pack("<Q", mix(i * 4 + k + 1)) for k in range(4)), bytes((i * 31 + k) & 255 for k in range(1 + mix(i + 77) % 900))


def crc(b):
    return zlib.crc32(b) ^ 0xFFFFFFFF


class Part:
    def __init__(self, folder, uuid=0x1234567890ABCDEF, other=None, version=1):
        self.folder = Path(folder)
        self.folder.mkdir()
        self.data = bytearray(HEAD.pack(b"MESA_DB\0", version, uuid))
        self.list = bytearray(HEAD.pack(b"MESA_DB\0", version, uuid if other is None else other))

    def add(self, key, b, record=True, damage=False):
        if record:
            self.list += RECORD.pack(struct.unpack("<Q", key[:8])[0], len(b), 5, len(self.data))
        self.data += BEFORE.pack(key, crc(b), len(b)) + (bytes([b[0] ^ 255]) + b[1:] if damage else b)

    def write(self):
        (self.folder / "mesa_cache.db").write_bytes(self.data)
        (self.folder / "mesa_cache.idx").write_bytes(self.list)
        return self

    def read_back(self):
        """What Mesa would load: every record whole and pointing at an entry of its hash and size with the right CRC32. {key: its last bytes}"""
        data, records = (self.folder / "mesa_cache.db").read_bytes(), (self.folder / "mesa_cache.idx").read_bytes()
        assert (len(records) - HEAD.size) % RECORD.size == 0, "the index ends inside a record"
        found = {}
        for at in range(HEAD.size, len(records), RECORD.size):
            h, size, when, where = RECORD.unpack_from(records, at)
            key, c, n = BEFORE.unpack_from(data, where)
            b = data[where + BEFORE.size:where + BEFORE.size + n]
            assert h and size == n == len(b) and struct.unpack("<Q", key[:8])[0] == h and crc(b) == c and when, "a record Mesa would not take"
            found[key] = b
        return found


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="ps5-shader-index-") as tmp:
        d = Path(tmp)
        made = [(n, subprocess.Popen([a.cc, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=" + f, "-DHOOKSHOT_PS5_HOST_MODEL=1",
                                      "-I", str(ROOT / "host/posix"), str(ROOT / "host/posix/ps5_shader_index.c"), str(ROOT / "tests/ps5_shader_index_test.c"),
                                      "-pthread", "-o", str(d / n)])) for n, f in (("addr", "address,undefined"), ("tsan", "thread"))]
        assert all(m.wait(120) == 0 for _, m in made), "not compiled"

        def run(which, part, *args, ok=0, env=None):
            r = subprocess.run([str(d / which), str(part.folder), *map(str, args)], capture_output=True, text=True, timeout=60, env=env)
            print(f"{part.folder.name:10} {' '.join(map(str, args)):18} {r.stdout.strip()}")
            assert r.returncode == ok, (r.returncode, r.stdout, r.stderr[-3000:])

        # as Mesa wrote it, 9,000 entries; then 200 more, written here
        one = Part(d / "plain")
        for i in range(9000):
            one.add(*entry(i))
        run("addr", one.write(), "read", 9000)
        run("addr", one, "write", 9000, 9200)
        run("addr", one, "read", 9200)
        back = one.read_back()
        assert len(back) == 9200 and all(back[k] == b for k, b in map(entry, range(9200)))

        # what the build 82873453 left: the right hash, the key cut after 20 bytes. Not the entry, and not in the right one's way
        cut = Part(d / "cut")
        for i in range(500):
            k, b = entry(i)
            cut.add(k if i < 300 else k[:20] + bytes(4) + b[:8].ljust(8, b"\0"), b)
        run("addr", cut.write(), "write", 300, 500)
        run("addr", cut, "read", 500)
        back = cut.read_back()
        assert all(back[k] == b for k, b in map(entry, range(500)))

        # damaged bytes: written again, and the newest counts. A record of nothing, one past the data and half a one at the end: passed over
        bad = Part(d / "damaged")
        for i in range(400):
            bad.add(*entry(i), damage=i >= 390)
        bad.list += RECORD.pack(0, 0, 0, 0) + RECORD.pack(99, 10, 1, 1 << 30) + b"\x07" * 11
        run("addr", bad.write(), "read", 390)
        run("addr", bad, "write", 390, 400)
        run("addr", bad, "read", 400)
        assert ((bad.folder / "mesa_cache.idx").stat().st_size - HEAD.size) % RECORD.size == 0

        run("addr", Part(d / "empty").write(), "write", 0, 100)
        many = Part(d / "many")
        for i in range(1000):
            many.add(*entry(i))
        run("tsan", many.write(), "many")

        # left to Mesa
        run("addr", Part(d / "two-uuids", other=5).write(), "stays")
        run("addr", Part(d / "version-2", version=2).write(), "stays")
        run("addr", Part(d / "no-files"), "stays")
        run("addr", one, "stays", env={"HOOKSHOT_PS5_CACHE_LIST": "0"})
    print("ps5_shader_index: ok")


if __name__ == "__main__":
    main()
