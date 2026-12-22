"""(ps5, Grapnel Shot Next) An upscaler (FSR 3.1) keeps its frame when a texture that is not the scene's depth goes in the middle of it, and
gives it up when the depth itself went. The renderer's own code: vk_temporal.cpp's depth_stands over vk_texture.cpp's log of what went."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEST = r"""
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
static int told;
static void logf(const char*, ...) { told++; }
static bool env_value_off(const char* e) { return !strcmp(e, "0"); }
static const char* name_of(int) { return "an engine"; }
struct Texture { uint32_t id = 0; };
struct Camera { Texture* depth = nullptr; uint64_t depth_gen = 0; uint32_t depth_id = 0; };
@GONE@
@STANDS@
static int bad;
#define NEED(c, what) do { if (!(c)) bad++, std::printf("FAILED: %s\n", what); } while (0)
int main(int c, char**) {
    const bool old = getenv("RX_VK_EXACT_STALE") != nullptr;
    Texture depth{77};
    const auto noted = [&] { return Camera{&depth, texture_destroy_generation(), depth.id}; };
    Camera k = noted();
    NEED(depth_stands(k, 3), "nothing went");
    gone_note(12), gone_note(76), gone_note(78);
    NEED(depth_stands(k, 3) == !old, "three others went");
    NEED(told == (old ? 0 : 1), "it is told once");
    gone_note(77);
    NEED(!depth_stands(k, 3), "the depth itself went");
    gone_note(5);
    NEED(!depth_stands(k, 3), "and stays gone");
    k = noted(), k.depth_id = 0;
    gone_note(5);
    NEED(!depth_stands(k, 3), "a depth without a number");
    k = noted();
    gone_note(kGoneAll);
    NEED(!depth_stands(k, 3), "every view gone stale");
    k = noted();
    for (uint32_t i = 0; i < kGoneLog / 2 - 1; i++) gone_note(1000 + i);
    NEED(depth_stands(k, 3) == !old, "half the log's length but one");
    gone_note(9);
    NEED(!depth_stands(k, 3), "further back than the log holds");
    std::printf("%s: %d failures\n", old ? "RX_VK_EXACT_STALE=0" : "exact", bad);
    return bad != 0;
}
"""


def cut(text, first, last):
    a = text.index(first)
    return text[a:text.index(last, a) + len(last)]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="g++")
    ap.add_argument("--source", type=Path, default=ROOT)
    a = ap.parse_args()
    tex = (a.source / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    tmp_cpp = (a.source / "gpu/vk/vk_temporal.cpp").read_text(encoding="utf-8")
    if re.findall(r"\bdestroy_gen(?:\+\+| \+=)|\+\+destroy_gen\b", tex) != ["destroy_gen++"]:
        raise SystemExit("a texture may go without a word in the log: destroy_gen moves outside gone_note")
    note = cut(tmp_cpp, "void temporal_note_scene_draw(", "\n}\n")
    engine = cut(tmp_cpp, "bool draw_engine(", "\n}\n")
    if "k.depth_gen = texture_destroy_generation()" not in note or "k.depth_id = depth->id;" not in note:
        raise SystemExit("the camera is not noted with its depth's number")
    if 'if (!depth_stands(cam, mode)) return no("the scene depth may be gone");' not in engine:
        raise SystemExit("the engine does not ask for its own depth")
    gone = "uint64_t destroy_gen = 1;\n" + cut(tex, "constexpr uint32_t kGoneLog", "\n}\n") + "uint64_t texture_destroy_generation() { return destroy_gen; }\n" + \
        cut(tex, "bool texture_still_resolved(", "\n}\n")
    code = TEST.replace("@GONE@", gone).replace("@STANDS@", cut(tmp_cpp, "bool depth_stands(", "\n}\n"))
    with tempfile.TemporaryDirectory(prefix="depth-stands-") as d:
        (Path(d) / "t.cpp").write_text(code, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wno-unused", str(Path(d) / "t.cpp"), "-o", str(Path(d) / "t")], check=True, timeout=60)
        for env in ({}, {"RX_VK_EXACT_STALE": "0"}):
            r = subprocess.run([str(Path(d) / "t")], capture_output=True, text=True, timeout=30, env=env)
            print(r.stdout.strip() or r.stderr)
            if r.returncode:
                raise SystemExit("engine_depth_stands: FAILED")
    print("engine_depth_stands: ok")


if __name__ == "__main__":
    main()
