#!/usr/bin/env python3
"""Write the near-copies of a function that matches: its text with their names, members and constants, compiled and compared.

    tools/dk.sh python3 tools/sisters.py FUNC               a finished function, or one that matches in another working copy
    tools/dk.sh python3 tools/sisters.py FUNC --src F       its text is in the file F (else: found by itself)

  --min 0.85    how similar the opcodes must be (tools/similar.py)      -n 60   at most so many
  --only X,Y    only these functions
  --write       put the exact ones in the place of their INCLUDE_ASM lines in src/ (else only into scratch/sisters/)

How a text is made: the instructions of both functions are laid side by side. Where they differ in a name, a string, a
float, a number, an enumerator or the offset of a member, the text gets the one of the near-copy. What stands
for several others is replaced one after the other, in the order of the code. The members come from the declarations: the class
of the near-copy must be in the headers or in the file itself, and its header is included by itself. A near-copy without a name is
taken for a member of the class of FUNC; it matches only when the offsets are those of this class too. Else give it its
name and class first (tools/given.py). Exact copies (dup_of in config/functions.csv) are not near-copies.
An exact near-copy is the pattern for those that are more like it than like FUNC.

One line per near-copy: MATCH, or the score and what still differs, with the file of the best text. Go on there with tools/try.py.
"""
import argparse
import collections
import concurrent.futures as cf
import difflib
import glob
import importlib
import os
import re
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cc  # noqa: E402
import cppscan  # noqa: E402
import demangle as dm  # noqa: E402
import heavy  # noqa: E402
import image as im  # noqa: E402
import nearest  # noqa: E402
import objcmp  # noqa: E402
import similar  # noqa: E402
import store  # noqa: E402

T = importlib.import_module('try')
OUT = os.path.join(ROOT, 'scratch', 'sisters')
TOKEN = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*|(?<![\w.])(?:0[xX][0-9a-fA-F]+[uUlL]*|\d+\.\d*(?:[eE][-+]?\d+)?[fF]?|\.\d+[fF]?|\d+[uUlL]*)|[A-Za-z_]\w*', re.S)
IMM = {8, 9, 10, 11, 12, 13, 14, 25, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 49, 54, 55, 57, 62, 63, 26, 27}


# ------------------------------------------------------------------ what a function refers to
def facts(org, f):
    """[{kind: value}] per instruction: name, string, float, int."""
    img, ws, out = org.img, org.words(f), []
    for i, w in enumerate(ws):
        op, d = w >> 26, {}
        r = org.target(f.addr + 4 * i)
        if r and r[0] != 'h':
            a = r[1] if r[0] == 'a' else None
            if a is not None and f.addr <= a < f.addr + f.size:
                r = None
            elif r[0] == 'n':
                d['name'] = r[1]
            elif org.at.get(a):
                d['name'] = org.at[a]
            elif img.in_func(a):
                d['name'] = org.text(r)
            else:
                s = img.cstring(a)
                if s and len(s) > 1 and op in (8, 9, 13):
                    d['string'] = s
                elif op == 49:
                    d['float'] = img.word(a)
                else:
                    d['name'] = 'D_%08X' % a
        elif op == 15:                                          # a constant in two halves, or a float
            rt, low = (w >> 16) & 31, None
            for k in range(i + 1, min(i + 6, len(ws))):
                if ws[k] >> 26 in (9, 13) and (ws[k] >> 21) & 31 == rt:
                    low = ws[k]
                    break
            v = (w & 0xFFFF) << 16
            if low is not None:
                v = v | low & 0xFFFF if low >> 26 == 13 else v + objcmp.s16(low) & 0xFFFFFFFF
            d['int'] = d['float'] = v
        elif op in IMM and (w >> 21) & 31 != 29 and not r:
            d['int'] = w & 0xFFFF if op in (12, 13, 14) else objcmp.s16(w) & 0xFFFFFFFF
        out.append(d)
    return out


