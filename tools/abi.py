#!/usr/bin/env python3
"""What a function takes and returns, read from its code (EABI: a0-a7 and f12-f19 in, v0 or f0 out).

  abi.py FUNC...     arguments by its given name and by the code, return value with the evidence
  abi.py --check     the code against the given names, and the return values against the callers

A C++ name that we gave (tools/given.py) says the arguments but never the return type; without one the code is all there is.
  arguments  a register that is read before it is written (or handed on to a call that takes it)
  return     v0/f0 written and not read before the return: only a return value makes the compiler keep that.
             A write in the delay slot of a branch proves nothing, a last call leaves its own result there.
             A caller that reads v0/f0 right after the call settles it.
             So does a constructor's name: it returns `this`.
Library: takes(img, f) -> Takes(ints, floats, fixed)   fixed: arguments before the '...', or None
         returns(img, f) -> 'int' | 'float' | 'void' | 'maybe'
         read_after(img, f, addr of the call) -> set of 'int', 'float'
         settled(img, f) -> (the same, or 'maybe' settled by the callers; calls looked at, how many read it)
         is_static(Name) -> a static member function (judged by its code and its callers)
         prototype(img, f or name) -> C declaration for m2c, or None
"""
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demangle as dm  # noqa: E402
import image as im  # noqa: E402

Takes = collections.namedtuple('Takes', 'ints floats fixed')
F = 32                                                     # register numbers: 0-31 general, 32-63 float
ARGS = [4, 5, 6, 7, 8, 9, 10, 11] + [F + i for i in range(12, 20)]
CLOBBER = set(im.CALLER) | {F + i for i in range(20)}
V0, F0 = 2, F
BIT = {'none': 1, 'def': 2, 'slot': 4, 'read': 8, 'call': 16}


def reads(w):
    op, rs, rt, rd, fn = w >> 26, (w >> 21) & 31, (w >> 16) & 31, (w >> 11) & 31, w & 63
    if op == 0:
        if fn in (0, 2, 3) or fn >= 0x38:
            return (rt,)
        if fn in (8, 9, 0x11, 0x13, 0x28, 0x29):
            return (rs,)
        if fn in (0xC, 0xD, 0xF, 0x10, 0x12):
            return ()
        return (rs, rt, rd) if fn in (0xA, 0xB) else (rs, rt)
    if op in (2, 3, 15):
        return ()
    if op == 17:
        if rs in (0, 2):
            return (F + rd,) if rs == 0 else ()
        if rs in (4, 6):
            return (rt,)
        if rs == 16:
            return (F + rd,) if fn in (5, 6, 7, 0x24) else (F + rt,) if fn == 4 else (F + rd, F + rt)
        return (F + rd,) if rs == 20 else ()
    if op in (16, 18):
        return (rt,) if rs in (4, 5, 6) else ()
    if op == 57:
        return rs, F + rt
    if op in (4, 5, 20, 21, 28, 31) or 40 <= op <= 46 or op == 63:
        return rs, rt
    return (rs,)                                           # also ldl/ldr and the like, which come in pairs


def writes(w):
    op, rs, fn = w >> 26, (w >> 21) & 31, w & 63
    if op == 49:
        return F + ((w >> 16) & 31)
    if op == 17 and rs == 4:
        return F + ((w >> 11) & 31)
    if op == 17 and (rs == 16 and (fn < 8 or fn in (0x16, 0x1C, 0x1D, 0x24, 0x28, 0x29)) or rs == 20 and fn == 0x20):
        return F + ((w >> 6) & 31)
    return im.dest(w)


def call_target(img, a, w):
    r = img.reloc_at.get(a)
    return r[1] if r and r[0] == 2 else (w & 0x3FFFFFF) << 2


