#!/usr/bin/env python3
"""What the game's code shows of a class with virtual functions.

  classes.py              all virtual tables: address, name, entries, place of the pointer, size, constructors
  classes.py NAME         one class: base, size, table, constructors, methods, members with the functions that use them
                          (NAME: the class, the address of its table, or Class_002B8638, its name until it gets one)

The program holds no names and no type information. A class is known by the address of its virtual table; a given name (tools/given.py)
of the table (_vt$3Foo) or of its constructor (__3Foo) names it. This is what can be read, and how sure it is:
  tables        an empty entry, then entries {offset, index 0, function}; code takes the address. Sure.
  constructor   stores the table in the object and does not stand in the table; one that stands in it is the destructor.
                (it may store only the table of the base: its own store is dead). Where the constructor is inline, this is the function that makes the object.
  base          its table is stored in the same object before (constructor) or after (destructor), or its constructor is called with the
                same object. A base whose table never shows is not seen.
  size          the number given to the allocator in front of the constructor; without one only `at least`, from the members
  members       loads and stores through `this` in the constructor, the functions of the table and those with a given name of the class.
                Read straight through the code without its branches: a rare one is wrong. What the base has is shown too.
Not possible here: classes without virtual functions, the names and the exact types of members, functions that are not virtual and have
no given name, private and protected.

Library: tables() -> [address]; table_at(addr); table_of(class); name_of(table); owner(func) -> class or ''; facts(table) -> Class
"""
import collections
import functools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demangle as dm  # noqa: E402
import image as im  # noqa: E402
import refs  # noqa: E402

ALLOC = {0x13DC78, 0x13D630}                              # allocate(heap, bytes): what `new` calls
WIDTH = {32: ('s8', 1), 36: ('u8', 1), 40: ('s8', 1), 33: ('s16', 2), 37: ('u16', 2), 41: ('s16', 2), 35: ('s32', 4), 39: ('u32', 4), 43: ('s32', 4),
         49: ('f32', 4), 57: ('f32', 4), 55: ('s64', 8), 63: ('s64', 8), 30: ('128 bit', 16), 31: ('128 bit', 16), 54: ('vector', 16), 62: ('vector', 16)}
Class = collections.namedtuple('Class', 'table name slots vptr base size sure makers destroyers methods members')
Slot = collections.namedtuple('Slot', 'index delta func')


def s16(w):
    return (w & 0xFFFF ^ 0x8000) - 0x8000


@functools.lru_cache(None)
def slots(t):
    """[Slot] of the table at t, without the empty entry; [] when there is no table."""
    m, out = im.load('main'), []
    if t & 3 or m.section(t) in (None, '.text', '.bss') or m.word(t) or m.word(t + 4):
        return out
    while len(out) < 400:
        a = t + 8 * (len(out) + 1)
        f = m.func(m.word(a + 4))
        if not f or m.word(a) >> 16 or out and a in starts():
            break
        out.append(Slot(len(out) + 1, s16(m.word(a)), f))
    return out


@functools.lru_cache(None)
def starts():
    """The addresses outside of the code that the code takes, and the tables with a given name."""
    m = im.load('main')
    return {t for t, us in refs.index()['idx'].items() if any(h == 'address' for _, _, h in us)} | \
        {s.addr for s in m.symbols if s.name.startswith('_vt$')}


@functools.lru_cache(None)
def tables():
    return sorted(t for t in starts() if slots(t))


def table_at(a):
    """The table that holds the address, or None."""
    return next((t for t in tables() if t <= a < t + 8 * len(slots(t)) + 8), None)