def compare(oa, a, ob, b):
    """{kind: [(value in a, value in b)]} in the order of the code, the equal ones too."""
    x, y = (similar.opstring(o.img, f) for o, f in ((oa, a), (ob, b)))
    fa, fb, out = facts(oa, a), facts(ob, b), collections.defaultdict(list)
    for i, j, n in difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks():
        for k in range(n):
            for kind in fa[i + k].keys() & fb[j + k].keys():
                out[kind].append((fa[i + k][kind], fb[j + k][kind]))
    return out


# ------------------------------------------------------------------ the declarations
FILES = []                  # the source file itself, and the headers


def class_items(cls):
    """The declarations of a class and its bases: [(class, item)]"""
    out, todo, seen = [], [cls], set()
    while todo:
        c = todo.pop(0)
        if not c or c in seen:
            continue
        seen.add(c)
        sc, _, b = c.rpartition('::')
        x = next((x for p in FILES for x in cppscan.items(p) if x.kind == 'class' and x.name == b and (not sc or x.scope.endswith(sc))), None)
        if x:
            out.append((c, x))
            m = re.search(r'\b(?:class|struct)\s+\w+\s*:([^{]*)', x.text)
            todo += [w for w in nearest.WORD.findall(m.group(1)) if w not in nearest.KEYWORDS] if m else []
    return out


def data_members(cls):
    """[name] of the data members of a class and its bases."""
    out = []
    for c, x in class_items(cls):
        full = '::'.join(p for p in (x.scope, x.name) if p)
        out += [y.name for y in cppscan.items(x.path) if y.kind == 'decl' and y.params is None and y.scope == full
                and not re.match(r'\s*static\b', y.text.split('\n')[-1])]
    return list(dict.fromkeys(out))


def classes_with(used, first):
    """The class first, then every other one that has a data member with one of these names."""
    out = [first]
    for p in FILES:
        for x in cppscan.items(p):
            if x.kind == 'class' and used & set(nearest.WORD.findall(x.text)):
                c = '::'.join(y for y in (x.scope, x.name) if y)
                if c not in out and used & set(data_members(c)):
                    out.append(c)
    return out[:20]


def enums():
    """[[names of one enum]]"""
    out = []
    for p in FILES:
        t = re.sub(r'/\*.*?\*/|//[^\n]*', ' ', cppscan.read(p), flags=re.S)
        for m in re.finditer(r'\benum\b[^{;()]*\{([^}]*)\}', t):
            out.append([w.group(1) for w in re.finditer(r'(?:^|,)\s*([A-Za-z_]\w*)', m.group(1))])
    return out


_PROBE = {}


def probe(head, exprs, how):
    """{expression: number} as the compiler sees them; one that does not compile is left out."""
    exprs = tuple(exprs)
    if not exprs:
        return {}
    if (head, exprs) in _PROBE:
        return _PROBE[head, exprs]
    text = '#define private public\n#define protected public\n%s\nextern "C" { extern const int probe_[] = {\n%s\n}; }\n' % (
        head, ',\n'.join('(int)(%s)' % e for e in exprs))
    out = {}
    with tempfile.TemporaryDirectory(dir=SCRATCH) as d:
        p = os.path.join(d, 'probe.cpp')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        try:
            obj = objcmp.Obj(cc.compile(p, None, how[0], None, how[1]).obj)
            shn, at = obj.where['probe_']
            out = dict(zip(exprs, struct.unpack_from('<%di' % len(exprs), obj.data[shn], at)))
        except (cc.CompileError, KeyError, struct.error):
            if len(exprs) > 1:
                k = len(exprs) // 2
                out = {**probe(head, exprs[:k], how), **probe(head, exprs[k:], how)}
    _PROBE[head, exprs] = out
    return out