def graph(img, f, _memo={}):
    """start of a block -> (steps, next blocks). A step is (address, word, 'op'|'slot') or ('call', target)."""
    if f.ref in _memo:
        return _memo[f.ref]
    lo, hi, out, todo = f.addr, f.addr + f.size, {}, [f.addr]
    while todo:
        s = a = todo.pop()
        if s in out:
            continue
        steps, nxt = [], []
        while True:
            if a >= hi:
                break
            if a != s and a in out:
                nxt = [a]
                break
            w = img.word(a)
            op, fn, t = w >> 26, w & 63, im.branch_target(a, w)
            steps.append((a, w, 'op'))
            jr = op == 0 and fn == 8
            if t is None and op not in (2, 3) and not (op == 0 and fn in (8, 9)):
                a += 4
                continue
            slot = (a + 4, img.word(a + 4), 'slot' if t is not None and not im.is_uncond(w) else 'op') if a + 4 < hi else None
            if op == 3 or op == 0 and fn == 9 or op == 1 and (w >> 16) & 31 in (16, 17, 18, 19):
                steps += [slot] * bool(slot) + [('call', call_target(img, a, w) if op == 3 else None)]
                a += 8
                continue
            if t is not None and (op in (20, 21, 22, 23) or op == 1 and (w >> 16) & 31 in (2, 3) or
                                  op in (16, 17, 18) and (w >> 16) & 2):       # likely: the slot belongs to the jump
                if lo <= t < hi:
                    out[-a] = ([slot] * bool(slot), [t])
                    nxt.append(-a)
                    todo.append(t)
                if not im.is_uncond(w):
                    nxt.append(a + 8)
            else:
                steps += [slot] * bool(slot)
                if jr:
                    tab = img.tables.get(a)
                    nxt = [img.reloc_at[tab[0] + 4 * k][1] for k in range(tab[1])] if tab else []
                else:
                    if op == 2:
                        t = call_target(img, a, w)
                    if isinstance(t, int) and lo <= t < hi:
                        nxt.append(t)
                    elif op == 2:
                        steps.append(('call', t))          # a tail call
                    if not im.is_uncond(w):
                        nxt.append(a + 8)
            break
        nxt = [n for n in nxt if n < hi]
        out[s] = (steps, nxt)
        todo += [n for n in nxt if n >= 0]
    _memo[f.ref] = out
    return out


def callee(img, t):
    """(image, function) of a call target, or None."""
    if isinstance(t, int):
        g = img.func(t)
        return (img, g) if g else None
    m = im.load('main')
    g = m.func(m._sn[t].addr) if t in m._sn else None
    return (m, g) if g else None


def flow(g, start, state, step, join):
    """Forward data flow to a fixed point."""
    seen, todo = {start: state}, [start]
    while todo:
        b = todo.pop()
        x = seen[b]
        for s in g[b][0]:
            x = step(x, s)
        for n in g[b][1]:
            y = join(seen[n], x) if n in seen else x
            if n not in seen or y != seen[n]:
                seen[n] = y
                todo.append(n)


def takes(img, f, _memo={}):
    if f.ref in _memo:
        return _memo[f.ref] or Takes(0, 0, None)
    _memo[f.ref] = None                                    # a recursive call adds nothing
    used, saved = set(), set()

    def step(x, s):
        if s[0] == 'call':
            c = callee(img, s[1])
            if c and x:
                t = given(c[1]) or takes(*c)
                used.update(x & (set(ARGS[:t.ints if t.fixed is None else t.fixed]) | set(ARGS[8:8 + t.floats])))
            return x - CLOBBER
        r = x.intersection(reads(s[1]))
        if r:
            used.update(r)
            if s[1] >> 21 == 0x7FD:                        # sd to the stack
                saved.update(r)
        return x - {writes(s[1])}
    flow(graph(img, f), f.addr, frozenset(ARGS), step, frozenset.union)
    n = [max([ARGS.index(r) % 8 + 1 for r in used if (r >= F) == fl] or [0]) for fl in (0, 1)]
    k = next((i for i in range(8) if ARGS[i] in saved), None)
    r = Takes(n[0], n[1], k if n[0] == 8 and k and set(ARGS[k:8]) <= saved else None)
    if r.fixed is not None:
        r = r._replace(floats=0)
    _memo[f.ref] = r
    return r


