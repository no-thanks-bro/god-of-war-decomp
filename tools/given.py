#!/usr/bin/env python3
"""The names given to functions and variables (the game has no symbol table): the one reader of them.

    tools/dk.sh python3 tools/given.py [IMAGE:0xADDR | NAME]     check them all; show one

They stand in tables with the columns image,addr,name (image is always main, the name as the compiler writes it:
update__5cFoof, _vt$5cFoo for a virtual table; `tools/demangle.py --mangle` makes it):
    config/symbols/<unit>.csv            of a source file of the main program, src/<unit>.cpp
    config/symbols.csv                   what belongs to no source file
An address has one name and a name one address, over all tables together, and neither may be one of the known
library functions already (their names stand in config/functions.csv). Everything else is an error that names both places.

    names(image)     {address: name}
    digest(image)    hash of them, for the keys of tools/store.py
    table_of(src)    the table for the names of a source file
    files()          the tables that exist
    address_in(name) the address in a made-up name (func_00121118__2A2), or None
    folders()        where a new table would appear, for build.ninja
"""
import collections
import csv
import functools
import hashlib
import importlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMMON, FOLDER = "config/symbols.csv", "config/symbols"
HEAD = ["image", "addr", "name"]
ADDRESS = re.compile(r"0x[0-9A-Fa-f]{1,8}$")
NAME = re.compile(r"[\w$.]+$")
MADE_UP = re.compile(r"(?:func|D)_([0-9A-F]{8})(?![0-9A-Za-z])")      # what our tools call a place without a name
SAYS = re.compile(r"(?:(?:func|D)_([0-9A-F]{8})(?:$|__)|_vt\$\d+Class_([0-9A-F]{8})$)")
Given = collections.namedtuple("Given", "image addr name where")


def address_in(name):
    """The address that a made-up name says: func_00121118, func_00121118__2A2 (what the compiler makes of it for a member or a
    function with arguments), D_0029CA9C, _vt$14Class_002B8DD0 (the virtual table of a class without a name). None for any other."""
    m = SAYS.match(name)
    return int(m[1] or m[2], 16) if m else None


def folders(root=ROOT):
    return [d for d in ("config", FOLDER) if os.path.isdir(os.path.join(root, d))]


def files(root=ROOT):
    out = [COMMON] if os.path.exists(os.path.join(root, COMMON)) else []
    for d in folders(root)[1:]:
        out += [d + "/" + n for n in sorted(os.listdir(os.path.join(root, d))) if n.endswith(".csv")]
    return out


def table_of(src):
    """src/pad.cpp -> config/symbols/pad.csv"""
    return "%s/%s.csv" % (FOLDER, os.path.splitext(src.replace(os.sep, "/"))[0].split("src/", 1)[-1])


def read(root=ROOT):
    """-> [Given], [what is wrong with the lines themselves]"""
    out, bad = [], []
    for path in files(root):
        with open(os.path.join(root, path), newline="", encoding="utf-8") as f:
            r = csv.reader(f)
            if next(r, None) != HEAD:
                bad.append("%s: the first line has to be %s" % (path, ",".join(HEAD)))
                continue
            for x in r:
                where = "%s:%d" % (path, r.line_num)
                if not x:
                    continue
                if len(x) != 3 or not x[0] or not ADDRESS.match(x[1]) or not NAME.match(x[2]):
                    bad.append("%s: not a line image,0xADDRESS,name: %s" % (where, ",".join(x)))
                    continue
                g = Given(x[0], int(x[1], 16), x[2], where)
                m = MADE_UP.match(g.name)
                if m and int(m[1], 16) != g.addr:
                    bad.append("%s: %s is the name of another address than 0x%x" % (where, g.name, g.addr))
                out.append(g)
    return out, bad


def of_the_game(root=ROOT):
    """[Given] of the library functions that are known by name (config/functions.csv)"""
    p = os.path.join(root, "config", "functions.csv")
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return [Given(r["image"], int(r["addr"], 16), r["name"], "config/functions.csv") for r in csv.DictReader(f)
                if not MADE_UP.match(r["name"])]


def clashes(given, game):
    """What two lines, or a line and the game, say differently (or twice)."""
    out, at, called = [], {}, {}
    for g in game:
        at.setdefault((g.image, g.addr), g)
        called.setdefault((g.image, g.name), g)
    for g in given:
        a, b = at.setdefault((g.image, g.addr), g), called.setdefault((g.image, g.name), g)
        if a is not g and a.name == g.name:
            out.append("%s:0x%x has the name %s twice: %s and %s" % (g.image, g.addr, g.name, a.where, g.where))
            continue
        if a is not g:
            out.append("%s:0x%x has two names: %s in %s, %s in %s" % (g.image, g.addr, a.name, a.where, g.name, g.where))
        if b is not g:
            out.append("%s: %s has two addresses: 0x%x in %s, 0x%x in %s" % (g.image, g.name, b.addr, b.where, g.addr, g.where))
    return out


def stop(bad):
    if bad:
        raise SystemExit("given.py: " + "\ngiven.py: ".join(bad[:20]))


@functools.lru_cache(None)
def every(root=ROOT):
    """{image: {address: name}}; stops with a message when the tables contradict each other or the game."""
    rows, bad = read(root)
    stop(bad + clashes(rows, of_the_game(root) if rows else []))
    out = {}
    for g in rows:
        out.setdefault(g.image, {})[g.addr] = g.name
    return out


def names(image, root=ROOT):
    return every(root).get(image, {})


def digest(image, root=ROOT):
    return hashlib.sha256(repr(sorted(names(image, root).items())).encode()).hexdigest()[:40]


def check(load, images):
    """The same, and only places that exist in the program. load: tools/image.py's."""
    rows, bad = read()
    game = of_the_game() if rows else []
    for n in sorted({g.image for g in rows}):
        mine = [g for g in rows if g.image == n]
        if n not in images:
            bad += ["%s: there is no image %s" % (g.where, n) for g in mine]
            continue
        m = load(n)
        bad += ["%s: %s has nothing at 0x%x" % (g.where, n, g.addr) for g in mine if not m.section(g.addr)]
    stop(bad + clashes(rows, game))
    return len(rows)


def main(args):
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    image = importlib.import_module("image")             # not `import`: tools/store.py would add it to every key
    n = check(image.load, image.names())
    if not args:
        print("%d given names in %d tables" % (n, len(files())))
        return 0
    i, _, a = args[0].rpartition(":")
    found = [g for g in read()[0] if g.name == args[0] or i and g.image == i and ADDRESS.match(a) and g.addr == int(a, 16)]
    print("\n".join("%s:0x%x %s  %s" % (g.image, g.addr, g.name, g.where) for g in found) or "no given name")
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
