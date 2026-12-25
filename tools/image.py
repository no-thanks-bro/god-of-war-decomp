#!/usr/bin/env python3
"""The game's program (disc/SCUS_973.99), one interface for all tools. It is the only image and is called `main`.

  image.py main --info      sections, counts, how the function boundaries were found, checks
  image.py main --funcs     address, size, evidence, name of every function
  image.py --check          the boundary checks, one line for each doubtful one

Library:
  load(name) -> Image       'main'; names() -> every image name (['main'])
  load(name, scan=True)     its functions as the scan of the code finds them. Without it the table config/functions.csv says
                            where each function starts and ends, as soon as there is one (tools/inventory.py writes it)
  Image: .name .sections {name: (start, end)} .read(addr, n) .word(addr) .funcs .func(name_or_addr)
         .sym_at(addr) .symbols .relocs(func) .masked(func) .vtable(addr) .cstring(addr) .in_func(addr)
         .reloc_at {addr: (type, target, addend)} .bounds (doubtful boundaries)
         .symbols: the program has no symbol table; these are the names of tools/given.py
  Func:  image addr size name demangled, plus .own (func_ADDRESS, where .name is one we gave: tools/given.py), .how (evidence for its start) and .ref ('main:0x100008')
         how = table (config/functions.csv), jal (called or jumped to), ptr (address taken), scan (code after a finished function)

The program is linked and has no relocations: the targets are recovered from jal/j, lui+addiu/load/store and pointers in the data,
and are a guess where a constant happens to look like an address. relocs(func) gives (offset, 'R_MIPS_26|HI16|LO16|32',
name or address, addend). A target without a name is given as a number.
"""
import bisect
import csv
import functools
import hashlib
import importlib
import os
import pickle
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demangle as dm  # noqa: E402
import store  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, 'disc', 'SCUS_973.99')
CACHE = os.path.join(ROOT, 'build', 'image_cache')
FUNCTIONS = os.path.join(ROOT, 'config', 'functions.csv')
R = {0: 'R_MIPS_LO16', 1: 'R_MIPS_HI16', 2: 'R_MIPS_26', 3: 'R_MIPS_32', 7: 'R_MIPS_GPREL16'}
JR_RA = 0x03E00008
LOADS = {26, 27, 30, 32, 33, 34, 35, 36, 37, 38, 39, 49, 54, 55}
STORES = {31, 40, 41, 42, 43, 44, 45, 46, 57, 62, 63}
MEM = LOADS | STORES


class Sym:
    __slots__ = ('name', 'addr', 'kind')

    def __init__(self, name, addr, kind):
        self.name, self.addr, self.kind = name, addr, kind


class Func:
    __slots__ = ('image', 'addr', 'size', 'name', 'how', 'own')

    def __init__(self, image, addr, size, name, how):
        self.image, self.addr, self.size, self.name, self.how, self.own = image, addr, size, name, how, name

    @property
    def demangled(self):
        return dm.demangle(self.name) or self.name

    @property
    def named(self):
        return not re.fullmatch('func_[0-9A-F]{8}', self.name)

    @property
    def ref(self):
        return '%s:0x%x' % (self.image, self.addr)

    def __repr__(self):
        return 'Func(%s, 0x%x, %s)' % (self.ref, self.size, self.name)


def names():
    return ['main']


def branch_target(a, w):
    """Target of a conditional or unconditional PC-relative branch, or None."""
    op = w >> 26
    if op in (4, 5, 6, 7, 20, 21, 22, 23) or (op == 1 and ((w >> 16) & 31) in (0, 1, 2, 3, 16, 17, 18, 19)) or \
       (op in (16, 17, 18) and ((w >> 21) & 31) == 8):
        o = w & 0xFFFF
        return a + 4 + ((o - 0x10000 if o & 0x8000 else o) << 2)
    return None


