#!/usr/bin/env python3
"""Work that needs much memory: all working copies of this PC share the places for it, and an index is made once for all.

    tools/dk.sh python3 tools/heavy.py                 who has places now
    tools/dk.sh python3 tools/heavy.py 1500 CMD...     run a command that needs up to 1500 MB

    with places(1200, 'headers.py'):     waits until 1200 MB are free, and has them until the end of the block
    run(work, jobs)                      [work(j) for j in jobs] in a few processes; an error when one of them is killed
    kept(kind, key, make, mb, path)      an index: from tools/store.py, else make(), which only one process does while the others wait

A place is PLACE megabytes, there are PLACES of them: a file in /cache/places that is locked by the process (a lock of the
kernel: it ends with the process, however that ends). What a tool asks for is its measured peak. Programs that are started inside a
block belong to it and do not ask again. Read an index before the block, not in it: its maker needs places too.
"""
import concurrent.futures as cf
import contextlib
import ctypes
import fcntl
import gc
import multiprocessing
import os
import pickle
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import store  # noqa: E402

PLACE = 500                             # megabytes
PLACES = 14
WORKERS = 6
WAIT = int(os.environ.get('HEAVY_WAIT', '1500'))       # seconds, then an error
SHARED = '/cache'
OPEN = set()                            # our locks: a child must not hold them on when we end
os.register_at_fork(after_in_child=lambda: [os.close(fd) for fd in OPEN] and OPEN.clear())


def folder():
    d = os.environ.get('HEAVY_DIR') or (os.path.join(SHARED, 'places') if os.path.ismount(SHARED) else os.path.join(ROOT, 'build', 'places'))
    os.makedirs(d, exist_ok=True)
    return d


