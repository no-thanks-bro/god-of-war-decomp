#!/usr/bin/env python3
"""Searches the source form of a C++ or C function that nearly matches.

    tools/dk.sh python3 tools/permute.py src/x.cpp -f 0x121118                       the function as it stands in the file
    tools/dk.sh python3 tools/permute.py src/x.cpp -f 0x121118 --from scratch/f.cpp  a version from another file
    options: --minutes N (10)  -j N (8, at most 8)  --seed N  --steps move,width,...
             --odd         also steps that no programmer would take (empty tests, do while (0), x = x)
             -o F          the best version goes there; the others with the same result to F.1, F.2, ...
             --print       only write the function as the tool reads it, and its score
             --test N      spoil the function with N steps first and look whether the search finds it again
             --list        the steps

It changes the text in small steps (tools/cppforms.py), compiles many versions at the same time with the
compiler and the flags of the file, keeps the better ones, the equal ones and a few that are a little worse, and
goes on from there. The score is the one of tools/try.py. Between versions of the same score `cost` decides: a wrong
register or number costs less than a wrong instruction. At the end every change that brings nothing is taken back, and
the difference to the first version is printed. A result is one form of many: read it before it is used.

It is fast because the headers are preprocessed only once, the other functions of the file are left out, and only
versions with new assembly text go to the assembler. The first version must have the same score both ways, else the
whole file is compiled each time. The best version is compiled in the whole file at the end.
"""
import argparse
import atexit
import difflib
import hashlib
import multiprocessing as mp
import os
import random
import re
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cc  # noqa: E402
import cppforms as F  # noqa: E402
import heavy  # noqa: E402
import objcmp  # noqa: E402
import ps2as  # noqa: E402
import store  # noqa: E402
import wall  # noqa: E402
import importlib  # noqa: E402

T = importlib.import_module("try")
CUT = "int permute_cut_%d;"
BATCH = 12                      # versions that go through the preprocessor together
POOL = 40                       # versions the search goes on from


# ------------------------------------------------------------------ compiling one function
def chunks(t):
    """The pieces of a preprocessed file at the outermost level."""
    m, k, start, depth = T.mask(t), 0, 0, 0
    for x in re.finditer(r"[(){};]", m):
        c, k = x[0], x.end()
        depth += (c in "({") - (c in ")}")
        if depth == 0 and (c == ";" or c == "}" and not re.match(r"\s*(?:[;,)=]|\w+\s*[;\[,=])", m[k:k + 200])):
            yield t[start:k]
            start = k
    yield t[start:]


def without_bodies(t):
    """The text without the ordinary functions: a declaration stays of those that are no members."""
    out = []
    for c in chunks(t):
        m = T.mask(c)
        head = m.split("{")[0]
        if re.match(r"\s*(?:(?:__)?asm(?:__)?\b|;)", m):
            continue
        if "{" not in m or "(" not in head or "=" in head.split("(")[0] or head.rstrip().endswith("=") or \
                re.search(r"\b(inline|template|class|struct \w+ *$|union|enum|namespace|extern \"C\")|extern\s+$", head) or "extern" in head:
            plain = "{" not in m and "(" in head.split("=")[0] and not re.search(r"\binline\b", head)
            out.append(re.sub(r"(?m)^\s*static\b", "", c) if plain else c)
            continue
        h = c[:len(head)]
        if not re.search(r"::\s*~?\w+\s*\(|::\s*operator", head):
            out.append(re.sub(r"(?m)^\s*static\b", "", h).rstrip() + ";")     # a static one without a body is an error
    return "\n".join(out)


def uncommented(t):
    """The text without its comments; the lines stay."""
    return re.sub(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'",
                  lambda m: m[0] if m[0][0] in "\"'" else " " + "\n" * m[0].count("\n"), t, flags=re.S)


