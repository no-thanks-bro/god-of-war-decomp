#!/usr/bin/env python3
"""Functions of a compiled object against the original's: the library under tools/try.py,
tools/bakeoff.py and tools/progress.py. No command of its own.

Obj(path)            sections, symbols, relocations, functions of an ELF object
Original(image)      the same view of an original image (tools/image.py does the reading)
compare(...)         one function: rows, score, MATCH or the class of the miss, notes
compare_data(...)    the data the compared functions use, and the named data of the object

When is it a MATCH: same length, every word equal outside the relocated fields, and every
relocation names what the original refers to there:
  - a symbol the original knows by name must be that symbol (+ the same offset);
  - a name nobody knows is accepted only when no name is known for that address either, and always
    for the same address; it is listed under `unnamed`. func_00121118, also with the rest that the
    compiler adds (func_00121118__FPv), is known: it means this address;
  - unnamed data of the object (string, constant, jump table) must have the same bytes.
"""
import bisect
import collections
import difflib
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wall  # noqa: E402

R32, R26, HI16, LO16, GPREL, LITERAL, PC16 = 2, 4, 5, 6, 7, 8, 10
MASK = {R32: 0xFFFFFFFF, R26: 0x03FFFFFF}
Ref = collections.namedtuple("Ref", "type sym off sec")     # sym None: offset `off` of section `sec`
# A name that says its address: func_00121118, D_002B85E8, func_00121118__2A2, and the virtual table of Class_002B85E8
AUTO = re.compile(r"(?:[A-Za-z]+_|_vt\$\d+Class_)([0-9A-Fa-f]{8})$|(?:func|D)_([0-9A-Fa-f]{8})__")
Result = collections.namedtuple("Result", "name match score n_orig n_comp cls detail rows unnamed notes local orig comp orefs crefs addr")


def s16(x):
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


