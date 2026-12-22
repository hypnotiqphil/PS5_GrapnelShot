"""(ps5, Grapnel Shot Next) What the title may still take of the console's memory: gpu/vk/vk_vma.cpp itself, with the real Vulkan Memory
Allocator, over a stand-in for the console's driver, whose own answer counts the largest free piece alone (gpu/vk/allowance.h). With
1200 MiB free in pieces of 20, much as in Hyrule Castle Town on 22/12/2026: that much is allowed, 600 textures get memory of their own, and the
small ones' blocks are small. The same without the console's rules shows the fault, so that the test is known to see it."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def arithmetic(src):
    h = (src / "gpu/vk/allowance.h").read_text(encoding="utf-8").replace("#pragma once\n", "")
    code = h + """
#include <cstdio>
using namespace mkwvk::allowance;
int main() {
    constexpr uint64_t M = 1ull << 20;
    const uint64_t k = keep(192 * M);
    int bad = 0;
    bad += k != 256 * M;
    bad += of(4155 * M, 4227 * M, 1255 * (int64_t)M, k) != (4155 + 1255 - 256) * M;   // (the town, 22/12/2026)
    bad += of(4155 * M, 4227 * M, -1, k) != 4227 * M;                                   // (not known: the driver's)
    bad += of(4155 * M, 4227 * M, 200 * (int64_t)M, k) != 4155 * M;                     // (under what stays free: nothing more)
    bad += of(4155 * M, 9000 * M, 0, k) != 4155 * M;
    std::printf("allowance: %d wrong\\n", bad);
    return bad;
}
"""
    return code


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    ap.add_argument("--source", type=Path, default=ROOT)
    ap.add_argument("--only", choices=("arithmetic", "allocator"))
    a = ap.parse_args()
    heads = next((p for p in (a.source / "tools/headers", ROOT / "tools/headers") if p.is_dir()), None)
    with tempfile.TemporaryDirectory(prefix="vma-console-") as tmp:
        tmp = Path(tmp)
        (tmp / "a.cpp").write_text(arithmetic(a.source), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-o", str(tmp / "a"), str(tmp / "a.cpp")], check=True, timeout=100)
        subprocess.run([str(tmp / "a")], check=True, timeout=10)
        find = lambda what: next(iter(sorted(heads.glob(what))), None) if heads else None
        vma, vulkan = find("vulkanmemoryallocator/*/include"), find("vulkanheaders/*/include")
        if a.only == "arithmetic" or not vma or not vulkan:
            print("vma_console: ok" + ("" if a.only else " (the arithmetic alone: no Vulkan headers in tools/headers)"))
            return
        gpu = a.source / "gpu"
        inc = [vma, vulkan, gpu / "vk/compat", gpu / "compat", gpu / "vk/eden", gpu / "third_party/suyu", gpu / "vk/sirit/include", gpu / "vk/sirit/src",
               gpu / "vk", a.source, a.source / "host/posix"] + [p for p in (find("spirv-headers/*/include"), find("spirv-headers/*/include/spirv/unified1")) if p]
        flags = [a.cxx, "-std=c++20", "-O1", "-g", "-w", "-DVK_NO_PROTOTYPES", "-DMKWVK_BUILDING", "-D_GNU_SOURCE", "-ffunction-sections", "-fdata-sections"]
        flags += [x for i in inc for x in ("-I", str(i))]
        both = [subprocess.Popen(flags + ["-c", str(f), "-o", str(tmp / o)]) for f, o in
                ((a.source / "gpu/vk/vk_vma.cpp", "vma.o"), (ROOT / "tests/vma_console_test.cpp", "test.o"))]
        if any(p.wait(timeout=240) for p in both):
            raise SystemExit("vma_console: does not compile")
        # (vk_vma.cpp's other functions name the rest of the renderer: left unresolved, and never called here)
        subprocess.run([a.cxx, str(tmp / "test.o"), str(tmp / "vma.o"), "-o", str(tmp / "t"), "-lpthread", "-Wl,--gc-sections",
                        "-Wl,--unresolved-symbols=ignore-all"], check=True, timeout=100)
        bad = []
        for way, more in (("console", {"RX_VK_ROOM_TEST_MB": "1200"}), ("driver", {"RX_VK_ROOM_TEST_MB": "1200", "RX_VK_ALLOWED_FREE": "0"}), ("pc", {})):
            env = {k: v for k, v in os.environ.items() if not k.startswith(("RX_VK_", "HOOKSHOT_"))}
            env.update(more, RX_VK_IMAGE_DEDICATED_KB="256", HOOKSHOT_PS5_MEMORY_FLOOR_MB="192")
            r = subprocess.run([str(tmp / "t"), way], capture_output=True, text=True, timeout=60, env=env)
            print("\n".join(l for l in (r.stdout + r.stderr[-1500:]).splitlines() if not l.startswith("  log:")))
            if r.returncode or "%s: 0 failures" % way not in r.stdout:
                bad.append(way)
        if bad:
            raise SystemExit("vma_console: FAILED: " + ", ".join(bad))
    print("vma_console: ok")


if __name__ == "__main__":
    main()
