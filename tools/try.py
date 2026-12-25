#!/usr/bin/env python3
"""Compile a source file and compare its functions with the original's.

    tools/dk.sh python3 tools/try.py src/x.cpp -f 0x121118             # one line + the first misses
    tools/dk.sh python3 tools/try.py src/x.cpp --all --data            # every function, and the data
    tools/dk.sh python3 tools/try.py src/x.cpp -f func_00121118 --variants scratch/v.cpp

FUNC (-f, repeatable) is an address (0x121118 or main:0x121118), a name as the compiler writes it, a readable name if
only one function has it, or OURS@0x121118 for a function that has another name in the source. func_00121118 is the name of a
function without one; a member or a function with arguments is then func_00121118__2A2 or func_00121118__FPv, and known by it.

  (default)     per function: MATCH or the score (equal instructions / the longer length), both
                lengths, [class] and what differs (tools/wall.py), the best score so far; then the
                first rows that differ
  --diff        ours and the original's side by side       --short   only the rows that differ
  --all         every function of the object; one that the image does not know is named and counts as a miss
  --data        also strings, constants, jump tables, tables, virtual tables against the original
  --variants F  versions separated by `//== NAME` lines; the text before the first one goes in
                front of each. A version replaces the function in SRC (or its INCLUDE_ASM line; at the
                end when SRC has neither); without SRC, head + version is the whole file. All are
                compiled in parallel; one line each, best first.   --version NAME  only that one
  --json        the results as JSON      --profile ID  --flags "..."  --add "..."   as in tools/cc.py
  --no-log      leave build/attempts.jsonl alone, and tell nobody about a match (else its text goes to tools/store.py)

The object is the one that the build links. A function still included as assembly is only a mark in it
(tools/fit.py puts the game's code there) and is left out here, so it can never count as a match.

A function, member or constant that does not exist: the three nearest real names are printed (tools/nearest.py).

`unnamed: x = main:0x...` under a MATCH: the original has no name for that address and neither do
our tables; the name was accepted. Give it that name (tools/given.py), the link needs it.

Attempt log: build/attempts.jsonl, one line per run and function (function, hash of its preprocessed
text, score). The same text again says so and is no new run; after 4 runs without a better score:
STALLED. Exit code: 0 all match, 1 something does not, 2 it does not compile.
"""
import argparse
import concurrent.futures as cf
import contextlib
import hashlib
import importlib
import json
import os
import re
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cc  # noqa: E402
import fit  # noqa: E402
import given  # noqa: E402
import objcmp  # noqa: E402
import store  # noqa: E402

LOG = os.environ.get("TRY_LOG") or os.path.join(ROOT, "build", "attempts.jsonl")
STALL = 4
JOBS = min(8, os.cpu_count() or 1)
SKIP = "-DSKIP_ASM"         # include_asm.h: INCLUDE_ASM leaves nothing at all in the object


def nearest():
    """tools/nearest.py; not a plain import, because it has no part in a result (store.scripts() counts the imports)."""
    return importlib.import_module("nearest")


def room(n):
    """Places for n versions (tools/heavy.py); a few need none. Not a plain import, for the same reason."""
    return importlib.import_module("heavy").places(500, "try.py --variants") if n > 8 else contextlib.nullcontext()


# ------------------------------------------------------------------ functions in source text
def mask(t):
    """t with comments and literals blanked, every position kept."""
    return re.sub(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'",
                  lambda m: re.sub(r"[^\n]", " ", m[0]), t, flags=re.S)


def closing(t, k, pair):
    """Index after the bracket that closes the one at k."""
    depth = 0
    while k < len(t):
        depth += (t[k] == pair[0]) - (t[k] == pair[1])
        k += 1
        if not depth:
            break
    return k


