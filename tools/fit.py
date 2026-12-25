#!/usr/bin/env python3
"""Compiled object -> the object that is linked: compares it with the file's place in the game and fills the gaps.

    tools/dk.sh python3 tools/fit.py OBJ --unit UNIT [--partial] -o OUT             (a step of build.ninja)

Inline and template functions and virtual tables come out of the compiler in sections of their own (.gnu.linkonce.t.*, .gnu.linkonce.d.*).
Where the original linker put them is not proven yet; the row `inline` of tools/split.py is for a range behind all files. Until there
is one, a source that makes the compiler write such a section stops the build here.

Checked here, an error stops the build:
  - the functions in .text are those of the file in the game, in its order. The game has no symbol table: a function without a
    name counts by its given name (tools/given.py) when it has one, else by the address in its name: func_00121118, in C++ also
    func_00121118__2A2 or func_00121118__FPv;
  - every inline function and virtual table that the compiler wrote is in the game, a table with the same entries;
  - a complete file has all its functions, and each section has the size of its place.
A name that says its address and is defined elsewhere (func_00121118__FPv, D_0029CA9C, _vt$14Class_002B8DD0) gets this address.

A file that is not complete (INCLUDE_ASM or INCLUDE_DATA of include/include_asm.h; --partial):
  - each INCLUDE_ASM left a function of two words, which gets the code of the game;
  - every written function must already be the game's: the same size and words;
  - what stands between the functions comes from the game too. The linker of the game took unused functions out in units of
    8 bytes: of one with an odd number of instructions its last instruction and an empty word are left. Anything else
    there is code that config/functions.csv does not know, and stops the build;
  - .data, .rodata and .bss come from the game's file, so the object's own go: a variable with a name becomes a
    reference to that name (its contents are compared here), a literal or static variable the address that the
    game's code has at the same instruction (tools/progress.py compares what stands there).
"""
import argparse
import functools
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import given  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB = 0x00DEC0DE                                       # first word of an INCLUDE_ASM
LOCAL, GLOBAL, WEAK = 0, 1, 2
FUNC, SECTION = 2, 3
ABS = 0xFFF1
R32, R26, HI16, LO16 = 2, 4, 5, 6
MASK = {R32: 0, R26: 0xFC000000, HI16: 0xFFFF0000, LO16: 0xFFFF0000}     # what the linker leaves of a field
# the places of the sections of their own: (row of the table of units, section) -> what their names begin with
ONCE = {('inline', '.text'): '.gnu.linkonce.t.', ('inline', '.data'): '.gnu.linkonce.d.'}
SECTIONS = ('.text', '.data', '.rodata', '.bss')        # of a compiled object, besides those of inline functions


class Error(Exception):
    pass


