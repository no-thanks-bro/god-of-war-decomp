#!/usr/bin/env python3
"""Take the program (disc/SCUS_973.99) apart into assembly: writes asm/.

    tools/dk.sh python3 tools/split.py [--force]      configure.py calls it; does nothing when asm/ is current

    asm/<unit>.s                       the code of a unit
    asm/data/<unit>.<section>.s        its .data, .rodata, .bss (names as splat gives them)
    asm/inline.s, asm/data/inline.data.s   every inline function and virtual table in a section of its own (tools/fit.py)
    asm/inline.ld, asm/vtables.ld      their places; asm/names.ld: the names made up here, for the linker
    asm/bin/elf_header.bin             what stands in front of the code, raw
    asm/bin/tail.bin                   all that is not loaded, raw: .reginfo, the vector unit overlays (.DVP...) and the
                                       section table (raw_segments())
    asm/undefined_*.txt                names for addresses that are not in any section

The disassembly is made by splat: the code unit by unit, every other section in one piece. cut() then divides those
at the places of the units, so that a corrected place takes a second and not a new disassembly. It all comes from
  - the section table of the ELF,
  - config/units.csv: the source files and where the code of each one starts,
  - config/sections.csv: where each one starts in the other sections (empty or no line = it has nothing
    there; it ends where the next one starts), and the pieces that are no source files: crt0, lib.
    A row `inline` (none yet) would be the range of the inline functions and virtual tables behind all files,
  - the functions of tools/image.py: those of config/functions.csv, or of its own scan until there is that table.
    The given names (tools/given.py) are not used here: they are second names for the addresses (configure.py), so
    that a new name does not split everything anew.

"""
import collections
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fit  # noqa: E402
import given  # noqa: E402
import image as im  # noqa: E402

ROOT = im.ROOT
UNITS = os.path.join(ROOT, 'config', 'units.csv')
PLACES = os.path.join(ROOT, 'config', 'sections.csv')
ASM = os.path.join(ROOT, 'asm')
TMP = os.path.join(ROOT, 'build', 'split')
WHOLE = os.path.join(TMP, 'whole')
STAMP = os.path.join(TMP, 'stamp')
ADDRESS = re.compile(r'    /\* (?:[0-9A-F]+ )?([0-9A-F]{8})\b[^*]*\*/ +\.')   # the letters of a string follow it in a comment alone
# in the order of the addresses; the file has nothing else that is loaded
SECTIONS = ['.text', '.data', '.rodata', '.bss']
KIND = {'.text': 'asm', '.data': 'data', '.rodata': 'rodata', '.bss': 'bss'}
FILE = {'.text': 'asm/%s.s', '.data': 'asm/data/%s.data.s', '.rodata': 'asm/data/%s.rodata.s', '.bss': 'asm/data/%s.bss.s'}


def units():
    """[(unit, {section: (start, end)})] in link order."""
    ends = {s: b for s, (a, b) in im.load('main').sections.items()}
    with open(UNITS, newline='', encoding='utf-8') as f:
        text = {r['unit']: r['start'] for r in csv.DictReader(f)}
    with open(PLACES, newline='', encoding='utf-8') as f:
        rows = {r['unit']: r for r in csv.DictReader(f)}
    for u, r in rows.items():
        if bool(r['.text']) == (u in text):
            sys.exit('config/sections.csv: %s needs its .text in exactly one of units.csv and sections.csv' % u)
        text.setdefault(u, r['.text'])
    names = sorted(text, key=lambda u: int(text[u], 16))
    out = [(u, {}) for u in names]
    for s in SECTIONS:
        end = ends[s]
        for u, d in reversed(out):
            v = text[u] if s == '.text' else rows.get(u, {}).get(s)
            if v:
                a = int(v, 16)
                if a > end or (a == ends[s] and s == '.text'):   # equal starts: the first unit has no code left
                    sys.exit('config/sections.csv: %s of %s starts after the next unit' % (s, u))
                d[s] = (a, end)
                end = a
        if end != im.load('main').sections[s][0]:
            sys.exit('config/sections.csv: no unit at the start of ' + s)
    return out