def spans(t, name):
    """[(start, end)] of the definitions of a function (mangled name) in C++ or assembly text."""
    m = re.search(r"^%s:" % re.escape(name), t, re.M)
    if m:
        start = m.start()
        while True:                                         # its .globl / .type lines
            p = t.rfind("\n", 0, max(start - 1, 0)) + 1
            if start and re.match(r"\s*\.(globl|global|type|ent|align|p2align)\b", t[p:start]):
                start = p
            else:
                break
        e = re.search(r"^\s*\.size\s+%s\b[^\n]*\n?" % re.escape(name), t[m.end():], re.M)
        return [(start, m.end() + e.end() if e else len(t))]
    import demangle
    t = mask(t)
    d = demangle.parse(name)
    base, cls = (d.base, d.cls) if d else (name, "")
    base = r"\s*".join(re.escape(x) for x in re.findall(r"\w+|\W", base) if x.strip())
    pats = [r"(?<![\w:])%s\s*\(" % base]
    if cls:
        pats.insert(0, r"\b%s\s*::\s*%s\s*\(" % (re.escape(cls.split("::")[-1]), base))
    elif re.fullmatch(r"func_[0-9A-Fa-f]{8}", name):         # a member that is known by its address only
        pats.append(r"\b\w+\s*::\s*%s\s*\(" % base)
    for pat in pats:
        out = []
        for m in re.finditer(pat, t):
            k = closing(t, m.end() - 1, "()")
            tail = k
            while k < len(t) and t[k] not in "{;=})":       # const, throw(), an initializer list
                k = closing(t, k, "()") if t[k] == "(" else k + 1
            if k >= len(t) or t[k] != "{" or "," in t[tail:k].split(":")[0]:
                continue
            start = t.rfind("\n", 0, m.start()) + 1
            prev = t.rfind("\n", 0, max(start - 1, 0)) + 1  # the return type on a line of its own
            if start and not t[start:m.start()].strip() and re.fullmatch(r"[\w\s*&:<>]*\w[\w\s*&:<>]*", t[prev:start]):
                start = prev
            out.append((start, closing(t, k, "{}")))
        if out:
            return out
    return []


def text_hash(pre, names):
    """Hash of the preprocessed text of the named functions (of the whole file if not found)."""
    parts = []
    for n in names:
        s = spans(pre, n)
        parts += [pre[a:b] for a, b in s] or [pre]
    return hashlib.sha1(" ".join(" ".join(parts).split()).encode("latin-1", "replace")).hexdigest()[:16]


def read_variants(path):
    with open(path, encoding="utf-8") as f:
        p = re.split(r"(?m)^//==[ \t]*(\S+)[^\n]*\n", f.read())
    names = p[1::2]
    if len(set(names)) != len(names):
        sys.exit("try.py: two versions have the same name in %s" % path)
    return p[0], list(zip(names, p[2::2]))


def substitute(src, name, new):
    """src with the definition of the function (or its INCLUDE_ASM line) replaced."""
    s = spans(src, name)
    if len(s) > 1:
        sys.exit("try.py: %d definitions fit %s; put the versions into a file of their own" % (len(s), name))
    if s:
        return src[:s[0][0]] + new + src[s[0][1]:]
    m = re.search(r"^[ \t]*INCLUDE_ASM\s*\([^)\n]*\b%s\s*\)\s*;?" % re.escape(name), src, re.M)
    return src[:m.start()] + new + src[m.end():] if m else src + "\n" + new


# ------------------------------------------------------------------ which original
def split_spec(spec):
    """'OURS@image:addr' | 'image:addr' | 'image:name' | name -> (our name or None, image or None, rest)"""
    ours, at, rest = spec.partition("@")
    if not at:
        ours, rest = None, spec
    m = re.match(r"(\w+):(?!:)(.+)$", rest)
    return (ours, m.group(1), m.group(2)) if m else (ours, None, rest)


def name_in(spec, org):
    """The name that the source has for the function of an -f value, as far as the value and our tables tell."""
    ours, _, rest = split_spec(spec)
    f = org.img.func(int(rest, 16)) if rest.startswith("0x") else org.func(rest)
    return ours or (org.label(f) if f and org.resolve(rest) is None else rest)


class Object(objcmp.Obj):
    """An object without the marks of INCLUDE_ASM: their names are undefined, as those of other files are.
    marks: {name: (section, offset, size)}"""

    def __init__(self, path):
        e = fit.Elf(open(path, "rb").read())
        self.marks = {}
        for s in e.syms:
            if s[3] & 15 == fit.FUNC and s[2] == 8 and 0 < s[5] < len(e.sh) and \
                    bytes(e.body[s[5]][s[1]:s[1] + 8]) == struct.pack("<2I", fit.STUB, 0):
                self.marks[e.sym_name(s)] = (s[5], s[1], s[2])
                s[1:] = [0, 0, fit.GLOBAL << 4, 0, 0]
        if self.marks:
            with tempfile.NamedTemporaryFile() as f:
                f.write(e.pack())
                f.flush()
                super().__init__(f.name)
        else:
            super().__init__(path)

    def clean(self):
        """No reference goes to a mark by its place instead of by its name."""
        at = {(shn, off + k) for shn, off, size in self.marks.values() for k in range(size)}
        return not at or not any((r.sec, r.off + (self.where[r.sym][1] if r.sym else 0)) in at
                                 for k in range(len(self.secs)) for r in self.refs(k).values() if r.sec is not None)