def offsets(cls, head, how):
    """{member: (offset, size)}"""
    ms = data_members(cls)
    if ms and not probe(head, ['sizeof(%s)' % cls], how):  # not declared here: one compile, not two for each member
        return {}
    got = probe(head, [e % (cls, m) for m in ms for e in ('&((%s *)0)->%s', 'sizeof(((%s *)0)->%s)')], how)
    a, b = '&((%s *)0)->%s', 'sizeof(((%s *)0)->%s)'
    return {m: (got[a % (cls, m)], got[b % (cls, m)]) for m in ms if a % (cls, m) in got and b % (cls, m) in got}


# ------------------------------------------------------------------ the text of a near-copy
def number(tok):
    """('float', bits) or ('int', value) of a literal."""
    t = tok.rstrip('fFuUlL') if tok[:2].lower() != '0x' else tok.rstrip('uUlL')
    try:
        if '.' in t or 'e' in t.lower() and tok[:2].lower() != '0x':
            return 'float', struct.unpack('<I', struct.pack('<f', float(t)))[0]
        return 'int', int(t, 0) if t[:2].lower() == '0x' or t == '0' else int(t, 10)
    except (ValueError, OverflowError):
        return None, None


def as_float(bits):
    v = struct.unpack('<f', struct.pack('<I', bits))[0]
    for n in range(1, 10):
        s = '%.*g' % (n, v)
        if struct.pack('<f', float(s)) == struct.pack('<f', v):
            break
    if 'e' in s:
        s = repr(float(s))
    return s + ('f' if '.' in s or 'e' in s else '.0f')


class Replace:
    """old -> the new ones, in the order of the code. One of them: it holds everywhere. Several: one after the other."""

    def __init__(self):
        self.to = collections.OrderedDict()

    def add(self, old, new):
        self.to.setdefault(old, []).append(new)

    def table(self, in_turn):
        """in_turn: False = the most frequent new one holds everywhere."""
        out = {}
        for old, new in self.to.items():
            kinds = list(dict.fromkeys(new))
            if kinds == [old]:
                continue
            out[old] = new if in_turn and len(kinds) > 1 else [max(kinds, key=lambda x: (new.count(x), x != old))]
        return out


def words_of(name):
    """The words of a symbol as they stand in the source: (classes outside in, bare name)."""
    p = dm.parse(name)
    if not p or not p.base:
        return [name]
    return [x for x in (p.cls or '').split('::') if x] + [p.base]


