#!/usr/bin/env python3
"""Write build.ninja and everything it needs. Then `ninja` rebuilds the game's program in build/out/.

    tools/dk.sh python3 configure.py && tools/dk.sh ninja        (configure.py after a new or removed file)

Both work in build/tree/, the build's own copy of the source: see tools/tree.py.

One object per source file of the game (config/units.csv, in link order):
  src/<unit>.cpp or .c when it exists, compiled by tools/cc.py (config/compiler.json) and compared with its place in
  the game (tools/fit.py). When it still has an INCLUDE_ASM or INCLUDE_DATA line, the missing functions,
  .data, .rodata and .bss come from the game's file;
  else its assembly in asm/, which tools/split.py makes from the disc.
The linker script gives every unit its original address in every section, so that a unit of the
wrong size shows up at its own place and does not move the others.
What is not loaded (the end of the file) comes from the disc in one piece: raw_segments() of tools/split.py.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import fit  # noqa: E402
import image as im  # noqa: E402
import given  # noqa: E402
import split  # noqa: E402
import tree  # noqa: E402

AS = 'mips-ps2-decompals-as -EL -march=r5900 -mabi=eabi -G0 -no-pad-sections -I include -I .'
LD = 'mips-ps2-decompals-ld -EL'
NAME = 'SCUS_973.99'
RULES = '''# written by configure.py
builddir = build
ninja_required_version = 1.10

rule configure
  command = python3 configure.py
  generator = 1
  description = configure
rule as
  command = %s $in -o $out
  description = as $out
rule cc
  command = python3 tools/cc.py $in -o $out --dep $out.d
  depfile = $out.d
  deps = gcc
  restat = 1
  description = cc $in
rule fit
  command = python3 tools/fit.py $in --unit $unit $partial -o $out
  restat = 1
  description = fit $unit
rule ld
  command = %s $in -T $script -Map $map -o $out
  description = ld $out
rule raw
  command = mips-ps2-decompals-objcopy -O binary $in $out
  description = $out
''' % (AS, LD)


def write(path, text, always=False):
    """Only when it changed, so that ninja does not rebuild for nothing."""
    p = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if not always and os.path.exists(p):
        with open(p, encoding='utf-8') as f:
            if f.read() == text:
                return
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def source(unit):
    for ext in ('.cpp', '.c', '.s'):
        if os.path.exists(os.path.join(ROOT, 'src', unit + ext)):
            return 'src/' + unit + ext
    return None


def write_data(m, u, d):
    """The data of a unit out of the game's file, with the names given to its variables."""
    w = []
    for s, (a, e) in sorted(d.items()):
        if s == '.text' or a >= e:
            continue
        nobits = s == '.bss'
        w.append('.section %s, "%s", @%s' % (s, 'a' if s == '.rodata' else 'wa', 'nobits' if nobits else 'progbits'))
        named = sorted((x, n) for x, n in given.names('main').items() if a <= x < e)
        at = a
        for x, n in named + [(e, None)]:
            if x > at:
                w.append('.space 0x%X' % (x - at) if nobits else '.incbin "disc/%s", 0x%X, 0x%X' % (NAME, at - m.bias, x - at))
                at = x
            if n:
                w.append('.globl "%s"\n"%s":' % (n, n))
    p = 'build/asm/%s.data.s' % u
    write(p, '\n'.join(w) + '\n')
    return p


def given_names():
    """The names of tools/given.py, for assembly and sources of other files."""
    return ['PROVIDE("%s" = 0x%X);' % (n, a) for a, n in sorted(given.names('main').items())]


def linker_script(m, table, objs, data):
    """ELF file = header, sections, then the parts that are not loaded. The output is taken out raw."""
    w = ['/* written by configure.py */', 'OUTPUT_ARCH(mips:5900)', 'ENTRY(%s)' % m.sym_at(m.header['entry']) if m.sym_at(m.header['entry']) else 'ENTRY(func_00100008)',
         'INCLUDE asm/undefined_funcs.txt', 'INCLUDE asm/undefined_syms.txt', 'INCLUDE asm/names.ld', '_gp = 0x%X;' % m.gp]
    w += given_names()
    w += ['PROVIDE("D_%08X" = 0x%X);' % (e, e) for _, e in m.sections.values()]           # the address behind the last variable of a section
    w += ['SECTIONS', '{',
          '  .elf_header 0 : AT(0) { build/asm/elf_header.o(.data) }']
    for s in sorted(m.sections, key=lambda s: m.sections[s]):
        a, e = m.sections[s]
        nobits = s == '.bss'
        w.append('  %s 0x%X %s: AT(0x%X)' % (s, a, '(NOLOAD) ' if nobits else '', a - m.bias))
        w.append('  {')
        for u, d in table:
            if (u, s) in fit.ONCE:
                w.append('    INCLUDE asm/%s.ld' % ('inline' if s == '.text' else 'vtables'))
            elif s in d and d[s][0] < d[s][1]:
                w.append('    . = 0x%X; %s(%s%s)' % (d[s][0] - a, objs[u] if s == '.text' else data.get(u, objs[u]), s, ' COMMON' if s == '.bss' else ''))
        w.append('    . = MAX(., 0x%X);' % (e - a))
        if s == '.bss':
            w.append('    PROVIDE(end = .); PROVIDE(_end = .);')
        w.append('  }%s' % ('' if nobits else ' = 0'))
    for off, n in split.raw_segments(m):
        w.append('  .raw_%s 0x%X : AT(0x%X) { build/asm/%s.o(.data) }' % (n, 0x10000000 + off, off, n))
    w += ['  /DISCARD/ : { *(*) }', '}']
    return '\n'.join(w) + '\n'


