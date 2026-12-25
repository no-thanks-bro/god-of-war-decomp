#!/usr/bin/env python3
"""The build's own copy of the source: brings it up to date and runs a command in it.

    python3 tools/tree.py CMD [args...]       in the container; tools/dk.sh does it for `ninja`
    python3 tools/tree.py --clean CMD ...     from an empty build/ and asm/, without tools/store.py

/work is a shared folder: one look at a file takes 2 to 15 ms there and a build needs thousands.
So the build works in build/tree/, which is on the container's own disk:
    configure.py README.md src/ include/ config/ tools/     copies
    disc/                                         copies of the files of config/checksums.sha1
    tools/compilers/<those in use>                copies
    build/ asm/                                   links to the ones of /work

Nothing is taken over by its time or size: every file is read and compared at every call (many at the same
time, about half a second), those of the disc by their hash. A changed file gets the present time of
the container's clock, or a later one if the clock was set back since the last build, so ninja sees every
change, also one back to an older version. Files that are gone are removed. When the programs of the container itself are others,
everything is built anew. One command at a time works in the tree; the next one waits.

build/land/ is a second checkout with a build/ and a tree of its own: tools/land.sh checks there what it lands, so the
two never wait for each other.
"""
import concurrent.futures as cf
import fcntl
import hashlib
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOPS = ('src', 'include', 'config', 'tools')
PROGRAMS = ('mips-ps2-decompals-as', 'mips-ps2-decompals-ld', 'mips-ps2-decompals-objcopy', 'mips-linux-gnu-as', 'wibo', 'cpp',
            'python3')
SKIP = ('compilers', '__pycache__')
STUB = '''# The build is in build/tree/: this only passes the call on (tools/tree.py).
rule tree
  command = python3 tools/tree.py ninja
  pool = console
build all: tree
'''


def inside(root=ROOT):
    """Is this checkout such a copy?"""
    return os.path.basename(root) == 'tree' and os.path.basename(os.path.dirname(root)) == 'build'


def listing(root, top, skip=()):
    """Every file under root/top, as path relative to root. (An entry of a listing needs no further look.)"""
    out = []
    try:
        entries = list(os.scandir(os.path.join(root, top)))
    except FileNotFoundError:
        return out
    for e in entries:
        if e.name in skip:
            continue
        p = top + '/' + e.name
        if e.is_dir(follow_symlinks=False):
            out += listing(root, p, skip)
        else:
            out.append(p)
    return out


def read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except FileNotFoundError:
        return None


def latest(dst):
    """The time a changed file must have at least: later than the last thing ninja has made (ns)."""
    out = 0
    for n in ('.ninja_log', 'build/.ninja_log'):
        try:
            out = max(out, os.stat(os.path.join(dst, n)).st_mtime_ns)
        except FileNotFoundError:
            pass
    return out


def put(path, data, after=0):
    """Write the file; its time is later than that of its last version and than after."""
    if after:
        try:
            after = max(after, os.stat(path).st_mtime_ns)
        except FileNotFoundError:
            pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.new'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.chmod(tmp, 0o755)
    if after and os.stat(tmp).st_mtime_ns <= after:
        os.utime(tmp, ns=(after + 1000000, after + 1000000))
    os.replace(tmp, path)
    if path.endswith('.py'):                    # python would take an old translation of the same time and size
        cache = os.path.join(os.path.dirname(path), '__pycache__')
        stem = os.path.basename(path)[:-2]
        for n in os.listdir(cache) if os.path.isdir(cache) else ():
            if n.startswith(stem):
                os.remove(os.path.join(cache, n))


def same(src, dst, files, ex):
    """Make the files in dst equal to those in src -> the changed ones."""
    changed, after = [], max(latest(dst), 1)
    for f, new, old in zip(files, ex.map(lambda f: read(os.path.join(src, f)), files),
                           ex.map(lambda f: read(os.path.join(dst, f)), files)):
        if new is None:
            sys.exit('tree.py: %s went away during the copy' % f)
        if new != old:
            put(os.path.join(dst, f), new, after)
            changed.append(f)
    return changed