def candidates(text, oa, a, ob, b, name, head, how):
    """The possible texts of b, the most likely first. name: a's name in the source; head: a file that declares
    both classes."""
    diff, words, nums, strs = compare(oa, a, ob, b), Replace(), Replace(), Replace()
    x, y = words_of(name), words_of(b.name)
    ca, cb = '::'.join(x[:-1]), '::'.join(y[:-1])
    if len(x) == len(y):
        for p, q in zip(x, y):
            for _ in range(1 + 100 * (p != q)):               # its own name counts more than what it calls
                words.add(p, q)
    elif len(y) == 1:                                         # without a name: taken for a member of the same class
        for _ in range(101):
            words.add(x[-1], y[0])
    pa, pb = dm.parse(name), dm.parse(b.name)
    for p, q in zip(pa.args or [], pb.args or []) if pa and pb else ():
        for u, v in zip(nearest.WORD.findall(str(p)), nearest.WORD.findall(str(q))):
            words.add(u, v)
    for p, q in diff['name']:
        p, q = words_of(p), words_of(q)
        for u, v in zip(p, q) if len(p) == len(q) else [(p[-1], q[-1])]:
            words.add(u, v)
    for p, q in diff['string']:
        strs.add(p, q)
    for kind in ('float', 'int'):
        for p, q in diff[kind]:
            nums.add((kind, p), (kind, q))
    moved = [(p, q) for p, q in diff['int']]
    alone = [[d['int'] for d in facts(o, f) if 'int' in d] for o, f in ((oa, a), (ob, b))]
    # members: the offset in the near-copy, and who is there
    used = {m.group() for m in TOKEN.finditer(text)}
    for ka, kb in dict.fromkeys([(ca, cb)] + [(u, v) for u, v in zip(*([w for w in nearest.WORD.findall(' '.join(map(str, n.args or [])))
                                                                       if w not in nearest.KEYWORDS] for n in (pa, pb)))]
                              + [(c, c) for c in classes_with(used, ca) if c != ca]) if pa and pb else ():
        if not ka or not kb:
            continue
        at, to = offsets(ka, head, how), offsets(kb, head, how)
        for m in [m for m in at if m in used]:
            off, size = at[m]
            seen = [(p - off, q) for p, q in moved if off <= p < off + max(size, 1)]
            if not seen and off in alone[0]:        # the same access with other instructions, because the offset is large in one only
                seen = [(0, q) for q in alone[1] if q > 0x40 and any(o == q and s == size for o, s in to.values())][:1]
            if not seen and ka == kb:
                continue
            for k, q in seen or [(0, off)]:
                n = next((n for n, (o, s) in to.items() if o <= q - k < o + max(s, 1) and (o == q - k or n == m)), None)
                if n:
                    words.add(m, n)
    # enumerators
    groups = [g for g in enums() if any(n in used for n in g)]
    if groups:
        val = probe(head, [n for g in groups for n in g], how)
        for g in groups:
            for n in g:
                for p, q in moved:
                    if n in used and val.get(n) == objcmp.s16(p) and p < 0x8000:
                        other = next((o for o in g if val.get(o) == q), None)
                        if other:
                            words.add(n, other)
    masks = [((~p) & 0xFFFF, (~q) & 0xFFFF) for p, q in moved if p != q and p >> 15 == 1 and q >> 15 == 1]
    out = []
    for in_turn, change in ((True, True), (False, True), (True, False)):        # the last one: numbers stay as they are
        w, s, n, turn = words.table(in_turn), strs.table(in_turn), nums.table(in_turn) if change else {}, collections.Counter()

        def take(kind, table, key):
            new = table[key]
            turn[kind, key] += 1
            return new[min(turn[kind, key], len(new)) - 1]

        def one(m):
            t = m.group()
            if t[0] == '"':
                key = t[1:-1]
                return '"%s"' % take('s', s, key) if key in s else t
            if t[:2] in ('/*', '//'):
                return t
            if t[0].isalpha() or t[0] == '_':
                return take('w', w, t) if t in w else t
            kind, v = number(t)
            if kind == 'float':
                return as_float(take('n', n, (kind, v))[1]) if (kind, v) in n else t
            if kind == 'int' and change:
                neg = text[:m.start()].rstrip()[-1:] == '-' and ('int', -v & 0xFFFFFFFF) in n
                q = take('n', n, ('int', -v & 0xFFFFFFFF if neg else v))[1] if neg or ('int', v) in n else None
                if q is None:
                    q = next((q for p, q in masks if p == v), None)
                if q is not None:
                    q = -q & 0xFFFFFFFF if neg else q
                    q = q - (1 << 32) if q >> 31 and t[:2].lower() != '0x' else q
                    return '0x%X' % q if t[:2].lower() == '0x' else str(q)
            return t
        new = TOKEN.sub(one, text)
        if new not in out:
            out.append(new)
    # a word or number of which only one place is another one: each place alone, the rest as in the first text
    several = [(k, o, [x for x in dict.fromkeys(new) if x != o]) for k, r in (('w', words), ('n', nums)) for o, new in r.to.items()
               if len(set(new)) > 1]
    plain = {k: r.table(False) for k, r in (('w', words), ('n', nums))}
    for k, old, others in several[:6]:
        spots = [m for m in TOKEN.finditer(text) if (m.group() == old if k == 'w' else number(m.group()) == old)]
        for spot in spots[:8] if len(spots) > 1 else ():
            for other in others[:2]:
                def single(m, k=k, old=old, spot=spot, other=other):
                    t = m.group()
                    if m.start() == spot.start():
                        return other if k == 'w' else as_float(other[1]) if other[0] == 'float' else \
                            '0x%X' % other[1] if t[:2].lower() == '0x' else str(objcmp.s16(other[1]) if other[1] >> 31 else other[1])
                    if t[:2] in ('/*', '//') or t[0] == '"':
                        return '"%s"' % s1[t[1:-1]][0] if t[0] == '"' and t[1:-1] in s1 else t
                    key = t if t[0].isalpha() or t[0] == '_' else number(t)
                    table = plain['w'] if isinstance(key, str) else plain['n']
                    if key == old or key not in table:
                        return t
                    v = table[key][0]
                    return v if isinstance(v, str) else as_float(v[1]) if v[0] == 'float' else '0x%X' % v[1] if t[:2].lower() == '0x' or v[1] >> 31 else str(v[1])
                s1 = strs.table(False)
                new = TOKEN.sub(single, text)
                if new not in out:
                    out.append(new)
    return out[:40]