def build(src, *how):
    """(cc.Result, Object) of a source file; how: profile, flags, image, add."""
    c = cc.compile(src, *how)
    return c, Object(c.obj)


def pick(obj, org, spec):
    """(name in the object, original Func) of one -f value. Raises LookupError."""
    ours, im, rest = split_spec(spec)
    if im and im != org.name:
        raise LookupError("%s: there is no image %s, only %s" % (spec, im, org.name))
    if re.fullmatch(r"0x[0-9A-Fa-f]+", rest):
        f = org.img.func(int(rest, 16))
    else:
        f = org.func(rest)
        same = [] if f else org.alike(rest)
        if same:
            raise LookupError("%s: %d functions are called that: %s" % (rest, len(same), " ".join(org.at[a] for a in same[:6])))
    if not f:
        raise LookupError("%s: no such function in the game%s" % (rest, nearest().hint(rest, org.name)))
    cand = [ours] if ours else [org.label(f), f.name, rest] + sorted(n for n in obj.funcs if org.resolve(n) == f.addr)
    for n in cand:
        if n in obj.funcs:
            return n, f
    have = sorted(obj.funcs)
    near = nearest().function(cand[0], among=set(have)) if len(have) > 6 else []
    raise LookupError("%s is not in the object (it has: %s%s)" % (
        cand[0], " ".join([g[0] for g in near] or have[:6]) or "no function",
        " and %d others" % (len(have) - (len(near) or 6)) if len(have) > 6 else ""))


def originals(obj, org):
    """{our function name: original address} for every function of the object that the game has."""
    at = {n: org.resolve(n) for n in obj.funcs}
    return {n: a for n, a in at.items() if a is not None and org.img.func(a)}


def left_out(obj, org, res, src):
    """[text] for each function of the object that was compared with nothing, or with one of another file."""
    import progress
    static = {s[0] for s in obj.syms if s[4] == 0}
    lo, hi = progress.unit_range(cc.rel(src))
    known = {r.name for r in res if r.name not in static or lo <= r.addr < hi}
    lost = sorted((n for n in obj.funcs if n not in known), key=lambda n: obj.funcs[n][:2])
    out = ["%s: NOT COMPARED, the game has no function of this name%s" % (n, " in this file" if n in static else "") for n in lost]
    if lost and hi < 1 << 32:
        out += progress.not_compared(obj, org, [r for r in res if lo <= r.addr < hi], lo, hi, given.table_of(cc.rel(src)))
    return len(lost), out


def layout(obj, res):
    """Where the data of the file has another order than the original's. The linker left out data that nothing used, so
    distances are not compared; and what weak functions use comes from the first file that has it."""
    out, seen = [], {}
    weak = {s[0] for s in obj.syms if s[4] == 2}
    for r in res:
        if r.name in weak:
            continue
        for (shn, off), addr in r.local.items():
            seen.setdefault(shn, {}).setdefault(off, (addr, r.name))
    for shn, at in sorted(seen.items()):
        if shn in obj.bss:
            continue
        rows = sorted((off, a, n) for off, (a, n) in at.items())
        for (o1, a1, n1), (o2, a2, n2) in zip(rows, rows[1:]):
            if a2 < a1:
                out.append("%s: +0x%X (%s) and +0x%X (%s) are 0x%X apart, in the original -0x%X" % (
                    obj.names[shn], o1, n1, o2, n2, o2 - o1, a1 - a2))
    return out


