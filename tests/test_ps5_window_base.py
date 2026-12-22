"""The console's guest window (Grapnel Shot Next): where it is, and that the renderer's page table reaches what lies in it.

The console's user address space ends at 0xFC_0000_0000. The window is a constant base plus 512 GiB, so a base above
0x7C_0000_0000 loses the window's top: the guest is told a shorter address space and hands its address regions out below it. The
page table the shaders follow pointers through has a window of 16 GiB for them, 496 to 512 GiB, fixed in every translated program.
With the base at 512 GiB (until 2026-12-21) the regions, the scene's meshes among them, lay wholly below it: each pointer into
them read 0, and the meshlet culling dropped objects by the camera's angle. This holds the three together."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER_END = 0xFC_0000_0000   # (measured: "stage 2 guest window: 496 GiB at 0x8000000000: the pieces granted from the base up")
SPACE = 512 << 30


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def one(pattern, text, what):
    found = re.findall(pattern, text, re.M)
    assert len(found) == 1, f"{what}: {len(found)} found"
    return int(found[0].replace("_", ""), 16)


def main():
    config = re.findall(r"^#define A64_HOST_BASE (0x[0-9a-fA-F]+)ULL", read("builder/rt/a64_config.h"), re.M)
    assert len(config) == 2, "a64_config.h: the PC's base and the console's"
    base = int(config[1], 16)

    lift = one(r"^\s*pub const MEMORY_BASE_PS5: u64 = (0x[0-9a-fA-F_]+);", read("builder/crates/llvm/src/lib.rs"), "the lift's base")
    assert lift == base, f"the lift is written for {lift:#x}, the runtime for {base:#x}"

    posix = read("host/posix/win32_posix.c")
    console = re.search(r"#ifdef __PROSPERO__\n#define GUEST_LO (0x[0-9a-fA-F]+)ULL", posix.replace("\r\n", "\n"))
    assert console and int(console[1], 16) == base, "win32_posix.c's GUEST_LO is not the console's base"

    assert base + SPACE <= USER_END, f"the window ends at {base + SPACE:#x}, past the console's {USER_END:#x}: its top is refused"
    assert base % (16 << 30) == 0, "the base is not on a 16 GiB step (the pieces' size)"

    # (the page table's windows: the regions' own is the last 16 GiB of the guest's 512)
    census = read("gpu/vk/page_table_census.h")
    windows = [(int(a, 16), int(gb) << 30) for a, gb in re.findall(r"\{(0x[0-9a-f]+)ull, (\d+)ull << 30,", census)]
    assert (SPACE - (16 << 30), 16 << 30) in windows, f"no window over the address regions: {windows}"
    print("ok: the console's window, the lift's and the page table's agree")


def test_ps5_window_base():
    main()


if __name__ == "__main__":
    main()