class Bench:
    """Everything that stays the same while the versions of one function change."""

    def __init__(self, src, func, image, prefix, whole=False):
        self.src, self.image, self.stem = src, image, os.path.splitext(os.path.basename(src))[0]
        self.func, self.whole = func, whole
        self.target, self.single = None, False
        self.sym = None                     # its name in the object, and the original's function: known after the first compile
        self.name = T.name_in(func, T.original(image))
        with open(os.path.join(ROOT, src), encoding="utf-8") as fh:
            self.file = fh.read()
        self.prefix = prefix
        _, self.prof, self.fl = cc.settings(src, None, None, image)
        self.steps = {s["name"]: s for s in self.prof["steps"]}
        self.compiler = self.steps.get("cc1plus") or self.steps["cc1"]          # C++ or C
        self.ext = os.path.splitext(src)[1]
        self.tmp = tempfile.mkdtemp(prefix="permute_", dir="/dev/shm" if os.path.isdir("/dev/shm") else None)
        atexit.register(lambda own=os.getpid(): os.getpid() == own and shutil.rmtree(self.tmp, True))
        text = T.substitute(self.file, self.name, prefix + "\n" + CUT % 0 + "\n")
        pre = self.cpp(text)
        a, _, b = pre.partition(CUT % 0)
        self.front, self.back = (a, b) if whole else (without_bodies(a), "")
        if not whole:                       # the end of an `extern "C" {` that the function stands in
            m = T.mask(self.front)
            self.back = "}" * (m.count("{") - m.count("}"))
        self.macros = "\n".join(x for x in self.cpp(prefix_of(text), ["-dM"]).split("\n") if x.startswith("#define") and " __" not in x[:10])
        self.names = set(re.findall(r"(?m)^#define (\w+)", self.macros))

    def cpp(self, text, more=()):
        d = tempfile.mkdtemp(dir=self.tmp)
        p, q = os.path.join(d, self.stem + self.ext), os.path.join(d, self.stem + ".ii")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        fl = dict(self.fl, cppflags=list(more) + self.fl["cppflags"] + ["-I" + os.path.dirname(self.src)])
        cc.run_step(self.prof["steps"][0], self.prof, fl, p, q)
        with open(q, encoding="latin-1", newline="") as f:
            t = f.read().replace("\r\n", "\n")
        os.unlink(p)
        os.unlink(q)
        os.rmdir(d)
        return re.sub(r"\n{2,}", "\n", cc.MARK.sub("", t)) if not more else t

    def expand(self, texts):
        """The versions as the compiler sees them: without comments, which it does not know."""
        texts = [uncommented(t) for t in texts]
        if not any(x in self.names for t in texts for x in set(re.findall(r"[A-Za-z_]\w*", T.mask(t)))):
            return [t.encode("utf-8").decode("latin-1") for t in texts]
        t = self.cpp(self.macros + "\n" + "\n".join(CUT % k + "\n" + x for k, x in enumerate(texts)) + "\n" + CUT % len(texts))
        return [t[t.index(CUT % k) + len(CUT % k):t.index(CUT % (k + 1))] for k in range(len(texts))]

    def assembly(self, body):
        """The compiler's text for one version, or None when it does not compile."""
        if not self.whole:                  # its declaration has lost the word too (without_bodies)
            body = re.sub(r"\A(\s*)static\b", r"\1", body)
        whole = '# 1 "%s"\n' % self.src + cc.shift_jis(self.front + "\n" + body + "\n" + self.back)
        p, q = (os.path.join(self.tmp, "%d_%s%s" % (os.getpid(), self.stem, x)) for x in (".ii", ".s"))
        with open(p, "w", encoding="latin-1", newline="\n") as f:
            f.write(whole)
        if os.path.exists(q):
            os.unlink(q)
        s = self.compiler
        d = os.path.join(ROOT, "tools", "compilers", self.prof["path"])
        cmd = ["wibo"] if s["run"] == "wibo" else []
        for a in s["cmd"]:
            cmd += self.fl["cflags"] if a == "{cflags}" else [a.replace("{dir}", d).replace("{in}", p).replace("{out}", q)]
        try:
            r = cc.run_limited(cmd, (20,))
        except Exception:                                   # a compiler that does not end
            self.why = "no end"
            return None
        if r.returncode or not os.path.exists(q):
            self.why = (r.stderr + r.stdout).decode("latin-1")
            return None
        with open(q, encoding="latin-1", newline="") as f:
            t = f.read().replace("\r\n", "\n")
        t = re.sub(r"(?m)^\t\.section[ \t]+\.gnu\.linkonce\.t\..*", "\t.text", t)
        t = re.sub(r"(?m)^\t\.section[ \t]+\.gnu\.linkonce\.d\..*", "\t.rdata", t)
        return re.sub(r"(?m)^[ \t]*\.stab[sn].*\n", "", t)

    def alone(self, asm, k):
        """The function of one version and its literals, with names of their own for this version."""
        n = re.escape(self.sym)
        m = re.search(r"(?m)^\t\.ent\t%s$" % n, asm)
        e = m and re.search(r"(?m)^\t\.end\t%s$" % n, asm[m.end():])
        if not e:
            return ""
        body = asm[m.start():m.end() + e.end()]
        rest, out, keep, sec = re.sub(r"(?ms)^\t\.ent\t(\S+)$.*?^\t\.end\t\1$", "", asm), [], False, ""
        for ln in rest.split("\n"):
            if re.match(r"\t\.(text|rdata|data|sdata|section|bss|sbss)\b", ln):
                keep, sec = False, ln
            elif re.match(r"\S+:", ln):
                if ln.startswith("$LC") and not keep and sec:
                    out += [sec, "\t.align\t3"]
                keep = ln.startswith("$LC")
            if keep:
                out.append(ln)
        t = "\n".join(out + ["\t.text", "\t.align\t3", "\t.globl\t" + self.sym, body, ""])
        t = re.sub(r"\$L[A-Za-z]*\d+\b", lambda m: "%sv%d" % (m[0], k), t)
        return re.sub(r"(?<![\w$.])%s(?![\w$.])" % n, "%s$v%d" % (self.sym, k), t)

    def assemble(self, asm):
        d = os.path.join(self.tmp, "a%d" % os.getpid())
        os.makedirs(d, exist_ok=True)
        p, q = os.path.join(d, self.stem + ".s"), os.path.join(d, self.stem + ".o")
        with open(p, "w", encoding="latin-1", newline="\n") as f:
            f.write(asm)
        s = self.steps["as"]
        exe = s["cmd"][2].replace("{dir}", os.path.join(ROOT, "tools", "compilers", self.prof["path"]))
        try:
            ps2as.main([exe] + self.fl["asflags"] + ["-o", q, p])
        except (SystemExit, ValueError, OSError):
            return None
        return T.Object(q)

    def compare(self, asm):
        """objcmp.Result of one version's assembly text"""
        o = self.assemble(asm)
        if not o:
            return None
        res = T.evaluate(self.src, [self.func], self.image, home=self.src, ready=(None, o))[1]
        return res[0] if res else None

    def compare_all(self, asms):
        """The same for many versions, which go through the assembler together."""
        if self.single:
            return [self.compare(x) for x in asms]
        o = self.assemble('\t.file\t1 "%s"\n\t.text\n' % self.src + "".join(self.alone(x, k) for k, x in enumerate(asms)))
        if not o:
            return [self.compare(asms[0])] if len(asms) == 1 else [y for x in asms for y in self.compare_all([x])]
        org = T.original(self.image)
        names = ["%s$v%d" % (self.sym, k) for k in range(len(asms))]
        return [objcmp.compare(o, n, org, self.target) if n in o.funcs else None for n in names]


