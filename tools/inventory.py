#!/usr/bin/env python3
"""List every function of the game once, with what is known about it.

  inventory.py            write config/functions.csv, print the summary
  inventory.py --summary  only the summary
  inventory.py --check    the doubtful places of the division into functions
  inventory.py --removed  addresses of the leftovers of functions that the linker removed
  inventory.py --vu       the vector unit programs in .data

config/functions.csv     image,addr,size,name,unit,kind,dup_of
  size without the padding behind the function. unit = the source file (tools/units.py, when it knows one).
  kind: game, or lib = the ranges in LIB. dup_of = image:addr of the first function of the same kind with the
  same masked code (fields that hold an address cleared): a "near duplicate" to be written only once.

How the functions are found. The program has no symbols. The linker removed unused functions, so every function
that is left is called (jal) or its address is taken (a word in .data/.rodata, or lui+addiu); only object files
written in assembly keep unused ones. A function ends behind the jump that no branch and no jump table leads
over. A removed function with an odd number of instructions leaves its last instruction and an empty word, 8
bytes: these leftovers belong to no function.

Library: load() -> Program with .funcs [Func: addr size how kind digest dup name], .removed, .func_at(addr), .word(addr)
"""
import bisect
import collections
import csv
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ELF = os.path.join(ROOT, 'disc', 'SCUS_973.99')
FCSV = os.path.join(ROOT, 'config', 'functions.csv')
NAMES = [os.path.join(ROOT, 'config', 'symbols.csv'), os.path.join(ROOT, 'process', 'notes', 'library_names.csv')]
JR_RA, ERET = 0x03E00008, 0x42000018
# library ranges: first address, end, what
LIB = [(0x100000, 0x100200, 'start-up'), (0x26B6D0, 0x26C5E8, '989snd, the sound library of Sony'),
       (0x26C5E8, 0x26CAD8, '989snd (likely)'), (0x26CAD8, 0x26F228, 'Sony ShlMpeg (likely)'),
       (0x26F228, 0x279838, 'libmpeg, libipu'), (0x279838, 0x279DF0, 'libgraph'), (0x279DF0, 0x27A4C8, 'libdma'),
       (0x27A4C8, 0x27ACA8, 'libcdvd'), (0x27ACA8, 0x27B7E8, 'libdbc'), (0x27B7E8, 0x27C100, 'libpad2'),
       (0x27C100, 0x283048, 'libmc2'), (0x283048, 0x2836C0, 'libscf (likely)'),
       (0x2836C0, 0x287360, 'gcc runtime'), (0x287360, 0x289200, 'libm'), (0x289200, 0x293740, 'newlib'),
       (0x293740, 0x29ADE0, 'libkernl'), (0x29ADE0, 0x29BBA4, 'gcc runtime')]
NOT_START = {0x285708, 0x286198, 0x286380}       # labels that the exception runtime takes the address of


class Func:
    __slots__ = ('addr', 'size', 'how', 'kind', 'digest', 'dup', 'name')

    def __init__(self, addr, size, how):
        self.addr, self.size, self.how = addr, size, how
        self.kind = 'lib' if any(a <= addr < b for a, b, _ in LIB) else 'game'
        self.digest = self.dup = None
        self.name = 'func_%08X' % addr


def branch_target(a, w):
    op, rt = w >> 26, w >> 16 & 31
    if op in (4, 5, 6, 7, 20, 21, 22, 23) or op == 1 and rt in (0, 1, 2, 3, 16, 17, 18, 19) or \
            op in (16, 17, 18) and w >> 21 & 31 == 8:
        return a + 4 + 4 * ((w & 0xFFFF) - ((w & 0x8000) << 1))
    return None


def is_jr(w):
    return w >> 26 == 0 and w & 0x1FFFFF == 8


def is_end(w):
    """An instruction behind whose delay slot the code does not go on."""
    return is_jr(w) or w >> 26 == 2 or w >> 26 == 4 and w >> 21 & 31 == w >> 16 & 31 or w >> 16 == 0x0401