def has_this(n):
    return bool(n.cls) and not (n.kind == 'oper' and re.search(r' (new|delete)', n.base)) and not is_static(n)


def is_static(n, _memo={}):
    """A static member function: the name does not say so, but it does not read its last argument register if one counts
    `this`, and no caller sets that register."""
    if n.kind != 'func' or not n.cls or '...' in (n.args or []):
        return False
    if n.mangled not in _memo:
        _memo[n.mangled] = False
        k = sum(t != 'float' for t in n.args or [])
        m = im.load('main')
        f = m.func(m._sn[n.mangled].addr) if n.mangled in m._sn else None
        if f and k < 8 and takes(m, f).ints <= k:
            at = [(x, a) for x, a, how in callers(m, f)[:12] if how == 'call']
            _memo[n.mangled] = bool(at) and not any(sets(im.load(x), a, ARGS[k]) for x, a in at)
    return _memo[n.mangled]


def callers(img, f):
    """[('main', address, how)] from tools/refs.py."""
    import refs
    return refs.index()['idx'].get(f.addr, [])


def sets(img, at, r):
    """Does the straight code in front of the call at `at` write register r, or can r still hold an argument?"""
    f = img.in_func(at)
    if not f:
        return True
    if writes(img.word(at + 4)) == r:
        return True
    for a in range(at - 4, f.addr - 4, -4):
        if a > f.addr and (img.word(a - 4) >> 26 in (2, 3) or img.word(a - 4) & 0xFC00003F == 9):
            return False                                   # a is the delay slot of the call before
        if writes(img.word(a)) == r:
            return True
    return r in ARGS[:(given(f) or takes(img, f)).ints]


def given(f):
    """Takes by the given name, or None."""
    n = dm.parse(f if isinstance(f, str) else f.name)
    if not n or n.kind not in ('func', 'oper', 'ctor', 'dtor'):
        return None
    p, d = [t for t in n.args or [] if t != '...'], '...' in (n.args or [])
    fl = p.count('float')
    i = len(p) - fl + has_this(n) + (n.kind == 'dtor' and not p)
    return Takes(min(i, 8), min(fl, 8), min(i, 8) if d else None)


def exits(img, f):
    """(state bits of v0, of f0, last calls) at the ends of the function."""
    g, end, calls = graph(img, f), [0, 0], set()

    def one(x, r, s, w):
        if s[0] == 'call':
            return BIT['call'] if r == V0 or x & ~BIT['none'] else x
        if r in reads(w):
            x = BIT['read'] if x & ~BIT['none'] else x
        if writes(w) == r:
            x = BIT[{'op': 'def', 'slot': 'slot'}[s[2]]]
        return x

    def step(x, s):
        w = None if s[0] == 'call' else s[1]
        return one(x[0], V0, s, w), one(x[1], F0, s, w), frozenset([s[1]]) if s[0] == 'call' else x[2]

    def join(a, b):
        return a[0] | b[0], a[1] | b[1], a[2] | b[2]
    seen, todo = {f.addr: (1, 1, frozenset())}, [f.addr]
    while todo:
        b = todo.pop()
        x = seen[b]
        for s in g[b][0]:
            x = step(x, s)
        if not g[b][1]:
            end = [end[0] | x[0], end[1] | x[1]]
            calls |= x[2]
        for n in g[b][1]:
            y = join(seen[n], x) if n in seen else x
            if n not in seen or y != seen[n]:
                seen[n] = y
                todo.append(n)
    return end[0], end[1], calls