def prefix_of(text):
    return text[:text.index(CUT % 0)]


def cost(r):
    """A finer measure than the score: 1 for an instruction that is missing, too many or another one."""
    n = 0.0
    for i, j, ok, why in r.rows:
        if ok:
            continue
        if i is None or j is None or why == "target":
            n += 1
            continue
        a, b = wall.split(r.orig[i]), wall.split(r.comp[j])
        if a[0] != b[0]:
            n += 1
        elif a[1] == b[1]:
            n += 0.1 if wall.branch(r.orig[i]) else 0.5
        else:
            x = a[1] ^ b[1]
            n += 0.4 + 0.15 * sum(1 for s in (6, 11, 16, 21) if x >> s & 31)
    return round(n, 2)


def rating(r):
    """(does not match, cost, score): the smaller the better"""
    return (not r.match, cost(r) if not r.match else 0.0, r.score) if r else None


# ------------------------------------------------------------------ the workers
_B = _SEEN = _KEEP = None


def init(bench, ctx, seen, keep):
    global _B, _SEEN, _KEEP
    _B, _SEEN, _KEEP = bench, seen, keep
    os.nice(5)
    heavy.child()
    bench.ctx = ctx
    sys.stderr = open(os.devnull, "w")


def key_of(asm):
    return hashlib.sha1(re.sub(r"\$L\w*\d+", "$L", asm).encode("latin-1") +
                        " ".join(re.findall(r"\$L\w*\d+", asm)).encode()).digest()[:10]