class Elf:
    """A relocatable MIPS object with REL sections, taken apart and written again."""

    def __init__(self, data):
        if data[:7] != b'\x7fELF\x01\x01\x01':
            raise Error('not a little-endian ELF32 object')
        self.head = bytearray(data[:52])
        off, = struct.unpack_from('<I', data, 32)
        n, names = struct.unpack_from('<2H', data, 48)
        self.sh = [list(struct.unpack_from('<10I', data, off + 40 * i)) for i in range(n)]
        self.body = [bytearray(data[s[4]:s[4] + s[5]]) if s[1] not in (0, 8) else bytearray() for s in self.sh]
        self.name = [self.cstr(names, s[0]) for s in self.sh]
        self.symtab = next(i for i, s in enumerate(self.sh) if s[1] == 2)
        self.strtab = self.sh[self.symtab][6]
        self.index = {}                                     # name -> symbol, see symbol()
        b = self.body[self.symtab]
        self.syms = [list(struct.unpack_from('<3I2BH', b, k)) for k in range(0, len(b), 16)]
        self.rels = {s[7]: [list(struct.unpack_from('<2I', self.body[i], k)) for k in range(0, len(self.body[i]), 8)]
                     for i, s in enumerate(self.sh) if s[1] == 9}
        self.relsec = {s[7]: i for i, s in enumerate(self.sh) if s[1] == 9}
        if any(s[1] == 4 for s in self.sh):
            raise Error('RELA sections are not supported')

    def cstr(self, sec, off):
        b = self.body[sec]
        return b[off:b.index(b'\0', off)].decode('latin-1')

    def sym_name(self, s):
        return self.cstr(self.strtab, s[0])

    def rename(self, s, name):
        s[0] = len(self.body[self.strtab])
        self.body[self.strtab] += name.encode('latin-1') + b'\0'
        self.index = {}

    def symbol(self, name):
        """Index of a symbol with this name, a new undefined one if there is none."""
        if not self.index:
            self.index = {self.sym_name(s): k for k, s in enumerate(self.syms) if s[3] >> 4 != LOCAL}
        if name not in self.index:
            index = self.index
            self.syms.append([0, 0, 0, GLOBAL << 4, 0, 0])
            self.rename(self.syms[-1], name)
            self.index = index
            index[name] = len(self.syms) - 1
        return self.index[name]

    def drop(self, sec):
        """Take out a section of its own with the function or table in it: the name becomes a reference to another file's copy."""
        names, = struct.unpack_from('<H', self.head, 50)
        self.sh[sec][0], self.sh[sec][2], self.sh[sec][5] = len(self.body[names]), 0, 0      # ld would count a copy by its name
        self.body[names] += b'.dropped\0'
        self.name[sec], self.body[sec] = '.dropped', bytearray()
        if sec in self.rels:
            self.rels[sec] = []
        for s in self.syms:
            if s[5] == sec and s[3] & 15 != SECTION:
                s[1:] = [0, 0, GLOBAL << 4, 0, 0]

    def need_rels(self, sec):
        """A section without relocations gets a list for them."""
        if sec in self.rels:
            return
        names, = struct.unpack_from('<H', self.head, 50)
        name = '.rel' + self.name[sec]
        self.sh.append([len(self.body[names]), 9, 0, 0, 0, 0, self.symtab, sec, 4, 8])
        self.body[names] += name.encode('latin-1') + b'\0'
        self.body.append(bytearray())
        self.name.append(name)
        self.rels[sec], self.relsec[sec] = [], len(self.sh) - 1
        struct.pack_into('<H', self.head, 48, len(self.sh))

    def pack(self):
        self.body[self.symtab] = bytearray(b''.join(struct.pack('<3I2BH', *s) for s in self.syms))
        for t, r in self.rels.items():
            self.body[self.relsec[t]] = bytearray(b''.join(struct.pack('<2I', *x) for x in r))
        out = bytearray(self.head)
        for s, b in zip(self.sh, self.body):
            if s[1] == 0:
                continue
            out += bytes(-len(out) % max(4, s[8]))
            s[4] = len(out)
            if s[1] != 8:
                s[5] = len(b)
                out += b
        out += bytes(-len(out) % 4)
        struct.pack_into('<I', out, 32, len(out))
        return bytes(out + b''.join(struct.pack('<10I', *s) for s in self.sh))


def word(b, o):
    return struct.unpack_from('<I', b, o)[0]


def signed(w):
    return (w & 0xFFFF ^ 0x8000) - 0x8000


def once(lines, prefix):
    """The assembly of the inline functions or the virtual tables: each one in the section that the compiler gives it."""
    out, name = [], None
    flags = 'ax' if prefix.endswith('.t.') else 'aw'
    for x in lines:
        w = x.split()
        if w and w[0] in ('glabel', 'weaklabel', 'dlabel', 'weakdlabel') and not name:
            name = w[1]
            out += ['', '.section "%s%s", "%s"' % (prefix, name, flags), '.align 3' if flags == 'ax' else '']
        if name:
            out.append(x.strip() if x.startswith('.align') else x)
        if w and w[0] in ('endlabel', 'enddlabel') and w[1] == name:
            name = None
    return out


def unit_info(m, unit, places, tables, tail, names, target):
    """What fit() has to know of a file: functions, inline: [[name, address, size]] in order; once: the inline
    functions of all files, tables: {virtual table: (address, size)}, sections: {section: (start, end)}, data: {variable: address};
    entry(address) -> the names of what a word of a table points to; why(name): a remark on a name that is not in once.
    tables: where the virtual tables stand, [(start, end)]; tail: the file's part of the inline functions; names: {address: [(name, weak)]}"""
    inside = lambda a: any(x <= a < y for k, (x, y) in places.items() if k != '.text')  # noqa: E731
    rows = lambda lo, hi: [[f.name, f.addr, f.size] for f in m.funcs if lo <= f.addr < hi]  # noqa: E731
    table = {names[a][0][0]: (a, b - a) for lo, hi in tables for here in [sorted(a for a in names if lo <= a < hi)] for a, b in zip(here, here[1:] + [hi])}
    where = {n: a for a, ns in names.items() for n, _ in ns}

    def entry(a):
        n = target(a)
        return {n} | {x for x, _ in names.get(where.get(n), ())} if n else set()

    return {'functions': rows(*places.get('.text', (0, 0))), 'inline': rows(*tail),
            'once': {n for a, ns in names.items() if tables and m.func(a) for n, _ in ns}, 'tables': table,
            'sections': places, 'data': {n: a for a, ns in names.items() if inside(a) for n, _ in ns}, 'entry': entry}