# ------------------------------------------------------------------ the file around it
def source_of(f, ref, given):
    """(file or None, name in the source, text of the function)"""
    import card
    names = card.given_names()
    x = None
    for src in [given] if given else [p for p in cppscan.sources(f.image)] + sorted(glob.glob('src/**/*.c*', root_dir=ROOT, recursive=True)):
        with open(os.path.join(ROOT, src), encoding='utf-8') as h:
            t = h.read()
        for n in dict.fromkeys([names.get(f.ref, f.name), f.name]):
            s = T.spans(t, n)
            if len(s) == 1:
                x = src.replace(os.sep, '/'), n, t[s[0][0]:s[0][1]]
                break
        if x:
            return x
    d = store.matches().get(f.ref) or similar.shared().get(ref)
    if d:
        src = d['src'] if os.path.exists(os.path.join(ROOT, d['src'])) else None
        return src, d['name'], d['text']
    sys.exit('sisters.py: the source of %s was not found (--src FILE)' % f.ref)


def header_of(cls):
    x = class_items(cls)
    return x[0][1].path if x and x[0][1].path.endswith(('.h', '.hpp')) else None


def include(text, paths):
    """The text with #include lines for these headers behind its last one."""
    lines = ''.join('#include "%s"\n' % re.sub(r'^include/', '', p) for p in dict.fromkeys(paths) if p and '"%s"' % re.sub(r'^include/', '', p) not in text)
    k = [m.end() for m in re.finditer(r'^[ \t]*#[ \t]*include[^\n]*\n', text, re.M)]
    k = k[-1] if k else 0
    return text[:k] + lines + text[k:]


def declared(whole, a_name, b_name):
    """The source file with b declared behind a in a's class, when a is a member and b a function without a name."""
    x, y = words_of(a_name), words_of(b_name)
    m = re.search(r'\b(?:class|struct)\s+%s\b[^;{]*\{' % re.escape(x[-2]), whole) if len(x) > 1 and len(y) == 1 else None
    if not m or re.search(r'\b%s\s*\(' % re.escape(y[0]), whole[m.end():].split('\n};')[0].split('\n')[0]):
        return whole
    d = re.compile(r'[^;{}]*\b%s\s*\([^;{}]*;' % re.escape(x[-1])).search(whole, m.end())
    if not d:
        return whole
    return whole[:d.end()] + re.sub(r'\b%s(?=\s*\()' % re.escape(x[-1]), y[0], d.group()) + whole[d.end():]


def place(whole, a_name, b_name, new):
    """The source file with new in the place of a's definition, and without b's own or its INCLUDE_ASM line."""
    s = T.spans(whole, b_name)
    if len(s) == 1:
        whole = whole[:s[0][0]] + whole[s[0][1]:]
    s = T.spans(whole, a_name)
    whole = whole[:s[0][0]] + new + whole[s[0][1]:] if len(s) == 1 else whole + '\n' + new
    whole = re.sub(r'^[ \t]*INCLUDE_ASM\(%s\)[ \t]*;?[ \t]*\n' % re.escape(b_name), '', whole, flags=re.M)
    return declared(whole, a_name, b_name)