class Obj:
    def __init__(self, path):
        with open(path, "rb") as f:
            b = self.b = f.read()
        shoff, = struct.unpack_from("<I", b, 0x20)
        n, strx = struct.unpack_from("<HH", b, 0x30)
        self.secs = [list(struct.unpack_from("<10I", b, shoff + 40 * i)) for i in range(n)]
        names = self.secs[strx][4]
        cstr = lambda o: b[o:b.index(b"\0", o)].decode("latin-1")
        self.names = [cstr(names + s[0]) for s in self.secs]
        self.syms = []
        for s in self.secs:
            if s[1] == 2:
                st = self.secs[s[6]][4]
                for k in range(s[5] // 16):
                    nm, val, size, info, _, shn = struct.unpack_from("<IIIBBH", b, s[4] + 16 * k)
                    self.syms.append((cstr(st + nm), val, size, info & 15, info >> 4, shn))
        self.data = [b[s[4]:s[4] + s[5]] if s[1] != 8 else bytes(s[5]) for s in self.secs]
        self.bss = {i for i, s in enumerate(self.secs) if s[1] == 8}
        # named places per section (no section symbols, no compiler labels)
        self.labels = collections.defaultdict(list)
        self.where = {}
        for nm, val, size, typ, bind, shn in self.syms:
            if not nm or typ in (3, 4) or not 0 < shn < 0xFF00 or re.match(r"[.$]L|gcc2_compiled|__gnu_compiled", nm):
                continue
            self.labels[shn].append((val, nm, size, typ, bind))
            self.where[nm] = (shn, val)
        for v in self.labels.values():
            v.sort(key=lambda x: x[0])
        self.funcs = {}
        for shn, lab in self.labels.items():
            if not self.secs[shn][2] & 4:
                continue
            code = [x for x in lab if x[3] == 2] or lab
            for k, (val, nm, size, typ, bind) in enumerate(code):
                nxt = [x[0] for x in code[k + 1:] if x[0] > val]
                self.funcs[nm] = (shn, val, size or (nxt[0] if nxt else len(self.data[shn])) - val)
        self._rel, self.cuts = {}, {}

    def refs(self, shn):
        """{offset: Ref} of one section, REL and RELA, HI16 with its LO16."""
        if shn in self._rel:
            return self._rel[shn]
        out, d = {}, self.data[shn]
        for s in self.secs:
            if s[1] not in (4, 9) or s[7] != shn:
                continue
            step, pend, last = 12 if s[1] == 4 else 8, [], {}
            luis = {off: info >> 8 for off, info in struct.iter_unpack("<II", self.b[s[4]:s[4] + s[5]]) if info & 0xFF == HI16} if step == 8 else {}
            for p in range(s[4], s[4] + s[5], step):
                off, info = struct.unpack_from("<II", self.b, p)
                t, k = info & 0xFF, info >> 8
                if t == 0:
                    continue
                w = struct.unpack_from("<I", d, off)[0]
                add = struct.unpack_from("<i", self.b, p + 8)[0] if step == 12 else None
                if add is None:
                    if t == HI16:
                        pend.append((off, k, w & 0xFFFF))
                        continue
                    if t == LO16:
                        mine = [x for x in pend if x[1] == k]
                        pend = [x for x in pend if x[1] != k]
                        for o, _, hi in mine:
                            out[o] = self._ref(HI16, k, (hi << 16) + s16(w))
                            last[k] = hi
                        hi = None if mine else self._upper(shn, off, k, luis)
                        add = ((last.get(k, 0) if hi is None else hi) << 16) + s16(w)
                    else:
                        add = {R26: (w & 0x3FFFFFF) << 2, R32: w}.get(t, s16(w))
                out[off] = self._ref(t, k, add)
            for o, k, hi in pend:
                out[o] = self._ref(HI16, k, hi << 16)
        self._rel[shn] = out
        return out

    def _upper(self, shn, off, k, luis):
        """The upper half that belongs to the LO16 at off, which has no HI16 of its symbol k in front of it in the table (the
        assembler puts one in front of any LO16 with the same address). Its own code tells: going back from there in the same
        function, the nearest HI16 of k whose lui writes the base register. An addu of base and index, and a copy, lead to the
        registers they read. None: there is no such HI16. luis: {offset: symbol} of every HI16 of the section."""
        d = self.data[shn]
        start = max((v for s, v, z in self.funcs.values() if s == shn and v <= off < v + z), default=off)
        regs = {struct.unpack_from("<I", d, off)[0] >> 21 & 31}
        for o in range(off - 4, start - 4, -4):
            w = struct.unpack_from("<I", d, o)[0]
            rs, rt, rd = w >> 21 & 31, w >> 16 & 31, w >> 11 & 31
            if luis.get(o) == k and w >> 26 == 0x0F and rt in regs:
                return w & 0xFFFF
            f = w & 0xFC0007FF
            if rd in regs and (f == 0x21 and rs | rt or f in (0x25, 0x2D) and (not rs) != (not rt)):     # addu; or, daddu with one $0
                regs = regs - {rd} | {rs, rt} - {0}
        return None

    def _ref(self, t, k, add):
        nm, val, size, typ, bind, shn = self.syms[k]
        add = add - (1 << 32) if add >= 1 << 31 else add
        if typ != 3 and nm and not re.match(r"[.$]L", nm):
            return Ref(t, nm, add, shn if 0 < shn < 0xFF00 else None)
        off = val + add
        lab = [x for x in self.labels[shn] if x[0] <= off and (off < x[0] + x[2] or x[0] == off)]
        if lab:
            return Ref(t, lab[-1][1], off - lab[-1][0], shn)
        return Ref(t, None, off, shn)

    def func(self, name):
        """(words, {index: Ref}) of one function."""
        shn, off, size = self.funcs[name]
        size &= ~3
        ws = list(struct.unpack_from("<%dI" % (size // 4), self.data[shn], off))
        refs = {(o - off) // 4: r for o, r in self.refs(shn).items() if off <= o < off + size}
        return ws, refs


def trim(ws):
    """Without the alignment nops at the end (a delay slot stays)."""
    n = len(ws)
    while n and ws[n - 1] == 0:
        n -= 1
    if n and n < len(ws) and (wall.branch(ws[n - 1]) or ws[n - 1] >> 26 in (2, 3) or ws[n - 1] & 0xFC00003E == 8):
        n += 1
    return ws[:n]


class Original:
    """The program with the names known for its addresses: those of config/functions.csv and of tools/given.py.
    addr: name -> address; at: address -> name, only where it has one that says more than the address."""

    def __init__(self, name="main"):
        import image
        self.img, self.name = image.load(name), name
        self.addr = {}                      # name -> address
        self.at = {}                        # address -> name
        for f in self.img.funcs:
            self.addr.setdefault(f.name, f.addr)
        for a, n in project_names().get(name, ()):
            if not AUTO.match(n):
                self.addr[n] = a
                self.at.setdefault(a, n)
        self.sorted = sorted(self.at)

    def func(self, name):
        """The function of this name, or None; the name may also be without what the compiler adds, if only one has it."""
        a = self.resolve(name)
        if a is None:
            same = self.alike(name)
            a = same[0] if len(same) == 1 else None
        return self.img.func(a) if a is not None else None

    def alike(self, name):
        """Addresses of the functions that are called `name` without their arguments, or in the readable form."""
        import demangle
        out = []
        for a, n in self.at.items():
            d = demangle.demangle(n) or n
            if name in (d, d.split("(")[0]) and self.img.func(a):
                out.append(a)
        return sorted(out)

    def label(self, f):
        """The name of a function: the given one, or func_ and its address."""
        return self.at.get(f.addr, f.name)

    def words(self, f):
        return list(struct.unpack("<%dI" % (f.size // 4), self.img.read(f.addr, f.size & ~3)))

    def target(self, addr):
        """What the field at addr refers to: ('n', name, off), ('a', address, 0), None, or
        ('h', upper half, 0) for a %hi that no %lo uses (the rest of its address is not known)."""
        r = self.img.reloc_at.get(addr)
        if not r:
            return None
        if r[1] is None:
            return ("h", self.img.word(addr) & 0xFFFF, 0)
        return ("n", r[1], r[2]) if isinstance(r[1], str) else ("a", r[1] + r[2], 0)

    def text(self, t):
        if t is None:
            return "a plain number"
        if t[0] == "n":
            return t[1] + ("+0x%X" % t[2] if t[2] else "")
        if t[0] == "h":
            return "0x%Xxxxx" % t[1]
        n = self.at.get(t[1])
        if n:
            return n
        k = bisect.bisect_right(self.sorted, t[1]) - 1
        if k >= 0 and t[1] - self.sorted[k] < 0x1000 and not self.img.func(t[1]):
            if self.img.section(self.sorted[k]) == self.img.section(t[1]):
                return "%s+0x%X" % (self.at[self.sorted[k]], t[1] - self.sorted[k])
        g = self.img.func(t[1])
        return g.name if g else "%s:0x%X" % (self.name, t[1])

    def resolve(self, sym):
        if sym in self.addr:
            return self.addr[sym]
        m = AUTO.match(sym)
        return int(m[1] or m[2], 16) if m else None


_NAMES = None


def project_names():
    """{image: [(address, name)]} from config/functions.csv and tools/given.py."""
    global _NAMES
    if _NAMES is None:
        import csv
        import given
        _NAMES = collections.defaultdict(list)
        p = os.path.join(given.ROOT, "config", "functions.csv")
        if os.path.exists(p):
            with open(p, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    if r.get("name"):
                        _NAMES[r["image"]].append((int(r["addr"], 0), r["name"]))
        for image, rows in given.every().items():
            _NAMES[image] += rows.items()
    return _NAMES


def ref_text(r):
    if r.sym is None:
        return "(data of this file)+0x%X" % r.off
    return r.sym + ("%s0x%X" % ("+" if r.off > 0 else "-", abs(r.off)) if r.off else "")


# ------------------------------------------------------------------ data of the object
def items(obj, shn):
    """Start offsets of the things in a data section: labels and referenced offsets."""
    if shn in obj.cuts:
        return obj.cuts[shn]
    cuts = {x[0] for x in obj.labels[shn]} | {0, len(obj.data[shn])}
    for k in range(len(obj.secs)):
        for r in obj.refs(k).values():
            if r.sec == shn:
                base = 0 if r.sym is None else obj.where.get(r.sym, (0, 0))[1]
                cuts.add(base + (r.off if r.sym is None else 0))
    obj.cuts[shn] = sorted(c for c in cuts if 0 <= c <= len(obj.data[shn]))
    return obj.cuts[shn]


def item_bytes(obj, shn, off):
    cut = items(obj, shn)
    k = bisect.bisect_right(cut, off)
    return off, (cut[k] if k < len(cut) else len(obj.data[shn]))


def data_equal(obj, shn, off, org, addr, fmap, check):
    """Compare the item at section offset off with the original at addr. '' = equal, else the
    first difference. fmap: {function name: original address} for tables of code addresses."""
    if shn in obj.bss:
        return ""
    a, e = item_bytes(obj, shn, off)
    d = obj.data[shn]
    refs = obj.refs(shn)
    code = {k for k, s in enumerate(obj.secs) if s[2] & 4}
    while e - a > 4 and not any(d[e - 4:e]) and e - 4 not in refs:
        e -= 4                              # alignment at the end of the item
    o = org.img.read(addr, e - a)
    if len(o) < e - a:
        return "+0x0: outside the image"
    k = a
    while k < e:
        r = refs.get(k)
        if r and k + 4 <= e:
            t = org.target(addr + k - a)
            if t is None:
                t = ("a", struct.unpack_from("<I", o, k - a)[0], 0)
            if r.sec in code and (r.sym is None or r.off):      # a place inside a function: a jump table
                p = r.off if r.sym is None else obj.where[r.sym][1] + r.off
                fn = next((n for n, (s, v, z) in obj.funcs.items() if s == r.sec and v <= p < v + z), None)
                if fn in fmap and (t is None or t[1] != fmap[fn] + p - obj.funcs[fn][1]):
                    return "+0x%X: table entry %s+0x%X, the original has %s" % (
                        k - a, fn, p - obj.funcs[fn][1],
                        "+0x%X" % (t[1] - fmap[fn]) if t and t[0] == "a" else org.text(t))
            else:
                bad = check(r, t)
                if bad:
                    return "+0x%X: %s" % (k - a, bad)
            k += 4
            continue
        if d[k] != o[k - a]:
            n = min(8, e - k)
            return "+0x%X: %s, the original has %s" % (k - a, show(d[k:k + n]), show(o[k - a:k - a + n]))
        k += 1
    return ""


def show(b):
    if b and all(32 <= c < 127 for c in b.rstrip(b"\0")) and b.strip(b"\0"):
        return repr(b.rstrip(b"\0").decode())
    return b.hex(" ")


# ------------------------------------------------------------------ one function
def align(orig, comp):
    """[(i, j)] over both word lists; None on one side = only on the other."""
    key = lambda w: wall.split(w)[0] | wall.split(w)[1]
    a, b = [key(w) for w in orig], [key(w) for w in comp]
    n, p = min(len(a), len(b)), 0
    while p < n and a[p] == b[p]:
        p += 1
    q = 0
    while q < n - p and a[-1 - q] == b[-1 - q]:
        q += 1
    rows = [(k, k) for k in range(p)]
    ma, mb = a[p:len(a) - q], b[p:len(b) - q]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes():
        if tag == "replace" and i2 - i1 != j2 - j1:         # inside: pair equal operations
            oa = [wall.split(w)[0] for w in orig[p + i1:p + i2]]
            ob = [wall.split(w)[0] for w in comp[p + j1:p + j2]]
            sub = difflib.SequenceMatcher(None, oa, ob, autojunk=False).get_opcodes()
        else:
            sub = [(tag, 0, i2 - i1, 0, j2 - j1)]
        for _, x1, x2, y1, y2 in sub:
            for k in range(max(x2 - x1, y2 - y1)):
                rows.append((p + i1 + x1 + k if x1 + k < x2 else None, p + j1 + y1 + k if y1 + k < y2 else None))
    rows += [(len(a) - q + k, len(b) - q + k) for k in range(q)]
    return rows


def opname(w):
    import rabbitizer
    if w == 0:
        return "nop"
    return rabbitizer.Instruction(w, category=rabbitizer.InstrCategory.R5900).getOpcodeName()


def compare(obj, name, org, func, fmap=None):
    """Compare function `name` of obj with func (a Func of org). fmap: {name: original address}
    of every function of the object that has an original."""
    fmap = dict(fmap or {})
    fmap[name] = func.addr
    comp, crefs = obj.func(name)
    comp, orig = trim(comp), trim(org.words(func))
    crefs = {j: r for j, r in crefs.items() if j < len(comp)}
    orefs = {i: t for i in range(len(orig)) for t in [org.target(func.addr + 4 * i)] if t}
    pairs = align(orig, comp)
    jmap = {j: i for i, j in pairs if i is not None and j is not None}
    unnamed, local, notes = {}, {}, []

    def check(r, t):
        """'' = our reference r is the original's target t."""
        if t is None:
            return "%s, the original has a plain number" % ref_text(r)
        want = org.text(t)
        if t[0] == "h":
            a = fmap.get(r.sym, org.resolve(r.sym)) if r.sym else None
            if a is None:
                notes.append("%%hi(%s) stands for %s, the rest cannot be checked" % (ref_text(r), want))
            return "" if a is None or (a + r.off + 0x8000) >> 16 == t[1] else "%s, the original has %s" % (ref_text(r), want)
        if r.sym is None or (r.sec is not None and r.sym not in fmap and org.resolve(r.sym) is None):
            if t[0] == "n":
                return "%s, the original has %s" % (ref_text(r), want)
            off = r.off + (obj.where[r.sym][1] if r.sym else 0)
            if r.sec in {s for s, _, _ in obj.funcs.values()}:      # inside our own code
                fn = next((n for n, (s, v, z) in obj.funcs.items() if s == r.sec and v <= off < v + z), None)
                if fn not in fmap:
                    notes.append("%s is not compared: no original known for it (it needs a given name: tools/given.py)" % fn)
                    return ""
                return "" if t[1] == fmap[fn] + off - obj.funcs[fn][1] else \
                    "%s+0x%X, the original has %s" % (fn, off - obj.funcs[fn][1], want)
            base = t[1] - (r.off if r.sym else 0)
            k = (r.sec, off - (r.off if r.sym else 0))
            if local.setdefault(k, base) != base:
                return "one item of this file, the original has two: %s:0x%X and 0x%X" % (org.name, local[k], base)
            bad = data_equal(obj, k[0], k[1], org, base, fmap, check)
            return "%s %s" % (r.sym or "unnamed data", bad) if bad else ""
        if t[0] == "n":
            return "" if (r.sym, r.off) == (t[1], t[2]) else "%s, the original has %s" % (ref_text(r), want)
        base = t[1] - r.off
        a = fmap.get(r.sym, org.resolve(r.sym))
        if a is not None:
            return "" if a == base else "%s, the original has %s" % (ref_text(r), want)
        if base in org.at:
            return "%s, the original has %s" % (ref_text(r), want)
        if unnamed.setdefault(r.sym, base) != base:
            return "%s stands for two addresses: 0x%X and 0x%X" % (r.sym, unnamed[r.sym], base)
        return ""

    def from_pair(j):
        """The program is linked: the address a %hi / %lo pair gives with the words of the original."""
        r = crefs[j]
        other = [k for k, x in crefs.items() if x.sym == r.sym and x.type == (LO16 if r.type == HI16 else HI16)
                 and (x.off == r.off or r.type == LO16) and k in jmap and (k > j) == (r.type == HI16)]
        if not other:
            return None
        k = min(other) if r.type == HI16 else max(other)
        hi, lo = (j, k) if r.type == HI16 else (k, j)
        return ("a", ((orig[jmap[hi]] & 0xFFFF) << 16) + s16(orig[jmap[lo]]), 0)

    rows, why_text = [], {}
    for i, j in pairs:
        if i is None or j is None:
            rows.append((i, j, False, ""))
            continue
        o, c = orig[i], comp[j]
        r, t = crefs.get(j), orefs.get(i)
        m = ~MASK.get(r.type, 0xFFFF) & 0xFFFFFFFF if r else 0xFFFFFFFF
        why = ""
        if (o ^ c) & m:
            k = wall.branch(o)
            ok = bool(k and k == wall.branch(c) and not (o ^ c) & 0xFFFF0000 and len(orig) != len(comp)
                      and jmap.get(wall.target(c, j)) == wall.target(o, i))
            if not ok and wall.split(o)[:2] == wall.split(c)[:2]:
                why = "imm"
            if not ok and r and t and wall.split(o)[0] == wall.split(c)[0] and check(r, t):
                why, why_text[j] = "target", check(r, t)
            rows.append((i, j, ok, why))
            continue
        ok = True
        if r and r.type != PC16:
            bad = check(r, t) if t else ""
            if (bad or t is None) and r.type in (HI16, LO16):
                p = from_pair(j)
                bad = check(r, p) if p else (bad or "%s, the original has a plain number" % ref_text(r))
            elif t is None:
                bad = "%s, the original has a plain number" % ref_text(r)
            if bad:
                ok, why, why_text[j] = False, "target", bad
        rows.append((i, j, ok, why))
    good = sum(1 for r in rows if r[2])
    n = max(len(orig), len(comp), 1)
    match = good == len(rows) and len(orig) == len(comp)
    score = 100.0 if match else min(100.0 * good / n, 99.99)
    # printable targets; where a reference was accepted, both sides get the original's name
    ot = {i: ("ref", org.text(t)) for i, t in orefs.items()}
    ct = {}
    for j, r in crefs.items():
        i = jmap.get(j)
        same = i in orefs and not check(r, orefs[i])
        ct[j] = ("ref", ot[i][1] if same else own_text(obj, org, r, local, fmap))
    cls, detail = (None, "") if match else wall.classify(orig, comp, rows, ot, ct, opname)
    m = cls == "referent" and re.match(r"\+0x([0-9A-F]+): ", detail)
    if m and int(m[1], 16) // 4 in why_text:                # the exact reason, e.g. which table entry
        detail = m[0] + why_text[int(m[1], 16) // 4] + (re.search(r" \(\d+ such places\)$", detail) or [""])[0]
    return Result(name, match, score, len(orig), len(comp), cls, detail, rows, unnamed, sorted(set(notes)),
                  local, orig, comp, ot, ct, func.addr)


def own_text(obj, org, r, local, fmap):
    """The name the original would use for our reference, where that is known."""
    if r.sym is None:
        return "data of this file+0x%X" % r.off
    a = fmap.get(r.sym, org.resolve(r.sym))
    return org.text(("a", a + r.off, 0)) if a is not None else ref_text(r)


def compare_data(obj, org, results, fmap):
    """[(ok, what, detail)] for the data items that the compared functions refer to, and for the
    named data of the object whose original address is known (tables, virtual tables)."""
    out, todo = [], {}
    for r in results:
        for (shn, off), addr in r.local.items():
            todo.setdefault((shn, off), (addr, None))
        for n, a in r.unnamed.items():
            if n in obj.where:
                todo.setdefault(obj.where[n], (a, n))
    code = {s for s, _, _ in obj.funcs.values()}
    skipped = []
    for shn, lab in obj.labels.items():
        if shn in code or not obj.secs[shn][2] & 2:
            continue
        for off, nm, size, typ, bind in lab:
            a = org.resolve(nm)
            if a is not None:
                todo[(shn, off)] = (a, nm)
            elif (shn, off) not in todo:
                skipped.append(nm)

    def check(r, t):
        if t is None:
            return "%s, the original has a plain number" % ref_text(r)
        if t[0] != "a":
            return "" if (r.sym, r.off) == (t[1], t[2]) else "%s, the original has %s" % (ref_text(r), org.text(t))
        a = fmap.get(r.sym, org.resolve(r.sym)) if r.sym else None
        if a is None:
            if r.sym is None or r.sec is not None:
                off = r.off if r.sym is None else obj.where[r.sym][1]
                return data_equal(obj, r.sec, off, org, t[1] - (r.off if r.sym else 0), fmap, check)
            return "%s, the original has %s" % (ref_text(r), org.text(t)) if t[1] - r.off in org.at else ""
        return "" if a + r.off == t[1] else "%s, the original has %s" % (ref_text(r), org.text(t))
    for (shn, off), (addr, nm) in sorted(todo.items()):
        a, e = item_bytes(obj, shn, off)
        bad = data_equal(obj, shn, off, org, addr, fmap, check)
        out.append((not bad, "%s %s = %s:0x%X, %d bytes" % (obj.names[shn], nm or "+0x%X" % off, org.name, addr, e - a), bad))
    for nm in skipped:
        out.append((None, nm, "no original address known (it needs a given name: tools/given.py)"))
    return out
