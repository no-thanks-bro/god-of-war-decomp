#!/usr/bin/env python3
"""The real names nearest to one that does not exist.

  nearest.py NAME...              functions, variables, classes, members and constants, of the game and of the source

Library, used by the tools that look something up:
  hint(x, image=None)   " - did you mean: ..." for a function that image.find() does not know ('' when nothing is near)
  function(x, image)    [(what to write, how it reads)] of the nearest functions
  word(x, scope='')     [(name, where)] of the nearest words: of a class and its bases first, if a scope is given
  explain(text, src)    lines for the unknown names in the errors of the compiler
"""
import collections
import functools
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cppscan  # noqa: E402
import demangle as dm  # noqa: E402
import image as im  # noqa: E402

try:
    from Levenshtein import ratio
except ImportError:
    from difflib import SequenceMatcher

    def ratio(a, b):
        return SequenceMatcher(None, a, b, autojunk=False).ratio()

LEAST = 0.55
EXTRA = []                          # source files that count like headers: the one that did not compile
WORD = re.compile(r'[A-Za-z_]\w{2,}')
KEYWORDS = set('''auto bool break case catch char class const continue default define delete double else endif enum extern false float for friend goto
    ifdef ifndef include inline int long mutable namespace new operator private protected public register return short signed sizeof static
    struct switch template this throw true try typedef typename undef union unsigned using virtual void volatile while'''.split())
# what the compiler says; the groups: scope (or none), name
ERRORS = [re.compile(x) for x in (
    r"no `[^']*?(?:(?P<s>[\w:]+)::)?(?P<n>~?\w+)\([^']*' member function declared in class",
    r"`(?:struct|class|union) (?P<s>[\w:]+)' has no member named `(?P<n>\w+)'",
    r"no matching function for call to `(?:(?P<s>[\w:]+)::)?(?P<n>~?\w+) ?\(",
    r"no method `(?:(?P<s>[\w:]+)::)?(?P<n>~?\w+)'",
    r"`(?P<n>\w+)' is not a member of type `(?P<s>[\w:]+)'",
    r"`(?P<n>\w+)' undeclared",
    r"implicit declaration of function `[^']*?(?P<n>\w+)\(",
    r"(?:syntax|parse) error before `(?P<n>[A-Za-z_]\w{2,})'")]
FILE = re.compile(r"(?:^|[\s:`])([\w./]+\.(?:h|inc))'?: No such file")


def score(x, y):
    a, b = x.lower().strip('_'), y.lower().strip('_')
    if a == b:
        return 1.0
    r = ratio(a, b)
    if min(len(a), len(b)) > 3 and (a in b or b in a):      # a part of the name was left out
        r = max(r, 0.75 + 0.2 * min(len(a), len(b)) / max(len(a), len(b)))
    return r


@functools.lru_cache(None)
def functions():
    """{name as the compiler writes it: (class, bare name, [images])} of all functions that have a name: given ones and those of the libraries."""
    out = {}
    for n in im.names():
        for f in im.load(n).funcs:
            if f.named:
                if f.name in out:
                    out[f.name][2].append(n)
                    continue
                p = dm.parse(f.name)
                out[f.name] = (p.cls or '', p.base, [n]) if p else ('', f.name, [n])
    return out


def split(x):
    """(class, bare name) of a name in any form."""
    p = dm.parse(x) if dm.looks_mangled(x) else None
    if p and p.base:
        return p.cls or '', p.base
    cls, _, base = x.split('(')[0].strip().rpartition('::')
    return cls, base.split()[-1] if base.split() else ''


def bases(cls):
    """[the class, its base, the base of that, ...] as the headers declare them."""
    out, line = [], cls
    while line and line not in out:
        out.append(line)
        m = next(filter(None, (re.search(r'\b(?:class|struct)\s+%s\s*:\s*(?:public\s+|virtual\s+)*(\w+)' % re.escape(line.split('::')[-1]), cppscan.read(p))
                               for p in cppscan.headers())), None)
        line = m[1] if m else ''
    return out


def function(x, image=None, n=3, among=None):
    m = re.match(r'(\w+):(?!:)(.+)$', x)
    if m:
        image, x = image or (m.group(1) if m.group(1) in im.names() else None), m.group(2)
    if re.fullmatch(r'0x[0-9A-Fa-f]+', x):
        img = im.load(image or 'main')
        a = int(x, 16)
        near = sorted(img.funcs, key=lambda f: 0 if f.addr <= a < f.addr + f.size else min(abs(f.addr - a), abs(f.addr + f.size - 1 - a)) + 1)
        return [(f.ref, f.demangled + (' (0x%x is inside it)' % a if f.addr < a < f.addr + f.size else '')) for f in near[:n]]
    cls, base = split(x)
    if not base:
        return []
    rows, line = [], bases(cls) if cls else []
    for name, (c, b, images) in functions().items():
        if image and image not in images or among is not None and name not in among:
            continue
        s = score(base, b)
        if s < LEAST and '__' not in x[1:]:
            continue
        if cls:                         # another class counts less than another name; the bases come first
            s = 0.8 * s + 0.2 * (1 - 0.1 * line.index(c) if c in line else 0.7 * score(cls, c) if c else 0)
        if '__' in x[1:]:
            s = max(s, ratio(x, name))
        rows.append((-s, 'main' not in images, images[0], name, images))
    out = []
    for s, _, first, name, images in sorted(rows, key=lambda r: r[:4]):
        if -s >= LEAST and len(out) < n and not any(dm.demangle(name) == dm.demangle(g[0]) for g in out):
            out.append((name, '%s, %s' % (dm.demangle(name) or name, first + (' and %d more' % (len(images) - 1) if len(images) > 1 else ''))))
    return out


