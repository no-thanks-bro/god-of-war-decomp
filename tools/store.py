#!/usr/bin/env python3
"""The store of finished results that all working copies of this PC share, and the keys for it.

    tools/dk.sh python3 tools/store.py [--check | --prune]      what is in it; read every entry; keep to the limit

/cache is a Docker volume (godofwar-cache) that tools/dk.sh mounts into every container of the project. A result is
an entry /cache/<kind>/<2>/<key>. The key is a hash of everything that decides the result: the inputs by content, all
settings, the programs and our own scripts by content. So an entry never becomes wrong, only unused. What is kept:
    cc        objects: tools/cc.py                         compare   tools/progress.py: one source against one image
    image     tools/image.py: what it finds in an original file
    match     the source text of a function that tools/try.py found equal in one of the working copies, by its place in the
              game. The key is not a hash of the inputs here: it is a text to learn from, never a result of a check

 - Without the volume, or with RESULT_STORE=off, nothing is read or written: `tools/verify.sh --clean` works so.
 - An entry is written into a file of its own and then renamed, so another container never sees half of one.
 - It starts with the hash of its contents. One that does not fit is removed and the result made anew.
 - once(): while one process makes a result, others that need the same one wait for it instead of making it too.
 - More than LIMIT bytes: the entries that were not used for the longest time go, down to four fifths.

    result(kind, key, make)      the entry, else make() -> bytes, or None when it must not be kept
Parts of keys:
    scripts('try', 'cc')         our own scripts: these and every script of tools/ that they import
    container()                  the programs of the container, by the list of their versions
    rows(table, image)           the rows of a table in config/ that belong to one image
    digest(...)                  one hash of several parts
"""
import ast
import contextlib
import csv
import functools
import hashlib
import json
import os
import sys
import tempfile
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS = '/opt/toolchain-versions.txt'                # written when the container's image is made
VOLUME = '/cache'
FORMAT = 'v1'                                           # part of every path: another one when the format changes
LIMIT = 10 << 30
WAIT = 200                                              # seconds for another process that makes the same result
EVERY = 1200                                            # seconds between two looks at the size


# ------------------------------------------------------------------ the entries
@functools.lru_cache(None)
def home():
    """The folder of the store, '' when there is none."""
    d = os.environ.get('RESULT_STORE', '')
    if d == 'off':
        return ''
    d = d or (VOLUME if os.path.ismount(VOLUME) else '')
    return d and os.path.join(d, FORMAT)


def path(kind, key):
    return os.path.join(home(), kind, key[:2], key)


def count(what, kind):
    """For the last lines of tools/verify.sh: one line per result in the file STORE_COUNT."""
    p = os.environ.get('STORE_COUNT')
    if p:
        with open(p, 'a') as f:
            f.write('%s %s\n' % (what, kind))


def get(kind, key):
    """The contents of an entry, or None."""
    if not home():
        return None
    p = path(kind, key)
    try:
        b = read(p)
    except OSError:
        return None
    try:
        if b[:32] != hashlib.sha256(kind.encode() + key.encode() + b[32:]).digest():
            raise ValueError
        data = zlib.decompress(b[32:])
    except (ValueError, zlib.error):
        count('damaged', kind)
        with contextlib.suppress(OSError):
            os.remove(p)
        return None
    with contextlib.suppress(OSError):
        if time.time() - os.stat(p).st_mtime > 600:
            os.utime(p)                                 # the time of its last use
    return data


def put(kind, key, data):
    """Keep it. A store that cannot be written (full, for example) is no error: the result is made again."""
    if not home():
        return
    p, b = path(kind, key), zlib.compress(data, 1)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='new.', dir=os.path.dirname(p))
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(hashlib.sha256(kind.encode() + key.encode() + b).digest() + b)
            os.chmod(tmp, 0o644)
            os.replace(tmp, p)
        except OSError:
            os.remove(tmp)
            raise
        tidy()
    except OSError as e:
        print('store.py: not kept: %s' % e.strerror, file=sys.stderr)


@contextlib.contextmanager
def once(kind, key):
    """Only one process at a time makes this result (a lock of the kernel: it ends with its owner). Two results can have the
    same lock, which costs time only. After WAIT seconds it goes on without the lock."""
    if not home():
        yield
        return
    import fcntl                                        # only Linux has it, and only there is a store
    d = os.path.join(home(), 'locks')
    os.makedirs(d, exist_ok=True)
    fd = os.open(os.path.join(d, '%s.%s' % (kind, key[:3])), os.O_CREAT | os.O_RDWR, 0o666)
    try:
        end, step = time.monotonic() + WAIT, 0.01
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > end:
                    break
                time.sleep(step)
                step = min(0.2, step * 1.5)
        yield
    finally:
        os.close(fd)


SHARE = True                # False: take results, but leave none (tools/try.py: a text that is not finished)


def has(kind, key):
    return bool(home()) and os.path.exists(path(kind, key))


def result(kind, key, make):
    """The result with this key: from the store, else what make() gives, which is kept. None from make(): not kept."""
    data = get(kind, key)
    if data is None and not SHARE:
        return make()
    if data is None:
        with once(kind, key):
            data = get(kind, key)
            if data is None:
                data = make()
                count('made', kind)
                if data is not None:
                    put(kind, key, data)
                return data
    count('taken', kind)
    return data


def keep_match(ref, name, src, text):
    """A function (ref = 'image:0xaddr') whose text compiles to the game's code, for the other working copies."""
    data = json.dumps({'ref': ref, 'name': name, 'src': src, 'text': text}, sort_keys=True).encode()
    if home() and get('match', digest(ref)) != data:
        put('match', digest(ref), data)