class Function:
    """A function of the object: its symbol, its place in the object, and the game's function: at, long, name there."""

    def __init__(self, e, k, sec):
        s = e.syms[k]
        self.sym, self.sec, self.lo, self.hi, self.name = k, sec, s[1], s[1] + s[2], e.sym_name(s)
        self.static = s[3] >> 4 == LOCAL
        self.stub = s[2] == 8 and word(e.body[sec], s[1]) == STUB
        self.at = self.long = self.theirs = None

    def game(self, row):
        self.theirs, self.at, self.long = row


def functions(e, sec):
    out = sorted((Function(e, k, sec) for k, s in enumerate(e.syms) if s[5] == sec and s[3] & 15 == FUNC), key=lambda f: f.lo)
    for f, g in zip(out, out[1:] + [None]):
        if f.hi == f.lo or f.hi & 3 or f.lo & 7 or g and g.lo < f.hi:
            raise Error('%s: no size, not at a multiple of 8, or two functions at one place' % f.name)
    return out


def ordinary(e, unit):
    """The functions of .text, each with the game's: the same ones in the same order."""
    out = functions(e, e.name.index('.text')) if '.text' in e.name else []
    here = unit['functions']
    for i in range(max(len(out), len(here))):
        have, want = out[i] if i < len(out) else None, here[i] if i < len(here) else None
        nameless = want and want[0].startswith('func_')
        ours = unit.get('names', {}).get(want[0]) if want else None
        says = given.address_in(have.name) if have else None
        if have and want and (have.name in (want[0], ours) or says == want[1] or says is None and nameless and not ours and (have.static or have.stub)):
            have.game(want)
            continue
        if have and says is None and nameless and not ours:
            raise Error('%s stands where the game has %s, a function without a name: give it this one (tools/given.py), or another function is missing' % (have.name, want[0]))
        raise Error('function %d of the file is %s in the game, %s in the source' % (
            i + 1, want[0] if want else 'nothing', have.name if have else 'nothing'))
    return out


def inline(e, unit, partial):
    """The sections of their own: inline functions and virtual tables. -> the functions that belong to this file; the
    copies of functions that an earlier file has are taken out."""
    out, theirs = [], {f[0]: f for f in unit['inline']}
    for i, n in enumerate(e.name):
        if not n.startswith('.gnu.linkonce.') or e.sh[i][1] != 1:
            continue
        kind, n = n[14:16], n[16:]
        if kind == 't.':
            f = functions(e, i)
            if len(f) != 1 or f[0].name != n or f[0].lo:
                raise Error('section of %s: one function was expected' % n)
            if n in theirs:
                f[0].game(theirs[n])
                out += f
            elif n in unit['once']:
                e.drop(i)
            else:
                raise Error('the source gives an inline function that the game does not have: %s' % n)
        elif kind == 'd.' and n not in unit['tables']:
            raise Error('the source gives a virtual table that the game does not have: %s' % n)
        elif kind not in ('t.', 'd.'):
            raise Error('unknown section %s' % e.name[i])
    lost = [n for n in theirs if n not in [f.name for f in out]]
    if lost and not partial:
        raise Error('%d inline functions of the file are not in the source yet: %s (INCLUDE_DATA keeps the file open)' % (len(lost), ' '.join(lost)))
    return out


