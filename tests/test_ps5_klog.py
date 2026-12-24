"""What the console's klog takes slowly holds no thread of the game (host/posix/ps5_platform.c, host/hos_thread.c; no game, no console).

klog takes about 11 KB a second. The reader of standard error gave it each line itself, and the log's writer put every line of
the log there: after a save was loaded the pipe was full, and the thread that submits the picture stood 4.6 s to print the
driver's report of every 10 s. Checked, with a klog of ten times that speed and a log of twice as much: the thread that prints the
report does not wait and the trail has its line at once; a klog that keeps up has every line in order; one that does not is told
how many it lacks; a line longer than the queue's is cut and the last lines are kept for a crash's report; the log's own
lines go to its file alone once it is open, to klog too with HOOKSHOT_PS5_KLOG=1.

python -I -B tests/test_ps5_klog.py [--platform <an older ps5_platform.c>: its "wait" case alone, which fails before the fix]"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--platform", type=Path)
    a = p.parse_args()
    platform = (a.platform or ROOT / "host/posix/ps5_platform.c").read_text(encoding="utf-8")
    log = (ROOT / "host/hos_thread.c").read_text(encoding="utf-8")
    fixture = (ROOT / "tests/ps5_klog_test.c").read_text(encoding="utf-8")
    fixture = fixture.replace('"../host/', '"%s/host/' % ROOT.as_posix())
    fixture = fixture.replace("/* ACTUAL_STDERR */", between(platform, "static FILE *err_klog;", "/* ---- the process ---- */"))
    fixture = fixture.replace("/* ACTUAL_LOG */", "#ifdef __PROSPERO__\n" + between(
        log, "FILE *hos_log_tee;\nint hos_log_klog;", "/* (longshot) and the writer waits a little after the line"))
    main_c = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    assert 'hos_log_klog = env_on("HOOKSHOT_PS5_KLOG");' in main_c, "nothing reads HOOKSHOT_PS5_KLOG"
    kinds = [("plain", []), ("tsan", ["-g", "-fsanitize=thread"]), ("asan", ["-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"])]
    # (the tail is read while its writer may write, as a crash's report does: not for the thread sanitizer)
    cases = {"plain": ["wait", "order", "left", "long", "log"], "tsan": ["wait", "order", "left"], "asan": ["order", "left", "long", "log"]}
    if a.platform:
        kinds, cases = kinds[:1], {"plain": ["wait"]}
    with tempfile.TemporaryDirectory(prefix="ps5-klog-") as tmp:
        source = Path(tmp) / "test.c"
        source.write_text(fixture, encoding="utf-8")
        for name, flags in kinds:
            exe = str(Path(tmp) / name)
            made = subprocess.run(["gcc", "-std=gnu11", "-D__PROSPERO__", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", *flags,
                                   str(source), "-pthread", "-o", exe], capture_output=True, text=True)
            if made.returncode and "san" in name and "cannot find" in made.stderr:
                print(f"({name}: no such sanitizer here: left out)")
                continue
            assert made.returncode == 0, made.stderr
            runs = [(c, subprocess.Popen([exe, c], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)) for c in cases[name]]
            for case, r in runs:
                out, err = r.communicate(timeout=120)
                assert r.returncode == 0, f"{name} {case}: {out}{err}"
                print(f"{name} {out.strip()}")
    print("ok")


if __name__ == "__main__":
    main()