def evaluate(src, specs, image="main", every=False, data=False, profile=None, flags=None, add="", home=None, order=None, lost=None, ready=None):
    """Compile and compare. -> (cc.Result, [objcmp.Result], [data rows], [errors]).
    home: the source file that src is a version of. order: a list that gets what layout() finds.
    lost: with every, a list that gets left_out(): the number of functions without an original, and what to say about them.
    ready: what build() gave for the same source and settings."""
    r, obj = ready or build(src, profile, flags, image, add)
    if not obj.clean():
        r, obj = build(src, profile, flags, image, (add + " " + SKIP).strip())
    org = original(image)
    fmap, res, errs, todo = originals(obj, org), [], [], []
    for s in specs:
        try:
            todo.append(pick(obj, org, s))
        except LookupError as e:
            errs.append(str(e))
    if every:
        done = {n for n, _ in todo}
        todo += [(n, org.img.func(a)) for n, a in fmap.items() if n not in done and n in obj.funcs]
    fmap = {**fmap, **{n: f.addr for n, f in todo}}
    for n, f in todo:
        res.append(objcmp.compare(obj, n, org, f, fmap))
    if lost is not None and every:
        lost += left_out(obj, org, res, home or src)
    if order is not None and every and all(x.match for x in res):
        order += layout(obj, res)
    return r, res, objcmp.compare_data(obj, org, res, fmap) if data else [], errs


_ORG = {}


def original(image="main"):
    if image not in _ORG:
        _ORG[image] = objcmp.Original(image)
    return _ORG[image]


# ------------------------------------------------------------------ the attempt log
def history(ref):
    out = []
    if os.path.exists(LOG):
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                if '"%s"' % ref in line:
                    d = json.loads(line)
                    if d["f"] == ref:
                        out.append(d)
    return out


def log_run(ref, name, texthash, key, score, match, extra=None):
    """Append this run; -> the text for the end of the function's line, and the STALLED line or ''."""
    old = history(ref)
    runs = [d for d in old if not d.get("same")]
    same = next((d for d in reversed(runs) if d["h"] == texthash and (d["k"] == key or d["s"] == round(score, 2))), None)
    n = same["r"] if same else len(runs) + 1
    d = {"f": ref, "n": name, "h": texthash, "k": key, "s": round(score, 2), "m": match, "r": n}
    if same:
        d["same"] = 1
    d.update(extra or {})
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.write(fd, (json.dumps(d, separators=(",", ":")) + "\n").encode())
    os.close(fd)
    if not same:
        runs.append(d)
    best = max(runs, key=lambda x: (x["m"], x["s"], -x["r"]))
    if same:
        note = "same text as run %d: not a new result" % n
    elif best is d:
        note = "run %d, best so far" % n if len(runs) > 1 else "run 1"
    else:
        note = "run %d, best %.1f%% in run %d" % (n, best["s"], best["r"])
    stalled = ""
    if not match and not best["m"] and len(runs) - best["r"] >= STALL:
        stalled = "STALLED: change the approach or park (best %.1f%% in run %d)" % (best["s"], best["r"])
    return note, stalled


def share(src, text, res, image):
    """The text of a function that matches goes to the store: tools/similar.py and sisters.py show it in every working copy."""
    if not res.match or os.path.splitext(src)[1] not in (".c", ".cpp"):
        return
    s = spans(text, res.name)
    if len(s) == 1:
        store.keep_match("%s:0x%x" % (image, res.addr), res.name, src, text[s[0][0]:s[0][1]].strip("\n") + "\n")


# ------------------------------------------------------------------ output
def asm(w, addr, ref):
    import rabbitizer
    t = rabbitizer.Instruction(w, vram=addr, category=rabbitizer.InstrCategory.R5900).disassemble()
    t = re.sub(r"\s+", " ", t)
    if ref:
        t = re.sub(r"(func_[0-9A-Fa-f]+|\(0x[0-9A-Fa-f]+[^()]*\)|-?0x[0-9A-Fa-f]+|(?<![\w$])-?\d+(?=\(|$))", lambda m: ref[1], t, count=1)
    return t


def row_text(res, row, width=46):
    i, j, ok, why = row
    a = asm(res.comp[j], res.addr + 4 * j, res.crefs.get(j)) if j is not None else ""
    b = asm(res.orig[i], res.addr + 4 * i, res.orefs.get(i)) if i is not None else ""
    pos = "%4X" % (4 * i) if i is not None else "   -"
    return "  %s %s %-*s %s" % (pos, " " if ok else "|" if a and b else "<" if a else ">", width, a, b)


