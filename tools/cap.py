#!/usr/bin/env python3
"""Keep the output of a tool short: everything goes to a file, the screen gets the beginning and the end.

    import cap; cap.limit('card')          first line of a tool's `if __name__ == '__main__'` part

What does not fit is in build/last/<tool>.txt, and the cut says which lines are missing:
    tools/dk.sh sed -n 90,160p build/last/card.txt
CAP=20000 in front of a call sets another limit (characters), CAP=0 none. In the container: tools/dk.sh env CAP=0 python3 tools/...
"""
import atexit
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 6000                    # long answers were the largest part of what a session had to carry along
TAIL = 1200


def cut(text, limit, name):
    """The text as it is, or its beginning and end in whole lines with a note between them."""
    if not limit or len(text) <= limit:
        return text
    lines = [x if len(x) <= 400 else x[:400] + ' ...\n' for x in text.splitlines(True)]
    a, n = 0, 0
    while a < len(lines) and n + len(lines[a]) <= limit - TAIL:
        n += len(lines[a])
        a += 1
    b, n = len(lines), 0
    while b > a and n + len(lines[b - 1]) <= TAIL:
        b -= 1
        n += len(lines[b])
    if a == b:
        return ''.join(lines)
    return '%s[lines %d-%d of %d left out: build/last/%s.txt]\n%s' % (''.join(lines[:a]), a + 1, b, len(lines), name, ''.join(lines[b:]))


def limit(name):
    n = int(os.environ.get('CAP') or LIMIT) if os.environ.get('CAP') != '0' else 0
    real, buf = sys.stdout, io.StringIO()
    if not n:
        return
    buf.reconfigure = lambda **k: None

    def show():
        sys.stdout = real
        text = buf.getvalue()
        if len(text) > n:
            p = os.path.join(ROOT, 'build', 'last', name + '.txt')
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text)
        real.write(cut(text, n, name))
        real.flush()
    sys.stdout = buf
    atexit.register(show)


if __name__ == '__main__':
    print(__doc__)
