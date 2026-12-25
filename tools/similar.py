#!/usr/bin/env python3
"""Nearest neighbours of a function by its sequence of opcodes.

  similar.py FUNC [-n 5]      the most similar distinct functions (FUNC: a name or an address),
                              finished ones marked with '*', and with '+' those that match in another working copy
                              and are not landed yet; --done-only lists only these two
  similar.py FUNC --text      the source text of the nearest one that is finished or matches in another working copy
  similar.py --clusters [-n 20] [--min 0.85]   groups of siblings, largest gain first
                              (gain = bytes that follow from the largest member once it is matched)
  similar.py --cluster FUNC   the members of the group that holds FUNC
  similar.py --order [-n 30]  work order for unfinished functions: best similarity to a finished
                              function x size; without finished functions, seeds: the function of each
                              cluster with the largest gain
  similar.py --build          rebuild the index (done by itself, once for all working copies, when its inputs changed)

Similarity = 2 x matching opcodes / total (Levenshtein ratio of the opcode strings; registers, constants and
addresses do not count). 1.00 means the same opcodes in the same order. Library functions are not
in the index; of functions whose code differs in addresses only, the first one stands for all (dup_of in config/functions.csv). The index holds the 12 best neighbours of
every function; it takes 10 to 30 seconds to build, with or without the python-Levenshtein package.
Finished functions come from the last run of tools/progress.py (build/progress_cache.json), those of other working copies
from tools/store.py, where tools/try.py leaves the text of everything that matches.
"""
import collections
import csv
import functools
import os
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heavy  # noqa: E402
import image as im  # noqa: E402
import store  # noqa: E402

PK = os.path.join(im.ROOT, 'build', 'similar.pkl')           # used only without tools/store.py
KEEP = 12


def token(w):
    op = w >> 26
    if op == 0:
        return 0 if w == 0 else 0x100 + (w & 63)
    if op == 1:
        return 0x200 + ((w >> 16) & 31)
    if op == 28:
        f = w & 63
        return 0x300 + f + (((w >> 6) & 31) << 6 if f in (8, 9, 40, 41) else 0)
    if op == 17:
        rs = (w >> 21) & 31
        return 0x1000 + (rs << 6) + (w & 63 if rs >= 16 else (w >> 16) & 3 if rs == 8 else 0)
    if op == 18:
        rs = (w >> 21) & 31
        return 0x2000 + (rs if rs < 16 else 0x40 + (w & 63) + (((w >> 6) & 31) << 6 if (w & 63) >= 60 else 0))
    return op


