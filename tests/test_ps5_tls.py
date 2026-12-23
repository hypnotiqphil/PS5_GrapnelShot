"""A thread's own variables on the console (host/posix/ps5_tls.c; no game, no console): this PC's thread_locals emulated as the console's
build has them, found by the thread pointer. What they hold is what compiler-rt's way gives: initial values, one's own, new ones after the
destructors, none of a dead thread's; with every slot taken, with more variables than a table holds, and while the switch is turned. And
that the console's build has the file and the calls it needs. `cost` says what a lookup takes both ways."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLANG = ROOT / "tools/llvm/bin/clang"   # (the build's own: gcc has no -femulated-tls)


def build_has_it():
    link = (ROOT / "builder/crates/build-compile/src/ps5.rs").read_text(encoding="utf-8")
    names = re.search(r"pub const POSIX_SOURCES: \[&str; (\d+)\] = \[(.*?)\];", link, re.S)
    listed = re.findall(r'"([\w.]+)"', names[2])
    assert int(names[1]) == len(listed) and "ps5_tls.c" in listed, "the console's build does not compile ps5_tls.c"
    # (the kit's recipe wraps pthread_create for its own threads.o: a second one here did not link, 22/12/2026)
    assert "--wrap=pthread_create" not in link
    assert "__wrap_pthread" not in (ROOT / "host/posix/ps5_tls.c").read_text(encoding="utf-8").replace("tests/", "")
    entry = (ROOT / "host/posix/win32_posix.c").read_text(encoding="utf-8")
    entry = entry[entry.index("static void *thread_entry(void *p) {"):]
    assert 0 < entry.find("hos_ps5_tls_thread_starts();") < entry.index("self_thread = t;"), "a host thread's first act"
    main = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    probe, window, start = main.find("hos_ps5_tls_probe();"), main.find("= hos_ps5_guest_reserve("), main.find("hos_ps5_tls_start(")
    assert 0 < probe < window < start, "the probe first in main, the start after the settings"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default=str(CLANG) if CLANG.exists() else "clang")
    a = p.parse_args()
    build_has_it()
    wraps = "-Wl," + ",".join(f"--wrap={n}" for n in ("malloc", "calloc", "realloc", "free"))
    small = ["-DTLS_SLOTS=8"]
    clang, gcc = [a.cc, "-femulated-tls", "-fuse-ld=lld"], ["gcc", "-DBY_HAND"]
    kinds = [("plain", clang, [], [("values", {}), ("churn", {}), ("rounds", {}), ("rounds", {"LATE": "4"}), ("rounds", {"LATE": "6"}), ("left", {}), ("switch", {}),
                                 ("values", {"BEFORE": "1"}), ("churn", {"BEFORE": "1"}), *[(r, {"BY_SELF": "1", **e}) for r, e in
                                 (("values", {}), ("churn", {}), ("rounds", {"LATE": "6"}), ("left", {}), ("switch", {}))]]),
             ("small", clang, [*small, "-DTLS_VARS=8"], [("values", {"WANT_NO_SLOT": "1"}), ("churn", {}), ("rounds", {}), ("rounds", {"LATE": "6"}), ("switch", {}), ("churn", {"BY_SELF": "1"})]),
             ("tsan", gcc, ["-g", "-fsanitize=thread"], [("values", {}), ("churn", {}), ("rounds", {"LATE": "2"}), ("switch", {}),
                                                         ("churn", {"BY_SELF": "1"}), ("switch", {"BY_SELF": "1"})]),
             ("tsan small", gcc, [*small, "-DTLS_VARS=8", "-g", "-fsanitize=thread"], [("churn", {}), ("switch", {})]),
             ("asan", gcc, ["-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"], [("values", {}), ("churn", {}), ("rounds", {}), ("left", {}), ("switch", {}), ("churn", {"BY_SELF": "1"}), ("left", {"BY_SELF": "1"})])]
    with tempfile.TemporaryDirectory(prefix="ps5-tls-") as tmp:
        made = []
        for name, cc, flags, runs in kinds:
            made.append((name, runs, subprocess.Popen(
                [*cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-variable", "-DPS5_TLS_TEST", *flags,
                 str(ROOT / "tests/ps5_tls_test.c"), wraps, "-pthread", "-o", str(Path(tmp) / name)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
        jobs = []
        for name, runs, c in made:
            said = c.communicate()[0]
            if c.returncode and "san" in name and "cannot find" in said:
                print(f"({name}: no such sanitizer here: left out)")
                continue
            assert c.returncode == 0, said
            jobs += [(name, r, env, subprocess.Popen([str(Path(tmp) / name), r], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for r, env in runs]
        bad = 0
        for name, r, env, j in jobs:
            out = j.communicate(timeout=100)[0]
            print(f"--- {name} {r} {' '.join(f'{k}={v}' for k, v in env.items())}: exit {j.returncode}\n{out}", end="")
            bad += j.returncode != 0
        for env in ({}, {"BY_SELF": "1"}):   # (alone: they are measurements)
            out = subprocess.run([str(Path(tmp) / "plain"), "cost"], env=env, capture_output=True, text=True, timeout=60)
            print(f"--- cost {env}: exit {out.returncode}\n{out.stdout}{out.stderr}", end="")
            bad += out.returncode != 0
        assert not bad


if __name__ == "__main__":
    main()
