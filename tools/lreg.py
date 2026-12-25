#!/usr/bin/env python3
"""Why the compiler gave a variable its saved register: the numbers of its register allocator.

  lreg.py SRC FUNC [--flags "..."]     FUNC = the beginning of its declaration, "int func_00121118("

Prints the variables (pseudo registers) that got a saved register, in the order in which they were dealt out:
priority = floor(log2(refs)) * refs / length. refs: uses, each counted by its loop depth (1 outside of loops);
length: instructions over which the value is alive, doubled for a variable that is set to a constant.
"""
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cc  # noqa: E402

NAMES = '$0 at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 s0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra'.split()


def part(t, func):
    i = t.find(';; Function ' + func)
    if i < 0:
        sys.exit('lreg.py: no "%s"; there are:\n%s' % (func, '\n'.join(re.findall(r';; Function (.*)', t))))
    j = t.find('\n;; Function ', i + 5)
    return t[i:j if j > 0 else None]


def main(src, func, flags=None):
    with open(src, encoding='utf-8') as f:
        d = cc.dumps(f.read(), src, flags, ['-dl', '-dg'])
    if d is None:
        sys.exit('lreg.py: %s does not compile' % src)
    low, glob = part(d['lreg'], func), part(d['greg'], func)
    got = {int(a): int(b) for a, b in re.findall(r'(\d+) in (\d+)', glob[glob.index('Register dispositions'):])}
    rows = []
    for m in re.finditer(r'Register (\d+) used (\d+) times across (\d+) insns([^\n]*)', low):
        r, n, k = int(m[1]), int(m[2]), int(m[3])
        g = got.get(r, 0)
        if 16 <= g <= 23 or g == 30 or 52 <= g <= 63:
            rows.append((math.floor(math.log2(n)) * n / max(k, 1) * 1000, r, n, k, NAMES[g] if g < 32 else 'f%d' % (g - 32),
                         'local ' if 'in block' in m[4] else '', 'variable' if 'user var' in m[4] else ''))
    for p, r, n, k, g, a, b in sorted(rows, reverse=True):
        print('%8.1f  %-4s refs %3d  length %4d  r%d %s%s' % (p, g, n, k, r, a, b))


if __name__ == '__main__':
    a = sys.argv[1:]
    fl = a[a.index('--flags') + 1] if '--flags' in a else None
    if '--flags' in a:
        i = a.index('--flags')
        del a[i:i + 2]
    if len(a) != 2:
        sys.exit(__doc__)
    main(a[0], a[1], fl)
