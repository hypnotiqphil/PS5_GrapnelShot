"""Textures kept while the console's memory is free (RX_VK_EVICT_KEEP_FREE_MB, gpu/vk/tex_peaks.h): the rule on made-up textures
(tex_keep_test.cpp), and that the eviction pass uses it. The second half was lost once (eeab8114, until 2026-12-21): the setting
was read and logged as on, and nothing asked the rule."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def code(text):
    return re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", text), flags=re.S)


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

    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "tex_keep"
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-I", str(ROOT / "gpu/vk"), str(ROOT / "tests/tex_keep_test.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


def test_tex_keep():
    main()


if __name__ == "__main__":
    main()
