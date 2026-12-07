# SPDX-License-Identifier: GPL-3.0-or-later
"""(builder 0.2.7) The player's own settings for the console: <output folder>/my_settings.txt, laid over the build's settings
file each time the title is sent (grapnel_send.data_files), never written over by a build or an update of the builder.

Before, step 6 sent the build's settings file (scripts/grapnel-builder/data/hookshot_env.txt) as it was, so a line the player
had changed on the console, or in the build's file, was gone at the next send or the next update. Now the player keeps theirs
in one file of their own:

    NAME=value    the build's line for NAME takes this value (where the build has it), or the line is added at the end
    -NAME         the build's line for NAME is left out (a setting back to the title's own default)
    # ...         a note; blank lines too

Only names of letters, digits and _ (as the title reads them). The file is made, with these notes and nothing set, the first
time the builder lays out a title (ensure), so a player finds it beside their build. What a send changed is said (merge's
changes) and kept in console-send/ beside the file sent.
"""
import os
import re

MY_SETTINGS = "my_settings.txt"
LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
REMOVE = re.compile(r"^\s*-\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")
HEADER = "# (the builder's step 6) the player's own settings, from my_settings.txt beside the build:"

TEMPLATE = """# Your own settings for the console, laid over the build's settings each time the builder sends the title (step 6).
# A build or an update of the builder never writes over this file.
#
#   NAME=value   sets NAME (the build's line for it takes this value, or the line is added)
#   -NAME        leaves the build's line for NAME out (back to the title's own default)
#
# For example (remove the # at the start of a line to use it):
#   HOS_OOT_CHEATS=0              the Debug tab's cheats hidden
#   RX_VK_RECORDER=thread         the recorder thread on (an experiment: remove the line if the game runs worse)
#   HOS_PS5_FAST_CLOCK=0          the system's clock for every read, as before v12
"""


def path(out):
    return os.path.join(out, MY_SETTINGS)


def ensure(out):
    """my_settings.txt made in the output folder with the notes above, when it is not there: its path, and whether it was made"""
    p = path(out)
    if os.path.exists(p):
        return p, False
    os.makedirs(out, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(TEMPLATE)
    return p, True


def parse(text):
    """The player's lines: ({NAME: value} to set, in their order, {NAME} to leave out, [lines not understood])"""
    sets, removes, bad = {}, set(), []
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith("#"):
            continue
        m = LINE.match(line)
        if m:
            name, value = m.group(1), m.group(2).strip()
            sets.pop(name, None)   # (the last one of a name counts, in its place)
            sets[name] = value
            removes.discard(name)
            continue
        m = REMOVE.match(line)
        if m:
            removes.add(m.group(1))
            sets.pop(m.group(1), None)
            continue
        bad.append(raw)
    return sets, removes, bad


def merge(base, mine):
    """The build's settings text (base) with the player's (mine) laid over it: (text, changes, lines not understood). changes:
    "NAME: old -> new", "NAME: added (value)", "NAME: left out". A name the build sets more than once takes the value at its
    first line and the others are left out; the build's comments stay where they are"""
    sets, removes, bad = parse(mine or "")
    if not sets and not removes:
        return base, [], bad
    out, done, changes = [], set(), []
    for raw in base.splitlines():
        m = LINE.match(raw)
        name = m.group(1) if m and not raw.lstrip().startswith("#") else None
        if name in removes:
            if name not in done:
                changes.append("%s: left out" % name)
                done.add(name)
            continue
        if name in sets:
            if name in done:
                continue
            old = m.group(2).strip()
            if old != sets[name]:
                changes.append("%s: %s -> %s" % (name, old or "(empty)", sets[name] or "(empty)"))
            out.append("%s=%s" % (name, sets[name]))
            done.add(name)
            continue
        out.append(raw)
    added = [(n, v) for n, v in sets.items() if n not in done]
    for name in sorted(removes - done):
        changes.append("%s: left out (the build has no such line)" % name)
    if added:
        while out and not out[-1].strip():
            out.pop()
        out += ["", HEADER] + ["%s=%s" % (n, v) for n, v in added]
        changes += ["%s: added (%s)" % (n, v or "empty") for n, v in added]
    return "\n".join(out) + "\n", changes, bad
