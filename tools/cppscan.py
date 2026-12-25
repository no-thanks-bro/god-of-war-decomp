#!/usr/bin/env python3
"""Find definitions and declarations in the C++ source: a light scanner, no compiler needed.

  cppscan.py NAME...     where a function, class or variable (remove, Pool::remove, Pool) is defined and declared

Library: items(path) -> [Item] of a file: the function bodies, declarations and classes at file, namespace and class level
           Item: path kind scope name params (list, None if not a function) first last (lines) text
           kind = def (with a body), decl, class, asm (a function that is still an INCLUDE_ASM line)
         find(names, paths) -> the items with one of these (scope, name)
         pick(items, parsed) -> the one whose parameters fit a demangled name best
         headers(), sources(image) -> files (relative to ROOT)
"""
import collections
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
Item = collections.namedtuple('Item', 'path kind scope name params first last text')
HIDE = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|^[ \t]*#(?:[^\n\\]|\\.|\\\n)*', re.S | re.M)
ASM = re.compile(r'^[ \t]*INCLUDE_ASM\([^)]*?([\w$.]+)"?\s*\)', re.M)
FUNC = re.compile(r'((?:~?\w+(?:<[^<>()]*>)?\s*::\s*)*)(operator\s*(?:\(\s*\)|[^\s(]+(?:\s*\[\s*\])?)|~?\w+(?:<[^<>()]*>)?)\s*\(')
SCOPE = re.compile(r'(?:^|[\s>])(class|struct|union)\s+(\w+(?:<[^{;]*>)?)?\s*(?::[^{;(]*)?$')
NOT = {'if', 'for', 'while', 'switch', 'return', 'sizeof', 'throw', '__attribute__', 'asm', '__asm__'}
_files = {}


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8', errors='replace') as f:
        return f.read()


def split_params(s):
    out, depth, cur = [], 0, ''
    for c in s:
        depth += c in '(<[' or -(c in ')>]')
        if c == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += c
    out = [' '.join(x.split()) for x in out + [cur]]
    return [] if out in ([''], ['void']) else out


def closing(t, i, a='{', b='}'):
    """Index of the bracket that closes the one at i."""
    d = 0
    for m in re.compile('[%s]' % re.escape(a + b)).finditer(t, i):
        d += 1 if m.group() == a else -1
        if d == 0:
            return m.start()
    return len(t) - 1


def items(path):
    if path in _files:
        return _files[path]
    text = read(path)
    t = HIDE.sub(lambda m: re.sub(r'[^\n]', ' ', m.group()), text)
    starts, out, stack = [0] + [m.end() for m in re.finditer('\n', text)], [], []
    lines, masked = text.split('\n'), t.split('\n')

    def line(i):
        import bisect
        return bisect.bisect_right(starts, i)

    def add(kind, a, b, name, params=None, scope=None):
        """The text from a to b with the comment directly above it."""
        a += len(t[a:b + 1]) - len(t[a:b + 1].lstrip())
        p, q = line(a), line(b)
        while p > 1 and lines[p - 2].strip() and not masked[p - 2].strip() and not lines[p - 2].lstrip().startswith('#'):
            p -= 1
        sc = '::'.join([x for x in stack_names() if x]) if scope is None else scope
        out.append(Item(path, kind, sc, name, params, p, q, '\n'.join(lines[p - 1:q])))

    def stack_names():
        return [s[0] for s in stack]

    def function(head, a):
        m = next((m for m in FUNC.finditer(head) if m.group(2) not in NOT), None)
        if not m or '=' in head[:m.start()]:
            return None
        e = closing(head, m.end() - 1, '(', ')')
        sc = re.sub(r'\s+', '', m.group(1)).rstrip(':')
        return ' '.join(m.group(2).split()), split_params(head[m.end():e]), '::'.join([x for x in stack_names() if x] + [sc] * bool(sc))

    i = s = 0
    step = re.compile('[{};]')
    while True:
        m = step.search(t, i)
        if not m:
            break
        i, c = m.end(), m.group()
        head = re.sub(r'\b(public|private|protected)\s*:', lambda x: ' ' * len(x.group()), t[s:m.start()])
        s0 = s + len(head) - len(head.lstrip())
        if c == ';':
            f = function(head, s0)
            if f and '(*' not in head.replace(' ', ''):
                add('decl', s0, m.start(), f[0], f[1], f[2])
            elif head.strip() and not re.match(r'\s*(typedef|friend|using|return)\b', head):
                v = re.search(r'([\w:]+)\s*(?:\[[^=]*\]\s*)*(?:=.*)?$', head, re.S)
                if v and len(head.split()) > 1:
                    q = v.group(1).split('::')
                    add('decl', s0, m.start(), q[-1], None, '::'.join([x for x in stack_names() if x] + q[:-1]))
            s = i
        elif c == '}':
            if stack:
                name, a, cls = stack.pop()
                if cls:
                    e = t.find(';', i)
                    tail = t[i:e].strip() if e >= 0 else ''
                    if not name and re.fullmatch(r'\w+', tail):
                        name = tail
                    if name:
                        add('class', a, max(e, m.start()), name)
            s = i
        elif re.search(r'\bnamespace\b|\bextern\s*$', head):
            stack.append(((re.findall(r'namespace\s+(\w+)', head) or [''])[0], s0, False))
            s = i
        elif SCOPE.search(head):
            stack.append((SCOPE.search(head).group(2) or '', s0, True))
            s = i
        else:
            e = closing(t, m.start())
            f = function(head, s0)
            if f:
                add('def', s0, e, f[0], f[1], f[2])
                s = e + 1
            elif re.search(r'\benum\b', head):
                s = e + 1
            i = e + 1                                      # an initialiser: the statement goes on
    for m in ASM.finditer(HIDE.sub(lambda m: m.group() if m.group()[0] == '"' else re.sub(r'[^\n]', ' ', m.group()), text)):
        out.append(Item(path, 'asm', '', m.group(1), None, line(m.end()), line(m.end()), m.group().strip()))
    _files[path] = out
    return out