def attempt(job):
    """Compile one text of a near-copy -> (score, match, Result or None, text, error)"""
    whole, base, text, b, how = job
    with tempfile.TemporaryDirectory(dir=SCRATCH) as d:
        p = os.path.join(d, base)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(whole)
        try:
            _, res, _, errs = T.evaluate(p, ['%s@%s' % (b.name, b.ref) if b.named else b.name], b.image, flags=how[0], add=how[1])
        except cc.CompileError as e:
            return -1, False, None, text, str(e).replace(cc.rel(d) + '/', '')
    if not res:
        return -1, False, None, text, '\n' + '; '.join(errs)
    return res[0].score, res[0].match, res[0], text, ''


def put_into_source(b, text):
    """In the place of its INCLUDE_ASM line -> the file, or None."""
    for p in sorted(glob.glob(os.path.join(ROOT, 'src', '**', '*.c*'), recursive=True)):
        with open(p, encoding='utf-8') as f:
            t = f.read()
        if re.search(r'^[ \t]*INCLUDE_ASM\(%s\)' % re.escape(b.name), t, re.M):
            with open(p, 'w', encoding='utf-8', newline='\n') as f:
                f.write(re.sub(r'^[ \t]*INCLUDE_ASM\(%s\)[ \t]*;?[ \t]*\n?' % re.escape(b.name), lambda m: text.strip('\n') + '\n', t, count=1, flags=re.M))
            return os.path.relpath(p, ROOT).replace(os.sep, '/')


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('func')
    ap.add_argument('--src')
    ap.add_argument('--min', type=float, default=0.85)
    ap.add_argument('-n', type=int, default=60)
    ap.add_argument('--only', default='')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('-j', type=int, default=8)
    a = ap.parse_args(argv)
    store.SHARE = False
    f = im.find(a.func)
    if not f:
        sys.exit('sisters.py: no function ' + a.func + nearest.hint(a.func))
    d, ref = similar.index(), similar.first_copy(f)
    fs, pos = d['fs'], {x[0]: i for i, x in enumerate(d['fs'])}
    if ref not in pos:
        sys.exit('sisters.py: %s is a library function' % f.ref)
    fin = similar.done()
    if a.only:
        todo = []
        for x in a.only.split(','):
            g = im.find(x)
            if not g:
                sys.exit('sisters.py: no function ' + x + nearest.hint(x))
            todo.append(similar.first_copy(g))
    else:
        group = next((g for _, g in similar.clusters(d, a.min) if any(j == pos[ref] for _, j in g)), [])
        todo = [fs[j][0] for _, j in sorted(group, key=lambda x: -x[0]) if fs[j][0] not in fin][:a.n]
    todo = [r for r in dict.fromkeys(todo) if r in pos and r != ref]
    if not todo:
        print('%s has no near-copy that is not finished' % f.ref)
        return 0
    src, name, text = source_of(f, ref, a.src)
    FILES[:] = [src] * bool(src) + cppscan.headers()                # what the file declares itself counts before a header's
    whole = open(os.path.join(ROOT, src), encoding='utf-8').read() if src else text
    how = ' '.join(cc.settings(src or 'src/x.cpp', None, None, f.image)[2]['cflags']), '-I' + (os.path.dirname(src) if src else '.'), \
        name[name.index('__', 1):] if '__' in name[1:] else ''
    org = {}
    of = lambda n: org.setdefault(n, None) or org.__setitem__(n, objcmp.Original(n)) or org[n]          # noqa: E731
    base = os.path.basename(src or 'sister.cpp')
    first = attempt((whole if src else include(text, [header_of('::'.join(words_of(name)[:-1]))]), base, text, f, how)) if name == f.name else None
    if first and not first[1]:
        sys.exit('sisters.py: %s itself does not match here: %s' % (f.ref, T.head(first[2]) if first[2] else first[4].split('\n')[0]))
    from Levenshtein import ratio
    seeds, best, rounds = [(ref, f, name, text)], {}, 0
    fresh = seeds
    while fresh and todo and rounds < 4:
        rounds += 1
        jobs = []
        for r in todo:
            b = im.find(r)
            near = lambda s: ratio(d['ops'][pos[s[0]]], d['ops'][pos[r]])            # noqa: E731,B023
            s = max(fresh, key=near)
            if rounds > 1 and near(s) <= best[r][1]:
                continue
            cls = '::'.join(words_of(b.name)[:-1])
            if cls and not class_items(cls):
                best[r] = (-1, False, None, s[3], '\nthe class %s is not declared yet' % cls), 0
                continue
            full = whole if src else text
            own = {'::'.join(words_of(n)[:-1]) for n in (name, s[2], b.name)}
            own = sorted(c for c in own if not re.search(r'^[ \t]*(class|struct)[ \t]+%s\b[^;{]*\{' % re.escape(c), full, re.M))    # else it is there twice
            full = include(full, [header_of(c) for c in own])
            for t in candidates(s[3], of(s[1].image), s[1], of(b.image), b, s[2], full, how):
                jobs.append((r, near(s), (place(full, name, b.name, t), base, t, b, how)))
        with heavy.places(500, 'sisters.py'), cf.ThreadPoolExecutor(max(1, min(8, a.j))) as ex:
            for (r, like, job), got in zip(jobs, ex.map(attempt, [j[2] for j in jobs])):
                old = best.get(r)
                if not old or (got[1], got[0]) > (old[0][1], old[0][0]):
                    best[r] = got, max(like, old[1] if old else 0)
        fresh = []
        for r in list(todo):
            if r in best and best[r][0][1]:
                b = im.find(r)
                fresh.append((r, b, b.name, best[r][0][3]))
                todo.remove(r)
    folder = os.path.join(OUT, re.sub(r'\W+', '_', f.demangled.split('(')[0]))
    os.makedirs(folder, exist_ok=True)
    good = size = 0
    for r, (got, _) in sorted(best.items(), key=lambda x: (-x[1][0][1], -x[1][0][0], x[0])):
        b = im.find(r)
        p = os.path.join(folder, '%s_%s.cpp' % (b.image, b.name))
        with open(p, 'w', encoding='utf-8', newline='\n') as h:
            h.write(got[3].strip('\n') + '\n')
        where = os.path.relpath(p, ROOT).replace(os.sep, '/')
        if got[1]:
            good, size = good + 1, size + b.size
            store.keep_match(r, b.name, src or 'src/x.cpp', got[3].strip('\n') + '\n')
            into = put_into_source(b, got[3]) if a.write else None
            print('MATCH   %-14s %s  %d bytes%s' % (r, b.demangled, b.size, '  -> ' + into if into else '  ' + where))
        elif got[2]:
            print('%6.2f%% %-14s %s  [%s] %s  %s' % (got[0], r, b.demangled, got[2].cls, got[2].detail[:90], where))
        else:
            print('ERROR   %-14s %s  %s' % (r, b.demangled, ' / '.join([x for x in got[4].split('\n')[1:] if ': In ' not in x][:2]) or got[4]))
            for x in nearest.explain(got[4], src, 2):
                print('        ' + x)
    print('%d of %d near-copies match (%d bytes)' % (good, len(best), size))
    return 0


if __name__ == '__main__':
    import cap
    cap.limit('sisters')
    SCRATCH = os.path.join(ROOT, 'build', 'variants')
    os.makedirs(SCRATCH, exist_ok=True)
    sys.exit(main(sys.argv[1:]))
