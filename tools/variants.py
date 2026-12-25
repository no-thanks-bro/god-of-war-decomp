#!/usr/bin/env python3
"""Many spellings of one function from a template, as a file for tools/try.py --variants.

    tools/dk.sh python3 tools/variants.py T.cpp --list                 the parts and their keys
    tools/dk.sh python3 tools/variants.py T.cpp P=* ORD=* -o v.cpp     chosen parts, all keys
    tools/dk.sh python3 tools/variants.py --sweep v.cpp [NAME] -o w.cpp    random legal statement orders
    tools/dk.sh python3 tools/try.py src/x.cpp -f FUNC --variants v.cpp

Template:
    extern int gX[];              <- text before the first //%% line: shared by all versions
    //%% BASE                     <- the function, @{NAME} where a part goes
    void func_00121118() {
        @{P}
        @{ORD}
    }
    //%% P ptr                    <- part P, key ptr (the first key is the default)
    int *w = gX;
    //%% P ref
    Foo &w = foo;
    //%%perm ORD                  <- lines (or blocks between `//--` lines) to permute;
    int a = 1;                       keys are orders: 01 (as written), 10, ...
    int b = 2;
A part may use other parts. Selection: NAME=key1,key2 or NAME=* ; parts not named keep their first
key; no selection at all = every key of every part. More than --max combinations (200): a random
choice of that many (--seed), always with the first; never silently, the count is printed.

--sweep moves one to six one-line assignments inside runs of assignments, never over a statement
that writes what they read or the other way round (names only: read a winner before using it).
"""
import argparse
import itertools
import math
import os
import random
import re
import sys

PH = re.compile(r"@\{(\w+)\}")
ASSIGN = re.compile(r"((?:\*\s*)?[A-Za-z_][\w.\[\]>\-+ ]*?) ([-+*/|&^]?)= (.*);$")
DECL = re.compile(r"(?:const )?[A-Za-z_]\w* [*&A-Za-z_]")


def die(msg):
    sys.exit("variants.py: " + msg)


def parse(text):
    """-> (head, base, {part: [(key, text)] or, for a perm part, a list of items})."""
    c = re.split(r"(?m)^//%%(perm)?[ \t]+(\w+)(?:[ \t]+(\S+))?[ \t]*\n", text)
    base, parts = None, {}
    for k in range(1, len(c), 4):
        perm, name, key, body = c[k], c[k + 1], c[k + 2], c[k + 3].rstrip("\n")
        if perm:
            it = re.split(r"(?m)^//--[^\n]*\n?", body + "\n") if re.search(r"(?m)^//--", body) else body.split("\n")
            parts[name] = [x.strip("\n") for x in it if x.strip()]
            if len(parts[name]) > 9:
                die("perm part %s: at most 9 items" % name)
        elif name == "BASE":
            base = body
        elif key is None:
            die("part %s has no key (//%%%% %s KEY)" % (name, name))
        else:
            parts.setdefault(name, []).append((key, body))
    if base is None:
        die("no `//%% BASE` section")
    return c[0], base, parts


def is_perm(p):
    return isinstance(p[0], str)


def count(p):
    return math.factorial(len(p)) if is_perm(p) else len(p)


def keys(p):
    return ["".join(map(str, o)) for o in itertools.permutations(range(len(p)))] if is_perm(p) else [k for k, _ in p]


def value(p, key):
    return "\n".join(p[int(c)] for c in key) if is_perm(p) else dict(p)[key]


def fill(text, vals, depth=0):
    if depth > 8:
        die("a part contains itself")

    def one(m):
        if m[1] not in vals:
            die("@{%s}: no such part" % m[1])
        v = fill(vals[m[1]], vals, depth + 1)
        ind = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
        return v.replace("\n", "\n" + ind) if not ind.strip() else v
    return PH.sub(one, text)


def used_parts(head, base, parts):
    used, todo = [], PH.findall(head) + PH.findall(base)
    while todo:
        n = todo.pop(0)
        if n in parts and n not in used:
            used.append(n)
            todo += PH.findall("\n".join(x if isinstance(x, str) else x[1] for x in parts[n]))
    return used


