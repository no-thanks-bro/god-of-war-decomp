#!/usr/bin/env python3
"""Checks tools/cppforms.py: a function that was read is written again as it was, and every step keeps it readable and legal.

    python3 tools/test_cppforms.py          needs neither the game nor the container
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cppforms as F  # noqa: E402

FAILED = []


def check(what, ok, more=""):
    print("%s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else "\n%s" % (more,)))
    if not ok:
        FAILED.append(what)


def main():
    ctx = F.Context("struct cObj { int no; float x; cObj* next; void draw(); };\ntypedef float Mtx[4][4];\nint get(int a);\n")
    src = "\n".join((
        "int cObj::find(cObj* p, int n)", "{", "    Mtx m;", "    int i;", "    float a = 1.0f, b;", "    int k = (n & 3) == 0 || (n > 4 && p->no);",
        "    b = a * (p->x - 2.0f) - (a - b);", "    /* all of them */", "    for (i = 0; i < n; i++) {", "        p[i].x = p[i].no = 0;",
        "        if (!p->next) {", "            continue;", "        } else if (k) {", "            m[i][0] = (float)i / -a;", "        } else {",
        "            break;", "        }", "        p->next->draw();", "    }", "    switch (n) {", "    case 1:", "        k = k ? *&n : get(n);", "        break;",
        "    }", "    MACRO { x }", "    return k;", "}")) + "\n"
    f = F.Function(src, ctx)
    t = f.text()
    check("cppforms.py: the text comes back", t == src.replace("a = 1.0f, b;", "a = 1.0f;\n    float b;").replace("MACRO { x }\n", "MACRO { x }\n"), t)
    check("cppforms.py: types", [f.typ(x) for x in f.body.walk() if x.k in ("mem", "cast") and x.v != (".", "draw")][:3] == ["int", "float", "float"])
    bad, seen = [], set()
    for k in range(600):
        g = F.change(f, random.Random(k), 1 + k % 3, list(F.STEPS))
        if g:
            u = g.text()
            seen.add(g.log[0].split(":")[0])
            if F.Function(u, ctx).text() != u or u.index("    MACRO") > u.index("return k") or u == t and len(g.log) == 1:
                bad.append(g.log)
    check("cppforms.py: every step gives a function that can be read again", not bad and len(seen) > 15, (bad[:3], len(seen)))
    f = F.Function("void f(cObj* p)\n{\n    int a;\n    int b;\n    a = p->no;\n    p->no = 2;\n    b = a;\n    get(b);\n    p->x = b;\n}\n", ctx)
    low = lambda u, *x: [u.index(y) for y in x] == sorted(u.index(y) for y in x)
    got = {F.change(f, random.Random(k), 3, ["move", "decl_order"]).text() for k in range(200)}
    bad = [u for u in got if not low(u, "int a", "a = p", "p->no = 2", "get(") or not low(u, "int b", "b = a", "get(", "p->x")]
    check("cppforms.py: only legal orders", len(got) > 3 and not bad, (len(got), bad[:1]))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