def norm(p):
    """Parameter type in one spelling: no name, no spaces, unsigned int and the usual short names alike."""
    p = re.sub(r'=.*', '', p)
    for a, b in (('u32', 'unsigned int'), ('u16', 'unsigned short'), ('u8', 'unsigned char'), ('s32', 'int'),
                 ('s16', 'short'), ('s8', 'char'), ('f32', 'float')):
        p = re.sub(r'\b%s\b' % a, b, p)
    w = re.findall(r'\w+|[*&]', re.sub(r'\b(struct|class|enum|signed|register)\b', '', p))
    if len(w) > 1 and re.match(r'\w', w[-1]) and w[-1] not in ('int', 'char', 'short', 'long', 'float', 'double', 'const'):
        w.pop()
    return ''.join(w)


def pick(found, args):
    """Of several overloads the one whose parameters fit the demangled argument types; None if none has the same number."""
    if args is None:
        return found[0] if found else None
    n = [x for x in found if x.params is not None and len(x.params) == len(args)]
    return max(n, key=lambda x: sum(norm(a) == norm(b) for a, b in zip(x.params, args))) if n else None


def find(names, paths):
    """{(scope, name): [items]}; a scope matches with or without outer scopes."""
    out, words = {n: [] for n in names}, {n: re.findall(r'\w+', n[1]) for n in names}
    for p in paths:
        text = read(p)
        want = [n for n in names if all(w in text for w in words[n])]
        if not want:
            continue
        have = set(re.findall(r'\w+', text))
        want = [n for n in want if set(words[n]) <= have or n[1].startswith('func_')]
        for x in items(p) if want else ():
            for n in want:
                if x.name == n[1] and (x.scope == n[0] or n[0] and x.scope.endswith('::' + n[0])):
                    out[n].append(x)
    return out


def headers():
    return sorted(os.path.relpath(p, ROOT).replace(os.sep, '/') for d in ('include', 'src') for e in ('h', 'hpp', 'inc')
                  for p in glob.glob(os.path.join(ROOT, d, '**', '*.' + e), recursive=True))


def manifest():
    try:
        with open(os.path.join(ROOT, 'build', 'manifest.json'), encoding='utf-8') as f:
            return [u for u in json.load(f)['units'] if not u['src'].endswith(('.s', '.S'))]
    except (OSError, ValueError, KeyError):
        return []


def sources(image=None):
    return [u['src'] for u in manifest() if (image is None or image in u['images']) and os.path.exists(os.path.join(ROOT, u['src']))]


def main(a):
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    src = sorted(os.path.relpath(p, ROOT).replace(os.sep, '/') for e in ('c', 'cpp')
                 for p in glob.glob(os.path.join(ROOT, 'src', '**', '*.' + e), recursive=True))
    for n in a:
        sc, _, b = n.rpartition('::')
        hit = [x for p in headers() + src for x in items(p) if x.name == b and (not sc or x.scope.endswith(sc))]
        for x in hit:
            print('%s:%d-%d  %s  %s%s%s' % (x.path, x.first, x.last, x.kind, x.scope + '::' if x.scope else '', x.name,
                                            '(%s)' % ', '.join(x.params) if x.params is not None else ''))
        if not hit:
            import nearest
            print(n + ': not in the source' + nearest.hint(n))


if __name__ == '__main__':
    import cap
    cap.limit('cppscan')
    main(sys.argv[1:])
