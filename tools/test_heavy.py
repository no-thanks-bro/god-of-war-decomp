#!/usr/bin/env python3
"""Tests of tools/heavy.py: tools/dk.sh python3 tools/test_heavy.py"""
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
bad = 0


def check(what, ok, note=''):
    global bad
    bad += not ok
    print('%s %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else ': %s' % (note,)))


def start(code, **env):
    return subprocess.Popen([sys.executable, '-c', 'import os, sys, time, signal\nsys.path.insert(0, %r)\nimport heavy\n%s' % (HERE, code)],
                            env=dict(os.environ, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def end(p):
    out, err = p.communicate(timeout=60)
    return p.returncode, out, err


def main():
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(HEAVY_DIR=d + '/places', RESULT_STORE=d + '/store')
        kept = "print(heavy.kept('test', 'k', lambda: [open(%r, 'a').write('x'), time.sleep(1), 7][2], 100, %r))" % (d + '/made', d + '/own.pkl')
        got = [end(p) for p in [start(kept) for _ in range(6)]]
        check('six ask for one index at the same time: it is made once', [g[1] for g in got] == ['7\n'] * 6 and os.path.getsize(d + '/made') == 1, got)
        off = dict(RESULT_STORE='off')
        check('without a store it is kept in a file of its own', [end(start(kept, **off))[1] for _ in 'ab'] == ['7\n'] * 2 and os.path.getsize(d + '/made') == 2)
        hold = "with heavy.places(%d, 'a'):\n    print('in', flush=True)\n    time.sleep(%g)\n"
        t = time.time()
        ps = [start("a = time.time()\nwith heavy.places(3000, 'a'):\n    b = time.time()\n    time.sleep(0.5)\n    print(b, time.time())") for _ in range(6)]
        spans = [tuple(map(float, end(p)[1].split())) for p in ps]
        most = max(sum(a <= x < b for a, b in spans) for x, _ in spans)
        check('never more than two of 3000 MB at a time, and all get their turn', most == 2 and len(spans) == 6 and time.time() - t < 30, (most, spans))
        p = start(hold % (7000, 60))
        p.stdout.readline()
        rc, _, err = end(start(hold % (500, 0), HEAVY_WAIT='1'))
        check('who waits too long gets an error that names the holder', rc == 1 and 'waited' in err and 'a, since' in err, (rc, err))
        rc, out, _ = end(start(hold % (500, 0), HEAVY_HELD='x'))
        check('a program inside a block does not ask again', (rc, out) == (0, 'in\n'), (rc, out))
        p.kill()
        end(p)
        t = time.time()
        check('the places of a killed process are free at once', end(start(hold % (7000, 0)))[0] == 0 and time.time() - t < 5)
        work = "def work(x):\n    if x == 5: %s\n    return x * x\n"
        rc, out, err = end(start(work % 'time.sleep(0.1)' + 'print(list(heavy.run(work, range(9))))'))
        check('results come in the order of the jobs', out == str([x * x for x in range(9)]) + '\n', (rc, out, err))
        rc, out, err = end(start(work % 'os.kill(os.getpid(), signal.SIGKILL)' + 'print(list(heavy.run(work, range(9))))'))
        check('a killed worker is an error, not an endless wait', rc == 1 and not out and 'was killed' in err, (rc, out, err))
        p = start("def work(x):\n    print(os.getpid(), flush=True)\n    time.sleep(60)\nwith heavy.places(7000, 'a'):\n    list(heavy.run(work, range(2), 2))")
        pids = [int(p.stdout.readline()) for _ in 'ab']
        p.send_signal(signal.SIGKILL)
        p.wait()
        time.sleep(0.5)

        def alive(n):
            try:
                with open('/proc/%d/stat' % n) as f:
                    return f.read().split()[2] != 'Z'
            except OSError:
                return False
        t = time.time()
        check('workers end with the process that started them, and so do its places',
              not any(map(alive, pids)) and end(start(hold % (7000, 0)))[0] == 0 and time.time() - t < 5, pids)
        rc = subprocess.run([sys.executable, HERE + '/heavy.py', '500', 'sh', '-c', 'exit 3']).returncode
        check('heavy.py MB CMD gives the exit code of the command', rc == 3, rc)
    print('test_heavy: %s' % ('OK' if not bad else '%d wrong' % bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
