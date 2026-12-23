# SPDX-License-Identifier: GPL-3.0-or-later
"""The preparation's passes over the program cache's file (gpu/vk/vk_progcache.cpp) read it in the file's order, and what they read counts as movement.

A player's PC prepares the PS5's shaders with a program cache of 7.6 GB, often on a hard disk. The records were read in a hash map's order: 20 MB/s,
three minutes for one step with no count of its own (23/12/2026), and the preparation's watchdog ends a run in which nothing has moved for 300 s with
"the GPU driver stopped responding". program_cache_in_file_order is cut out of the source and run; the calls are looked for in the source.
Needs a C++20 compiler (--cxx, CXX, clang++ or g++).
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEST = r"""
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <unordered_map>
#include <vector>
struct DiskRecord { int64_t at; size_t size; uint32_t kind; };
std::unordered_map<uint64_t, std::vector<DiskRecord>> disk_records, disk_taken;
std::mutex disk_mu;
bool disk_on = true;
void disk_init() {}
@FUNCTIONS@
int main() {
    // (7: no record; 4: read in already, its records in disk_taken; 5: some of its records there, the first in the file; 9: an entry with none)
    disk_records = {{1, {{500, 1, 0}, {90, 1, 0}}}, {2, {{100, 1, 0}}}, {3, {{300, 1, 0}}}, {5, {{900, 1, 0}}}, {9, {}}};
    disk_taken = {{4, {{200, 1, 0}}}, {5, {{50, 1, 0}}}};
    std::vector<uint64_t> keys{1, 7, 3, 4, 9, 2, 5};
    program_cache_in_file_order(keys);
    const std::vector<uint64_t> want{5, 2, 4, 3, 1, 7, 9};
    if (keys != want) { for (uint64_t k : keys) std::printf("%d ", (int)k); std::puts(": not the file's order"); return 1; }
    std::vector<uint64_t> none;
    program_cache_in_file_order(none);
    disk_on = false;
    std::vector<uint64_t> as_it_is{3, 1};
    program_cache_in_file_order(as_it_is);
    return none.empty() && as_it_is == std::vector<uint64_t>{3, 1} ? 0 : 1;
}
"""


def block(text, marker):
    if text.count(marker) != 1:
        raise SystemExit("FAIL: no single " + marker)
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default=os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++") or "g++")
    args = parser.parse_args()
    cache = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    some = block(cache, "size_t program_cache_load_some(")
    order = "std::sort(work.begin(), work.end(), [](const auto& a, const auto& b) { return first_place(a.second) < first_place(b.second); });"
    if order not in some or not some.index(order) < some.index("std::vector<std::vector<std::unique_ptr<Program>>> made(work.size());"):
        raise SystemExit("FAIL: program_cache_load_some does not read its records in the file's order")
    worker = some[some.index("const auto worker = [&] {"):some.index("if (in) fclose(in);")]
    if "prepare_compiled();" not in worker:
        raise SystemExit("FAIL: program_cache_load_some does not tell the preparation's watchdog that the disk reads")
    warm = block(draw, "void precompile_warm(void (*progress)(size_t done, size_t total)) {")
    line = "for (std::vector<uint64_t>* const keys : {&progs, &computes, &meshes}) program_cache_in_file_order(*keys);"
    if line not in warm or not warm.index("computes.erase(") < warm.index(line) < warm.index("warm_bounded::run("):
        raise SystemExit("FAIL: precompile_warm does not take its programs in the file's order")
    functions = block(cache, "static int64_t first_place(") + "\n" + block(cache, "void program_cache_in_file_order(")
    with tempfile.TemporaryDirectory(prefix="file-order-") as tmp:
        source, exe = Path(tmp) / "order.cpp", Path(tmp) / "order.exe"
        source.write_text(TEST.replace("@FUNCTIONS@", functions), encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)
    print("PASS: the preparation reads the program cache in its file's order, and the watchdog sees it read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