def hint(x, image=None, among=None):
    got = function(x, image, among=among)
    if not got and image:
        got = function(x)
    return ' - did you mean:' + ''.join('\n    %s   %s' % g for g in got) if got else ''


@functools.lru_cache(None)
def source_words():
    """{word: header:line} of everything the headers name."""
    out = {}
    for p in cppscan.headers() + EXTRA:
        if p.endswith('.inc'):
            continue
        t = cppscan.read(p)
        t = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', lambda m: re.sub(r'[^\n]', ' ', m.group()), t, flags=re.S)
        for k, line in enumerate(t.split('\n'), 1):
            for w in WORD.findall(line):
                if w not in KEYWORDS:
                    out.setdefault(w, '%s:%d' % (p, k))
    return out


@functools.lru_cache(None)
def game_words():
    """{bare name: how it reads} of the given names."""
    out = {}
    for n in im.names():
        for s in im.load(n).symbols:
            if s.name and s.kind != 'import' and not s.name.startswith(('_vt', '_GLOBAL_', '__ti', '__tf')):
                p = dm.parse(s.name)
                b = p.base if p else s.name
                if b and WORD.fullmatch(b):
                    out.setdefault(b, '%s, %s' % (dm.demangle(s.name) or s.name, n))
    return out


def class_words(cls):
    """{word: header:line} of a class and its bases as the headers declare them."""
    out, todo, seen = collections.OrderedDict(), [cls.split('::')[-1]], set()
    while todo:
        c = todo.pop(0)
        if c in seen:
            continue
        seen.add(c)
        for p in cppscan.headers() + EXTRA:
            if not re.search(r'\b%s\b' % re.escape(c), cppscan.read(p)):
                continue
            for x in cppscan.items(p):
                if x.kind == 'class' and x.name == c:
                    t = re.sub(r'/\*.*?\*/|//[^\n]*', lambda m: re.sub(r'[^\n]', ' ', m.group()), x.text, flags=re.S)
                    head = t.split('{')[0]
                    todo += [w for w in WORD.findall(head.partition(':')[2]) if w not in ('public', 'private', 'protected', 'virtual')]
                    for k, line in enumerate(t.split('\n')):
                        for w in WORD.findall(line):
                            if w not in KEYWORDS:
                                out.setdefault(w, '%s:%d' % (p, x.first + k))
    return out


def word(x, scope='', n=3):
    rows, seen = [], {x}
    pools = [(class_words(scope), 0.12)] if scope else []
    if not scope:
        pools += [(source_words(), 0.05), ({} if x.isupper() else game_words(), 0)]     # a constant is only in the source
    for pool, plus in pools:
        for w, where in pool.items():
            if w not in seen:
                seen.add(w)
                s = score(x, w) + plus + 0.03 * (w.isupper() == x.isupper())
                if s >= LEAST + 0.1:
                    rows.append((-s, w, where))
    known = [] if scope else [(x, p[x]) for p in (source_words(), game_words()) if x in p][:1]
    return known + [(w, where) for _, w, where in sorted(rows)[:n - len(known)]]


def explain(text, src=None, most=6):
    """One line for each unknown name; a name that exists and is only not declared or included is said to.
    src: the file that was compiled."""
    bad = set(re.findall(r"`(\w+)' undeclared", text))
    EXTRA[:] = [src] if src and os.path.isfile(os.path.join(cppscan.ROOT, src)) else []
    out, seen = [], set()
    for line in text.split('\n'):
        m = FILE.search(line)
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            hs = sorted(cppscan.headers(), key=lambda p: -score(os.path.basename(m.group(1)), os.path.basename(p)))
            if hs:
                out.append('%s: did you mean %s' % (m.group(1), ', '.join(hs[:3])))
        m = next((m for m in (e.search(line) for e in ERRORS) if m), None)
        if not m:
            continue
        x, scope = m.group('n'), m.groupdict().get('s') or ''
        if (x, scope) in seen:
            continue
        seen.add((x, scope))
        if scope and x in class_words(scope):               # it exists, the arguments are others
            out.append('%s::%s is declared in %s' % (scope, x, class_words(scope)[x]))
            continue
        got = [g for g in word(x, scope) if g[0] not in bad]
        if scope:                                            # a function of the game that the class does not declare yet
            got += [g for g in function(scope + '::' + x) if split(g[0])[0] and split(g[0])[1] not in [w for w, _ in got]]
        if got and got[0][0] == x:
            out.append('%s is not declared: %s' % (x, got[0][1]))
        elif got:
            out.append('%s%s: did you mean %s' % (scope + '::' if scope else '', x, ', '.join('%s (%s)' % g for g in got[:3])))
    return out[:most]


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    image = None
    if a[0] == '--in':
        image, a = a[1], a[2:]
        if image not in im.names():
            sys.exit('nearest.py: no image ' + image)
    for x in a:
        print('%s%s' % (x, hint(x, image) or ': no function is near'))
        cls, base = split(x)
        for g in () if image or x.startswith('0x') else word(base, cls):
            print('    %s   %s' % g)
    return 0


if __name__ == '__main__':
    import cap
    cap.limit('nearest')
    sys.exit(main(sys.argv[1:]))