def is_vu0(w):
    return w >> 26 in (18, 54, 62)


class Program:
    def __init__(self, path=ELF):
        with open(path, 'rb') as f:
            self.data = f.read()
        shoff, = struct.unpack_from('<I', self.data, 32)
        num, stri = struct.unpack_from('<2H', self.data, 48)
        sh = [struct.unpack_from('<10I', self.data, shoff + 40 * i) for i in range(num)]
        st = sh[stri][4]
        self.sections, self.headers = {}, []
        for s in sh:
            n = self.data[st + s[0]:self.data.index(b'\0', st + s[0])].decode()
            self.headers.append((n, s))
            if s[3]:
                self.sections[n] = (s[3], s[3] + s[5])
        self.bias = sh[1][3] - sh[1][4]
        self.t0, self.t1 = self.sections['.text']
        self.removed = []
        self._refs()
        self._find()
        self._digests()
        self._names()

    def word(self, a):
        return struct.unpack_from('<I', self.data, a - self.bias)[0]

    def code(self, f):
        return struct.unpack_from('<%dI' % (f.size // 4), self.data, f.addr - self.bias)

    def func_at(self, a):
        i = bisect.bisect_right(self._starts, a) - 1
        f = self.funcs[i] if i >= 0 else None
        return f if f and a < f.addr + f.size else None

    def _refs(self):
        t0, t1 = self.t0, self.t1
        ws = struct.unpack_from('<%dI' % ((t1 - t0) // 4), self.data, t0 - self.bias)
        self.jal = {(w & 0x3FFFFFF) << 2 for w in ws if w >> 26 == 3}
        self.j = {(w & 0x3FFFFFF) << 2 for w in ws if w >> 26 == 2}
        self.la, self.tables = collections.defaultdict(list), {}
        ro = (self.sections['.data'][0], self.sections['.rodata'][1])
        hi = {}
        for i, w in enumerate(ws):
            op, rs, rt, s = w >> 26, w >> 21 & 31, w >> 16 & 31, (w & 0xFFFF) - ((w & 0x8000) << 1)
            if op == 15:
                hi[rt] = ((w & 0xFFFF) << 16, i)
            elif op == 9 and rs in hi and i - hi[rs][1] < 60:
                v = hi[rs][0] + s
                if t0 <= v < t1 and not v & 7:
                    self.la[v].append(t0 + 4 * i)
                if rt == rs:
                    del hi[rs]
            if w == JR_RA:
                hi = {}
            elif is_jr(w):
                h, tab = {}, None
                for x in ws[max(0, i - 24):i]:
                    op, rs, s = x >> 26, x >> 21 & 31, (x & 0xFFFF) - ((x & 0x8000) << 1)
                    if op == 15:
                        h[x >> 16 & 31] = (x & 0xFFFF) << 16
                    elif op in (9, 35, 39) and rs in h and ro[0] <= h[rs] + s < ro[1]:
                        tab = h[rs] + s
                if tab:
                    self.tables[t0 + 4 * i] = tab
        self.table_words, known = {}, set(self.tables.values())
        for a, tab in self.tables.items():
            p, out = tab, []
            while p < ro[1] and abs(self.word(p) - a) < 0x8000 and not self.word(p) & 3 and (p == tab or p not in known):
                out.append(self.word(p))
                p += 4
            self.table_words[a] = out
        inside = {tab + 4 * i for a, tab in self.tables.items() for i in range(len(self.table_words[a]))}
        self.ptr = collections.defaultdict(list)
        for sec in ('.data', '.rodata'):
            lo, up = self.sections[sec]
            for a in range(lo, up - 3, 4):
                v = self.word(a)
                if t0 <= v < t1 and not v & 7 and a not in inside:
                    self.ptr[v].append(a)

    def _after_end(self, a):
        """The code cannot run into a from above."""
        w2, w1 = self.word(a - 8), self.word(a - 4)
        return is_end(w2) or w1 == 0 and (is_end(self.word(a - 12)) or not is_end(w1)
                                          and (w2 == 0 or self.word(a - 16) == JR_RA))

    def _find(self):
        soft = {a for a in set(self.ptr) | set(self.la) if a > self.t0 + 8 and a not in NOT_START and self._after_end(a)}
        cand = sorted(self.jal | soft)
        cut = set()
        for a in range(self.t0, self.t1, 4):            # a branch never leads out of a function
            t = branch_target(a, self.word(a))
            if t:
                i = bisect.bisect_right(cand, min(a, t))
                while i < len(cand) and cand[i] <= max(a, t):
                    if cand[i] != min(a, t):
                        cut.add(cand[i])
                    i += 1
        self.crossed = cut & self.jal
        starts = sorted((self.jal | soft) - cut)
        known, a, fs = set(starts), self.t0 + 8, []
        while a < self.t1:
            if a not in known and self.word(a) == 0 and a & 7:
                a += 4
                continue
            if a not in known and a + 8 <= self.t1 and self.word(a + 4) == 0 and not a & 7:
                self.removed.append((a, self.word(a)))
                a += 8
                continue
            i = bisect.bisect_right(starts, a)
            lim = starts[i] if i < len(starts) else self.t1
            e = self._end(a, lim)
            while self.word(e - 4) == 0 and not is_end(self.word(e - 8)) and e - a > 8:
                e -= 4
            how = 'jal' if a in self.jal else 'ptr' if a in self.ptr else 'la' if a in self.la else 'j' if a in self.j else 'none'
            if how == 'none' and fs and fs[-1].addr + fs[-1].size == a and e - a < 8:
                fs[-1].size += e - a                    # one more jr ra of a function in assembly
            else:
                fs.append(Func(a, e - a, how))
            a = e
        self.funcs = fs
        self._starts = [f.addr for f in fs]

    def _end(self, s, lim):
        far = a = s
        while a < lim:
            w = self.word(a)
            t = branch_target(a, w)
            if t is None and w >> 26 == 2:
                t = (w & 0x3FFFFFF) << 2
            for v in [t] if t else self.table_words.get(a, ()):
                if s < v < lim:
                    far = max(far, v)
            if w == ERET and far <= a:
                return a + 4
            if is_end(w) and far < a + 8:
                return min(a + 8, lim)
            a += 4
        return lim

    def masked(self, f):
        """The code with the fields cleared that hold an address."""
        out, hi = [], {}
        lo, up = self.t0, self.sections['.bss'][1]
        for w in self.code(f):
            op, rs, rt, rd = w >> 26, w >> 21 & 31, w >> 16 & 31, w >> 11 & 31
            m = w
            if op in (2, 3):
                m = w & 0xFC000000
            elif op == 15:
                if lo >> 16 <= w & 0xFFFF <= (up >> 16) + 1:
                    m = w & 0xFFFF0000
                    hi[rt] = len(out)
            elif rs in hi and (op == 9 or op >= 32 or op in (30, 31, 26, 27)):
                m = w & 0xFFFF0000
            out.append(m)
            if op == 9 and rt in hi or op == 0 and rd in hi or 32 <= op < 40 and rt in hi:
                hi.pop(rt if op else rd, None)
        return out

    def _digests(self):
        first = {}
        for f in self.funcs:
            m = self.masked(f)
            f.digest = hashlib.md5(struct.pack('<%dI' % len(m), *m)).digest()
            g = first.setdefault((f.kind, f.digest), f)
            f.dup = None if g is f else g

    def _names(self):
        for p in reversed(NAMES):
            if os.path.exists(p):
                with open(p, newline='') as h:
                    for r in csv.DictReader(h):
                        f = self.func_at(int(r['addr'], 16))
                        if f and f.addr == int(r['addr'], 16) and r.get('certain|likely', r.get('sure', 'certain')) == 'certain':
                            f.name = r['name']

    def vu_programs(self):
        """[(address, size, place in vector memory, name of the section)] of the programs in .data."""
        tab = [s for n, s in self.headers if n == '.DVP.ovlytab'][0]
        st = [s for n, s in self.headers if n == '.DVP.ovlystrtab'][0]
        out = []
        for i in range(tab[5] // 12):
            n, at, vma = struct.unpack_from('<3I', self.data, tab[4] + 12 * i)
            name = self.data[st[4] + n:self.data.index(b'\0', st[4] + n)].decode()
            size = [s[5] for m, s in self.headers if m == name][0]
            out.append((at, size, vma, name))
        return out


def load(_memo=[]):
    if not _memo:
        _memo.append(Program())
    return _memo[0]


def unit_of(a):
    try:
        import units
        return units.unit_of(a) or ''
    except Exception:                                   # the list of source files is not made yet
        return ''


def write(p):
    with open(FCSV, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['image', 'addr', 'size', 'name', 'unit', 'kind', 'dup_of'])
        for x in p.funcs:
            w.writerow(['main', '0x%x' % x.addr, x.size, x.name, unit_of(x.addr), x.kind,
                        'main:0x%x' % x.dup.addr if x.dup else ''])


def summary(p):
    for k in ('game', 'lib'):
        fs = [f for f in p.funcs if f.kind == k]
        d = [f for f in fs if not f.dup]
        v = [f for f in d if any(map(is_vu0, p.code(f)))]
        print('%-5s %5d functions %8d bytes | distinct %5d, %8d bytes | with VU0 instructions %d, %d bytes' % (
            k, len(fs), sum(f.size for f in fs), len(d), sum(f.size for f in d), len(v), sum(f.size for f in v)))
    g = [f for f in p.funcs if f.kind == 'game' and not f.dup]
    if g:
        lim = [8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4000, 1 << 30]
        c = collections.Counter(bisect.bisect_left(lim, f.size) for f in g)
        b = collections.Counter()
        for f in g:
            b[bisect.bisect_left(lim, f.size)] += f.size
        print('distinct game functions by size: ' + ', '.join('%s %d (%d bytes)' % (
            'up to %d' % lim[i] if lim[i] < 1 << 30 else 'more', c[i], b[i]) for i in sorted(c)))
        g.sort(key=lambda f: -f.size)
        print('over 1,000 instructions: %d; the biggest: %s' % (sum(f.size > 4000 for f in g), ', '.join(
            '0x%x %d' % (f.addr, f.size // 4) for f in g[:12])))
    print('leftovers of removed functions: %d' % len(p.removed))


def check(p):
    for f in p.funcs:
        if f.how == 'none':
            print('0x%x %d: nothing refers to it' % (f.addr, f.size))
        for i, w in enumerate(p.code(f)):
            a = f.addr + 4 * i
            for t in filter(None, [branch_target(a, w)]):
                if not f.addr <= t < f.addr + f.size:
                    print('0x%x: branch at 0x%x to 0x%x, outside of the function' % (f.addr, a, t))
        w = p.code(f)
        if len(w) < 2 or not (is_end(w[-2]) or w[-1] == ERET):
            print('0x%x %d: does not end with a jump' % (f.addr, f.size))
    s = {f.addr for f in p.funcs}
    print('called addresses inside a function: %s' % ' '.join('0x%x' % a for a in sorted(p.crossed)))
    print('called addresses that are no start: %s' % ' '.join('0x%x' % a for a in sorted(p.jal - s)))
    print('taken addresses that are no start: %s' % ' '.join('0x%x' % a for a in sorted((set(p.ptr) | set(p.la)) - s)))


def main(a):
    if a and a[0] in ('-h', '--help'):
        print(__doc__)
        return
    p = load()
    if '--check' in a:
        check(p)
    elif '--removed' in a:
        for x, w in p.removed:
            print('0x%x %08x' % (x, w))
    elif '--vu' in a:
        for x in p.vu_programs():
            print('0x%x %5d at 0x%04x %s' % x)
    else:
        if '--summary' not in a:
            write(p)
        summary(p)


if __name__ == '__main__':
    main(sys.argv[1:])