def returns(img, f, _memo={}):
    if f.ref in _memo:
        return _memo[f.ref] or 'maybe'
    _memo[f.ref] = None
    v, fl, calls = exits(img, f)
    if v & BIT['def'] or getattr(dm.parse(f.name), 'kind', '') == 'ctor':
        r = 'int'
    elif fl & BIT['def']:
        r = 'float'
    elif v & BIT['call']:
        k = {returns(*c) if c else 'maybe' for c in (callee(img, t) for t in calls)}
        r = 'void' if k == {'void'} else 'maybe'
    else:
        r = 'maybe' if (v | fl) & BIT['slot'] else 'void'
    _memo[f.ref] = r
    return r


def read_after(img, f, at):
    """Which result registers the function f reads after its call at address `at`."""
    g, got = graph(img, f), set()
    for b, (steps, nxt) in g.items():
        i = next((i for i, s in enumerate(steps) if s[0] == at), None)
        if i is None:
            continue
        while i < len(steps) and steps[i][0] != 'call':
            i += 1
        seen, todo = set(), [(steps[i + 1:], nxt, frozenset((V0, F0)))]
        while todo:
            st, nx, live = todo.pop()
            for s in st:
                if s[0] == 'call':
                    live = frozenset()
                else:
                    got |= live & set(reads(s[1]))
                    live -= {writes(s[1])}
                if not live:
                    break
            for n in nx if live else ():
                if (n, live) not in seen:
                    seen.add((n, live))
                    todo.append((*g[n], live))
        break
    return {'int' if r == V0 else 'float' for r in got}


def settled(img, f, most=60):
    r, sites = returns(img, f), [(n, a) for n, a, how in callers(img, f) if how == 'call']
    n, got = 0, collections.Counter()
    for m, a in sites[:most]:
        m = im.load(m)
        g = m.in_func(a)
        if g:
            n += 1
            got.update(read_after(m, g, a))
    if got and r not in got:
        r = got.most_common(1)[0][0]
    elif r == 'maybe' and (n or not exits(img, f)[0] & BIT['call']):      # slot writes only: seldom a result
        r = 'void'
    return r, n, sum(got.values())


# ---- C declarations for m2c
CTYPE = {'float': 'f32', 'double': 's64', 'int': 's32', 'long': 's32', 'short': 's16', 'char': 's8', 'signed char': 's8',
         'long long': 's64', 'bool': 'u8', 'unsigned int': 'u32', 'unsigned long': 'u32', 'unsigned short': 'u16',
         'unsigned char': 'u8', 'unsigned long long': 'u64', 'wchar_t': 'u16', 'void': 'void'}
HEAD = ''.join('typedef %s %s;\n' % (b, a) for a, b in (
    ('s8', 'signed char'), ('u8', 'unsigned char'), ('s16', 'short'), ('u16', 'unsigned short'), ('s32', 'int'),
    ('u32', 'unsigned int'), ('s64', 'long long'), ('u64', 'unsigned long long'), ('f32', 'float'), ('M2C_UNK', 'int')))


def ident(s):
    return re.sub(r'\W+', '_', s).rstrip('_')


def ctype(t, structs):
    """A demangled type in C, class names as struct names; None when it has no simple form."""
    m = re.fullmatch(r'((?:const |volatile )*)([\w:<>, ]+?)\s*((?:\*|&|const|volatile|\s)*)', t)
    if not m:
        return 'void *' if '(*' in t and '::*' not in t else None
    base, ptr = m.group(2), '*' * len(re.findall(r'[*&]', m.group(3)))
    if base in CTYPE:
        return CTYPE[base] + (' ' + ptr if ptr else '')
    if not ptr:                                            # enum, small struct, or a pointer to a copy: one register
        return 'M2C_UNK'
    structs.add(ident(base))
    return ident(base) + ' ' + ptr


RET = {'int': 'M2C_UNK', 'maybe': 'M2C_UNK', 'float': 'f32', 'void': 'void'}