def main():
    if not tree.inside():
        tree.run(['python3', 'configure.py'] + sys.argv[1:])
    given.check(im.load, im.names())
    needs = 'build cc_needs: phony tools/cc.py tools/ps2as.py config/compiler.json ' + ' '.join([
        f for c in tree.compilers(ROOT) for f in tree.listing(ROOT, 'tools/compilers/' + c)])
    split.split()
    m, table = im.load('main'), split.units()
    n = [RULES, needs]
    objs, data, manifest = {}, {}, []       # data: units whose data comes from the game's file
    for u, d in table:
        src = source(u)
        if src:
            objs[u] = 'build/src/%s.o' % u
            code = [(f.addr, f.size, f.own) for f in m.funcs if '.text' in d and d['.text'][0] <= f.addr < d['.text'][1]]
            write('build/units/%s' % u, '%s %s %s %s\n' % (d, split.tail(u), split.given_in(d), hashlib.sha1(repr(code).encode()).hexdigest()))      # what a step depends on besides the object
            n.append('build build/cc/%s.o: cc %s | cc_needs config/units.csv' % (u, src))
            n.append('build %s: fit build/cc/%s.o | tools/fit.py tools/split.py tools/image.py tools/given.py build/units/%s\n  unit = %s\n  partial = %s' % (
                objs[u], u, u, u, '--partial' if fit.partial(src) else ''))
            if fit.partial(src) and any(a < e for s, (a, e) in d.items() if s != '.text'):
                data[u] = 'build/asm/%s.data.o' % u
                n.append('build %s: as %s | disc/%s' % (data[u], write_data(m, u, d), NAME))
            manifest.append({'src': src, 'images': ['main']})
        else:
            objs[u] = 'build/asm/%s.o' % u
            n.append('build %s: as %s | include/macro.inc' % (
                objs[u], ' '.join(split.FILE[s] % u for s in split.SECTIONS if s in d and d[s][0] < d[s][1])))
    raw = [x for _, x in split.raw_segments(m)] + ['elf_header']
    for x in raw:
        write('build/asm/%s.s' % x, '.section .data\n.incbin "asm/bin/%s.bin"\n' % x)
        n.append('build build/asm/%s.o: as build/asm/%s.s | asm/bin/%s.bin' % (x, x, x))
    write('build/%s.ld' % NAME, linker_script(m, table, objs, data))
    done = [u for u in objs if source(u)]       # the first copy of an inline function or a virtual table counts
    every = [objs[u] for u in done] + list(data.values()) + [objs[u] for u in objs if u not in done] + ['build/asm/%s.o' % x for x in raw]
    n.append('build build/%s.elf: ld %s | build/%s.ld asm/undefined_funcs.txt asm/undefined_syms.txt asm/names.ld asm/inline.ld asm/vtables.ld\n'
             '  script = build/%s.ld\n  map = build/%s.map' % (NAME, ' '.join(every), NAME, NAME, NAME))
    n.append('build build/out/%s: raw build/%s.elf' % (NAME, NAME))
    n.append('default build/out/%s' % NAME)
    tables = given.files() + given.folders() + ['config/functions.csv'] * bool(im.table())
    n.append('build build.ninja: configure | configure.py tools/split.py tools/image.py '
             'tools/given.py config/units.csv config/sections.csv ' + ' '.join(tables))
    n += ['build %s: phony' % f for f in tables]       # one that is gone is a change, not an error
    write('build.ninja', '\n'.join(n) + '\n', always=True)
    write('build/manifest.json', json.dumps({'units': manifest}, indent=1) + '\n')
    print('configure: %d units, %d sources in src/ (%d not complete)' % (
        len(table), len(manifest),
        sum(fit.partial(x['src']) for x in manifest)))


if __name__ == '__main__':
    main()