def is_likely(w):
    """A branch whose delay slot runs only when it is taken (beql, bnel, bgezl, bc1tl ...)."""
    op = w >> 26
    return op in (20, 21, 22, 23) or (op == 1 and ((w >> 16) & 31) in (2, 3, 18, 19)) or \
        (op in (16, 17, 18) and ((w >> 21) & 31) == 8 and bool((w >> 17) & 1))


def is_uncond(w):
    """b target (beq/beql of a register with itself, bgez zero) or j."""
    op = w >> 26
    return op == 2 or (op in (4, 20) and ((w >> 21) & 31) == ((w >> 16) & 31)) or w >> 16 == 0x0401


def dest(w):
    """General register written by an instruction, or 0."""
    op = w >> 26
    if op == 0:
        return 0 if (w & 63) in (8, 12, 13, 15, 17, 19) else (w >> 11) & 31
    if op == 28:
        return (w >> 11) & 31
    if op in (3,):
        return 31
    if 8 <= op <= 15 or op in (24, 25) or (op in LOADS and op not in (49, 54)):
        return (w >> 16) & 31
    if op in (16, 17, 18) and ((w >> 21) & 31) in (0, 1, 2):
        return (w >> 16) & 31
    return 0


CALLER = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 24, 25, 31]


class Image:
    def __init__(self, name):
        self.name = name
        self.path = {'main': MAIN}[name]
        with open(self.path, 'rb') as f:
            self.data = f.read()
        self.symbols, self.sections, self.reloc_at, self.bounds, self.stats = [], {}, {}, [], {}
        self.gp = None

    # ---- raw access
    def read(self, addr, n):
        o = addr - self.bias
        for s, (a, e) in self.sections.items():
            if a <= addr < e and s == '.bss':
                return bytes(min(n, e - addr))
        return self.data[o:o + n] if o >= 0 else b''

    def word(self, addr):
        o = addr - self.bias
        return struct.unpack_from('<I', self.data, o)[0] if 0 <= o <= len(self.data) - 4 else 0

    def cstring(self, addr, limit=400):
        """The printable C string at addr (Shift-JIS bytes allowed), or None."""
        b = self.read(addr, limit).split(b'\0')[0]
        if not b or len(b) == limit or any(c < 32 and c not in (9, 10, 13, 27) for c in b):
            return None
        try:
            return b.decode('shift_jis')
        except UnicodeDecodeError:
            return None

    def section(self, addr):
        for s, (a, e) in self.sections.items():
            if a <= addr < e:
                return s
        return None

    # ---- lookup
    def _index(self):
        self._fa = [f.addr for f in self.funcs]
        self._fn = {f.name: f for f in self.funcs}
        self._sa, self._sn = {}, {}
        for s in self.symbols:
            if s.kind in ('global', 'weak'):
                self._sa.setdefault(s.addr, s)
                self._sn[s.name] = s
                if s.name not in self._fn:
                    i = bisect.bisect_left(self._fa, s.addr)
                    if i < len(self._fa) and self._fa[i] == s.addr:
                        self._fn[s.name] = self.funcs[i]
        self._labels = sorted(self._sa)

    def func(self, x):
        """Function by exact address, 0x string, mangled name or demangled name (None if there is none)."""
        if isinstance(x, str):
            if re.fullmatch(r'0x[0-9a-fA-F]+', x):
                x = int(x, 16)
            else:
                f = self._fn.get(x)
                return f or next((f for f in self.funcs if f.demangled == x or f.demangled.split('(')[0] == x), None)
        i = bisect.bisect_left(self._fa, x)
        return self.funcs[i] if i < len(self._fa) and self._fa[i] == x else None

    def in_func(self, addr):
        """The function that contains addr."""
        i = bisect.bisect_right(self._fa, addr) - 1
        return self.funcs[i] if i >= 0 and addr < self.funcs[i].addr + self.funcs[i].size else None

    def sym_at(self, addr):
        s = self._sa.get(addr)
        return s.name if s else None

    def label(self, addr):
        """Best text for an address: symbol, function, or symbol+offset (offset up to 0x1000, same section)."""
        n = self.sym_at(addr)
        if n:
            return n
        f = self.in_func(addr)
        if f:
            return f.name if f.addr == addr else '%s+0x%x' % (f.name, addr - f.addr)
        i = bisect.bisect_right(self._labels, addr) - 1
        if i >= 0 and addr - self._labels[i] < 0x1000 and self.section(addr) == self.section(self._labels[i]):
            return '%s+0x%x' % (self._sa[self._labels[i]].name, addr - self._labels[i])
        return '0x%x' % addr

    def relocs(self, f):
        out = []
        for a in range(f.addr, f.addr + f.size, 4):
            r = self.reloc_at.get(a)
            if r:
                t = r[1]
                if isinstance(t, int):
                    g = self.func(t)
                    t = self.sym_at(t) or (g.name if g else t)
                out.append((a - f.addr, R[r[0]], t, r[2]))
        return out

    def masked(self, f):
        """The function's words with the relocated fields cleared (what two copies have in common)."""
        ws = list(struct.unpack_from('<%dI' % (f.size // 4), self.data, f.addr - self.bias))
        for i in range(len(ws)):
            r = self.reloc_at.get(f.addr + 4 * i)
            if r:
                ws[i] &= 0xFC000000 if r[0] == 2 else 0 if r[0] == 3 else 0xFFFF0000
        return ws

    def vtable(self, addr):
        """Entries of a GCC 2.9x virtual table: 8 bytes each {short delta, short index, function}; the first
        one is the type_info function. The end is a zero entry after the first."""
        out = []
        for i in range(400):
            a = addr + 8 * i
            r = self.reloc_at.get(a + 4)
            v = r[1] if r else self.word(a + 4)
            if not v or (isinstance(v, int) and not self.func(v)):
                if i:
                    break
            out.append(v if isinstance(v, str) else (self.sym_at(v) or (self.func(v).name if self.func(v) else v)))
        return out

    # ---- parsing
    def _walk_regs(self, lo, hi, visit, back=None):
        """Linear pass that keeps the state of the registers and carries it over forward branches.
        visit(a, w, regs) returns the new value of the written register or None.
        back is filled with {target: state} of the backward branches. Given to a second pass it serves the
        places that nothing in front leads to: the body of a loop that is entered at its test below."""
        known = dict(back or {})
        regs, saved, pend, stop, skipped, dead = {}, {}, None, False, None, False
        for a in range(lo, hi, 4):
            w = self.word(a)
            if a in saved:
                s = saved.pop(a)
                if not regs:
                    regs = s
                else:
                    for k, v in s.items():
                        regs.setdefault(k, v)
            elif dead and a in known:
                regs = dict(known[a])
            dead = dead and w == 0 and a not in known          # padding in front of the loop
            v = visit(a, w, regs)
            r = dest(w)
            if r:
                if v is None:
                    regs.pop(r, None)
                else:
                    regs[r] = v
            dead = dead or stop or pend == 'stop'
            if pend == 'call':
                for k in CALLER:
                    regs.pop(k, None)
            elif pend == 'stop':
                regs = {}
            elif isinstance(pend, int) and pend > a:
                saved.setdefault(pend, dict(regs))
                if stop:
                    regs = {}
            elif isinstance(pend, int) and back is not None:
                back.setdefault(pend, dict(regs))
            if skipped is not None:                        # not taken: the delay slot has not run
                regs, skipped = {} if stop else skipped, None
            op, pend, stop = w >> 26, None, False
            if op == 3 or (op == 0 and (w & 63) == 9):
                pend = 'call'
            elif op == 0 and (w & 63) == 8:
                pend = 'stop' if w == JR_RA else None
            else:
                t = branch_target(a, w)
                if t is not None:
                    pend, stop = t, is_uncond(w)
                    skipped = dict(regs) if is_likely(w) else None
                elif op == 2:
                    pend = 'stop'

    def _slot_target(self, a, sure):
        """A lui in the delay slot (address a) of a branch backwards that no use has claimed: at the loop's head another
        lui, in front of the loop, holds the same register. Follows only the taken branch, straight on from the head.
        sure(address, value) says whether that instruction is known to use this address. Returns the address or None."""
        t = branch_target(a - 4, self.word(a - 4))
        if t is None or t >= a - 4:
            return None
        w = self.word(a)
        high, holds, last = (w & 0xFFFF) << 16, {(w >> 16) & 31}, None
        x = t
        while x < a - 4:
            w = self.word(x)
            op, rs, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
            if (op == 9 or op in MEM) and rs in holds:
                v = high + (imm - 0x10000 if imm & 0x8000 else imm)
                return v if sure(x, v) else None
            moved = op == 0 and (w & 63) in (0x21, 0x2D) and (rs in holds or rt in holds)
            holds = holds | {dest(w)} if moved else holds - {dest(w)}
            if last == 'call':
                holds -= set(CALLER)
            if not holds or last == 'stop':
                return None
            last = None
            if op == 3 or (op == 0 and (w & 63) == 9):
                last = 'call'
            elif is_uncond(w) or (op == 0 and (w & 63) == 8):
                last = 'stop'
            elif is_likely(w):                             # going straight on, its delay slot does not run
                x += 4
            x += 4
        return None

    def _parse(self):
        d = self.data
        self.bias = 0x100000 - 0x1000
        shoff, = struct.unpack_from('<I', d, 32)
        ents, num, stri = struct.unpack_from('<3H', d, 46)
        sh = [struct.unpack_from('<10I', d, shoff + ents * i) for i in range(num)]
        so = sh[stri][4]
        for s in sh:
            nm = d[so + s[0]:d.index(b'\0', so + s[0])].decode()
            if s[3] >= 0x100000 and s[5]:
                self.sections[nm] = (s[3], s[3] + s[5])
            if nm == '.reginfo':
                self.gp = struct.unpack_from('<I', d, s[4] + 20)[0]
        self.header = {'entry': struct.unpack_from('<I', d, 24)[0], 'gp': self.gp}
        lo, hi = self.sections['.text']
        img_hi = max(e for _, e in self.sections.values())
        rel = self.reloc_at

        def visit(a, w, regs):
            op, rs, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
            simm = imm - 0x10000 if imm & 0x8000 else imm
            if op in (2, 3):
                t = (w & 0x3FFFFFF) << 2
                if lo <= t < hi:
                    rel[a] = (2, t, 0)
            elif op == 15:
                return (a, imm << 16) if 0x10 <= imm <= (img_hi >> 16) + 1 else None
            elif op == 9 or op in MEM:
                h = regs.get(rs)
                if h:
                    t = h[1] + simm
                    # lui x; addiu -1 is a mask, and an address must lie in a section
                    if self.section(t) and not (op == 9 and simm == -1):
                        rel[a] = (0, t, 0)
                        rel.setdefault(h[0], (1, t, 0))
                elif rs == 28:
                    rel[a] = (7, self.gp + simm, 0)
            elif op == 0 and (w & 63) in (0x21, 0x2D):
                return regs.get(rs) or regs.get(rt)
            return None
        back = {}
        self._walk_regs(lo, hi, visit, back)
        self._walk_regs(lo, hi, visit, back)
        for a in range(lo + 4, hi, 4):
            if self.word(a) >> 26 == 15 and a not in rel:
                t = self._slot_target(a, lambda x, v: rel.get(x) == (0, v, 0))
                if t is not None:
                    rel[a] = (1, t, 0)
        for s in ('.data', '.rodata'):
            a, e = self.sections[s]
            for x in range(a, e - 3, 4):
                v = self.word(x)
                if 0x100000 <= v < img_hi and self.section(v) and (v >= hi or v % 4 == 0):
                    rel[x] = (3, v, 0)

    # ---- function boundaries
    def _jump_table(self, a, lo, hi):
        """Targets of the switch table used by the jr at address a."""
        w = self.word(a)
        reg = (w >> 21) & 31
        tab = bound = None
        x = a - 4
        while x >= max(lo, a - 0x60):
            v = self.word(x)
            r = self.reloc_at.get(x)
            if r and r[0] == 0 and isinstance(r[1], int) and tab is None and r[1] >= lo and (v >> 26) in (9, 35, 39):
                tab = r[1]
            if (v >> 26) == 11 and bound is None:
                bound = v & 0xFFFF
            x -= 4
        if tab is None:
            return None, []
        out = []
        for i in range(bound if bound and bound < 2000 else 2000):
            r = self.reloc_at.get(tab + 4 * i)
            t = r[1] if r and r[0] == 3 else None
            if not isinstance(t, int) or not lo <= t < hi:
                break
            out.append(t)
        return (tab, reg), out

    def _walk(self, s, limit):
        """Follow a function from its start: (end, how it ends, branches that leave [s, limit))."""
        a, far, out, frames = s, s, [], 0
        while a < limit:
            w = self.word(a)
            t = branch_target(a, w)
            op = w >> 26
            if op == 2 and a in self.reloc_at and isinstance(self.reloc_at[a][1], int):
                t = self.reloc_at[a][1]
                if not s <= t < limit:                     # a tail call
                    t = None
            if w >> 16 == 0x27BD and w & 0x8000:           # addiu sp,sp,-N
                frames += 1
                if frames > 1 and a > far and a % 8 == 0 and a > s:
                    pw = self.word(a - 8)
                    if self.word(a - 4) == 0 or (pw >> 26) == 3:
                        e = a
                        while e > s and self.word(e - 4) == 0:
                            e -= 4
                        pe = self.word(e - 4)
                        return (e + 4 if pe >> 26 in (2, 3) or branch_target(e, pe) else e), 'noreturn', out
            if t is not None:
                if s <= t < limit:
                    far = max(far, t)
                else:
                    out.append((a, t))
            stop = w == JR_RA or is_uncond(w)
            if op == 0 and (w & 63) == 8 and w != JR_RA:
                tab, ts = self._jump_table(a, s, limit)
                if ts:
                    far = max([far] + ts)
                    self.tables[a] = (tab[0], len(ts))
                stop = True
            if stop and far <= a + 4:
                return min(a + 8, limit), 'return', out
            a += 4
        e = limit
        while e > s + 4 and self.word(e - 4) == 0:
            e -= 4
        pw = self.word(e - 4)
        if e < limit and ((pw >> 26) in (2, 3) or pw == JR_RA or branch_target(e, pw)):
            e += 4
        return e, 'limit', out

    def _find_funcs(self):
        self.tables = {}
        lo, hi = self.sections['.text']
        how = {self.header['entry']: 'ptr'}
        for a, r in self.reloc_at.items():
            # every forward j is a tail call too: GCC uses b inside a function
            if r[0] == 2 and lo <= r[1] < hi and (self.word(a) >> 26 == 3 or r[1] > a):
                how.setdefault(r[1], 'jal')
        for round_ in range(2):
            starts = sorted(how)
            funcs, crossing, ends = {}, [], {}
            i, a, prev = 0, lo, None
            while a < hi:
                while i < len(starts) and starts[i] < a:
                    i += 1
                if i < len(starts) and starts[i] == a:
                    ev = how[a]
                else:
                    nxt = starts[i] if i < len(starts) else hi
                    b = a
                    while b < nxt and self.word(b) == 0:
                        b += 4
                    if b >= nxt:
                        a = nxt
                        continue
                    a, ev = b, 'scan'
                lim = next((x for x in starts[i:i + 2] if x > a), hi)
                e, end, out = self._walk(a, lim)
                if ev == 'scan' and prev is not None and (a % 8 or any(prev <= t < a for _, t in out)):
                    # not a start: code after a call that does not return, or an exception landing pad
                    funcs[prev] = (e, funcs[prev][1], end)
                    crossing += [(prev, x, t) for x, t in out if not prev <= t < e]
                    a = max(e, a + 4)
                    continue
                prev = a
                funcs[a] = (e, ev, end)
                crossing += [(a, x, t) for x, t in out]
                a = max(e, a + 4)
            if round_ == 0:                                # addresses taken in data or code that start nothing yet
                added, tabs = 0, set()
                for x, (t, n) in self.tables.items():
                    tabs.update(range(t, t + 4 * n, 4))
                fa = sorted(funcs)
                for x, r in self.reloc_at.items():
                    t = r[1]
                    if r[0] in (0, 3) and x not in tabs and isinstance(t, int) and lo <= t < hi and t % 8 == 0 and \
                            t not in funcs:
                        k = bisect.bisect_right(fa, t) - 1
                        s0 = fa[k]
                        # only where the code before it is finished: a jump and its delay slot, then padding
                        p = t - 4
                        while p > s0 and self.word(p) == 0:
                            p -= 4
                        if (self.word(p) == JR_RA or self.word(p - 4) == JR_RA) and self.word(t) and \
                                (r[0] == 0 or t == s0 or self.section(x) != '.text'):
                            how[t] = 'ptr'
                            added += 1
                if not added:
                    break
        self.funcs = []
        for a in sorted(funcs):
            e, ev, end = funcs[a]
            self.funcs.append(Func(self.name, a, e - a, 'func_%08X' % a, ev))
        taken = {r[1] for r in self.reloc_at.values() if r[0] in (0, 3)}
        for f in self.funcs:
            if f.how == 'scan' and f.addr in taken:
                f.how = 'ptr'
        # branches out of a function: into another function = a doubtful boundary
        for f0, x, t in crossing:
            self.bounds.append(('branch', f0, x, t))
        for a, (e, ev, end) in funcs.items():
            if end == 'limit':
                pw, qw = self.word(e - 8), self.word(e - 4)
                if not (pw >> 26 in (2, 3) or (pw >> 26 == 0 and pw & 63 in (8, 9)) or is_uncond(pw) or qw in (0x42000018,)):
                    self.bounds.append(('open end', a, e, 0))
                elif pw >> 26 == 3:
                    self.stats['ends_in_call'] = self.stats.get('ends_in_call', 0) + 1

    def _build(self):
        self._parse()
        self._find_funcs()

    def check(self):
        """(overlaps, code bytes outside every function)."""
        over, gap = 0, 0
        prev = self.sections['.text'][0]
        for f in self.funcs:
            over += f.addr < prev
            gap += sum(4 for a in range(prev, f.addr, 4) if self.word(a))
            prev = f.addr + f.size
        gap += sum(4 for a in range(prev, self.sections['.text'][1], 4) if self.word(a))
        return over, gap


_loaded = {}


@functools.lru_cache(None)
def own_hash():
    with open(os.path.abspath(__file__), 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


def save(path, data):
    """Write a file of the build. The same content leaves it untouched, so that ninja does not go on from there."""
    if isinstance(data, str):
        data = data.encode('utf-8')
    if os.path.exists(path):
        with open(path, 'rb') as f:
            if f.read() == data:
                return
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def cached(name):
    """Is there a parsed image in the cache (current or not)?"""
    return os.path.exists(os.path.join(CACHE, name + '.pkl'))


def table():
    """The functions of config/functions.csv: [(addr, size, name)], or None when there is no such table."""
    if not os.path.exists(FUNCTIONS):
        return None
    with open(FUNCTIONS, newline='', encoding='utf-8') as f:
        return sorted((int(r['addr'], 16), int(r['size'], 0), r['name']) for r in csv.DictReader(f) if r['image'] == 'main')


def load(name, scan=False):
    if (name, scan) in _loaded:
        return _loaded[name, scan]
    img = Image(name)
    key = (hashlib.sha1(img.data).hexdigest(), own_hash())
    pk = os.path.join(CACHE, name + '.pkl')
    def take(img, c):
        for k in attrs:
            setattr(img, k, c[k])
        img.symbols = [Sym(*s) for s in c['symbols']]
        img.funcs = [Func(name, *f) for f in c['funcs']]
    attrs = ('bias', 'gp', 'header', 'sections', 'reloc_at', 'bounds', 'stats', 'tables')
    try:
        with open(pk, 'rb') as f:
            c = pickle.load(f)
        if c['key'] != key:
            raise ValueError
        take(img, c)
    except (OSError, ValueError, KeyError, EOFError, pickle.PickleError):
        def make():
            img._build()
            return pickle.dumps(dict({k: getattr(img, k) for k in attrs}, key=key,
                                     symbols=[(s.name, s.addr, s.kind) for s in img.symbols],
                                     funcs=[(f.addr, f.size, f.name, f.how) for f in img.funcs]), 4)
        c = store.result('image', store.digest(name, *key, store.scripts('image'), store.container()), make)
        try:
            os.makedirs(CACHE, exist_ok=True)
            tmp = '%s.%d' % (pk, os.getpid())
            with open(tmp, 'wb') as f:
                f.write(c)
            os.replace(tmp, pk)
        except OSError:
            pass
        take(img, pickle.loads(c))
    img._index()
    rows = None if scan else table()
    if rows:
        lo, hi = img.sections['.text']
        for (a, n, x), nxt in zip(rows, [r[0] for r in rows[1:]] + [hi]):
            if not lo <= a < a + n <= nxt or (a | n) & 3:
                raise SystemExit('image.py: %s at 0x%x with %d bytes in config/functions.csv is not in .text or runs into the next one' % (x, a, n))
        img.funcs = [Func(name, a, n, x, 'table') for a, n, x in rows]
        ours = importlib.import_module('given').names(name)     # not `import`: tools/store.py would add it to every key
        for f in img.funcs:
            f.name = ours.get(f.addr, f.name)
        img.symbols = [Sym(n, a, 'global') for a, n in sorted(ours.items())]
        img._index()
    _loaded[name, scan] = img
    return img


def find(ref):
    """'main:0x100008', a name or an address -> Func; an address inside of a function finds it too."""
    x = ref.split(':', 1)[1] if ref.startswith('main:') and '::' not in ref[:6] else ref
    f = load('main').func(x)
    if not f and re.fullmatch(r'0x[0-9a-fA-F]+', x):
        f = load('main').in_func(int(x, 16))
    return f


def info(img):
    print('%s: %d functions' % (img.name, len(img.funcs)))
    for s, (a, e) in img.sections.items():
        print('  %-18s 0x%06x-0x%06x  %d' % (s, a, e, e - a))
    ev = {}
    for f in img.funcs:
        ev[f.how] = ev.get(f.how, 0) + 1
    over, gap = img.check()
    print('  starts by evidence:', ', '.join('%s %d' % x for x in sorted(ev.items())))
    print('  checks: %d overlaps, %d code bytes outside functions, %d doubtful (%s)' % (
        over, gap, len(img.bounds), img.stats))
    print('  switch tables: %d;  header: %s' % (len(img.tables), {
        k: hex(v) if isinstance(v, int) else v for k, v in img.header.items()}))
    for b in img.bounds[:30]:
        print('    %s in %s at 0x%x -> 0x%x (%s)' % (b[0], img.func(b[1]).name, b[2], b[3], img.label(b[3])))


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    if a[0] == '--check':
        tot = [0] * 5
        for n in names():
            i = load(n)
            over, gap = i.check()
            t = (len(i.funcs), over, gap, len(i.bounds), sum(f.how == 'scan' for f in i.funcs))
            tot = [x + y for x, y in zip(tot, t)]
            if over or gap or i.bounds:
                print('%-6s %5d functions, %d overlaps, %d loose code bytes, %d doubtful, %d by scan only' % ((n,) + t))
        print('all: %d functions, %d overlaps, %d loose code bytes, %d doubtful, %d by scan only' % tuple(tot))
        return
    img = load(a[0])
    what = a[1] if len(a) > 1 else '--info'
    if what == '--info':
        info(img)
    elif what == '--funcs':
        for f in img.funcs:
            print('0x%06x %6d %-4s %s' % (f.addr, f.size, f.how, f.demangled))
    else:
        sys.exit('image.py: unknown option ' + what)


if __name__ == '__main__':
    main(sys.argv[1:])