def compilers(root):
    """The directories under tools/compilers/ that config/compiler.json uses for the source files."""
    c = json.loads(read(os.path.join(root, 'config', 'compiler.json')))
    ids = [c.get('default')] + list(c.get('by_ext', {}).values()) + [u.get('profile') for u in c.get('units', {}).values()]
    return sorted({c['profiles'][i].get('path') for i in ids if i in c['profiles']} - {None, ''})


def disc(src, dst, ex):
    """The files of the disc: a copy is good when it has the hash of config/checksums.sha1."""
    want = [x.split() for x in read(os.path.join(src, 'config', 'checksums.sha1')).decode().splitlines() if x.strip()]

    def one(x):
        sha, n = x
        p = os.path.join(dst, 'disc', n)
        d = read(p)
        if d is None or hashlib.sha1(d).hexdigest() != sha:
            d = read(os.path.join(src, 'disc', n))
            if d is None or hashlib.sha1(d).hexdigest() != sha:
                return n
            put(p, d)
    bad = [n for n in ex.map(one, want) if n]
    if bad:
        sys.exit('tree.py: disc/%s is missing or not the game\'s (tools/extract.py makes it)' % bad[0])


def sync(src, dst):
    """Bring the copy up to date -> the changed files."""
    os.makedirs(dst, exist_ok=True)
    for n in ('build', 'asm'):
        if not os.path.islink(os.path.join(dst, n)):
            os.symlink(os.path.join(src, n), os.path.join(dst, n))
    for c in compilers(src):
        if not os.path.isdir(os.path.join(src, 'tools', 'compilers', c)):
            sys.exit('tree.py: tools/compilers/%s is missing (tools/get_compilers.sh fetches it)' % c)
    with cf.ThreadPoolExecutor(32) as ex:
        files = ['configure.py', 'README.md'] + [f for t in TOPS for f in listing(src, t, SKIP)]
        tools = [f for c in compilers(src) for f in listing(src, 'tools/compilers/' + c)]
        changed = same(src, dst, files + tools, ex)
        disc(src, dst, ex)
    keep = set(files + tools)
    for t in TOPS:
        for f in listing(dst, t, ('__pycache__',)):
            if f not in keep:
                os.remove(os.path.join(dst, f))
                changed.append(f)
    return changed


def container():
    """Hash of the programs of the container that the build runs."""
    h = hashlib.sha1()
    for n in PROGRAMS:
        h.update((read(shutil.which(n) or '') or b'-') + b'\0')
    return h.hexdigest().encode()


def lock():
    """Wait for the tree. It is free again when this process, or the command it becomes, ends."""
    f = os.open('/tmp/tree%s.lock' % ('' if ROOT == '/work' else '.' + hashlib.sha1(ROOT.encode()).hexdigest()[:8]), os.O_CREAT | os.O_RDWR, 0o666)
    fcntl.flock(f, fcntl.LOCK_EX)
    os.set_inheritable(f, True)


def run(cmd, clean=False):
    """Update the copy and become the command."""
    if inside():
        os.execvp(cmd[0], cmd)
    tree = os.path.join(ROOT, 'build', 'tree')
    if clean:                                               # from nothing: no results of others either
        os.environ['RESULT_STORE'] = 'off'
    lock()
    tools, stamp = container(), os.path.join(tree, '.container')
    if clean or read(stamp) not in (None, tools):           # ninja cannot see that the container is another one
        for e in [e for d in ('build', 'asm') for e in os.scandir(os.path.join(ROOT, d)) if e.name != 'land']:
            shutil.rmtree(e.path) if e.is_dir(follow_symlinks=False) else os.remove(e.path)
    sync(ROOT, tree)
    put(stamp, tools)
    stub = os.path.join(ROOT, 'build.ninja')
    if read(stub) != STUB.encode():
        with open(stub, 'w', newline='\n') as f:
            f.write(STUB)
    os.chdir(tree)
    sys.stdout.flush()
    os.execvp(cmd[0], cmd)


if __name__ == '__main__':
    args = sys.argv[1:]
    clean = args[:1] == ['--clean']
    if not args[clean:] or args[0] in ('-h', '--help'):
        print(__doc__)
    else:
        run(args[clean:], clean)
