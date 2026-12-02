"""(grapnel) zstd's contexts kept by each thread on the program cache's paths (gpu/vk/vk_progcache.cpp, from rimidalv333's
Longshot Oberon's HK1).

Reads vk_progcache.cpp: the kept helpers, on unless RX_VK_HEAP_KEEP=0, falling back to the one-shot calls when a context could not
be made; every compress and decompress of the file through them. No Vulkan, no game.

    python -I -B tests/test_zstd_kept.py
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    src = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    assert 'const char* e = getenv("RX_VK_HEAP_KEEP"); return !e || atoi(e) != 0;' in src
    assert "static thread_local ZSTD_CCtx* c = ZSTD_createCCtx();" in src and "ZSTD_compressCCtx(c," in src
    assert "static thread_local ZSTD_DCtx* d = ZSTD_createDCtx();" in src and "ZSTD_decompressDCtx(d," in src
    helpers_end = src.index("}   // namespace mkwvk")
    rest = src[helpers_end:]
    assert not re.search(r"\bZSTD_(compress|decompress)\(", rest), "a one-shot zstd call left on the program cache's paths"
    assert rest.count("zstd_compress_kept(") == 2 and rest.count("zstd_decompress_kept(") == 2
    print("PASS: zstd contexts kept by each thread for the program cache's packing and reading (RX_VK_HEAP_KEEP)")


if __name__ == "__main__":
    main()
