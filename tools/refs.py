#!/usr/bin/env python3
"""Who calls, reads or points to a function or a data address.

  refs.py X                 users of X: a name, func_00121118, D_002B8638 or an address (0x2b8638)
  refs.py X --from          the other direction: what the function X calls and reads
  refs.py --strings [RE]    strings with their users

The program is linked: its references are recovered from the code (tools/image.py), so a rare one is missing or wrong.
A variable with a given name (tools/given.py) lists the users of every address up to the next name: +0x8 is a place inside it.
"""
import bisect
import collections
import functools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demangle as dm  # noqa: E402
import heavy  # noqa: E402
import image as im  # noqa: E402
import store  # noqa: E402

PK = os.path.join(im.ROOT, 'build', 'refs.pkl')              # used only without tools/store.py
SHORT = {0: 'lo', 1: 'hi', 2: 'call', 3: 'pointer', 7: 'gp'}
READ = {32: 'read', 33: 'read', 34: 'read', 35: 'read', 36: 'read', 37: 'read', 39: 'read', 49: 'read', 55: 'read',
        30: 'read', 54: 'read', 40: 'write', 41: 'write', 43: 'write', 57: 'write', 63: 'write', 31: 'write',
        62: 'write', 9: 'address', 2: 'jump', 3: 'call'}


def build():
    """address -> [('main', address of the word, how)]"""
    return {'idx': {t: [('main', a, how) for a, how in us] for t, us in local_index(im.load('main')).items()}}


@functools.lru_cache(None)                              # tools/abi.py asks for every function
def index():
    return heavy.kept('refs', store.digest(heavy.tools('image', 'refs'), heavy.game_files(), store.read(im.FUNCTIONS), store.container()), build, 500, PK)


def local_index(img):
    """address -> [(address of the word, how)] inside one image."""
    out = {}
    lo, hi = img.sections['.text']
    for a, (t, tgt, add) in img.reloc_at.items():
        if t != 1 and isinstance(tgt, int):
            out.setdefault(tgt, []).append((a, READ.get(img.word(a) >> 26, SHORT[t]) if lo <= a < hi else 'pointer'))
    return out


def print_users(rows, base=None):
    """rows: (image, word address, how, target address)"""
    grp = collections.OrderedDict()
    for n, a, how, t in sorted(rows, key=lambda r: (r[0] != 'main', r[0], r[1])):
        img = im.load(n)
        f = img.in_func(a)
        k = (n, f.addr if f else a)
        grp.setdefault(k, (f, img, collections.OrderedDict()))[2].setdefault(
            how + ('+0x%x' % (t - base) if base is not None and t != base else ''), []).append(a)
    for (n, a), (f, img, hs) in grp.items():
        print('  %-15s %-46s %s' % ('%s:0x%x' % (n, a), (f.demangled if f else img.label(a) + ' (data)')[:46],
                                      ', '.join(h + (' x%d' % len(v) if len(v) > 1 else '') for h, v in hs.items())))
    print('%d users' % len(grp))


def users(x):
    img = im.load('main')
    x = x[5:] if re.match('main:(?!:)', x) else x
    if re.fullmatch(r'0x[0-9a-fA-F]+', x):
        addr = int(x, 16)
    else:
        f = img.func(x)
        s = img._sn.get(x) or next((s for s in img.symbols if dm.demangle(s.name) == x), None)
        m = re.fullmatch(r'(?:func|D|jtbl)_([0-9A-F]{8})', x)
        if not f and not s and not m:
            import nearest
            sys.exit('refs.py: nothing called ' + x + nearest.hint(x))
        addr = f.addr if f else s.addr if s else int(m[1], 16)
    s = img.cstring(addr) if not img.in_func(addr) else None
    n = img.label(addr)
    print('main:0x%x %s%s' % (addr, dm.demangle(n) or n, '  "%s"' % s if s and len(s) > 2 else ''))
    d, end = index()['idx'], addr + 1
    if img.sym_at(addr) and not img.func(addr):            # a variable with a name: up to the next name, at most 0x1000 bytes
        i = bisect.bisect_right(img._labels, addr)
        end = min(img._labels[i] if i < len(img._labels) else addr + 0x1000, addr + 0x1000, img.sections[img.section(addr)][1])
    print_users([(n, a, h, t) for t in range(addr, end) for n, a, h in d.get(t, ())], addr)


def uses(x):
    f = im.find(x)
    if not f:
        import nearest
        sys.exit('refs.py: no function ' + x + nearest.hint(x))
    img = im.load(f.image)
    print('%s %s, %d bytes' % (f.ref, f.demangled, f.size))
    seen = collections.OrderedDict()
    for a in range(f.addr, f.addr + f.size, 4):
        r = img.reloc_at.get(a)
        if r and r[0] != 1:
            seen.setdefault((r[1], r[2]), []).append(READ.get(img.word(a) >> 26, SHORT[r[0]]))
    for (t, add), hs in seen.items():
        if isinstance(t, int) and f.addr < t < f.addr + f.size:
            continue
        n = t if isinstance(t, str) else img.label(t)
        s = img.cstring(t) if isinstance(t, int) and not img.in_func(t) and not img.sym_at(t) else None
        print('  %-8s %s%s%s%s' % (hs[0], dm.demangle(n) or n, '+0x%x' % add if add else '',
                                   ' x%d' % len(hs) if len(hs) > 1 else '', '  %r' % s if s and len(s) > 2 else ''))


def strings(img):
    """[(address, text, [functions that use it])] for the literals that code or data point to."""
    out = []
    for t, us in sorted(local_index(img).items()):
        if img.section(t) in ('.rodata', '.data', '.sdata') and not img.sym_at(t):
            s = img.cstring(t)
            if s and len(s) > 2 and (img.word(t - 1 & ~3) >> (8 * ((t - 1) & 3)) & 255) == 0:
                fs = []
                for a, h in us:
                    f = img.in_func(a)
                    if (f.name if f else '(data)') not in fs:
                        fs.append(f.name if f else '(data)')
                out.append((t, s, fs))
    return out


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    if a[0] == '--strings':
        rx = re.compile(a[1] if len(a) > 1 else '')
        for t, s, fs in strings(im.load('main')):
            if rx.search(s):
                print('0x%x %r  %s' % (t, s[:90], ', '.join((dm.demangle(x) or x)[:40] for x in fs[:4]) + (' +%d' % (len(fs) - 4) if len(fs) > 4 else '')))
    elif '--from' in a:
        a.remove('--from')
        uses(a[0])
    else:
        users(a[0])


if __name__ == '__main__':
    import cap
    cap.limit('refs')
    main(sys.argv[1:])
