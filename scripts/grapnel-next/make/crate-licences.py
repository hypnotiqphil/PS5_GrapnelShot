#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The licences of the Rust crates inside the Windows package's programs, as one text: the package's LICENSES\\Rust-crates.txt.

    python3 -I crate-licences.py --tree <the source> --cargo <cargo> --out rust-crates.txt

MIT, BSD, ISC and the like ask for their text beside a program that has their code in it. Which crates that are is asked of cargo (offline:
they were all there for the build), and each crate's own files are read from cargo's folder. A text stands once, after the crates it came with."""
import argparse
import glob
import os
import re
import subprocess
import sys

# (a program's Rust, and the system it is built for: the PS5's is FreeBSD's as far as crates are concerned)
PROGRAMS = (("builder\\grapnel-next-builder.exe", "ps5-builder", "x86_64-pc-windows-gnullvm"),
            ("prepare\\longshot-game.exe", "longshot-rs", "x86_64-pc-windows-gnullvm"),
            ("kit\\rust\\liblongshot_rs.a", "longshot-rs", "x86_64-unknown-freebsd"))
TEXT = re.compile(r"^(licen[sc]e|copying|unlicense|notice|copyright)", re.I)


def crates_of(tree, cargo, package, target):
    """{(name, version): licence} of the crates from elsewhere in one program"""
    r = subprocess.run([cargo, "tree", "--locked", "--offline", "-p", package, "--target", target, "-e", "normal", "--prefix", "none",
                        "--format", "{p}|{l}"], cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if r.returncode:
        sys.exit("crate-licences: cargo tree -p %s --target %s: %s" % (package, target, r.stderr.strip()[-600:]))
    out = {}
    for line in r.stdout.splitlines():
        m = re.match(r"(\S+) v(\S+)(.*?)\|(.*)", line)
        if m and "(/" not in m[3]:   # (a path: this source's own)
            out[m[1], m[2]] = m[4].replace("(*)", "").strip()
    return out


def texts_of(folder):
    """The licence texts in a crate's folder, by file name; its authors if it brings none"""
    found = {}
    for d in (folder, *(os.path.join(folder, x) for x in ("LICENSES", "licenses"))):
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else ():
            p = os.path.join(d, f)
            if os.path.isfile(p) and (TEXT.match(f) or d != folder) and not f.endswith((".rs", ".py", ".sh")):
                with open(p, encoding="utf-8", errors="replace") as t:
                    text = t.read().replace("\r\n", "\n").replace("\t", "    ").strip("\n")
                if text.strip() and os.path.getsize(p) < 200000:
                    found[f] = text
    if found:
        return found, None
    with open(os.path.join(folder, "Cargo.toml"), encoding="utf-8") as t:
        m = re.search(r"^authors = \[(.*?)\]", t.read(), re.S | re.M)
    return {}, ", ".join(re.findall(r'"([^"]+)"', m[1])) if m else ""


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--tree", required=True)
    a.add_argument("--cargo", required=True)
    a.add_argument("--registry", default=os.path.expanduser("~/.cargo/registry/src"))
    a.add_argument("--out", required=True)
    a = a.parse_args()
    where, licence = {}, {}
    for program, package, target in PROGRAMS:
        for k, l in crates_of(a.tree, a.cargo, package, target).items():
            where.setdefault(k, []).append(program)
            licence[k] = l
    texts, bare = {}, []
    for (name, version) in sorted(where):
        folder = glob.glob(os.path.join(a.registry, "*", "%s-%s" % (name, version)))
        if not folder:
            sys.exit("crate-licences: %s %s is not in %s" % (name, version, a.registry))
        found, authors = texts_of(folder[0])
        for text in found.values():
            # (the same text, however its lines are broken)
            texts.setdefault(re.sub(r"\s+", " ", text).strip(), [text, []])[1].append("%s %s" % (name, version))
        if not found:
            bare.append("%s %s (%s): %s" % (name, version, licence[name, version] or "no licence named", authors or "no author named"))
    lines = ["The Rust crates inside this download's programs, and their licences", "=" * 67, "",
             "Each is by its own authors, from crates.io, unchanged. Where a crate offers a choice (MIT OR Apache-2.0), either holds.", ""]
    for program, _, _ in PROGRAMS:
        mine = sorted(k for k, v in where.items() if program in v)
        lines += ["%s, %d crates" % (program, len(mine)), "-" * 72] + ["%s %s: %s" % (*k, licence[k] or "see its text") for k in mine] + [""]
    if bare:
        lines += ["Crates that bring no text of their own, with their authors (the MIT text: below; Apache-2.0: beside this file)", "-" * 72] + bare + [""]
    lines += ["", "The texts", "========="]
    for text, names in sorted(texts.values(), key=lambda x: (-len(x[1]), x[1])):
        names = sorted(set(names))
        lines += ["", "-" * 100, "Of: " + ", ".join(names), "-" * 100, "", text]
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("crate-licences: %d crates, %d texts, %d crates with no text: %s (%d KB)" %
          (len(where), len(texts), len(bare), a.out, os.path.getsize(a.out) >> 10))


if __name__ == "__main__":
    main()