def job(arg):
    """Makes BATCH versions of one tree. -> [(rate, key, Function)], number compiled, number that failed"""
    f, seed, names = arg
    rnd = random.Random(seed)
    f.ctx = _B.ctx
    vs, texts = [], set()
    for _ in range(BATCH):
        g = F.change(f, rnd, rnd.choice((1, 1, 1, 2, 2, 3, 4)), names)
        if g:
            t = g.text()
            h = hashlib.sha1(t.encode()).digest()[:10]
            if t not in texts and h not in _SEEN:
                texts.add(t)
                _SEEN[h] = None
                vs.append((g, t))
    out, bad = [], 0
    if not vs:
        return out, 0, 0
    try:
        bodies = _B.expand([t for _, t in vs])
    except cc.CompileError:
        return out, len(vs), len(vs)
    new = {}
    for (g, t), body in zip(vs, bodies):
        asm = _B.assembly(body)
        if asm is None:
            bad += 1
            continue
        k = key_of(asm)
        out.append((k, g))
        if k not in new and _SEEN.get(k) is None:
            new[k] = asm
    if new:
        for k, r in zip(new, _B.compare_all(list(new.values()))):
            _SEEN[k] = rating(r) or (True, 1e9, 0.0)
    got = [(_SEEN[k], k, g) for k, g in out]
    return [x for x in got if x[0][1] <= _KEEP.value], len(vs), bad


def rate_texts(ts):
    """[rating or None] for whole texts of the function"""
    try:
        asm = [_B.assembly(x) for x in _B.expand(ts)]
    except cc.CompileError:
        return [None] * len(ts)
    good = [x for x in asm if x]
    got = iter(_B.compare_all(good) if good else [])
    return [rating(next(got)) if x else None for x in asm]


# ------------------------------------------------------------------ the search
def wait(pool, r):
    """The result r of a pool. A pool puts a new worker in the place of a killed one, and its result never comes: an error."""
    while not r.ready():
        r.wait(0.5)
        alive(pool)
    return r.get()


def alive(pool):
    now = [p.pid for p in pool._pool]
    if now != pool.__dict__.setdefault("first_workers", now):
        sys.exit("permute.py: a worker process was killed (no memory left for this container?)")


def reduce(pool, first, best, goal):
    """best without the changes that bring nothing"""
    a = first.split("\n")
    cur = best.split("\n")
    while True:
        ops = [o for o in difflib.SequenceMatcher(None, a, cur, autojunk=False).get_opcodes() if o[0] != "equal"]
        tries = [cur[:j1] + a[i1:i2] + cur[j2:] for _, i1, i2, j1, j2 in ops]
        for x in range(len(ops)):                               # two together: a line that moved
            for y in range(x + 1, len(ops)):
                _, i1, i2, j1, j2 = ops[x]
                _, k1, k2, l1, l2 = ops[y]
                tries.append(cur[:j1] + a[i1:i2] + cur[j2:l1] + a[k1:k2] + cur[l2:])
        tries = tries[:400]
        texts = ["\n".join(t) for t in tries]
        got = [r for part in wait(pool, pool.map_async(rate_texts, [texts[k:k + BATCH] for k in range(0, len(texts), BATCH)], 1)) for r in part]
        good = [t for t, g in zip(tries, got) if g and g[:2] <= goal[:2]]
        if not good:
            return "\n".join(cur)
        cur = min(good, key=lambda t: sum(1 for x in difflib.ndiff(a, t) if x[0] in "+-"))