@functools.lru_cache(None)
def matches():
    """{ref: {'ref', 'name', 'src', 'text'}} of all that keep_match() got."""
    out = {}
    for _, _, p in entries('match') if home() else ():
        if not os.path.basename(p).startswith('new.'):
            data = get('match', os.path.basename(p))
            if data:
                d = json.loads(data)
                out[d['ref']] = d
    return out


def pack(parts):
    """{name: bytes} -> bytes"""
    return json.dumps([(n, len(b)) for n, b in parts.items()]).encode() + b'\n' + b''.join(parts.values())


def unpack(data):
    head, _, rest = data.partition(b'\n')
    out, at = {}, 0
    for n, k in json.loads(head):
        out[n] = rest[at:at + k]
        at += k
    return out


def entries(kind=''):
    """[(time of last use, size, path)], of one kind or of all"""
    out = []
    for top, dirs, files in os.walk(os.path.join(home(), kind) if kind else home()):
        if top == home() and 'locks' in dirs:
            dirs.remove('locks')
        for n in files:
            with contextlib.suppress(OSError):
                s = os.stat(os.path.join(top, n))
                out.append((s.st_mtime, s.st_size, os.path.join(top, n)))
    return out


def tidy(limit=LIMIT, every=EVERY):
    """Keep to the limit. Looks only when the last look was long ago, and one process at a time."""
    import fcntl
    p = os.path.join(home(), 'looked')
    with contextlib.suppress(OSError):
        if every and time.time() - os.stat(p).st_mtime < every:
            return 0
    with open(p, 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        os.utime(p)
        now, all_, gone = time.time(), sorted(entries()), 0
        for t, _, q in all_:                            # left behind by a process that was stopped
            if os.path.basename(q).startswith('new.') and now - t > 3600:
                with contextlib.suppress(OSError):
                    os.remove(q)
        size = sum(s for _, s, _ in all_)
        if size > limit:
            for _, s, q in all_:
                if size <= limit * 4 // 5:
                    break
                if os.path.basename(q) in ('looked',) or os.path.basename(q).startswith('new.'):
                    continue
                with contextlib.suppress(OSError):
                    os.remove(q)
                    size, gone = size - s, gone + 1
        return gone


def summary(p):
    """One line about the file STORE_COUNT."""
    n = {}
    with contextlib.suppress(OSError), open(p) as f:
        for x in f:
            w, k = x.split()
            n.setdefault(k, {}).setdefault(w, 0)
            n[k][w] += 1
    if not home():
        return 'store: not used'
    total = {w: sum(x.get(w, 0) for x in n.values()) for w in ('taken', 'made', 'damaged')}
    return 'store: %d results taken from it, %d made anew%s%s' % (total['taken'], total['made'],
        ', %d damaged entries removed' % total['damaged'] if total['damaged'] else '',
        ' (%s)' % ', '.join('%s %d/%d' % (k, x.get('taken', 0), x.get('taken', 0) + x.get('made', 0)) for k, x in sorted(n.items())) if n else '')


# ------------------------------------------------------------------ parts of keys
def read(path):
    with open(path, 'rb') as f:
        return f.read()


def digest(*parts):
    h = hashlib.sha256()
    for p in parts:
        p = p if isinstance(p, bytes) else p.encode('utf-8', 'surrogateescape') if isinstance(p, str) else repr(p).encode()
        h.update(b'%d:' % len(p) + p)
    return h.hexdigest()[:40]


@functools.lru_cache(None)
def closure(*names):
    """The scripts with these names and all of tools/ that they import, anywhere in the text -> [path]."""
    todo, done = list(names), {}
    while todo:
        n = todo.pop()
        p = os.path.join(ROOT, 'tools', n + '.py')
        if n in done or not os.path.isfile(p):
            continue
        done[n] = p
        for x in ast.walk(ast.parse(read(p))):
            if isinstance(x, ast.Import):
                todo += [a.name.split('.')[0] for a in x.names]
            elif isinstance(x, ast.ImportFrom):
                todo.append((x.module or '').split('.')[0])
    return [done[n] for n in sorted(done)]


@functools.lru_cache(None)
def scripts(*names):
    return digest(*[x for p in closure(*names) for x in (os.path.basename(p), read(p))])


@functools.lru_cache(None)
def container():
    return digest(read(VERSIONS))


@functools.lru_cache(None)
def table(name, column='image'):
    """{image: hash of its rows} of config/<name>, with the head of the table."""
    out = {}
    with open(os.path.join(ROOT, 'config', name), newline='', encoding='utf-8') as f:
        r = csv.reader(f)
        head = next(r)
        k = head.index(column)
        for x in r:
            out.setdefault(x[k], [head]).append(x)
    return {i: digest(x) for i, x in out.items()}


def rows(name, image, column='image'):
    return table(name, column).get(image, '')


def main(a):
    if a[:1] not in ([], ['--check'], ['--prune'], ['--summary']):
        print(__doc__)
        return 0
    if a[:1] == ['--summary']:
        print(summary(a[1]))
        return 0
    if not home():
        print('no store here (the volume is not mounted, or RESULT_STORE=off)')
        return 0
    if a == ['--prune']:
        print('%d entries removed' % tidy(every=0))
    kinds, bad = {}, 0
    for t, size, p in entries():
        kind, _, key = os.path.relpath(p, home()).partition(os.sep)
        if not key or os.path.basename(p).startswith('new.'):
            continue
        k = kinds.setdefault(kind, [0, 0])
        k[0] += 1
        k[1] += size
        if a == ['--check']:
            bad += get(kind, os.path.basename(p)) is None
    for kind, (n, size) in sorted(kinds.items()):
        print('%-9s %7d entries %8.1f MB' % (kind, n, size / 1e6))
    if a == ['--check']:
        print('%d damaged entries, removed' % bad)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