def prototype(img, f, structs, ret=None):
    """C declaration of a function (or of an imported name that no image here defines)."""
    name = f if isinstance(f, str) else f.name
    n, t = dm.parse(name), given(f)
    if t:
        a = [ctype(x, structs) if x != '...' else '...' for x in n.args or []]
        if None in a:
            return None
        if has_this(n):
            structs.add(ident(n.cls))
            a.insert(0, ident(n.cls) + ' *this')
        if n.kind == 'dtor' and not n.args:
            a.append('s32 in_chrg')
    elif isinstance(f, str):
        return None
    else:
        t = takes(img, f)
        a = ['M2C_UNK'] * (t.ints if t.fixed is None else t.fixed) + ['f32'] * t.floats + ['...'] * (t.fixed is not None)
    r = ret or ('maybe' if isinstance(f, str) else returns(img, f))
    return '%s %s(%s);' % (RET[r], re.sub(r'[$.]', '_', name), ', '.join(a) or 'void')


def context(img, f, ret=None):
    """Declarations of f and of everything it calls."""
    structs, out, seen = set(), [prototype(img, f, set(), ret)], {f.name}
    prototype(img, f, structs)
    for steps, _ in graph(img, f).values():
        for s in steps:
            if s[0] != 'call' or s[1] is None:
                continue
            c = callee(img, s[1])
            k = c[1].name if c else s[1]
            if isinstance(k, str) and k not in seen:
                seen.add(k)
                out.append(prototype(*(c or (img, k)), structs))
    return HEAD + ''.join('typedef struct %s %s;\n' % (s, s) for s in sorted(structs)) + '\n'.join(p for p in out if p) + '\n'


def check():
    m = im.load('main')
    import similar
    kd, tot = {a: r['kind'] for a, r in similar.rows().items()}, collections.Counter()
    bad = collections.defaultdict(list)
    for f in m.funcs:
        if kd[f.addr] == 'lib':
            continue
        g, t = given(f), takes(m, f)
        tot['return ' + returns(m, f)] += 1
        if g:
            tot['with a given C++ name'] += 1
            tot['static members'] += is_static(dm.parse(f.name))
            if t.ints > g.ints or t.floats > g.floats:
                bad['takes more than its name says'].append('%s %s: name %s, code %s' % (f.ref, f.demangled, g[:2], t[:2]))
            tot['arguments equal' if t[:2] == g[:2] else 'an argument not used'] += 1
        for steps, _ in graph(m, f).values():
            for i, s in enumerate(steps):
                if s[0] == 'call' and isinstance(s[1], int) and m.func(s[1]):
                    c = m.func(s[1])
                    at = next((x[0] for x in reversed(steps[:i]) if x[0] != 'call' and x[1] >> 26 == 3), None)
                    if at is None or kd[c.addr] == 'lib':
                        continue
                    u = read_after(m, f, at)
                    r = returns(m, c)
                    tot['calls'] += 1
                    tot['calls whose result is read'] += bool(u)
                    if u and r != 'maybe' and r not in u:
                        bad['a caller reads another result'].append('%s %s: %s, read by %s 0x%x as %s' % (
                            c.ref, c.demangled, r, f.name, at, '/'.join(u)))
    for k, v in sorted(tot.items()):
        print('%6d %s' % (v, k))
    for k, v in bad.items():
        print('%6d %s' % (len(v), k))
        for x in v[:25]:
            print('         ' + x)


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    if a[0] == '--check':
        return check()
    for x in a:
        f = im.find(x)
        if not f:
            import nearest
            sys.exit('abi.py: no function ' + x + nearest.hint(x))
        img = im.load(f.image)
        print('%s %s\n  by name: %s\n  by code: %s\n  returns: %s' % (f.ref, f.demangled, given(f), takes(img, f), returns(img, f)))


if __name__ == '__main__':
    main(sys.argv[1:])
