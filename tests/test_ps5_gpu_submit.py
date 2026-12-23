"""The driver's submits and suspend points made by a thread of their own on the console (host/posix/ps5_gpu_submit.c; no game,
no console): with stand-ins for the system's two calls, every submission is made once, in the order each caller handed them
over, by the one thread; no run of more than four goes without a suspend point and the last has one; a full ring holds the
caller; a refused submit is told at the next one; HOOKSHOT_PS5_SUBMIT_THREAD=0 gives the driver's calls back. And that the
console's build has the file and wraps the two calls."""
import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build_has_it():
    link = (ROOT / "builder/crates/build-compile/src/ps5.rs").read_text(encoding="utf-8")
    names = re.search(r"pub const POSIX_SOURCES: \[&str; (\d+)\] = \[(.*?)\];", link, re.S)
    listed = re.findall(r'"([\w.]+)"', names[2])
    assert int(names[1]) == len(listed) and "ps5_gpu_submit.c" in listed, "the console's build does not compile ps5_gpu_submit.c"
    wraps = re.search(r"const GPU_SUBMIT_WRAPS: \[&str; 2\] = \[(.*?)\];", link, re.S)
    assert re.findall(r'"(\w+)"', wraps[1]) == ["sceAgcDriverSubmitDcb", "sceAgcSuspendPoint"]
    assert "args.extend(GPU_SUBMIT_WRAPS.iter()" in link, "the two calls are not wrapped at the link"
    source = (ROOT / "host/posix/ps5_gpu_submit.c").read_text(encoding="utf-8")
    for n in ("sceAgcDriverSubmitDcb", "sceAgcSuspendPoint"):
        assert f"__wrap_{n}(" in source and f"__real_{n}(" in source


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    build_has_it()
    kinds = [("plain", []), ("tsan", ["-g", "-fsanitize=thread"]), ("asan", ["-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"])]
    cases = [("off", {"HOOKSHOT_PS5_SUBMIT_THREAD": "0"}), ("one", {}), ("order", {}), ("room", {}), ("refused", {})]
    with tempfile.TemporaryDirectory(prefix="ps5-gpu-submit-") as tmp:
        for name, flags in kinds:
            exe = str(Path(tmp) / name)
            made = subprocess.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", *flags,
                                   str(ROOT / "tests/ps5_gpu_submit_test.c"), "-pthread", "-o", exe], capture_output=True, text=True)
            if made.returncode and "san" in name and "cannot find" in made.stderr:
                print(f"({name}: no such sanitizer here: left out)")
                continue
            assert made.returncode == 0, made.stderr
            for case, env in cases:
                r = subprocess.run([exe, case], env={**os.environ, "HOOKSHOT_PS5_SUBMIT_THREAD": "", **env}, capture_output=True,
                                   text=True, timeout=120)
                assert r.returncode == 0, f"{name} {case}: {r.stdout}{r.stderr}"
                print(f"{name} {r.stdout.strip().splitlines()[-1]}")
    print("ok")


if __name__ == "__main__":
    main()
