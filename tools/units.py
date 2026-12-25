#!/usr/bin/env python3
"""The source files (units) of the game: config/units.csv, checked against the code.

  units.py            check the table, print one line for each contradiction and the totals
  units.py --list     every unit: start, bytes, functions, how many of them inline, name, how it is known
  units.py --unit U   the functions of a unit
  units.py --csv      unit,start,end,functions,bytes,inline_functions,inline_bytes

config/units.csv     start,unit,name_from,start_from,opt,inline
  A unit reaches from its start to the start of the next one, or of a piece without a source (config/sections.csv).
  name_from   path (its own path is in a string), class (the file with the type name of this class), guess
  start_from  why the file starts here: init (behind the initialisers of the file before), block (a new block of
              literals starts here), names (only the names and the subject change: a guess), piece (no file yet: a border
              between two functions, so that the pieces are not too large)
  opt         the unit's optimisation level (tools/cc.py uses it)
  inline      start of its inline functions behind all files, if the game has them there: not proven, empty until then
config/sections.csv  where each unit starts in .data, .rodata, .bss (tools/split.py)

Library: load() -> [{start, end, unit, name_from, start_from, ordinary, funcs}], unit_of(addr) -> name or ''.
"""
import bisect
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image as im  # noqa: E402

UCSV = os.path.join(im.ROOT, 'config', 'units.csv')
INLINE = 'inline'                                       # the last row


def load(_memo=[]):
    if not _memo:
        import split
        m = im.load('main')
        places = dict(split.units())
        with open(UCSV, newline='', encoding='utf-8') as f:
            us = [dict(r, start=int(r['start'], 16)) for r in csv.DictReader(f)]
        us = [u for u in us if u['unit'] != INLINE]
        part = lambda lo, hi: m.funcs[bisect.bisect_left(m._fa, lo):bisect.bisect_left(m._fa, hi)]     # noqa: E731
        for u in us:
            u['ordinary'] = part(*places[u['unit']]['.text'])
            u['end'] = places[u['unit']]['.text'][1]
            u['tail'] = part(*split.tail(u['unit']))
            u['funcs'] = u['ordinary'] + u['tail']
        _memo += us
    return _memo


def unit_of(addr, _memo={}):
    if not _memo:
        _memo.update({f.addr: u['unit'] for u in load() for f in u['funcs']})
    f = im.load('main').in_func(addr)
    return _memo.get(f.addr, '') if f else ''


def analyse():
    """[contradictions]"""
    m, us, bad, seen = im.load('main'), load(), [], set()
    fs = {f.addr for f in m.funcs}
    for a, b in zip(us, us[1:] + [None]):
        if a['start'] not in fs or b and a['start'] >= b['start']:
            bad.append('%s: 0x%x is not a function start, or out of order' % (a['unit'], a['start']))
        if a['unit'] in seen:
            bad.append('%s: used twice' % a['unit'])
        seen.add(a['unit'])
    tails = [int(u['inline'], 16) for u in us if u['inline']]
    if tails != sorted(tails) or not set(tails) <= fs:
        bad.append('the inline functions are not in the order of the units')
    return bad


def main(a):
    if a and a[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    us = load()
    size = lambda fs: sum(f.size for f in fs)              # noqa: E731
    if '--csv' in a:
        w = csv.writer(sys.stdout, lineterminator='\n')
        w.writerow('unit start end functions bytes inline_functions inline_bytes'.split())
        for u in us:
            t = u.get('tail', [])
            w.writerow([u['unit'], '0x%x' % u['start'], '0x%x' % u['end'], len(u['funcs']), size(u['funcs']), len(t), size(t)])
        return 0
    if '--unit' in a:
        for u in us:
            if u['unit'] == a[-1]:
                for f in u['funcs']:
                    print('%s %6d %s' % (f.ref, f.size, f.demangled))
        return 0
    if '--list' in a:
        for u in us:
            print('0x%06x %6d %4d %3d  %-20s %-7s%s' % (
                u['start'], size(u['funcs']), len(u['funcs']), len(u.get('tail', [])), u['unit'], u['name_from'], u['start_from']))
    bad = analyse()
    for b in bad:
        print('CONTRADICTION', b)
    print('%d units; names: %s; starts: %s; %d contradictions' % (
        len(us), *(', '.join('%s %d' % k for k in collections.Counter(u[c] for u in us).most_common())
                   for c in ('name_from', 'start_from')), len(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    import cap
    cap.limit('units')
    sys.exit(main(sys.argv[1:]))
