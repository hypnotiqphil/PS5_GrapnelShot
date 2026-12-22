"""The console's packed shader modules (gpu/vk/vk_progcache.cpp, "Lazy shader modules", lot 87, from Longshot Oberon): a stage read
from the program cache keeps its SPIR-V packed behind a stand-in, and a pipeline build makes the driver's module for the call.

Before them a program read kept its whole SPIR-V in the driver's heap for the session: 5,539 programs read in half an hour of play
on the console, and that heap 1.1 GB bigger at its end. eeab8114 left the code in the tree and everything that called it out: nothing
was packed. And the tree before it packed the stages without ever putting the wrappers in place, which hands the driver stand-ins.

Checked: the section cut from the source on a stand-in driver that stops at a handle it did not make (lazy_modules_test.cpp), with
the renderer's own zstd: nothing packed before the install, off with RX_VK_LAZY_MODULES=0 and on a PC, on with =1 and in a run that
prepares the console's driver cache; and that the source calls the install once the driver's functions are loaded, the report, and
gives the stages their modules through it. No game or GPU is needed.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from srccut import between, block   # noqa: E402


def need(ok, why):
    if not ok:
        raise SystemExit("FAIL: " + why)


def check_source(cache):
    main = (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    need(main.count("lazy_modules_install();") == 1, "vk_main.cpp does not put the packed modules' functions in place, once")
    after = main[main.index("load_device(dev.device);"):main.index("lazy_modules_install();")]
    need(after.count(";") == 1, "vk_main.cpp: something runs between load_device and lazy_modules_install: it could keep the driver's own functions")
    need("if (frame_no % 600 == 0)" in texture[:texture.index("lazy_modules_report();")], "vk_texture.cpp does not report the packed modules")
    read = block(cache, "void program_cache_read(FILE* in")
    need("st.module = stage_module(st, spirv, key);" in read, "a program read from the cache does not keep its code packed")
    remake = block(cache, "bool program_cache_complete_graphics(")
    need("made[i] = stage_module(holder, spirv, prog.key);" in remake and
         "p.stages[i].packed = std::move(packs[i]), p.stages[i].module = made[i];" in remake,
         "a program's modules made again are not packed, or their packing is not the stage's")
    # (the driver is asked for a compute module's identifier: a stand-in there is a crash)
    whole = block(cache, "bool complete_from(")
    need("st.module = make_module(spirv, p.key, busy);" in whole and "stage_module(" not in whole and
         cache.count("module_id_learned(") == 1, "a module whose identifier the driver is asked for may be a stand-in")
    for name in ("size_t program_cache_drop_loaded(", "size_t program_cache_drop_modules("):
        body = block(cache, name)
        need("stage_module_drop(" in body and "vkDestroyShaderModule(" not in body, name + ") lets a module go and keeps its packing")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    args = ap.parse_args()
    cache = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    check_source(cache)
    lazy = between(cache, "struct PackedSpirv {", "// ---- (ps5, lot 87) end of the lazy shader modules ----")
    grace = "constexpr std::chrono::seconds kPackedGrace{10};"
    need(lazy.count(grace) == 1, "the packings' grace is not where this check shortens it")
    zbic = ROOT / "third_party/zbic"
    with tempfile.TemporaryDirectory(prefix="lazy-modules-") as tmp:
        folder = Path(tmp).resolve()
        (folder / "lazy_modules.inc").write_text(lazy.replace(grace, grace.replace("{10}", "{1}")), encoding="utf-8")
        exe, zstd = folder / "lazy-modules.exe", folder / "zstd.o"
        subprocess.run([args.cxx, "-x", "c", "-O1", "-I" + str(zbic), "-c", str(zbic / "zstd.c"), "-o", str(zstd)], check=True, cwd=folder)
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                        "-pthread", "-I" + str(folder), "-I" + str(zbic), str(ROOT / "tests/lazy_modules_test.cpp"), str(zstd), "-o", str(exe)],
                       check=True, cwd=folder)
        keep = {k: v for k, v in os.environ.items() if not k.startswith("RX_VK_")}
        for mode, env in (("off", {}), ("off", {"RX_VK_LAZY_MODULES": "0"}), ("on", {"RX_VK_LAZY_MODULES": "1"}),
                          ("on", {"RX_VK_LAZY_MODULES": "1", "RX_VK_PACK_FLEX": "1"}), ("on", {"RX_VK_LAZY_MODULES": "1", "RX_VK_PACK_FLEX": "0"}),
                          ("on", {"RX_VK_CONSOLE_PREPARE_RUN": "1"}), ("off", {"RX_VK_CONSOLE_PREPARE_RUN": "1", "RX_VK_LAZY_MODULES": "0"})):
            ran = subprocess.run([str(exe), mode], capture_output=True, text=True, timeout=60, env={**keep, **env})
            need(ran.returncode == 0, "%s, %s: %s%s" % (mode, env, ran.stdout, ran.stderr))
            print("%s: %s" % (" ".join("%s=%s" % e for e in env.items()) or "nothing set", ran.stdout.strip()))


if __name__ == "__main__":
    main()