@functools.lru_cache(None)
def flow(addr):
    """(tables stored through `this` [(offset, table)], members {(offset, type, bytes): 'rw'}, [(function called with this, offset)],
    {('ctor' or 'table', address): size given to the allocator}) of the function at addr."""
    m = im.load('main')
    f, regs = m.func(addr), {4: ('T', 0)}
    stored, members, calls, made, call = [], {}, [], {}, None
    for a in range(f.addr, f.addr + f.size, 4):
        w, r = m.word(a), m.reloc_at.get(a)
        op, rs, rt, val = w >> 26, w >> 21 & 31, w >> 16 & 31, None
        v = regs.get(rs)
        if op in WIDTH and v and v[0] in 'TN' and rs != 29 and not r:
            off = v[-1] + s16(w)
            if v[0] == 'T' and off >= 0:
                k = (off,) + WIDTH[op]
                members[k] = ''.join(sorted(set(members.get(k, '')) | {'w' if op in im.STORES else 'r'}))
            x = regs.get(rt)
            if op == 43 and x and x[0] == 'A' and slots(x[1]):
                if v[0] == 'T':
                    stored.append((off, x[1]))
                else:
                    made['table', x[1]] = v[1]
        if op == 9 and r and isinstance(r[1], int):
            val = ('A', r[1] + r[2])
        elif op in (9, 25) and v and v[0] != 'A':
            val = ('I', v[1] + s16(w)) if v[0] == 'I' else v[:-1] + (v[-1] + s16(w),)
        elif op in (9, 25, 13) and rs == 0:
            val = ('I', s16(w))
        elif op == 0 and w & 63 in (33, 37, 45) and 0 in (rs, rt):      # move
            val = regs.get(rs or rt)
        elif op == 28 and w & 0x7FF in (0x4A9, 0x209) and rt == 0:
            val = v
        d = im.dest(w)
        if d and op != 3:
            regs.pop(d, None)
            if val:
                regs[d] = val
        if call:                                          # this was the delay slot
            t, o, n = call[0], regs.get(4), regs.get(5)
            if o and o[0] == 'T':
                calls.append((t, o[1]))
            elif o and o[0] == 'N' and o[2] == 0:
                made['ctor', t] = o[1]
            regs = {k: x for k, x in regs.items() if 16 <= k < 24 or k == 30}
            if t in ALLOC and n and n[0] == 'I':
                regs[2] = ('N', n[1], 0)
            call = None
        if op == 3 or op == 0 and w & 63 == 9:
            call = (r[1] if op == 3 and r else 0,)
    return stored, members, calls, made


@functools.lru_cache(None)
def makers():
    """{table: [function that stores its address]}"""
    m, out = im.load('main'), {}
    for t in tables():
        fs = {m.in_func(a).addr for _, a, h in refs.index()['idx'].get(t, ()) if h == 'address' and m.in_func(a)}
        out[t] = [m.func(a) for a in sorted(fs)]
    return out


@functools.lru_cache(None)
def names():
    """{table: class} from the given names of tables, constructors and destructors."""
    out = {}
    for f in im.load('main').symbols:
        n = dm.parse(f.name)
        if n and n.kind == 'vtable':
            out[f.addr] = n.cls
    for t, fs in makers().items():
        own = [dm.parse(f.name) for f in fs]
        c = {n.cls for f, n in zip(fs, own) if n and n.kind in ('ctor', 'dtor') and role(f, t) in ('constructor', 'destructor')}
        if t not in out and len(c) == 1 and not c & set(out.values()):
            out[t] = c.pop()
    return out


def name_of(t):
    return names().get(t, 'Class_%08X' % t)


def table_of(c):
    m = re.fullmatch(r'(?:Class_|D_|0x)([0-9A-Fa-f]{6,8})', c)
    if m:
        return int(m[1], 16) if slots(int(m[1], 16)) else None
    return next((t for t, n in names().items() if n == c), None)


def role(f, t):
    """What f is for the class of the table t."""
    seq = [x for x in flow(f.addr)[0]]
    here = [x for o, x in seq if (o, t) in seq]
    if not here:
        return 'makes one'
    if any(s.func.addr == f.addr for s in slots(t)):
        return 'destructor'
    if any(s.func.addr == f.addr for x in here for s in slots(x)):
        return 'destructor of a derived class'
    return 'constructor' if here[-1] == t else 'constructor of a derived class'


def owner(f):
    """The class whose table, constructor or destructor f is (the one with the shortest table, when several share it), or ''."""
    got = [t for t, fs in makers().items() if any(x.addr == f.addr and role(x, t) == 'constructor' for x in fs)] or \
        sorted((t for t in tables() if any(s.func.addr == f.addr for s in slots(t))), key=lambda t: (len(slots(t)), t))
    return name_of(got[0]) if got else ''


@functools.lru_cache(None)
def sizes():
    """{('ctor' or 'table', address): bytes} over the whole program."""
    m, out = im.load('main'), {}
    for a in {m.in_func(x).addr for t in ALLOC for _, x, h in refs.index()['idx'].get(t, ()) if h == 'call' and m.in_func(x)}:
        for k, n in flow(a)[3].items():
            out.setdefault(k, set()).add(n)
    return {k: v.pop() for k, v in out.items() if len(v) == 1}


_busy = []


