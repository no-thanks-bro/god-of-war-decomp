#!/usr/bin/env python3
"""A first version of the header of a class with virtual functions, from its table, its constructors and the given names.

    tools/dk.sh python3 tools/headers.py CLASS...      print the declarations, the unknown bases in front (CLASS as in tools/classes.py)
      -o include/foo.h                                 write them into this file, which must not exist yet

What is right by the code: the order of the virtual functions, the place of the table pointer, the names and arguments of
functions with a given C++ name (tools/given.py); an entry has one name in the class and its bases. What has to be corrected by hand: members are called unk and their offset and have the type of
the first access; a virtual function without a C++ name is `vfunc` and its entry, without arguments; the return type is int, float or void by
tools/abi.py; a size marked `at least`. All is public. A static member function cannot be told from an ordinary one.
Members with offsets that contradict each other are left out with a comment. tools/check_headers.py compares the header with the game.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import abi  # noqa: E402
import classes as K  # noqa: E402
import demangle as dm  # noqa: E402
import image as im  # noqa: E402

TYPE = {'s8': 'signed char', 'u8': 'unsigned char', 's16': 'short', 'u16': 'unsigned short', 's32': 'int', 'u32': 'unsigned int', 'f32': 'float', 's64': 'long',
        '128 bit': 'int', 'vector': 'float'}
RET = {'int': 'int', 'float': 'float', 'void': 'void', 'maybe': 'void'}


def line_of(t):
    """The table with its bases, the lowest first."""
    out = []
    while t and t not in out:
        out.insert(0, t)
        t = K.facts(t).base
    return out


def end_of(t):
    """Where the members of a class derived from this one can start."""
    x = K.facts(t)
    return x.size if x.sure else max(x.vptr or 0, 0) + 4


def members(x, lo, hi):
    """The lines of the members from lo to hi, the gaps filled."""
    out, at = [], lo
    for off, kind, n in sorted(k for k in x.members if lo <= k[0] and k[0] + k[2] <= hi and k[0] != x.vptr):
        if off < at:
            if off % n == 0 and not any('unk%X' % off == re.sub(r'\W.*', '', y.split()[-1]) for y in out):
                out.append('    // +0x%x is also used as %s' % (off, kind))
            continue
        if off % n:
            continue
        if off > at:
            out.append('    char pad%X[0x%X];' % (at, off - at))
        out.append('    %s unk%X%s;' % (TYPE[kind], off, '[4]' if n == 16 else '') + (' // %s' % kind if n == 16 else ''))
        at = off + n
    if at < hi:
        out.append('    char pad%X[0x%X];' % (at, hi - at))
    return out


def signature(f, bare):
    n = dm.parse(f.name)
    if n and n.kind in ('func', 'oper'):
        args = ', '.join(a for a in n.args if a != 'void')
        return '%s(%s)%s' % (n.base, args, ' const' if n.const else '')
    return bare + '()'


def one(t, base, ts):
    x, m = K.facts(t), im.load('main')
    if x.vptr is None:
        sys.exit('headers.py: no constructor or destructor shows where %s has the pointer to its table' % x.name)
    up = {s.index: s.func.addr for s in x.slots} if not base else {s.index: s.func.addr for s in K.slots(base)}
    out = ['// virtual table 0x%x, %s%d bytes' % (t, '' if x.sure else 'at least ', x.size), 'class %s%s {' % (x.name, ' : public ' + K.name_of(base) if base else ''), 'public:']
    if base:
        out += members(x, end_of(base), x.size)
    else:
        out += members(x, 0, x.vptr)
    ctor = [f for f, r in x.makers if r == 'constructor']
    if ctor:
        n = dm.parse(ctor[0].name)
        out += ['', '    %s(%s);' % (x.name.split('::')[-1], ', '.join(a for a in n.args if a != 'void') if n else '')]
    kill = {f.addr for f in x.destroyers}
    for s in x.slots:
        if base and up.get(s.index) == s.func.addr:
            continue
        if s.func.addr in kill:
            out.append('    virtual ~%s();' % x.name.split('::')[-1])
            continue
        f, bare = s.func, 'vfunc%d' % s.index
        for b in [b for b in ts if b in line_of(t) or t in line_of(b)]:      # one name for the entry in all classes of the line
            g = next((y.func for y in K.slots(b) if y.index == s.index), None)
            if g and dm.parse(g.name) and dm.parse(g.name).kind == 'func':
                f = g
                break
        out.append('    virtual %s %s; // 0x%x' % (RET[abi.settled(m, s.func)[0]], signature(f, bare), s.func.addr))
    table = {s.func.addr for s in x.slots}
    for f in x.methods:
        n = dm.parse(f.name)
        if n.kind in ('func', 'oper') and f.addr not in table:
            out.append('    %s %s;' % (RET[abi.settled(m, f)[0]], signature(f, n.base)))
    if not base and x.size > x.vptr + 4:                   # behind the pointer: members of a class whose base does not show
        out += ['    // the code also uses +0x%x to +0x%x: a class with members behind the pointer has a base that holds the pointer' % (x.vptr + 4, x.size)]
    return out + ['};']


def text(cs):
    ts, words, own = [], set(), set()
    for c in cs:
        t = K.table_of(c)
        if not t:
            sys.exit('headers.py: no virtual table is known for %s; tools/classes.py lists them' % c)
        ts += [x for x in line_of(t) if x not in ts]
    body = []
    for t in ts:
        b = K.facts(t).base
        body += one(t, b if b in ts else None, ts) + ['']
        own.add(K.name_of(t))
    for d in re.findall(r'\(([^()]*)\)', '\n'.join(re.sub(r'//.*', '', y) for y in body)):
        words |= set(re.findall(r'[A-Za-z_]\w*', d))
    words -= own | set('const volatile unsigned signed char short int long float double bool void struct class'.split())
    return ['class %s;' % w for w in sorted(words)] + [''] * bool(words) + body


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    path = None
    if '-o' in a:
        i = a.index('-o')
        path = os.path.join(im.ROOT, a[i + 1])
        del a[i:i + 2]
        if os.path.exists(path):
            sys.exit('headers.py: %s exists' % path)
    out = text(a)
    if path:
        g = re.sub(r'\W', '_', os.path.basename(path)).upper()
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(['#ifndef ' + g, '#define ' + g, ''] + out + ['#endif', '']))
    else:
        print('\n'.join(out))
    return 0


if __name__ == '__main__':
    import cap
    cap.limit('headers')
    sys.exit(main(sys.argv[1:]))