def raw_segments(m):
    """The parts of the file that are not loaded: [(file offset, name)]. It is one part, from the end of .rodata to the end of the file."""
    return [(m.sections['.rodata'][1] - m.bias, 'tail')]


def write_symbols(m, path):
    with open(path, 'w', encoding='utf-8') as o:
        for f in m.funcs:
            o.write('%s = 0x%X; // type:func size:0x%X\n' % (f.own, f.addr, f.size))


def config(m, table):
    off = lambda a: a - m.bias  # noqa: E731
    sub = []
    for s in SECTIONS:
        for name, d in table if s == '.text' else [('whole', m.sections)]:
            if s in d and d[s][0] < d[s][1]:
                a = d[s][0]
                sub.append({'type': KIND[s], 'vram': a, 'name': name} if s == '.bss' else [off(a), KIND[s], name])
    raw = raw_segments(m)
    segs = [{'name': 'elf_header', 'type': 'bin', 'start': 0},
            {'name': 'main', 'type': 'code', 'start': off(m.sections['.text'][0]), 'vram': m.sections['.text'][0],
             'bss_size': m.sections['.bss'][1] - m.bias - raw[0][0], 'subsegments': sub}]
    segs += [{'name': n, 'type': 'bin', 'start': a} for a, n in raw] + [[len(m.data)]]
    return {'name': 'God of War (USA)', 'sha1': hashlib.sha1(m.data).hexdigest(), 'segments': segs, 'options': {
        'basename': 'SCUS_973.99', 'target_path': 'disc/SCUS_973.99', 'base_path': '../..',
        'platform': 'ps2', 'compiler': 'EEGCC', 'gp_value': m.gp,
        'asm_path': 'asm', 'asset_path': 'asm/bin', 'src_path': 'build/split/src', 'build_path': 'build',
        'cache_path': 'build/split/cache', 'ld_script_path': 'build/split/unused.ld',
        'symbol_addrs_path': ['build/split/symbols.txt'],
        'undefined_funcs_auto_path': 'asm/undefined_funcs.txt', 'undefined_syms_auto_path': 'asm/undefined_syms.txt',
        'section_order': SECTIONS,
        'find_file_boundaries': False, 'create_c_files': False, 'generate_asm_macros_files': False,
        'pair_rodata_to_text': False, 'disasm_unknown': True, 'string_encoding': 'ASCII', 'data_string_encoding': 'ASCII',
        'rodata_string_guesser_level': 2, 'data_string_guesser_level': 2}}


class Unit:
    """A file of the program as tools/fit.py needs it for a compiled source."""

    def __init__(self, unit):
        self.m = m = im.load('main')
        table = dict(units())
        ours = given.names('main')
        names = {f.addr: [(f.own, False)] for f in m.funcs}
        for a, n in ours.items():
            names[a] = names.get(a, []) + [(n, False)]
        self.info = fit.unit_info(m, unit, table[unit], [table['inline']['.data']] if 'inline' in table else [], tail(unit), names,
                                  lambda a: names[m.word(a)][0][0] if m.word(a) in names else None)
        self.info['names'] = {'func_%08X' % a: n for a, n in given_in(table[unit]).items()}


def given_in(places):
    """{address: given name} of what stands in a unit; configure.py makes its step depend on them."""
    return {a: n for a, n in sorted(given.names('main').items()) if any(lo <= a < hi for lo, hi in places.values())}


def tail(unit):
    """(start, end) of the inline functions of a file."""
    with open(UNITS, newline='', encoding='utf-8') as f:
        rows = {r['unit']: int(r['inline'], 16) for r in csv.DictReader(f) if r['inline']}
    if unit not in rows:
        return 0, 0
    return rows[unit], min([a for a in rows.values() if a > rows[unit]], default=dict(units())['inline']['.text'][1])


