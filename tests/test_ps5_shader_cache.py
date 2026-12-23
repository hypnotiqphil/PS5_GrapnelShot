"""The driver's shader cache on the console (host/posix/ps5_shader_cache.c; no game, no console): what the driver puts in it is written
later by a thread of its own, one entry at a time and in calm moments, found meanwhile, and a look never waits for a write. Against a
stand-in for Mesa's cache whose writes take as long as the console's disk does (ps5_shader_cache_fake*.c). And that the link wraps
what the file wraps: entering Hyrule Field the castle was missing for 25 s while the threads that make pipelines waited there."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "gcc"]   # (tests/run_all.py reads it)
ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "host/posix/ps5_shader_cache.c"


def wrapped():
    text = FILE.read_text(encoding="utf-8")
    ours = set(re.findall(r"^\w[\w *]*?\b__wrap_(\w+)\(", text, re.M))
    link = (ROOT / "builder/crates/build-compile/src/ps5.rs").read_text(encoding="utf-8")
    names = re.search(r"const SHADER_CACHE_WRAPS: \[&str; (\d+)\] = \[(.*?)\];", link, re.S)
    named = re.findall(r'"(\w+)"', names[2])
    assert int(names[1]) == len(named) and set(named) == ours, f"the link wraps {sorted(named)}, the file {sorted(ours)}"
    return named


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    a = p.parse_args()
    wraps = ["-Wl," + ",".join(f"--wrap={n}" for n in wrapped())]
    with tempfile.TemporaryDirectory(prefix="ps5-shader-cache-") as tmp:
        d = Path(tmp)
        jobs = []
        for name, flags, runs in (("plain", ["-O1", "-Werror"], ("later", "at-once", "many")),
                                  ("tsan", ["-O1", "-g", "-fsanitize=thread"], ("many",))):
            made = subprocess.run([a.cc, "-std=gnu11", "-Wall", "-Wextra", *flags, "-DHOOKSHOT_PS5_HOST_MODEL=1", "-DLATER_MOST=((uint64_t)60000)",
                                   "-DTEST_MANY=160", "-I", str(ROOT / "host/posix"), "-I", str(ROOT / "tests"), str(FILE), str(FILE.with_name("ps5_shader_index.c")),
                                   *(str(ROOT / "tests" / f"ps5_shader_cache_{n}.c") for n in ("test", "fake", "fake_multipart")),
                                   *wraps, "-pthread", "-o", str(d / name)], capture_output=True, text=True)
            if made.returncode and name == "tsan" and "tsan" in made.stderr:
                print("(no thread sanitizer here: left out)")
                continue
            assert made.returncode == 0, made.stderr
            for r in runs:
                env = {"HOOKSHOT_PS5_CACHE_LATER": "0"} if r == "at-once" else {}
                jobs.append((name, r, subprocess.Popen([str(d / name), r], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
        bad = 0
        for name, r, j in jobs:   # (side by side: most of it is waiting)
            out = j.communicate(timeout=60)[0]
            print(f"--- {name} {r}: exit {j.returncode}\n{out}", end="")
            bad += j.returncode != 0
        assert not bad


if __name__ == "__main__":
    main()
