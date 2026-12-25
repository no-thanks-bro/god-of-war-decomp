#!/usr/bin/env python3
"""Compares the classes of the headers with the game, as far as the game shows them (tools/classes.py).

    tools/dk.sh python3 tools/check_headers.py [CLASS...]      default: every class of include/ that a virtual table is known for

For a class that is connected with its virtual table by a given name (the table, _vt$3Foo, or the constructor) or that is called
Class_ and the address of the table, a derived class is compiled, and three things are compared:
  size          sizeof against the number given to the allocator; where that is unknown, it must not be smaller than what the code uses
  pointer       the place of the pointer to the table
  table         the number of virtual functions, and the name in every entry whose function has a given C++ name
Not compared: the members, classes without virtual functions, functions that are not virtual. Those show when their code is compared.
"""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cc  # noqa: E402
import classes as K  # noqa: E402
import cppscan  # noqa: E402
import demangle as dm  # noqa: E402


def declared():
    """{class: header} for include/"""
    out = {}
    for p in cppscan.headers():
        for c in re.findall(r'^\s*(?:class|struct)\s+(\w+)\s*(?::[^;{]*)?\{', cppscan.read(p), re.M):
            out.setdefault(c, p)
    return out


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def compiled(c, header):
    """(size, place of the pointer or None, [names in the table]) by the compiler; raises cc.CompileError."""
    src = '#include "%s"\nstruct CHECK_ : %s { virtual ~CHECK_(); };\nCHECK_::~CHECK_() {}\nchar size_[sizeof(%s)];\n' % (
        header.split('include/', 1)[-1], c, c)
    os.makedirs(os.path.join(cc.ROOT, 'build'), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.join(cc.ROOT, 'build')) as d:
        p = os.path.join(d, 'check.cpp')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(src)
        o = cc.compile(cc.rel(p)).obj
        syms = run('mips-linux-gnu-nm', '-S', o)
        size = int(re.search(r'^\w+ (\w+) \w size_$', syms, re.M)[1], 16)
        rel = run('mips-linux-gnu-objdump', '-r', o)
        code = run('mips-linux-gnu-objdump', '-dr', '-Mno-aliases', o)
    table = [n for sec in rel.split('RELOCATION RECORDS FOR ')[1:] if not re.match(r'\[\.(text|gnu\.linkonce\.t|rel|pdr|mdebug|eh_)', sec)
             for n in re.findall(r'^\w+ R_MIPS_32\s+(\S+)', sec, re.M)]
    m = re.search(r'\bsw\s+\w+,(\d+)\((?:a0|s\d)\)', code)
    return size, int(m[1]) if m else None, table


def check(c, header):
    x, bad = K.facts(K.table_of(c)), []
    try:
        size, vptr, table = compiled(c, header)
    except cc.CompileError as e:
        return ['does not compile: ' + str(e).strip()[:600]]
    if x.sure and size != x.size or size < x.size and not x.sure:
        bad.append('size %d, in the game %s%d' % (size, '' if x.sure else 'at least ', x.size))
    if None not in (vptr, x.vptr) and vptr != x.vptr:
        bad.append('the pointer to the table at +0x%x, in the game +0x%x' % (vptr, x.vptr))
    kill = {f.addr for f in x.destroyers}
    dtor = [i for i, n in enumerate(table) if n.startswith('_$_')]
    if len(table) - (bool(dtor) and dtor[0] >= len(x.slots)) != len(x.slots):         # a class without a virtual destructor gets one more, ours
        bad.append('%d virtual functions, in the game %d' % (len(table) - (bool(dtor) and dtor[0] >= len(x.slots)), len(x.slots)))
    for s, n in zip(x.slots, table):
        p, q = dm.parse(s.func.name), dm.parse(n)
        if (s.func.addr in kill) != n.startswith('_$_') and (s.func.addr in kill or n.startswith('_$_')):
            bad.append('entry %d: %s, in the game 0x%x %s' % (s.index, dm.demangle(n) or n, s.func.addr, 'the destructor' if s.func.addr in kill else s.func.demangled))
        elif p and p.kind == 'func' and s.func.name != n and not (q and (q.base, q.args) == (p.base, p.args) and n.startswith('vfunc')):
            bad.append('entry %d: %s, in the game %s' % (s.index, dm.demangle(n) or n, s.func.demangled))
    return bad


def main(a):
    if a[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 0
    have = declared()
    missing = [c for c in a if c not in have]
    if missing:
        sys.exit('check_headers.py: not in the headers: ' + ' '.join(missing))
    cs = [c for c in a or sorted(have) if a or K.table_of(c)]
    wrong = 0
    for c in cs:
        bad = check(c, have[c]) if K.table_of(c) else ['no virtual table is known for it: give the table or the constructor a name']
        wrong += bool(bad)
        print('%s  %s (%s)' % ('WRONG' if bad else 'ok   ', c, have[c]) + ''.join('\n    ' + b for b in bad))
    print('%d classes compared, %d wrong; %d in the headers without a known table' % (len(cs), wrong, len(have) - len([c for c in have if K.table_of(c)])))
    return 1 if wrong else 0


if __name__ == '__main__':
    import cap
    cap.limit('check_headers')
    sys.exit(main(sys.argv[1:]))
