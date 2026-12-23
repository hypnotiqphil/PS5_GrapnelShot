"""Textures kept while the console's memory is free (RX_VK_EVICT_KEEP_FREE_MB, gpu/vk/tex_peaks.h): the rule on made-up textures
(tex_keep_test.cpp), and that the eviction pass uses it. The second half was lost once (eeab8114, until 2026-12-21): the setting
was read and logged as on, and nothing asked the rule. And room made before an image is made (RX_VK_ROOM_MB, the same header)."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def code(text):
    return re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", text), flags=re.S)


def check_room(body):
    """room made before an image is made (tex_peaks::Room): the title ended itself at its memory floor going into Castle Town"""
    made = body[body.index("take_output_trial_image(t, ci, x.image, x.allocation);"):]
    ours = made.index("room_for(need, as_target && !is_bc(x.format) && !is_astc(x.format))")
    assert made.index("pool_take(pool_key") < ours, "a waiting target's own image is not looked for first"
    assert ours < made.index("create_image_in_class(need") and ours < made.index("!create_image(ci,"), "asked for before room was made"
    present = body[body.index("void texture_frame(uint64_t completed) {"):]
    assert present.index("completed_value = completed;") < present.index("room_make(0);") < present.index("struct Evict { Texture* tex;")
    assert present.index("room_make(0);") < present.index("pool_young = room_free() >= 0 && room_reserve() ? kRoomYoung : 0;")
    last = body[body.index("bool room_last("):body.index("bool room_for(ImageNeed& need")]
    assert "dead_send(done, sent)" in last and "completed_value =" not in last, "the present's own progress is moved in the middle of a frame"
    pick = body[body.index("size_t room_textures("):body.index("bool room_last(")]
    assert "tex_peaks::room_may_go(frame_no, t->last_frame, unused, t->gpu_written, t->last_value, completed_value)" in pick
    assert "destroy_later(*t, completed_value);" in pick and "vk_timeline_completed" not in pick, "past the GPU as of the last present, no later"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()

    body = code((ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8"))
    frame = body[body.index("struct Evict { Texture* tex;"):]
    chosen = frame.index("evict.push_back(")
    order = [chosen, frame.index("look.chosen(", chosen), frame.index("keep_rule.room(", chosen), frame.index("look.pick(", chosen),
             frame.index("evict.erase(", chosen), frame.index("destroy_later(", chosen)]
    assert order == sorted(order), "the pass must ask the rule after it chose what goes and before it lets go of it"
    assert "keep_held = keep_bytes" in frame, "what is held is not told to keep_due"
    check_room(body)

    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "tex_keep"
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-I", str(ROOT / "gpu/vk"), str(ROOT / "tests/tex_keep_test.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


def test_tex_keep():
    main()


if __name__ == "__main__":
    main()
