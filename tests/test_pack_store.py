"""(ps5, Grapnel Shot Next) The memory of its own that the packed SPIR-V has on the console, gpu/vk/pack_store.h, by itself with the address and
the thread sanitizer: pack_store_test.cpp says what is looked at. That the packings go there and come back is test_lazy_modules.py's."""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="pack-store-") as d:
        both = []
        for name in ("address,undefined", "thread"):
            exe = Path(d) / name.split(",")[0]
            both.append((name, exe, subprocess.Popen([a.cxx, "-std=c++20", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=" + name, "-pthread",
                                                      "-I", str(ROOT), str(ROOT / "tests/pack_store_test.cpp"), "-o", str(exe)])))
        for name, exe, made in both:
            if made.wait(120):
                raise SystemExit("pack_store: not compiled")
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=100)
            print(name + ": " + r.stdout.strip().replace("\n", "\n    ") + r.stderr[-1500:])
            if r.returncode or not r.stdout.endswith("\n0 failures\n"):
                raise SystemExit("pack_store: FAILED")
    print("pack_store: ok")


if __name__ == "__main__":
    main()