@functools.lru_cache(None)
def facts(t):
    m, c = im.load('main'), name_of(t)
    who = [(f, role(f, t)) for f in makers()[t]]
    make, kill = [f for f, r in who if r == 'constructor'], [f for f, r in who if r == 'destructor']
    vptr = next((o for f in make + kill for o, x in flow(f.addr)[0] if x == t), None)
    kill += [s.func for s in slots(t) if s.func not in kill and vptr is not None and any(o == vptr for o, _ in flow(s.func.addr)[0])]
    base = None
    for f in make + kill:
        line = [x for o, x in flow(f.addr)[0] if o == vptr]
        i = line.index(t) if t in line else -1
        near = line[max(i - 1, 0):i] if f in make else line[i + 1:i + 2]
        if not near and f in make:                        # the constructor of the base is called with the same object
            near = [b for g, o in flow(f.addr)[2] if o == 0 for b, fs in makers().items() if b != t for x in fs if x.addr == g and (vptr, b) in flow(g)[0] and role(x, b) == 'constructor']
        if near:
            base = near[0]
            break
    if base and base not in _busy:                        # where the base has its destructor, there stands this one's too
        _busy.append(t)
        far = {f.addr for f in facts(base).destroyers}
        at = {s.index for s in slots(base) if s.func.addr in far}
        kill += [s.func for s in slots(t) if s.index in at and s.func not in kill]
        _busy.pop()
    methods = [f for f in m.funcs if f.named and getattr(dm.parse(f.name), 'cls', None) == c]
    members = {}
    for f in {f.addr: f for f in make + kill + methods + [s.func for s in slots(t) if not s.delta]}.values():
        if any(getattr(dm.parse(f.name), k, None) for k in ('static',)):
            continue
        for k, how in flow(f.addr)[1].items():
            members.setdefault(k, []).append((f, how))
    sure = next((n for k, n in sizes().items() if k == ('table', t) or k[0] == 'ctor' and any(f.addr == k[1] for f in make)), None)
    least = max([k[0] + k[2] for k in members] + [0 if vptr is None else vptr + 4])
    if sure and least > sure:                             # a function of the table that other classes share reads more
        members = {k: v for k, v in members.items() if k[0] + k[2] <= sure}
    return Class(t, c, slots(t), vptr, base, sure or least, bool(sure), [x for x in who if x[1] != 'destructor'], kill, methods, members)


def brief(c, users=0):
    t = table_of(c)
    if not t:
        return ['nothing is known of its table: it has no virtual functions, or neither the table nor a constructor has a given name']
    x = facts(t)
    out = ['%s: %s%d bytes, virtual table 0x%x with %d functions, its pointer at %s%s' % (
        x.name, '' if x.sure else 'at least ', x.size, t, len(x.slots), 'an unknown place' if x.vptr is None else '+0x%x' % x.vptr,
        ', base ' + name_of(x.base) if x.base else '')]
    ms = sorted(k for k in x.members if k[0] != x.vptr)
    if not users:
        return out + ['members: ' + ' '.join('+0x%x:%s' % k[:2] for k in ms[:40]) + (' ...' if len(ms) > 40 else '')]
    out += ['  %-30s 0x%x %s' % (r, f.addr, f.demangled) for f, r in x.makers + [(f, 'destructor') for f in x.destroyers]]
    up = {s.index: s.func.addr for s in slots(x.base)} if x.base else {}
    out += ['  [%d] +0x%x%s 0x%x %s%s' % (s.index, 8 * s.index, ' this%+d' % s.delta if s.delta else '', s.func.addr, s.func.demangled,
                                          '  (as in the base)' if up.get(s.index) == s.func.addr else '') for s in x.slots]
    out += ['  method 0x%x %s' % (f.addr, f.demangled) for f in x.methods if f.addr not in [s.func.addr for s in x.slots]]
    for k in ms:
        us = x.members[k]
        out.append('  +0x%-4x %-8s %s' % (k[0], k[1], ', '.join('0x%x %s' % (f.addr, h) for f, h in us[:users]) + (' +%d' % (len(us) - users) if len(us) > users else '')))
    return out


def main(a):
    if a[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 0
    if a:
        c = name_of(table_of(a[0])) if table_of(a[0]) else a[0]
        print('\n'.join(brief(c, 4)))
        return 0 if table_of(c) else 1
    for t in tables():
        x = facts(t)
        print('0x%x %-22s %3d functions, pointer %-6s %s%5d bytes%s; %s' % (
            t, x.name, len(x.slots), '?' if x.vptr is None else '+0x%x' % x.vptr, ' ' if x.sure else '>', x.size, ', base ' + name_of(x.base) if x.base else '',
            ' '.join('0x%x' % f.addr for f, r in x.makers if r == 'constructor') or 'no constructor of its own'))
    return 0


if __name__ == '__main__':
    import cap
    cap.limit('classes')
    sys.exit(main(sys.argv[1:]))
