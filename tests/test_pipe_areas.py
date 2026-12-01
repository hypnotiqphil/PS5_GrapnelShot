"""(grapnel) Pipelines of areas left behind let go (gpu/vk/pipe_areas.h, from rimidalv333's Longshot Oberon).

Compiles the plain rules and runs them: how an area is told from the presents (a load's quiet frames, then new textures; a
pause menu is not one), which pipelines leave at a new area, RX_VK_PIPE_AREAS as read. Then reads vk_draw.cpp and
vk_replay.cpp for what keeps the release safe: nothing is let go while a worker's build still writes its entry, nor with the
parallel replay on; every thread's tables forget what left before they look anything up; a pipeline let go is destroyed only
once the GPU is past every recording made before the sweep. No Vulkan, no game.

    python -I -B tests/test_pipe_areas.py [--cxx g++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#include "pipe_areas.h"
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)
using namespace pipe_areas;

// presents: n frames of `draws` draws each, `tex` new textures a frame; true if an area was told in them
static bool run(AreaDetector& a, int64_t& draws, int64_t& made, int n, int64_t per_frame, int64_t tex) {
    bool told = false;
    for (int i = 0; i < n; i++) {
        draws += per_frame, made += tex;
        told |= a.present(draws, made);
    }
    return told;
}

int main() {
    // RX_VK_PIPE_AREAS as read
    CHECK(keep_of(nullptr, 3) == 3 && keep_of(nullptr, 0) == 0);
    CHECK(keep_of("0", 3) == 0 && keep_of("1", 0) == 2 && keep_of("4", 0) == 4 && keep_of("-2", 3) == 0);
    CHECK(keep_of("", 3) == 3 && keep_of("x", 3) == 0);

    // an area: a load's quiet frames, then gameplay making textures
    {
        AreaDetector a;
        int64_t draws = 0, made = 0;
        CHECK(!run(a, draws, made, 200, 1500, 0));    // (play)
        CHECK(!run(a, draws, made, 30, 9, 0));        // (a load: black frames)
        CHECK(run(a, draws, made, 60, 1500, 2));      // (the new area: 120 textures in 60 presents)
        CHECK(!run(a, draws, made, 300, 1500, 1));    // (once only)
    }
    {   // a pause menu: quiet frames, then play again with no new textures: not an area
        AreaDetector a;
        int64_t draws = 0, made = 0;
        run(a, draws, made, 100, 1500, 0);
        CHECK(!run(a, draws, made, 40, 120, 0));
        CHECK(!run(a, draws, made, 120, 1500, 0));
    }
    {   // fewer than 8 quiet frames (a hitch, a cut): not a load
        AreaDetector a;
        int64_t draws = 0, made = 0;
        run(a, draws, made, 100, 1500, 0);
        CHECK(!run(a, draws, made, 5, 10, 0));
        CHECK(!run(a, draws, made, 120, 1500, 3));
    }
    {   // the textures counted from the load's first quiet frame: made during the load count too
        AreaDetector a;
        int64_t draws = 0, made = 0;
        run(a, draws, made, 100, 1500, 0);
        CHECK(!run(a, draws, made, 20, 50, 2));       // (40 made while loading)
        CHECK(run(a, draws, made, 60, 1500, 0));
    }

    // which pipelines leave, keep 3, at area 5: those drawn last in area 2 or before
    CHECK(let_go(2, 5, 3, true, true, false, false));
    CHECK(let_go(0, 5, 3, true, true, false, false));
    CHECK(!let_go(3, 5, 3, true, true, false, false));    // (drawn two areas back: kept)
    CHECK(!let_go(5, 5, 3, true, true, false, false));
    CHECK(!let_go(1, 5, 0, true, true, false, false));    // (off)
    CHECK(!let_go(1, 5, 3, false, true, false, false));   // (no pipeline: nothing to let go)
    CHECK(!let_go(1, 5, 3, true, false, false, false));   // (not built yet)
    CHECK(!let_go(1, 5, 3, true, true, true, false));     // (a worker's build still writes the entry)
    CHECK(!let_go(1, 5, 3, true, true, false, true));     // (a quick build being made)
    CHECK(!let_go(0xfffffffeu, 1, 3, true, true, false, false));   // (no wrap: an area number near the top is not "long ago")
    std::puts("ok");
    return 0;
}
'''


def between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def check_sources():
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    header = (ROOT / "gpu/vk/vk_draw.h").read_text(encoding="utf-8")
    assert '#include "pipe_areas.h"' in draw
    assert "void pipeline_sweep();" in header and "void pipeline_area_present();" in header, \
        "the sweep and the present's hook are declared once, outside any anonymous namespace (a declaration inside one is " \
        "never defined: the link fails)"
    # (the default: on for the PS5, off elsewhere, and the switch read through pipe_areas::keep_of)
    keep = between(draw, "int pr_keep() {", "\n}\n")
    assert "#if defined(__PROSPERO__)" in keep and "platform_default = 3;" in keep and "platform_default = 0;" in keep
    assert 'pipe_areas::keep_of(getenv("RX_VK_PIPE_AREAS"), platform_default)' in keep

    # (the lookup: the sweep and the epoch first, before any table of this thread is read)
    look = between(draw, "PipeEntry* graphics_pipeline(const Program& p, const NvnState& s,", "\n}\n")
    i_sweep = look.index("pipeline_sweep();")
    i_clear = look.index("mine.clear();")
    assert look.index("static thread_local FlatMap<uint64_t, PipeEntry*> mine;") < i_sweep < i_clear
    assert "pipe_fast[0].on = pipe_fast[1].on = false;" in look[i_sweep:i_clear + 20]
    assert i_clear < look.index("for (const PipeFast& f : pipe_fast)") and i_clear < look.index("mine.find(key)"), \
        "a thread's tables are read before they forget what was let go"
    assert look.count("static thread_local FlatMap<uint64_t, PipeEntry*> mine;") == 1
    # (a new entry: this area; and the worker's job holds the entry open from before it is queued to its last write)
    assert "e->area.store(pr_area.load(std::memory_order_relaxed)" in look
    i_open = look.index("e->job_open.store(true, std::memory_order_release);")
    assert i_open < look.index("jobs_push([job] {"), "the entry is open only once its job is queued: a sweep in between"
    job = look[look.index("jobs_push([job] {"):]
    body = job[:job.index("}, false, &e->ready, [job]() noexcept {")]
    # (every way out of the job closes the entry: a guard made first, so destroyed last, after the job's last write to it)
    guard = body.index("~Close() { e->job_open.store(false, std::memory_order_release); }")
    assert guard < body.index("} close{job->e};") < body.index("job->e->"), "the guard is not made before the job's first use"
    assert "job_open.store(false" not in body.replace("~Close() { e->job_open.store(false, std::memory_order_release); }", "")
    assert "gpl_build_cold(*job->p, job->s, job->at, job->topo" in body, "the cold libraries read job->p, not the entry"
    cancel = job[job.index("}, false, &e->ready, [job]() noexcept {"):]
    assert "job->e->job_open.store(false, std::memory_order_release);" in cancel[:cancel.index("});")], \
        "a job the queue drops (its cancel) closes the entry too"

    # (the draw: the area it was last drawn in, each time it is looked up)
    d = draw[draw.index("pe = graphics_pipeline(p, s, at, topo, types);"):]
    d = d[:d.index("if (use.on) use.pipeline(")]
    assert "pe->area.store(a, std::memory_order_relaxed)" in d

    # (the sweep: not with the parallel replay, not without a retirement value, the rules of pipe_areas.h, under note_mu,
    # the epoch moved on, each let go queued for destruction after that value)
    sweep = between(draw, "void pipeline_sweep() {", "\n}\n")
    assert "par_active.load(std::memory_order_relaxed)) return;" in sweep
    assert "const uint64_t after = vk_retirement_value();" in sweep and "if (!after) return;" in sweep
    assert sweep.index("if (!after) return;") < sweep.index("pipelines.erase(it)")
    assert "std::lock_guard nl(note_mu);" in sweep and sweep.index("std::lock_guard nl(note_mu);") < sweep.index("for (auto it")
    assert "pipe_areas::let_go(" in sweep and "quick_pipe::kMaking" in sweep and "job_open.load" in sweep
    assert "vkDestroyPipeline" not in sweep, "the sweep destroys nothing: recordings may still use what it lets go"
    assert "pr_epoch.fetch_add(1, std::memory_order_acq_rel);" in sweep
    assert "out.push_back({pl, after});" in sweep and "pr_dead.insert(" in sweep

    # (each present: an area told, and only what the GPU is past destroyed)
    present = between(draw, "void pipeline_area_present() {", "\n}\n")
    assert "areas.present(st_draws, (int64_t)texture_made())" in present
    assert "if (x.after > completed) return false;" in present and "vk_timeline_completed()" in present
    assert present.index("vk_timeline_completed()") < present.index("vkDestroyPipeline")
    stats = between(replay, "void log_frame_stats() {", "\n}\n")
    assert "pipeline_area_present();" in stats

    # (what else keeps an entry or a handle beyond a draw: the bound pipeline is forgotten at each recording's start, so a
    # destroyed handle's number reused by a new pipeline is bound again)
    begin = between(draw, "void draw_begin_recording(int slot, VkCommandBuffer cmd, uint64_t value) {", "\n}\n")
    assert "last_pipeline = VK_NULL_HANDLE" in begin
    holders = [l for l in draw.splitlines() if "PipeEntry*" in l and not l.lstrip().startswith("//")]
    known = ("PipeEntry* pe = nullptr;", "FlatMap<uint64_t, PipeEntry*> mine;", "PipeEntry* graphics_pipeline(",
             "PipeEntry* e = pipelines.emplace(", "auto remember = [&](PipeEntry* e) {", "PipeEntry* pe;", "PipeEntry* e;",
             "PipeEntry* e = it->second.get();")
    unknown = [l.strip() for l in holders if not any(k in l for k in known)]
    assert not unknown, "a new holder of a pipeline entry: can it outlive a sweep? %s" % unknown


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_sources()
    with tempfile.TemporaryDirectory(prefix="pipe-areas-") as tmp:
        src = Path(tmp) / "t.cpp"
        exe = Path(tmp) / "t"
        src.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "gpu/vk"), str(src), "-o",
                        str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.strip()
        assert out == "ok", out
    print("PASS: pipe areas: an area told from a load's quiet frames and its new textures (not a pause menu); a pipeline "
          "undrawn in the last areas let go, never while its build is open or the parallel replay is on; every thread's "
          "tables forget it before a lookup; destroyed only once the GPU is past it")


if __name__ == "__main__":
    main()
