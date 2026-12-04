"""(grapnel) The cheats' edits a save keeps (host/hos_main.c, Longshot #3107 and #2326/#3089).

Switch age writes Link's age in play and in the save's copy (+23 of the bool's entry), and puts both back when the map change
was not requested; a song goes through the game's own Bool setter (f_806a2b20) alone, nothing written in play before it.
Reads the source; tests/test_oot_song_inventory.py runs the song edit itself. No game.

    python -I -B tests/test_cheat_saves.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def main():
    src = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    copies = between(src, "static int oot_gamedata_set_bool_copies(Ctx *c, uint32_t hash, int value, int saved) {", "\n}\n")
    assert "index * 24ULL + 22, value ? 1 : 0);" in copies
    assert "if (saved) recomp_store8(c, recomp_load64(c, mgr + 24) + index * 24ULL + 23, value ? 1 : 0);" in copies
    assert "return oot_gamedata_set_bool_copies(c, hash, value, 0); }" in src, "the plain writer as before: in play only"
    q = between(src, "static int oot_gamedata_set_bool_queued(Ctx *c, uint32_t hash, int value) {", "\n}\n")
    assert "a64_lookup(0x806a2b20ULL)" in q and "c->x[0] = mgr, c->x[1] = value ? 1 : 0, c->x[2] = hash;" in q
    assert "*c = saved;" in q and "recomp_store8" not in q, "the setter alone"
    age = between(src, "static int oot_toggle_age(Ctx *c, uint64_t actor) {", "\n}\n")
    assert age.count("oot_gamedata_set_bool_copies(c, 0xcea220d3u, ") == 2 and age.count(", 1)") >= 2
    assert "oot_gamedata_set_bool(c, 0xcea220d3u" not in age
    edit = between(src, "static void oot_inventory_edit(Ctx *c, int action) {", "\n}\n")
    assert "oot_gamedata_set_bool_queued(c, song, !have)" in edit and "oot_gamedata_set_bool(c, song" not in edit
    print("PASS: Switch age writes Link's age in play and in the save's copy; songs go through the game's setter alone")


if __name__ == "__main__":
    main()
