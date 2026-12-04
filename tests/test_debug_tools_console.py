#!/usr/bin/env python3
"""The Debug tab's tools (cheats: inventory, songs, age, teleport, flight, free camera), the map log and the first adult
night's repair are compiled on the console too. hos_main.c kept them under `#if defined(_WIN32) || defined(__linux__)`, so
on the PS5 hos_oot_lift_player was empty and HOS_OOT_CHEATS=1 showed rows that did nothing. Every debug-tools guard must
name __PROSPERO__, and env_on_or (which the first night's repair calls and no header of this tree has) must be defined."""
RUN_ALL_ARGS = []

import re

import sys
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "host" / "hos_main.c").read_text(encoding="utf-8")


def main():
    guards = [l for l in SRC.splitlines() if l.startswith("#if") and "(the debug tools" in l]
    if len(guards) < 8:
        sys.exit(f"FAIL: {len(guards)} debug-tools guards found (want 8 or more)")
    missing = [g for g in guards if "defined(__PROSPERO__)" not in g]
    if missing:
        sys.exit("FAIL: a debug-tools guard leaves the console out: " + missing[0])
    if not re.search(r"static int env_on_or\(const char \*name, int otherwise\) \{", SRC):
        sys.exit("FAIL: env_on_or is not defined in hos_main.c")
    first = SRC.find("(the debug tools")
    if SRC.find("static int env_on_or(") > first:
        sys.exit("FAIL: env_on_or is defined after the first debug-tools block")
    print(f"PASS: all {len(guards)} debug-tools blocks are compiled on the console; env_on_or is defined before them")


if __name__ == "__main__":
    main()