def expand(text, select=None, cap=200, seed=1):
    """-> (variants file text, number written, number of combinations)."""
    head, base, parts = parse(text)
    used = used_parts(head, base, parts)
    lists = []
    for n in used:
        if not select:
            lists.append(keys(parts[n]))
        elif n in select:
            want = keys(parts[n]) if select[n] == ["*"] else select[n]
            bad = set(want) - set(keys(parts[n]))
            if bad:
                die("part %s has no key %s" % (n, " ".join(sorted(bad))))
            lists.append(want)
        else:
            lists.append(keys(parts[n])[:1])
    for n in select or {}:
        if n not in used:
            die("no part %s in use" % n)
    total = math.prod(len(x) for x in lists)
    if total <= cap:
        combos = list(itertools.product(*lists))
    else:
        pick = sorted({0} | set(random.Random(seed).sample(range(1, total), cap - 1)))
        combos = []
        for x in pick:
            c = []
            for lst in reversed(lists):
                x, r = divmod(x, len(lst))
                c.append(lst[r])
            combos.append(tuple(reversed(c)))
    shared = not PH.search(head)
    out, seen = [head.rstrip("\n") + "\n" if shared and head.strip() else ""], set()
    for c in combos:
        vals = {n: value(parts[n], k) for n, k in zip(used, c)}
        body = fill(base if shared else head.rstrip("\n") + "\n" + base, vals)
        if body not in seen:
            seen.add(body)
            out.append("//== %s\n%s\n" % ("_".join(c) or "base", body))
    return "".join(out), len(seen), total


# ------------------------------------------------------------------ random legal orders
def access(line):
    """(written names, read names, stores through memory, reads memory) of a simple assignment."""
    m = ASSIGN.match(line)
    if not m or DECL.match(line) or "(" in m[3]:
        return None
    lhs, op, rhs = m[1].strip(), m[2], m[3]
    names = lambda s: set(re.findall(r"(?<![\w.>])[A-Za-z_]\w*", s))
    if re.fullmatch(r"\w+", lhs):
        return {lhs}, names(rhs) | ({lhs} if op else set()), False, bool(re.search(r"->|\[|\*\w", rhs))
    return {"@" + lhs}, names(rhs) | names(lhs) | ({"@" + lhs} if op else set()), True, bool(re.search(r"->|\[|\.", rhs))


def clash(a, b):
    (w1, r1, s1, m1), (w2, r2, s2, m2) = a, b
    return (s1 and m2) or (m1 and s2) or bool(w1 & w2 or w1 & r2 or r1 & w2)


def sweep(text, name=None, cap=200, seed=1):
    p = re.split(r"(?m)^//== (\S+).*\n", text)
    versions = dict(zip(p[1::2], p[2::2]))
    if not versions or (name and name not in versions):
        die("no version %s" % (name or "at all"))
    lines = versions[name or p[1]].rstrip("\n").split("\n")
    acc, runs, cur = [access(x.strip()) for x in lines] + [None], [], []
    for i, a in enumerate(acc):
        if a:
            cur.append(i)
        else:
            if len(cur) > 1:
                runs.append(cur)
            cur = []
    if not runs:
        die("no two assignments in a row")
    rnd, seen, out = random.Random(seed), {"\n".join(lines)}, [p[0]]
    for _ in range(cap * 50):
        if len(seen) > cap:
            break
        new = list(lines)
        for run in rnd.sample(runs, min(len(runs), rnd.randint(1, 2))):
            o = list(run)
            for _ in range(rnd.randint(1, 3)):
                i, d = rnd.randrange(len(o)), rnd.choice((-1, 1))
                for _ in range(rnd.randint(1, 6)):
                    if not 0 <= i + d < len(o) or clash(acc[o[i]], acc[o[i + d]]):
                        break
                    o[i], o[i + d] = o[i + d], o[i]
                    i += d
            for x, y in zip(run, o):
                new[x] = lines[y]
        t = "\n".join(new)
        if t not in seen:
            seen.add(t)
            out.append("//== S%d_%d\n%s\n" % (seed, len(seen) - 1, t))
    return "".join(out), len(seen) - 1, len(runs)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("select", nargs="*")
    ap.add_argument("-o", "--out")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--max", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    with open(a.file, encoding="utf-8") as f:
        text = f.read()
    if a.list:
        for n, p in parse(text)[2].items():
            print("%-8s %s" % (n, "%d items, %d orders" % (len(p), count(p)) if is_perm(p) else " ".join(keys(p))))
        return 0
    if a.sweep:
        out, n, runs = sweep(text, a.select[0] if a.select else None, a.max, a.seed)
        msg = "%d orders of %d runs of assignments" % (n, runs)
    else:
        sel = {}
        for s in a.select:
            k, eq, v = s.partition("=")
            if not eq:
                die("%r: use NAME=key1,key2 or NAME=*" % s)
            sel[k] = v.split(",")
        out, n, total = expand(text, sel, a.max, a.seed)
        msg = "%d versions%s" % (n, "" if total <= a.max else ", a random choice of %d combinations" % total)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(out)
        print("%s: %s" % (os.path.basename(a.out), msg))
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