def opstring(img, f):
    return ''.join(chr(token(w) + 0x100) for w in struct.unpack_from('<%dI' % (f.size // 4), img.data, f.addr - img.bias))


@functools.lru_cache(None)
def rows():
    """{address: row of config/functions.csv}"""
    with open(im.FUNCTIONS, newline='', encoding='utf-8') as f:
        return {int(r['addr'], 16): r for r in csv.DictReader(f)}


def build():
    try:
        from Levenshtein import ratio
    except ImportError:
        def ratio(a, b, score_cutoff=0):
            """The same number (2 x longest common subsequence / total), bit-parallel in Python integers."""
            pos, full = {}, (1 << len(a)) - 1
            for k, ch in enumerate(a):
                pos[ch] = pos.get(ch, 0) | 1 << k
            v = full
            for ch in b:
                u = v & pos.get(ch, 0)
                v = (v + u | v - u) & full
            return 2 * (len(a) - bin(v).count('1')) / (len(a) + len(b))
    fs, ops = [], []
    img, table = im.load('main'), rows()
    for f in img.funcs:
        r = table[f.addr]
        if r['kind'] != 'lib' and not r['dup_of']:
            fs.append((f.ref, f.size))
            ops.append(opstring(img, f))
    grams = []
    post = collections.defaultdict(list)
    for i, s in enumerate(ops):
        k = 3 if len(s) < 16 else 6
        g = {s[j:j + k] for j in range(max(1, len(s) - k + 1))}
        grams.append(g)
        for x in g:
            post[x].append(i)
    near = []
    for i, s in enumerate(ops):
        c = collections.Counter()
        for x in grams[i]:
            p = post[x]
            if len(p) <= 400 or len(grams[i]) < 12:
                w = 1.0 / len(p) ** 0.3
                for j in (p if len(p) <= 3000 else p[:3000]):
                    c[j] += w
        c.pop(i, None)
        best, scored = [], sorted(c.items(), key=lambda t: -t[1] / (len(grams[t[0]]) + len(grams[i])))[:60]
        for j, _ in scored:
            a, b = len(s), len(ops[j])
            cut = max(0.4, best[-1][0] if len(best) >= KEEP else 0)
            if 2 * min(a, b) / (a + b) < cut:
                continue
            r = ratio(s, ops[j], score_cutoff=cut)
            if r >= cut:
                best.append((round(r, 4), j))
                best.sort(key=lambda t: (-t[0], t[1]))
                del best[KEEP:]
        near.append(best)
    return {'fs': fs, 'near': near, 'ops': ops}


def index(fresh=False):
    k = store.digest(heavy.tools('image', 'similar'), heavy.game_files(), store.read(im.FUNCTIONS), store.container())
    return heavy.kept('similar', k, build, 500, PK, fresh)


def done(root=im.ROOT, fresh=False):
    """Refs ('main:0xaddr') of finished functions, the first one for all with the same code: what tools/progress.py found MATCH in its last run
    (every check of the build runs it); it runs again when a source was never compared, or with fresh."""
    import json
    memo, manifest = (os.path.join(root, 'build', x) for x in ('progress_cache.json', 'manifest.json'))

    def load(p):
        try:
            with open(p, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}
    jobs = sum(len(u['images']) for u in load(manifest).get('units', []) if not u['src'].endswith(('.s', '.S')))
    if not jobs:
        return set()                                       # nothing is written in C yet
    if fresh or len(load(memo)) < jobs:
        subprocess.run([sys.executable, os.path.join(root, 'tools', 'progress.py')], capture_output=True, text=True)
    good = {r for res, _ in load(memo).values() for r, ok, _ in res if ok}
    with open(os.path.join(im.ROOT, 'config', 'functions.csv'), newline='', encoding='utf-8') as f:
        return {r['dup_of'] or r['image'] + ':' + r['addr'] for r in csv.DictReader(f) if r['image'] + ':' + r['addr'] in good}


def shared(fin=()):
    """{first copy: record of tools/store.py} of the functions that match in some working copy and are not in fin."""
    out = {}
    for ref, d in store.matches().items():
        f = im.find(ref)
        if f and f.ref == ref and first_copy(f) not in fin:
            out[first_copy(f)] = d
    return out


def text_of(ref, record=None):
    """(where, source text) of a finished function, or of a record of shared()."""
    if record:
        return record['src'] + ' of another working copy', record['text']
    import card
    f = im.find(ref)
    x = card.locate(im.load(f.image), f, card.given_names(), card.table().get(ref, {}).get('unit', ''))
    return ('%s:%d' % (x.path, x.first), x.text) if x and x.kind == 'def' else ('', '')


def first_copy(f):
    return rows().get(f.addr, {}).get('dup_of') or f.ref


def show(d, i, r=None, mark=''):
    ref, size = d['fs'][i]
    f = im.find(ref)
    print('%s %-1s %-15s %6d  %s' % ('%.3f' % r if r is not None else '     ', mark, ref, size,
                                     f.demangled[:80] if f.named else '-'))


def clusters(d, least):
    """Greedy groups: the largest function first takes every free neighbour at or above the limit."""
    fs, near = d['fs'], d['near']
    link = [dict() for _ in fs]
    for i, l in enumerate(near):
        for r, j in l:
            if r >= least:
                link[i][j] = link[j][i] = r
    free, out = [True] * len(fs), []
    for i in sorted(range(len(fs)), key=lambda i: -len(link[i]) * fs[i][1]):
        if not free[i]:
            continue
        free[i], grp, todo = False, [(1.0, i)], [(i, 1.0)]
        while todo:
            a, ra = todo.pop()
            for j, r in link[a].items():
                if free[j] and r * ra >= least * 0.9:
                    free[j] = False
                    grp.append((r * ra, j))
                    todo.append((j, r * ra))
        if len(grp) > 1:
            out.append((sum(fs[j][1] * r for r, j in grp[1:]), grp))
    out.sort(key=lambda t: -t[0])
    return out


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    n = int(a[a.index('-n') + 1]) if '-n' in a else 0
    least = float(a[a.index('--min') + 1]) if '--min' in a else 0.85
    if a[0] == '--build':
        d = index(True)
        print('%d functions in the index' % len(d['fs']))
        return
    d = index()
    fs = d['fs']
    pos = {f[0]: i for i, f in enumerate(fs)}
    fin = done()
    far = shared(fin)
    mark = lambda ref: '*' if ref in fin else '+' if ref in far else ''     # noqa: E731
    if a[0] in ('--clusters', '--cluster'):
        cl = clusters(d, least)
        if a[0] == '--cluster':
            i = pos.get(first_copy(im.find(a[1])))
            g = next((g for _, g in cl if any(j == i for _, j in g)), None)
            if not g:
                print('not in a cluster')
                return
            for r, j in sorted(g, key=lambda t: -t[0]):
                show(d, j, r, mark(fs[j][0]))
            return
        tot = sum(f[1] for f in fs)
        print('%d functions (%d bytes) in the index; %d clusters at %.2f hold %d functions, gain %d bytes (%.1f%%)' % (
            len(fs), tot, len(cl), least, sum(len(g) for _, g in cl), sum(x for x, _ in cl),
            100 * sum(x for x, _ in cl) / tot))
        for gain, g in cl[:n or 20]:
            i = max((j for _, j in g), key=lambda j: fs[j][1])
            print('gain %7d  %3d members %2d finished ' % (gain, len(g), sum(bool(mark(fs[j][0])) for _, j in g)), end='')
            show(d, i)
        return
    if a[0] == '--order':
        rows = []
        if fin or far:
            for i, f in enumerate(fs):
                if mark(f[0]):
                    continue
                r = max([r for r, j in d['near'][i] if mark(fs[j][0])], default=0)
                if r:
                    rows.append((r * f[1], i, r))
        else:
            print('no finished function yet: the seeds of the largest clusters')
            for gain, g in clusters(d, least):
                c = [j for _, j in g]
                if c:
                    rows.append((gain, max(c, key=lambda j: fs[j][1]), None))
        rows.sort(key=lambda t: -t[0])
        for s, i, r in rows[:n or 30]:
            print('%8d ' % s, end='')
            show(d, i, r)
        return
    f = im.find(a[0])
    if not f:
        import nearest
        sys.exit('no function ' + a[0] + nearest.hint(a[0]))
    ref = first_copy(f)
    i = pos.get(ref)
    if i is None:
        sys.exit('%s is a library function, not in the index' % f.ref)
    print('%s %s, %d bytes%s' % (f.ref, f.demangled, f.size, '' if ref == f.ref else ', the same code as ' + ref))
    l = [(r, j) for r, j in d['near'][i] if '--done-only' not in a and '--text' not in a or mark(fs[j][0])]
    for r, j in l[:n or 5]:
        show(d, j, r, mark(fs[j][0]))
    if not l:
        print('  nothing similar' + (' is finished' if '--done-only' in a or '--text' in a else ''))
    elif '--text' in a:
        where, text = text_of(fs[l[0][1]][0], far.get(fs[l[0][1]][0]))
        print('\n/* %s */\n%s' % (where, text) if text else 'its source was not found')


if __name__ == '__main__':
    import cap
    cap.limit('similar')
    main(sys.argv[1:])