def show_rows(res, mode):
    bad = [k for k, r in enumerate(res.rows) if not r[2]]
    if mode == "diff":
        keep = range(len(res.rows))
    elif mode == "short":
        keep = bad
    else:
        first = bad[0] if bad else 0
        keep = [k for k in range(max(0, first - 2), min(len(res.rows), first + 6))]
    print("       %-47s %s" % ("ours", "original"))
    last = None
    for k in keep:
        if last is not None and k != last + 1:
            print("       ...")
        print(row_text(res, res.rows[k]))
        last = k


def head(res):
    if res.match:
        return "MATCH   %s  %d" % (res.name, res.n_orig)
    return "%6.2f%% %s  ours %d, original %d  [%s] %s" % (res.score, res.name, res.n_comp, res.n_orig, res.cls, res.detail)


def as_json(res, image, note=""):
    return dict(name=res.name, original="%s:0x%x" % (image, res.addr), match=res.match, score=round(res.score, 2),
                ours=res.n_comp, orig=res.n_orig, cls=res.cls, detail=res.detail, unnamed=res.unnamed,
                notes=res.notes, log=note)


def report(res, image, note, stalled, mode):
    print(head(res) + ("  (%s)" % note if note else ""))
    for n, a in sorted(res.unnamed.items()):
        print("        unnamed: %s = %s:0x%X" % (n, image, a))
    for n in res.notes:
        print("        " + n)
    if not res.match or mode == "diff":
        show_rows(res, mode)
    if stalled:
        print(stalled)


def run_variants(a, image="main"):
    prefix, vs = read_variants(a.variants)
    if a.version:
        vs = [v for v in vs if v[0] in a.version.split(",")]
    if not vs:
        sys.exit("try.py: no version in %s" % a.variants)
    ext = os.path.splitext(a.src or a.variants)[1]
    text = open(a.src, encoding="utf-8").read() if a.src else ""
    name = name_in(a.func[0], original(image))
    base = os.path.dirname(cc.rel(a.src or a.variants))
    tmp = os.path.join(ROOT, "build", "variants")
    os.makedirs(tmp, exist_ok=True)
    unit = cc.config().get("units", {}).get(cc.rel(a.src), {}) if a.src else {}

    flags = a.flags                                 # those of the unit: its -O is found by its name in src/
    if flags is None and a.src:
        flags = " ".join(cc.settings(a.src, a.profile, None, image)[2]["cflags"])

    def one(v):
        # not beside the source (a build must never see it): its folder goes on the include path
        whole = substitute(text, name, prefix + v[1]) if a.src else prefix + v[1]
        with tempfile.TemporaryDirectory(dir=tmp) as d:
            p = os.path.join(d, os.path.basename(a.src or "variant" + ext))
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(whole)
            try:
                return v[0], evaluate(p, a.func[:1], image, home=a.src or None, profile=a.profile or unit.get("profile"),
                                      flags=flags,
                                      add=" ".join(x for x in (unit.get("add"), (unit.get("images") or {}).get(image),
                                                               a.add, "-I" + (base or ".")) if x))
            except cc.CompileError as e:
                return v[0], str(e)
    with room(len(vs)), cf.ThreadPoolExecutor(max(1, min(JOBS, a.jobs))) as ex:
        got = list(ex.map(one, vs))
    good = [(n, e[1][0], e[0]) for n, e in got if not isinstance(e, str) and e[1]]
    good.sort(key=lambda x: (-x[1].match, -x[1].score))         # stable: the first written wins a tie
    out = {"variants": [dict(as_json(r, image), version=n) for n, r, _ in good], "errors": {}}
    for n, e in got:
        if isinstance(e, str) or not e[1]:
            out["errors"][n] = e if isinstance(e, str) else "; ".join(e[3])
    note = stalled = ""
    if good:
        n, r, c = good[0]
        if not a.no_log:
            h = hashlib.sha1("".join(sorted(text_hash(c2.pre, [r2.name]) for _, r2, c2 in good)).encode()).hexdigest()[:16]
            note, stalled = log_run("%s:0x%x" % (image, r.addr), r.name, h, h, r.score, r.match, {"v": n, "of": len(vs)})
        out["best"] = n
        if not a.no_log:
            share(cc.rel(a.src or a.variants), next(v[1] for v in vs if v[0] == n), r, image)
    if a.json:
        out["log"] = note
        print(json.dumps(out, indent=1))
    else:
        for n, r, _ in good[:a.top]:
            print("%-16s %s" % (n, "MATCH" if r.match else "%6.2f%% ours %d [%s] %s" % (r.score, r.n_comp, r.cls, r.detail[:110])))
        if len(good) > a.top:
            print("... %d more (--top N)" % (len(good) - a.top))
        for n, e in out["errors"].items():
            print("%-16s ERROR %s" % (n, " / ".join(l for l in e.strip().split("\n")[:3])))
        for x in nearest().explain("\n".join(out["errors"].values()), a.src and cc.rel(a.src)):
            print("  " + x)
        if good:
            print("best: %s" % good[0][0])
            report(good[0][1], image, note, stalled, a.mode)
    return 0 if good and good[0][1].match else 1 if good else 2


