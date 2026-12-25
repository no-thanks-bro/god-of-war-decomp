#!/usr/bin/env python3
"""Which constants and addresses the compiler takes out of a loop, and why.

  loops.py SRC FUNC [--variants FILE] [--flags "..."]

The pass "loop" runs twice. In each run it goes through the constants of a loop in their order and moves one out when
    T * savings * life >= number of instructions in the loop       (T falls by 3 with each one that is moved)
What the first run leaves behind can be moved by the second, behind the others: so one instruction more or less in the
loop changes which constants are moved and in which order, and with it their saved registers. An instruction more that is
gone at the end: a getter, a local of another width (u32 for a u8), an index in place of a pointer.
Prints for the function (or for each version, the format of try.py --variants) every loop with its instructions and what
was moved out of it.
"""
import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cc  # noqa: E402


def section(text, name):
    for part in re.split(r'\n;; Function ', text):
        if re.search(r'\b%s\b' % re.escape(name), part.split('\n')[0]):
            return part
    sys.exit('loops.py: no function "%s"' % name)


def report(source, name, flags, src):
    d = cc.dumps(source, src, flags, ['-ds', '-dL'])
    if d is None:
        return 'does not compile'
    part, before = section(d['loop'], name), section(d['cse'], name)
    value = {}
    for no, body in re.findall(r'\(set \(reg\S* (\d+)\)\s+(\(.*?)\) (?:-?\d+ \{|-1 )', before, re.S):
        body = re.sub(r'\(const_int (-?\d+) \[[^]]*\]\)', r'\1', ' '.join(body.split()))
        value.setdefault(no, body[:70])
    lines = []
    for m in re.finditer(r'^Loop from \d+ to \d+: (\d+) real insns|^Insn (\d+): regno (\d+) \(life (\d+)\),(.*)$', part, re.M):
        if m[1]:
            lines.append('  loop of %s instructions' % m[1])
        else:
            saved = re.search(r'savings (\d+)', m[5])
            lines.append('    %-6s r%s life %s savings %s  %s' % ('moved' if 'moved to' in m[5] else 'stays', m[3], m[4],
                                                                  saved[1] if saved else '?', value.get(m[3], '')))
    return '\n'.join(lines) or '  no loop'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('src')
    p.add_argument('func', help='its name, as in INCLUDE_ASM')
    p.add_argument('--variants')
    p.add_argument('--flags', help='in place of the flags of the file')
    a = p.parse_args()
    with open(a.src, encoding='utf-8') as f:
        source = f.read()
    name = a.func.split('__')[0]
    if not a.variants:
        print(report(source, name, a.flags, a.src))
        return
    with open(a.variants, encoding='utf-8') as f:
        parts = re.split(r'^//== (\S+)\n', f.read(), flags=re.M)
    line = 'INCLUDE_ASM(%s);' % a.func
    if line not in source:
        sys.exit('loops.py: %s has no line %s' % (a.src, line))
    with ThreadPoolExecutor(8) as pool:
        texts = [source.replace(line, parts[0] + parts[i + 1]) for i in range(1, len(parts), 2)]
        for key, text in zip(parts[1::2], pool.map(lambda t: report(t, name, a.flags, a.src), texts)):
            print('%s:\n%s' % (key, text))


if __name__ == '__main__':
    main()