def attempt(path, who):
    """The lock on this file, or None when another process has it."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, ('%s: %s, since %s UTC' % (os.environ.get('DK_NAME', 'a container'), who, time.strftime('%H:%M:%S', time.gmtime()))).encode())
    OPEN.add(fd)
    return fd


def free(fd):
    OPEN.discard(fd)
    os.close(fd)


def wait(paths, n, who, what):
    """n locks out of these files, one after the other."""
    got, start, step, told = [], time.monotonic(), 0.02, False
    try:
        while True:
            for p in paths:
                if len(got) < n:
                    fd = attempt(p, who)
                    if fd is not None:
                        got.append(fd)
            if len(got) == n:
                return got
            t = time.monotonic() - start
            if t > WAIT:
                sys.exit('%s: waited %d seconds for %s: %s' % (who, t, what, holders(paths)))
            if t > 3 and not told:
                told = True
                print('%s: waiting for %s: %s' % (who, what, holders(paths)), file=sys.stderr, flush=True)
            time.sleep(step)
            step = min(0.3, step * 1.5)
    except BaseException:
        for fd in got:
            free(fd)
        raise


def holders(paths):
    """Who has the locks on these files."""
    n = {}
    for p in paths:
        with contextlib.suppress(OSError):
            fd = os.open(p, os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                w = os.read(fd, 300).decode('utf-8', 'replace')
                n[w] = n.get(w, 0) + 1
            finally:
                os.close(fd)
    return '; '.join('%s%s' % (w, ' (%d MB)' % (k * PLACE) if len(paths) > 1 else '') for w, k in sorted(n.items())) or 'nobody'


def files():
    return [os.path.join(folder(), 'place.%02d' % i) for i in range(PLACES)]


@contextlib.contextmanager
def places(mb, who):
    """Room for so many megabytes. One process at a time collects its places, so two can never wait for each other's."""
    if os.environ.get('HEAVY_HELD'):
        yield
        return
    n = max(1, min(PLACES, -(-mb // PLACE)))
    gate, got = wait([os.path.join(folder(), 'gate')], 1, who, 'its turn'), []
    try:
        got = wait(files(), n, who, '%d MB of memory' % (n * PLACE))
        free(gate.pop())
        os.environ['HEAVY_HELD'] = who
        yield
    finally:
        os.environ.pop('HEAVY_HELD', None)
        for fd in gate + got:
            free(fd)


LIBC = ctypes.CDLL(None)


def child():
    """A worker ends together with the process that started it."""
    LIBC.prctl(1, signal.SIGKILL)


def run(work, jobs, workers=WORKERS):
    """The results in the order of the jobs. The workers are forks: they see all that is loaded here."""
    gc.collect()
    gc.freeze()                                         # the collector leaves these pages alone, so they stay shared
    try:
        with cf.ProcessPoolExecutor(min(workers, os.cpu_count() or 1), multiprocessing.get_context('fork'), child) as ex:
            yield from ex.map(work, jobs)
    except cf.process.BrokenProcessPool:
        sys.exit('%s: a worker process was killed (no memory left for this container?); nothing was kept, run it again' % os.path.basename(sys.argv[0]))
    finally:
        gc.unfreeze()


def load(kind, key, path):
    """[value] or []"""
    if store.home():
        b = store.get(kind, key)
        return [pickle.loads(b)] if b is not None else []
    with contextlib.suppress(OSError, ValueError, EOFError, pickle.PickleError):
        with open(path, 'rb') as f:
            if pickle.load(f) == key:
                return [pickle.load(f)]
    return []


def kept(kind, key, make, mb, path, fresh=False, first=lambda: None):
    """The value of make() for this key. Without a store it is kept in the file `path`. first() reads the indexes that make() needs."""
    who = '%s of %s' % (kind, os.path.basename(sys.argv[0]))
    old = [] if fresh else load(kind, key, path)
    if old:
        return old[0]
    lock = wait([os.path.join(folder(), 'make.%s.%s' % (kind, key[:3]))], 1, who, 'another working copy that makes the same index')
    try:
        old = [] if fresh else load(kind, key, path)
        if old:
            return old[0]
        first()
        with places(mb, who):
            print('%s: making the index of the %s ...' % (os.path.basename(sys.argv[0]), kind), file=sys.stderr, flush=True)
            value = make()
            if store.home():
                store.put(kind, key, pickle.dumps(value, 4))
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = '%s.%d' % (path, os.getpid())
                with open(tmp, 'wb') as f:
                    pickle.dump(key, f, 4)
                    pickle.dump(value, f, 4)
                os.replace(tmp, path)
        return value
    finally:
        free(lock[0])


def game_files():
    """The hash of the original files, by content. It is kept with their sizes and times: reading all takes a second."""
    import image as im
    ps = [im.MAIN]
    now = [(os.path.basename(p), s.st_size, s.st_mtime_ns) for p in ps for s in [os.stat(p)]]
    memo = os.path.join(ROOT, 'build', 'game_files.pkl')
    with contextlib.suppress(OSError, ValueError, EOFError, pickle.PickleError):
        with open(memo, 'rb') as f:
            old = pickle.load(f)
        if old[0] == now:
            return old[1]
    h = store.digest(*[x for p in ps for x in (os.path.basename(p), store.read(p))])
    os.makedirs(os.path.dirname(memo), exist_ok=True)
    with open('%s.%d' % (memo, os.getpid()), 'wb') as f:
        pickle.dump((now, h), f)
    os.replace('%s.%d' % (memo, os.getpid()), memo)
    return h


def tools(*names):
    """The scripts that make an index, by content: exactly these, not all that they could import."""
    return store.digest(*[x for n in names for x in (n, store.read(os.path.join(ROOT, 'tools', n + '.py')))])


def main(a):
    if a[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 0
    if not a:
        print('%d MB in %d places; taken: %s' % (PLACES * PLACE, PLACES, holders(files())))
        return 0
    with places(int(a[0]), ' '.join(a[1:4])):
        p = subprocess.Popen(a[1:], preexec_fn=child)
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda n, _: p.send_signal(n))
        rc = p.wait()
        return rc if rc >= 0 else 128 - rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
