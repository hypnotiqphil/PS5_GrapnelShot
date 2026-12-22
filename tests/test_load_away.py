"""Loads away from the draws (gpu/vk/vk_programs.cpp program_on_its_way, RX_VK_LOAD_AWAY; on by default on the console alone).

On the console the renderer's start came back before the call that makes the loader's index (vk_draw.cpp pipeline_cache_play), so with
the preparation before the title off (RX_VK_PRECOMPILE=0) nothing the game made was loaded ahead: 18,788 create calls before the
index, none queued, and every program was read from the disk at its first draw, on the thread replaying: 80 of the 187 pauses of
30 ms or more in half an hour of play. Now the index is made before the game's first instruction, and a draw whose program is not
there yet is left out of the frame while a worker reads it, before the others, where a translation not ready would leave it out too.

Checked: the loader's own code (its job, workers, create call, first-use wait, program_on_its_way) on a stand-in disk
(load_away_test.cpp): with draws that may be left out the replay thread reads nothing, waits for nothing and translates nothing the
preparation kept; a draw that may not be left out goes on with its program; no record is read twice and no draw is left out for ever
(a file that does not open, records that do not read); with too little memory free nothing is read ahead; a program in view does not
wait behind a room's queue; and two recording threads against the game making and freeing programs. And the source: the console's
start makes the index, the draw asks before it picks its program, by the rule a translation not ready has. No game or GPU.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from srccut import between, block   # noqa: E402


def need(ok, why):
    if not ok:
        raise SystemExit("FAIL: " + why)


def check_source(src):
    main = (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    start = between(main, 'logf("vk: renderer startup failed after display and swapchain initialization");', "\n#e")
    order = [start.find(x) for x in ("start_menu_shown();", "pipeline_cache_play();", "return 1;")]
    need(-1 < order[0] < order[1] < order[2], "vk_main.cpp: the console's start comes back before play begins (pipeline_cache_play): nothing "
                                              "is loaded ahead of its first draw")
    play = block(draw, "void pipeline_cache_play() {")
    console = play[play.index("#ifdef __PROSPERO__"):play.index("#else")]
    need("const bool state_lists = false;" in console and "if (state_lists) {" in play and
         "state_open_locked();" in console[console.index("disk_write_later("):] and console.count("state_open_locked();") == 1,
         "the console's start opens the state list itself: it can write it to the disk while the start waits")
    body = block(draw, "\nvoid draw(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d) {")
    ask = body.index("program_on_its_way(s.prog, s.vattr, types,")
    need(ask < body.index("cp = program_for(s, d.mesh ? ProgramKind::Mesh : ProgramKind::Graphics, types, actor_turf);"),
         "a draw picks its program before it asks whether it is on its way")
    asked = body[body.rindex("if (programs_load_away", 0, ask):body.index("\n    }\n", ask)]
    need("!actor_turf" in asked and "targets_persistent(" in asked and "return use.skipped(), void(st_pending_skips++);" in asked,
         "a draw is left out for its program by another rule than a translation not ready")
    late = body[body.index("if (p.fallback && d.mesh && !actor_turf && p.compute_state.load(std::memory_order_acquire) != 2 && !fallback_waits()"):]
    need("targets_persistent(at) && !writes_memory(p)" in late[:400],
         "a mesh fallback draw whose picture is not redrawn next frame, or that writes memory, is left out without a wait")
    # (the loader's two of vk_draw.cpp: defined inside its nameless namespace they compile and the renderer does not link)
    outside = draw.find("\n}   // namespace\nbool fallback_pipelines_from_caches(Program& p) {")
    need(outside > 0 and draw.index("\nbool fallback_pipelines_ahead(Program& p) {") < draw.index("\nnamespace {", outside),
         "the loader's mesh fallback functions are in vk_draw.cpp's nameless namespace: the renderer does not link")
    work = block(src, "void load_work(LoadJob& job) {")
    need(work.index("load_room_short()") < work.index("program_cache_take("), "a load put off for want of memory has taken its records")
    index = block(src, "void programs_index(std::vector<NoteRef> notes")
    need(index.index("programs_load_away = load_away_wanted();") < index.index("index_ready.store(true") and "CompileThread(" in index,
         "programs_index sets the loads away from the draws too late, or its workers have a small stack to build pipelines on")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    ap.add_argument("--sanitize", help="also with this sanitizer (thread, address)")
    args = ap.parse_args()
    src = (ROOT / "gpu/vk/vk_programs.cpp").read_text(encoding="utf-8")
    head = (ROOT / "gpu/vk/vk_programs.h").read_text(encoding="utf-8")
    shader_h = (ROOT / "gpu/vk/vk_shader.h").read_text(encoding="utf-8")
    cache = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    cache_h = (ROOT / "gpu/vk/vk_progcache.h").read_text(encoding="utf-8")
    check_source(src)
    header = "\n".join((block(head, "struct ProgramCensus {") + ";", block(head, "struct UseCounters {") + ";",
                        block(head, "struct PipelineSource {") + ";", block(shader_h, "struct CreatedProgram {") + ";",
                        block(cache_h, "struct DiskRecord {") + ";"))
    disk = "\n".join(block(cache, m) for m in ("bool program_cache_has(uint64_t key) {", "std::vector<DiskRecord> program_cache_records(uint64_t key) {",
                                               "std::vector<DiskRecord> program_cache_take("))
    parts = [between(src, "struct Signature {", "/// What one create call queues"), block(src, "struct LoadJob {") + ";",
             between(src, "std::mutex jobs_mu;", "std::mutex load_ms_mu;"), "std::mutex load_ms_mu;\nstd::vector<float> load_ms;"]
    parts += [block(src, m) for m in ("bool load_away_wanted() {", "int64_t load_room_bytes() {", "bool load_room_short() {", "bool fallback_ahead_wanted() {",
                                      "void load_work(LoadJob& job) {", "void load_done(LoadJob& job) {",
                                      "void load_publish(const std::shared_ptr<LoadJob>& job) {", "int workers_cap(bool loading) {",
                                      "int workers_count() {")]
    parts += ["std::atomic<int> workers_busy{0};", block(src, "void load_worker(int index) {"), block(src, "void programs_load_wait(uint64_t key) {"),
              between(src, "struct Arrived {", "}   // namespace\nbool program_on_its_way("), block(src, "bool program_on_its_way("),
              block(src, "void load_at_create(const nvn_prog& prog, const CreatedProgram& made) {")]
    with tempfile.TemporaryDirectory(prefix="load-away-") as tmp:
        folder = Path(tmp).resolve()
        (folder / "header.inc").write_text(header, encoding="utf-8")
        (folder / "disk.inc").write_text(disk, encoding="utf-8")
        (folder / "programs.inc").write_text("\n".join(parts), encoding="utf-8")
        keep = {k: v for k, v in os.environ.items() if not k.startswith("RX_VK_")}
        keep["RX_VK_LOAD_AWAY"] = "1"
        for sanitize in [None] + ([args.sanitize] if args.sanitize else []):
            exe = folder / ("load-away-%s.exe" % (sanitize or "plain"))
            subprocess.run([args.cxx, "-std=c++20", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-D_CRT_SECURE_NO_WARNINGS",
                            "-pthread", "-I" + str(folder)] + (["-fsanitize=" + sanitize] if sanitize else []) +
                           [str(ROOT / "tests/load_away_test.cpp"), "-o", str(exe)], check=True, cwd=folder)

            def run(mode):
                env = {**keep, **({"RX_VK_LOAD_ROOM_TEST_MB": "900"} if mode == "short" else {})}
                return mode, subprocess.run([str(exe), mode], capture_output=True, text=True, timeout=100, env=env)
            with ThreadPoolExecutor(4) as pool:
                for mode, ran in pool.map(run, ("frames", "must", "short", "nofile", "unread", "hurry", "stress")):
                    need(ran.returncode == 0, "%s: exit %d: %s%s" % (mode, ran.returncode, ran.stdout, ran.stderr[-3000:]))
                    print(("%s: " % sanitize if sanitize else "") + ran.stdout.strip())


if __name__ == "__main__":
    main()
