#!/usr/bin/env python3
"""Print one function as GNU assembler text with names, or a first C draft of it by m2c.

  funcasm.py FUNC              a name or an address
      --raw                    with the address and the word in front of each instruction
      --no-data                without its literals (strings, floats, switch tables) at the end
      --draft                  the m2c draft (needs the container); --draft-asm: only the text given to m2c
      --m2c "ARGS"             more arguments for m2c, e.g. --m2c "--context build/ctx.c"

Notes in the output: demangled callees, the text of strings, the value of float constants (lui + mtc1),
of variables with a given name. In a virtual table entry n is {delta +8n, index, function +8n+4}: +0x14 is entry 2's function.
A target without a name is func_XXXXXXXX (code) or D_XXXXXXXX (data), jtbl_XXXXXXXX (switch table). m2c is run as `-t mipsee-gcc-c` (MIPS R5900, GCC style switch tables); in the draft the
arguments and return types of the callees come from their given names and code (tools/abi.py), a class is a struct with unknown
fields (unk408 = offset 0x408), and an unaligned ldl/ldr (sdl/sdr) pair becomes one ld (sd). Needs rabbitizer: run it as tools/dk.sh python3 tools/funcasm.py ...
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demangle as dm  # noqa: E402
import image as im  # noqa: E402

M2C = '/opt/m2c/m2c.py'
# m2c counts 4 bytes for an argument on the stack; in this ABI each takes 8
RUN = '''import inspect, runpy, sys
sys.path.insert(0, sys.argv[1].rsplit("/", 1)[0])
import m2c.arch_mips as a
s = inspect.getsource(a.MipseeArch)
if s.count("stack_offset += 4") == 1:
    exec(s.replace("stack_offset += 4", "stack_offset += 8"), a.__dict__)
sys.argv = sys.argv[1:]
from m2c.main import main
sys.setrecursionlimit(10000)
main()
'''


def label_of(img, t):
    if isinstance(t, str):
        return t
    n = img.sym_at(t)
    if n:
        return n
    f = img.func(t)
    return f.name if f else ('D_%08X' if not img.in_func(t) else '.L%08X') % t


def fl(w):
    v = struct.unpack('<f', struct.pack('<I', w))[0]
    return '%.7g' % v


def render(img, f, raw=False, data=True, draft=False):
    import rabbitizer
    rabbitizer.config.regNames_namedRegisters = True
    # the text: t0-t7 = $8-$15, the names GNU as uses for this ABI; m2c wants a4-a7, t0-t3 for its EE target
    rabbitizer.config.regNames_gprAbiNames = rabbitizer.Abi.N64 if draft else rabbitizer.Abi.O32
    rabbitizer.config.regNames_fprAbiNames = rabbitizer.Abi.NUMERIC
    rabbitizer.config.pseudos_pseudoB = True
    lo, hi = f.addr, f.addr + f.size
    words = [img.word(a) for a in range(lo, hi, 4)]
    fix = (lambda s: re.sub(r'[$.]', '_', s)) if draft else (lambda s: s)
    labels, tables, lits = set(), {}, {}
    for i, w in enumerate(words):
        a = lo + 4 * i
        t = im.branch_target(a, w)
        if t is not None:
            labels.add(t)
        elif w >> 26 == 2 and a in img.reloc_at and isinstance(img.reloc_at[a][1], int) and lo <= img.reloc_at[a][1] < hi:
            labels.add(img.reloc_at[a][1])
        if a in img.tables:
            tab, n = img.tables[a]
            ts = [img.reloc_at[tab + 4 * k][1] for k in range(n)]
            tables[tab] = ts
            labels.update(ts)
    out = []
    if not draft:
        out.append('# %s  %s  0x%x bytes, %d instructions' % (f.ref, f.demangled, f.size, f.size // 4))
    out += ['.set noat', '.set noreorder', '', 'glabel %s' % fix(f.name)] if draft else \
           ['    .set noat', '    .set noreorder', '    .globl %s' % f.name, '    .type %s, @function' % f.name, '%s:' % f.name]
    lui = {}
    for i, w in enumerate(words):
        a = lo + 4 * i
        if a in labels and a != lo:
            out.append(('jlabel ' if draft and any(a in ts for ts in tables.values()) else '') +
                       '.L%08X' % a + ('' if draft and any(a in ts for ts in tables.values()) else ':'))
        r, note, imm = img.reloc_at.get(a), '', None
        t = im.branch_target(a, w)
        if t is None and r and r[0] == 2:
            t = r[1]
            imm = '.L%08X' % t if t in labels else fix(label_of(img, t))
            d = dm.demangle(label_of(img, t)) if t not in labels else None
            note = d or ''
        elif t is not None:
            imm = '.L%08X' % t if lo <= t < hi else fix(label_of(img, t))
        elif r:
            n = ('jtbl_%08X' % r[1] if r[1] in tables else label_of(img, r[1])) + ('+0x%x' % r[2] if r[2] else '')
            if isinstance(r[1], int) and r[1] in labels:
                n = '.L%08X' % r[1]
            imm = '%s(%s)' % ({0: '%lo', 1: '%hi', 7: '%gp_rel'}[r[0]], fix(n) if n[0] != '.' else n)
            if r[0] != 1:
                if isinstance(r[1], int) and not img.sym_at(r[1]) and not img.in_func(r[1]):
                    s, op = img.cstring(r[1]), w >> 26
                    if r[1] in tables:
                        note = 'switch table, %d cases' % len(tables[r[1]])
                    elif op == 49:
                        note = fl(img.word(r[1])) + 'f'
                        lits[r[1]] = '.float %s' % fl(img.word(r[1]))
                    elif s and len(s) > 1 and op == 9:
                        note = repr(s)
                        lits[r[1]] = '.asciz %s' % ('"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
                                                    .replace('\t', '\\t').replace('\r', '\\r').replace('\x1b', '\\033') + '"')
                    if note == '' and img.section(r[1]) in ('.data', '.bss', '.rodata'):
                        q = img.label(r[1])
                        note = q if '+' in q else ''
                else:
                    note = dm.demangle(label_of(img, r[1])) or ''
        ins = rabbitizer.Instruction(w, vram=a, category=rabbitizer.InstrCategory.R5900)
        op, rt = w >> 26, (w >> 16) & 31
        if op == 15:
            lui[rt] = (w & 0xFFFF) << 16
        elif op == 13 and (w >> 21) & 31 in lui:
            lui[rt] = lui[(w >> 21) & 31] | (w & 0xFFFF)
        elif op == 17 and (w >> 21) & 31 == 4 and rt in lui and not note:
            note = fl(lui[rt]) + 'f'
        elif im.dest(w):
            lui.pop(im.dest(w), None)
        s = ins.disassemble(immOverride=imm) if imm else ins.disassemble()
        if not ins.isValid() or s.startswith('.word') or '/* invalid' in s.lower():
            s = '.word      0x%08X' % w
            if w & 0xFFFF003F == 0x46000024:               # rabbitizer does not know this one, GNU as has it as trunc.w.s
                s = 'trunc.w.s   $f%d, $f%d' % (w >> 6 & 31, w >> 11 & 31)
        if draft:                                          # forms that m2c does not know
            s = re.sub(r'^(?:por|paddub)\s+(\S+), (\S+), \$zero$', r'move        \1, \2', s)
            s = re.sub(r'^[ls]dl\s.*', 'nop', re.sub(r'^([ls]d)r\s', r'\1          ', s))   # unaligned pair -> ld/sd
        delay = i and (im.branch_target(a - 4, words[i - 1]) is not None or words[i - 1] >> 26 in (2, 3) or
                       (words[i - 1] >> 26 == 0 and words[i - 1] & 63 in (8, 9)))
        if draft:
            out.append('/* %06X %08X %08X */  %s%s' % (a - lo, a, w, ' ' if delay else '', s))
        else:
            out.append('%s    %s%s%s' % ('%06X %08X' % (a, w) if raw else '', ' ' if delay else '', s,
                                         ' ' * max(2, 44 - len(s) - bool(delay)) + '# ' + note if note else ''))
    out.append('endlabel %s' % fix(f.name) if draft else '    .size %s, . - %s' % (f.name, f.name))
    if data and (tables or lits):
        out += ['', '.section .rodata'] if draft else ['', '    .section .rodata']
        for t in sorted(set(tables) | set(lits)):
            n = 'jtbl_%08X' % t if t in tables else fix(label_of(img, t))
            out.append(('dlabel %s' if draft else '%s:') % n)
            if t in tables:
                out += ['    .word .L%08X' % x for x in tables[t]]
            else:
                out.append('    ' + lits[t])
    return '\n'.join(out) + '\n'


def draft_start(img, f, ret=None, extra=()):
    """Start m2c on f; draft_end() waits for it. The declarations of f and its callees come from their given
    names and their code (abi.py); without them m2c guesses the arguments of a call, often wrongly."""
    import abi
    if not os.path.exists(M2C):
        sys.exit('funcasm.py: no m2c here; run it in the container (tools/dk.sh python3 tools/funcasm.py ...)')
    p = tempfile.mkdtemp(prefix='draft')
    for e, t in (('f.s', render(img, f, draft=True)), ('f.c', abi.context(img, f, ret or abi.settled(img, f)[0]))):
        with open(os.path.join(p, e), 'w', encoding='utf8') as h:
            h.write(t)
    return p, subprocess.Popen([sys.executable, '-c', RUN, M2C, '-t', 'mipsee-gcc-c', '--no-cache', '--context', p + '/f.c', *extra, p + '/f.s'],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf8')


def draft_end(img, f, run):
    """(the C with readable names, [what m2c could not do])"""
    out, err = run[1].communicate()
    shutil.rmtree(run[0], ignore_errors=True)
    r = subprocess.CompletedProcess('', run[1].returncode, out, err)
    out = r.stdout if r.returncode == 0 else ''
    bad = [re.sub(r'\s+on line \d+$', '', x.strip()) for x in re.findall(r'M2C_ERROR\(/\* (.*?) \*/\)', out)]
    if not out or 'Decompilation failure' in out:
        bad.append('m2c stopped: ' + ((r.stderr or out).strip().splitlines() or ['no output'])[-1][:120])
    names = {re.sub(r'[$.]', '_', n): n for n in [f.name] + [x[2] for x in img.relocs(f) if isinstance(x[2], str)]}

    def readable(m):
        n = dm.parse(names.get(m.group(), ''))
        return (n.cls + '::' if n.cls else '') + n.base if n and n.kind in ('func', 'oper', 'ctor', 'dtor', 'static') else \
            n.cls.replace('::', '_') + '_vtable' if n and n.kind == 'vtable' else m.group()
    out = '\n'.join(x for x in out.split('\n') if not re.match(r'/\* Warning: struct .* is not defined', x))
    return re.sub(r'\b[A-Za-z_]\w*\b', readable, out).strip('\n') + '\n', bad


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf8')
    extra = []
    if '--m2c' in a:
        i = a.index('--m2c')
        extra = a[i + 1].split()
        del a[i:i + 2]
    x = next((y for y in a if not y.startswith('--')), None)
    if not x:
        sys.exit('funcasm.py: which function?')
    f = im.find(x)
    if not f:
        import nearest
        sys.exit('funcasm.py: no function ' + x + nearest.hint(x))
    img = im.load(f.image)
    if '--draft' in a:
        text, bad = draft_end(img, f, draft_start(img, f, extra=extra))
        print('/* %s  %s */\n%s' % (f.ref, f.demangled, text), end='')
        if bad:
            print('/* NOT RELIABLE, m2c does not know: %s */' % '; '.join(sorted(set(bad))))
        return
    try:
        print(render(img, f, '--raw' in a, '--no-data' not in a, '--draft-asm' in a), end='')
    except ImportError:
        sys.exit('funcasm.py: rabbitizer is missing; run it as tools/dk.sh python3 tools/funcasm.py ...')


if __name__ == '__main__':
    import cap
    cap.limit('funcasm')
    main(sys.argv[1:])