def write_once(m, table, whole):
    """asm/inline.s and asm/data/inline.data.s with every inline function and virtual table in a section of its own;
    asm/inline.ld and asm/vtables.ld put them in their places."""
    if whole is None:                               # inline functions stand in the units themselves, like any other
        for ld in ('inline.ld', 'vtables.ld'):
            im.save(os.path.join(ASM, ld), '')
        return
    names = {f.addr: f.own for f in m.funcs}
    for s, text, ld in (('.text', whole, 'inline.ld'), ('.data', None, 'vtables.ld')):
        path = os.path.join(ROOT, FILE[s] % 'inline')
        if text is None:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        prefix, (a, b) = fit.ONCE['inline', s], dict(table)['inline'][s]
        im.save(path, '\n'.join(['.include "macro.inc"', '.set noat', '.set noreorder'] + fit.once(text.split('\n'), prefix)) + '\n')
        im.save(os.path.join(ASM, ld), ''.join('. = 0x%X; *("%s%s")\n' % (x - m.sections[s][0], prefix, names[x])
                                               for x in sorted(names) if a <= x < b))


def write_names():
    """asm/names.ld: the names that splat made up (func_, D_, .L, $LEH_), for the other objects of the program."""
    out = {}
    for d in (ASM, os.path.join(ASM, 'data')):
        for n in os.listdir(d):
            if n.endswith('.s'):
                with open(os.path.join(d, n), encoding='utf-8') as f:
                    out.update((x[0], int(x[1], 16)) for x in re.findall(r'^ *(?:[adgj]|eh)label ((?:\w+_|\.L|\$LEH_)([0-9A-F]{8}))$', f.read(), re.M))
    im.save(os.path.join(ASM, 'names.ld'), ''.join('PROVIDE("%s" = 0x%X);\n' % x for x in sorted(out.items())))


def cut(text, places, data):
    """The assembly of a whole section (splat's, with addresses in the comments) -> {unit: the text of its part}.

    places: [(unit, start, end)] in order. A start in the middle of a line's bytes takes them from the program instead."""
    head, _, body = text.partition('/* Generated by')
    body = body[body.index('\n') + 1:]
    items, early = [], []                               # [address, lines in front and at it, lines behind it]
    for x in body.split('\n'):
        m = ADDRESS.match(x)
        if m:
            items.append([int(m.group(1), 16), early + [x], []])
            early = []
        elif items and (x.startswith('enddlabel') or x.startswith('    /*') and not early):
            items[-1][2].append(x)
        else:
            early.append(x)
    out, k = {}, 0
    for u, lo, hi in places:
        w = []
        while k < len(items) and items[k][0] < hi:
            at, front, behind = items[k]
            end = items[k + 1][0] if k + 1 < len(items) else places[-1][2]
            if at < lo or end > hi:                     # only a part of it belongs to this unit
                x, y = max(at, lo), min(end, hi)
                w += [t for t in front[:-1] if at >= lo and not t.startswith('.align')]
                w += ['    /* %X %08X */ %s' % (x, x, '.space 0x%X' % (y - x) if data is None else '.byte ' + ', '.join('0x%02X' % c for c in data(x, y)))]
                w += behind if end <= hi else []
            else:                                       # .align counts from the start of the unit, which can be any word
                w += ['.org 0x%X' % (at - lo) if t.startswith('.align') else t for t in front] + behind
            if end > hi:
                break
            k += 1
        here = {t.split()[1].rstrip(',') for t in w if t.startswith('dlabel')}
        w = [t for t in w if not t.startswith('enddlabel') or t.split()[1] in here]     # a variable cut in two has no size
        if not w:
            sys.exit('split.py: nothing in the assembly of %s for %s' % (head.split('.section ')[1].split(',')[0], u))
        out[u] = head + '\n'.join(w).rstrip('\n') + '\n'
    return out