def search(bench, ctx, f, a, names):
    first = f.text()
    seen = mp.Manager().dict()
    keep = mp.Value("d", 1e9)
    rnd = random.Random(a.seed)
    with heavy.places(500, "permute.py"), mp.Pool(a.jobs, init, (bench, ctx, seen, keep)) as pool:
        alive(pool)
        r0 = wait(pool, pool.apply_async(rate_texts, ([first],)))[0]
        if r0 is None:
            sys.exit("permute.py: the function does not compile: %s" % bench.why)
        if a.test:
            for _ in range(200):
                g = F.change(f, rnd, a.test, names)
                r = g and wait(pool, pool.apply_async(rate_texts, ([g.text()],)))[0]
                if r and r[0]:
                    f, r0 = g, r
                    break
            print("spoiled:\n" + diff(first, f.text()))
            f.log, first = [], f.text()
        print("start: %6.2f%%, cost %g" % (r0[2], r0[1]), flush=True)
        slack = max(1.5, r0[1] * 0.15)
        state = [(r0, b"", f)]                      # versions with different code, best first
        twins = {}                                  # {code: versions with this code}
        t0, n, bad, last = time.time(), 0, 0, 0
        best = r0
        todo = []
        stop = t0 + 60 * a.minutes
        while time.time() < stop and best[0]:
            while len(todo) < 2 * a.jobs:
                x = min(len(state) - 1, int(rnd.expovariate(0.25)))
                r, k, g = state[x]
                if twins.get(k) and rnd.random() < 0.5:
                    g = rnd.choice(twins[k])
                todo.append(pool.apply_async(job, ((g, rnd.random(), names),)))
            done = [x for x in todo if x.ready()]
            if not done:
                alive(pool)
                time.sleep(0.02)
                continue
            todo = [x for x in todo if not x.ready() or x not in done]
            for x in done:
                got, m, b = x.get()
                n, bad = n + m, bad + b
                for r, k, g in got:
                    t = twins.setdefault(k, [])
                    if len(t) < 12:
                        t.append(g)
                    else:
                        t[rnd.randrange(12)] = g
                    if not any(k == s[1] for s in state):
                        state.append((r, k, g))
                    if (r[:2], -r[2]) < (best[:2], -best[2]):
                        best, last = r, time.time()
                        print("%5.0f s  %6.2f%%, cost %g   %s" % (last - t0, r[2], r[1], g.log[-1]), flush=True)
            state.sort(key=lambda s: (s[0][:2], -s[0][2], len(s[2].log)))
            del state[POOL:]
            keep.value = min(best[1] + slack, state[-1][0][1] if len(state) == POOL else 1e9)
            state = [s for s in state if s[0][1] <= best[1] + slack]
            if len(twins) > 4000:
                have = {s[1] for s in state}
                twins = {k: v for k, v in twins.items() if k in have}
        for x in todo:
            wait(pool, x)
        print("%d versions in %.0f s, %d did not compile, %d with different code" % (
            n, time.time() - t0, bad, sum(1 for v in seen.values() if v)))
        out = []
        for r, k, g in [s for s in state if s[0][:2] == best[:2]][:3]:
            if r[:2] < r0[:2]:
                out.append((r, reduce(pool, first, g.text(), r)))
        if not out:
            print("nothing better than the start; equal cost, other code: %d" % sum(1 for s in state if s[0][:2] == r0[:2] and s[1]))
        return first, out, state


def diff(a, b):
    return "\n".join(x for x in difflib.unified_diff(a.split("\n"), b.split("\n"), lineterm="", n=2) if not x.startswith(("---", "+++")))