def check_tables(e, unit):
    """A virtual table must be the game's: size and entries."""
    for i, n in enumerate(e.name):
        if not n.startswith('.gnu.linkonce.d.') or e.sh[i][1] != 1:
            continue
        n, body = n[16:], e.body[i]
        at, size = unit['tables'][n]
        ours = {off: e.sym_name(e.syms[info >> 8]) for off, info in e.rels.get(i, [])}
        for off in range(4, max(size, len(body)), 8):
            want = unit['entry'](at + off) if off < size else set()
            if ours.get(off) not in (want or {None}):
                raise Error('%s: entry %d is %s in the game, %s in the source' % (
                    n, off // 8, ' '.join(sorted(want)) or 'nothing', ours.get(off, 'nothing')))


def same(e, f, read):
    """A function of a file that is not complete must already be the game's: size, words, places of the addresses."""
    if f.hi - f.lo != f.long:
        raise Error('%s has 0x%X bytes, 0x%X in the game (tools/try.py shows the difference)' % (f.name, f.hi - f.lo, f.long))
    fields = {off: MASK.get(info & 255, 0xFFFFFFFF) for off, info in e.rels.get(f.sec, []) if f.lo <= off < f.hi}
    for off in range(f.lo, f.hi, 4):
        at = f.at + off - f.lo
        if (word(e.body[f.sec], off) ^ read(at)) & fields.get(off, 0xFFFFFFFF):
            raise Error('%s differs from the game at +0x%X (tools/try.py shows the difference)' % (f.name, off - f.lo))


def code_of(e, f, read):
    """The bytes of a function in a file that is not complete, and its relocations [[offset in it, info]]: an INCLUDE_ASM
    as the game has it; else the source's own, but literals and variables of this file at the game's address."""
    if f.stub:
        return b''.join(struct.pack('<I', read(f.at + o)) for o in range(0, f.long, 4)), []
    body, rel = bytearray(e.body[f.sec][f.lo:f.hi]), []
    for off, info in e.rels.get(f.sec, []):
        if not f.lo <= off < f.hi:
            continue
        s = e.syms[info >> 8]
        if s[5] and s[3] & 15 != FUNC and (s[3] >> 4 == LOCAL or s[3] & 15 == SECTION):
            struct.pack_into('<I', body, off - f.lo, read(f.at + off - f.lo))
        else:
            rel.append([off - f.lo, info])
    return bytes(body), rel


def between(rows, lo, hi, bytes_of):
    """The game's .text of a file, with only what stands between its functions: the last instructions of functions that the linker
    took out, each at a multiple of 8 with an empty word behind it. rows: [name, address, size] of the functions."""
    out, at = bytearray(hi - lo), lo
    for name, a, size in [*rows, ['the end of the file', hi, 0]]:
        if a < at:
            raise Error('%s starts inside the function in front of it' % name)
        out[at - lo:a - lo] = gap = bytes_of(at, a - at)
        for o in range(0, a - at, 4):
            if (at + o) % 8 and any(gap[o:o + 4]):
                raise Error('0x%X, in front of %s, belongs to no function of config/functions.csv and is not the rest of one that was taken out' % (at + o, name))
        at = a + size
    return out


def check_data(e, unit, bytes_of):
    """The variables with a name that the source of a file defines, which is not complete, against the game's."""
    for s in e.syms:
        a = unit['data'].get(e.sym_name(s))
        if a is None or s[3] >> 4 == LOCAL or not 0 < s[5] < len(e.sh) or e.sh[s[5]][1] == 8 or e.name[s[5]].startswith('.gnu.'):
            continue
        ours, theirs = e.body[s[5]][s[1]:s[1] + s[2]], bytearray(bytes_of(a, s[2]))
        for off, _ in e.rels.get(s[5], []):             # addresses in it: `tools/try.py --data` compares them
            if s[1] <= off < s[1] + s[2]:
                ours[off - s[1]:off - s[1] + 4] = theirs[off - s[1]:off - s[1] + 4] = bytes(4)
        if ours != theirs:
            raise Error('%s differs from the game at byte 0x%X' % (
                e.sym_name(s), next((i for i, (x, y) in enumerate(zip(ours, theirs)) if x != y), len(theirs))))


def addresses(e):
    """What the object only refers to by a name that says its address gets this address."""
    for s in e.syms:
        if s[5] == 0 and s[3] >> 4 != LOCAL:
            at = given.address_in(e.sym_name(s))
            if at is not None:
                s[1], s[2], s[3], s[5] = at, 0, WEAK << 4, ABS


def without_data(e):
    """The object's own data goes; the linker finds the variables with a name in the game's."""
    own = {i for i, s in enumerate(e.sh) if s[2] & 2 and not s[2] & 4 and not e.name[i].startswith('.gnu.')}
    for s in e.syms:
        if s[5] in own and s[3] & 15 != SECTION:
            s[1] = s[2] = 0
            s[3], s[5] = (s[3], ABS) if s[3] >> 4 == LOCAL else (GLOBAL << 4, 0)
    for i in own:
        e.body[i] = bytearray()
        e.sh[i][5] = 0
        if i in e.rels:
            e.rels[i] = []


def fits(e, unit, plain, bytes_of):
    """The sections of a complete file must fill the file's place in the game; behind them only padding."""
    if plain:
        start = unit['sections']['.text'][0]
        for f in plain:
            if f.lo != f.at - start:
                raise Error('%s stands at +0x%X of the file in the game, at +0x%X in the source: a function in front of it has another size, or the '
                            'rest of a function that the linker took out stands there (INCLUDE_DATA keeps the file open)' % (f.name, f.at - start, f.lo))
    for i, s in enumerate(e.sh):
        if e.name[i] not in SECTIONS or not s[5]:
            continue
        a, z = unit['sections'].get(e.name[i], (0, 0))
        size = s[5] if s[1] == 8 else len(e.body[i])
        rest = max(0, z - a - size)
        if size > z - a or s[1] != 8 and rest and any(bytes_of(a + size, rest)):
            raise Error('%s of the file has 0x%X bytes, 0x%X in the game' % (e.name[i], size, z - a))
    for n, (a, z) in unit['sections'].items():
        if n != '.text' and not any(e.name[i] == n and s[5] for i, s in enumerate(e.sh)) and any(bytes_of(a, z - a)):
            raise Error('the source has no %s, the game 0x%X bytes' % (n, z - a))


def fit(data, unit, bytes_of, partial):
    """object -> object. unit: unit_info(); bytes_of(address, size) -> the game's bytes."""
    e = Elf(data)
    read = lambda a: word(bytes_of(a, 4), 0)            # noqa: E731
    for s in e.syms:                                    # the made-up part of the names of static initialisers
        m = re.match(r'_GLOBAL_\$[ID]\$', e.sym_name(s))
        want = [f[0] for f in unit['functions'] if m and f[0].startswith(m.group(0))]
        if want and s[5]:
            e.rename(s, want[0])
    plain = ordinary(e, unit)
    own = inline(e, unit, partial)
    check_tables(e, unit)
    if not partial:
        if any(f.stub for f in plain):
            raise Error('INCLUDE_ASM in a file that is built as complete')
        fits(e, unit, plain, bytes_of)
        addresses(e)
        return e.pack()

    check_data(e, unit, bytes_of)
    for f in plain + own:
        if not f.stub:
            same(e, f, read)
    done = [(f, *code_of(e, f, read)) for f in plain + own]
    start, end = unit['sections'].get('.text', (0, 0))
    if start < end:                                     # .text anew, every function at the game's distance
        if '.text' not in e.name:
            raise Error('the object has no .text')
        e.body[e.name.index('.text')] = between(unit['functions'], start, end, bytes_of)
    for sec in {f.sec for f in plain + own if any(d[0].sec == f.sec and d[2] for d in done)}:
        e.need_rels(sec)
    for sec in {f.sec for f in plain + own}:
        if sec in e.rels:
            e.rels[sec] = []
    for f, body, rel in done:
        at = f.at - start if f in plain else 0
        e.body[f.sec][at:at + len(body)] = body
        if rel:
            e.rels[f.sec] += [[at + o, info] for o, info in rel]
        s = e.syms[f.sym]
        s[1], s[2] = at, len(body)
        if f.name != f.theirs and (f.stub or given.address_in(f.name) is not None and not f.static):
            e.rename(s, f.theirs)
    without_data(e)
    addresses(e)
    return e.pack()


@functools.lru_cache(None)
def partial(src):
    """Does a source file still have an INCLUDE_ASM or INCLUDE_DATA?"""
    with open(os.path.join(ROOT, src), encoding='utf-8') as f:
        return re.search(r'^\s*INCLUDE_(ASM|DATA)\b', f.read(), re.M) is not None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('obj')
    ap.add_argument('--unit', required=True)
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--partial', action='store_true', help='the source still has INCLUDE_ASM or INCLUDE_DATA')
    a = ap.parse_args()
    import image
    import split
    u = split.Unit(a.unit)
    with open(a.obj, 'rb') as f:
        data = f.read()
    try:
        new = fit(data, u.info, lambda at, n: u.m.data[at - u.m.bias:at - u.m.bias + n], a.partial)
    except Error as x:
        print('%s: %s' % (a.unit, x), file=sys.stderr)
        return 1
    image.save(a.out, new)
    return 0


if __name__ == '__main__':
    sys.exit(main())
