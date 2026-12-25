#!/usr/bin/env python3
"""Turn a unit that is still assembly into a source file: src/<unit>.cpp with one INCLUDE_ASM line per ordinary function.

    tools/dk.sh python3 tools/newunit.py UNIT...               a unit of config/units.csv

The build is the same after it (configure.py && ninja). Then every line is replaced by its function, one after the
other. A file without functions gets INCLUDE_DATA.

A function without a name is called func_ and its address.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image as im  # noqa: E402


def info(unit):
    """What tools/fit.py knows of a unit, or None."""
    import split
    return split.Unit(unit).info if unit in dict(split.units()) else None


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    for u in a:
        p = os.path.join(im.ROOT, 'src', u + '.cpp')
        x = info(u)
        if not x or any(os.path.exists(p[:-4] + e) for e in ('.cpp', '.c')):
            print('%s: %s' % (u, 'the source exists' if x else 'no such unit in config/units.csv'))
            return 1
        given = x.get('names', {})
        w = ['#include "%s.h"' % os.path.basename(u)] if os.path.exists(os.path.join(im.ROOT, 'include', os.path.basename(u) + '.h')) else []
        w += ['#include "include_asm.h"', '']
        for f in x['functions']:
            w += ['INCLUDE_ASM(%s);' % given.get(f[0], f[0]), '']
        if not x['functions']:
            w += ['INCLUDE_DATA', '']
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(w[:-1]) + '\n')
        print('src/%s.cpp: %d functions' % (u, len(x['functions'])))
        if x['inline']:
            print('%d inline functions belong to it: %s' % (len(x['inline']), ' '.join(f[0] for f in x['inline'])))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