def main():
    store.SHARE = False
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?")
    ap.add_argument("-f", dest="func")
    ap.add_argument("--from", dest="version")
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("-j", "--jobs", type=int, default=8)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--steps")
    ap.add_argument("--odd", action="store_true")
    ap.add_argument("-o", "--out")
    ap.add_argument("--print", dest="show", action="store_true")
    ap.add_argument("--test", type=int, default=0)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for d, w in ((F.STEPS, ""), (F.ODD, " (--odd)")):
            for k, v in d.items():
                print("%-13s %s%s" % (k, v.__doc__.split("\n")[0], w))
        return 0
    if not a.src or not a.func:
        ap.error("SRC and -f FUNC are needed")
    a.jobs = max(1, min(8, a.jobs))
    names = a.steps.split(",") if a.steps else list(F.STEPS) + (list(F.ODD) if a.odd else [])
    if set(names) - set(F.STEPS) - set(F.ODD):
        ap.error("no step %s (--list)" % " ".join(set(names) - set(F.STEPS) - set(F.ODD)))
    a.src = cc.rel(a.src)
    image = "main"
    text = open(a.version or os.path.join(ROOT, a.src), encoding="utf-8").read()
    bench = Bench(a.src, a.func, image, "")
    sp = T.spans(text, bench.name)
    if len(sp) != 1:
        sys.exit("permute.py: %d definitions of %s in %s" % (len(sp), bench.name, a.version or a.src))
    body = text[sp[0][0]:sp[0][1]]
    if a.version and T.mask(text[:sp[0][0]]).strip():
        bench = Bench(a.src, a.func, image, text[:sp[0][0]])
    ctx = F.Context(T.mask(bench.front))
    f = F.Function(body, ctx)
    # the same score as in the whole file, and with the text as it was
    full = T.substitute(bench.file, bench.name, bench.prefix + "\n" + body)
    want = whole_score(full, a.src, bench, image)
    bench.sym, bench.target = want.name, T.original(image).img.func(want.addr)
    asm = bench.assembly(bench.expand([f.text()])[0])
    if asm is None:
        sys.exit("permute.py: it does not compile\n" + "\n".join(bench.why.split("\n")[:12]))
    got = rating(bench.compare(asm))
    if rating(bench.compare_all([asm, asm])[1]) != got:
        bench.single = True
        print("the versions go through the assembler one by one")
    if a.show:
        print(f.text())
    print("%s: %.2f%% in the whole file, %.2f%% here, cost %g" % (bench.name, want.score, got[2], got[1]))
    if abs(want.score - got[2]) > 0.005:
        asm = bench.assembly(bench.expand([body])[0])
        r = asm and rating(bench.compare(asm))
        print("the text as it was: %s" % (r and "%.2f%%" % r[2]))
        if not r or abs(r[2] - want.score) > 0.005:
            print("other functions of the file count: the whole file is compiled each time")
            bench = Bench(a.src, a.func, image, bench.prefix, True)
            bench.sym, bench.target = want.name, T.original(image).img.func(want.addr)
            bench.single = True
    if a.show or (not got[0] and not a.test):
        return 0
    first, out, _ = search(bench, ctx, f, a, names)
    for k, (r, t) in enumerate(out):
        w = whole_score(T.substitute(bench.file, bench.name, bench.prefix + "\n" + t), a.src, bench, image)
        print("\n== %d: %s, cost %g; in the whole file %s" % (k, "MATCH" if not r[0] else "%.2f%%" % r[2], r[1], "MATCH" if w and w.match else w and "%.2f%%" % w.score))
        print(diff(first, t))
        if a.out:
            with open(a.out + (".%d" % k if k else ""), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(bench.prefix + t)
    return 0 if out and not out[0][0][0] else 1


def whole_score(text, src, bench, image):
    """objcmp.Result of the function in the whole file, compiled as tools/try.py --variants does it."""
    d = tempfile.mkdtemp(dir=bench.tmp)
    p = os.path.join(d, os.path.basename(src))
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    unit = cc.config().get("units", {}).get(src, {})
    add = " ".join(x for x in (unit.get("add"), (unit.get("images") or {}).get(image), "-I" + os.path.dirname(src)) if x)
    try:
        res = T.evaluate(p, [bench.func], image, home=src, profile=unit.get("profile"), flags=" ".join(bench.fl["cflags"]), add=add)[1]
    except cc.CompileError as e:
        sys.exit("permute.py: %s" % "\n".join(str(e).split("\n")[:12]))
    return res[0] if res else None


if __name__ == "__main__":
    sys.exit(main())