def hashed(*parts):
    with open(os.path.abspath(__file__), 'rb') as f:
        return hashlib.sha1(f.read() + b'\0'.join(x if isinstance(x, bytes) else repr(x).encode() for x in parts)).hexdigest()


def keys():
    """-> (hash of all that the work of splat depends on: the program, what tools/image.py finds in it, where the code
    of every unit starts; the same with the places of the units in the other sections)."""
    m, table = im.load('main'), units()
    with open(fit.__file__.replace('.pyc', '.py'), 'rb') as f:
        own = f.read()
    whole = hashed(m.data, m.bias, m.gp, m.header, m.sections, [(f.addr, f.size, f.own) for f in m.funcs], [(u, d['.text']) for u, d in table])
    return whole, hashed(whole, table, own)


def disassemble(m, table):
    """splat: asm/<unit>.s, and every other section in one piece in build/split/whole/. Takes half a minute."""
    import yaml
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(WHOLE)
    for n in os.listdir(ASM):                       # asm/ itself is a mounted volume
        p = os.path.join(ASM, n)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    write_symbols(m, os.path.join(TMP, 'symbols.txt'))
    y = os.path.join(TMP, 'SCUS_973.99.yaml')
    with open(y, 'w', encoding='utf-8') as f:
        yaml.safe_dump(config(m, table), f, sort_keys=False)
    r = subprocess.run(['splat', 'split', y], capture_output=True, text=True, cwd=ROOT)
    with open(os.path.join(TMP, 'splat.log'), 'w') as f:
        f.write(r.stdout + r.stderr)
    if r.returncode:
        sys.exit(r.stdout[-3000:] + r.stderr[-3000:] + 'split.py: splat failed')
    for s in SECTIONS[1:]:
        shutil.move(os.path.join(ROOT, FILE[s] % 'whole'), os.path.join(WHOLE, s))
    if 'inline' in dict(table):
        shutil.move(os.path.join(ASM, 'inline.s'), os.path.join(WHOLE, 'inline'))


def split(force=False):
    """-> True when something in asm/ was written anew."""
    whole, all_ = keys()
    old = []
    if not force and os.path.exists(STAMP):
        with open(STAMP) as f:
            old = f.read().split()
    if old == [whole, all_]:
        return False
    m, table = im.load('main'), units()
    if not old or old[0] != whole:
        disassemble(m, table)
    elif os.path.exists(STAMP):
        os.remove(STAMP)                            # not current until everything is written
    files = set()
    for s in SECTIONS[1:]:
        with open(os.path.join(WHOLE, s), encoding='utf-8') as f:
            text = f.read()
        nobits = s == '.bss'
        if s == '.bss':                             # so that common variables of C units can be merged with them
            text = re.sub(r'(\.section \.bss[^\n]*\n)', r'\1.align 3\n', text, count=1)
        places = [(u, *d[s]) for u, d in table if s in d and d[s][0] < d[s][1]]
        for u, t in cut(text, places, None if nobits else lambda a, b: m.data[a - m.bias:b - m.bias]).items():
            im.save(os.path.join(ROOT, FILE[s] % u), t)
            files.add(os.path.basename(FILE[s] % u))
    for n in os.listdir(os.path.join(ASM, 'data')):
        if n not in files:
            os.remove(os.path.join(ASM, 'data', n))
    text = None
    if 'inline' in dict(table):
        with open(os.path.join(WHOLE, 'inline'), encoding='utf-8') as f:
            text = f.read()
    write_once(m, table, text)
    write_names()
    with open(STAMP, 'w') as f:
        f.write('%s %s' % (whole, all_))
    return True


if __name__ == '__main__':
    if '-h' in sys.argv or '--help' in sys.argv:
        print(__doc__)
    else:
        print('split: ' + ('asm/ written' if split('--force' in sys.argv) else 'asm/ is current'))