def main():
    store.SHARE = False
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?")
    ap.add_argument("-f", dest="func", action="append", nargs="+", default=[])
    ap.add_argument("--diff", dest="mode", action="store_const", const="diff", default="")
    ap.add_argument("--short", dest="mode", action="store_const", const="short")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--data", action="store_true")
    ap.add_argument("--variants")
    ap.add_argument("--version")
    ap.add_argument("--profile")
    ap.add_argument("--flags")
    ap.add_argument("--add", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--top", type=int, default=12, help="variants listed (default 12)")
    ap.add_argument("-j", "--jobs", type=int, default=JOBS, help="compiles at a time, at most %d" % JOBS)
    a = ap.parse_args(cc.glue(sys.argv[1:]))
    a.func = [x for group in a.func for x in group]
    if not (a.src or a.variants) or not (a.func or a.all):
        ap.error("SRC (or --variants) and -f FUNC or --all are needed")
    if a.variants:
        if len(a.func) != 1:
            ap.error("--variants needs exactly one -f FUNC")
        return run_variants(a)
    code, js, im = 0, [], "main"
    order, lost = [], []
    try:
        c, res, data, errs = evaluate(a.src, a.func, im, a.all, a.data, a.profile, a.flags, a.add, order=order, lost=lost)
    except cc.CompileError as e:
        lines = str(e).split("\n")
        print("COMPILE ERROR %s: %s" % (a.src, "\n".join(lines[:25] + (["..."] if len(lines) > 25 else []))))
        for x in nearest().explain(str(e), cc.rel(a.src)):
            print("  " + x)
        return 2
    log = [x for x in c.log.strip().split("\n") if x.strip()]
    if any("warning" in x or "error" in x for x in log) and not a.json:
        print("warnings:\n  " + "\n  ".join(log[:10]))
    n = 0
    with open(a.src, encoding="utf-8", errors="replace") as f:
        text = f.read()
    for r in sorted(res, key=lambda r: r.match) if a.all else res:
        note = stalled = ""
        if not a.no_log:
            note, stalled = log_run("%s:0x%x" % (im, r.addr), r.name, text_hash(c.pre, [r.name]), c.key, r.score, r.match)
            share(cc.rel(a.src), text, r, im)
        js.append(as_json(r, im, note))
        n += r.match
        if a.json or (a.all and r.match and not r.unnamed and not a.mode and len(res) > 12):
            continue
        report(r, im, "" if r.match and a.all else note, stalled, a.mode)
    missing, texts = lost or (0, [])
    for e in errs + texts + ["data order, " + x for x in order]:
        print("ERROR " + e, file=sys.stderr if a.json else sys.stdout)
    bad = [d for d in data if d[0] is False]
    if a.data and a.json:
        js.append({"data": [dict(ok=o, what=w, detail=d) for o, w, d in data]})
    elif a.data:
        for o, w, d in data:
            if not o:
                print("data %s  %s: %s" % ("DIFF" if o is False else "  ? ", w, d))
        print("data: %d equal, %d different, %d without a known address" % (
            sum(1 for d in data if d[0]), len(bad), sum(1 for d in data if d[0] is None)))
    if a.all and not a.json:
        print("%d of %d functions match" % (n, len(res) + missing))
    if missing or errs or order or bad or n < len(res) or not res:
        code = 1
    if a.json:
        print(json.dumps(js, indent=1))
    return code


if __name__ == "__main__":
    import cap
    cap.limit('try')
    sys.exit(main())
