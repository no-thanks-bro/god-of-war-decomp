#!/usr/bin/env python3
"""Source file -> object. The ONE place that runs a compiler: build.ninja, tools/try.py and
tools/bakeoff.py all go through compile() below, so the harness sees exactly the build's object.

    tools/dk.sh python3 tools/cc.py src/x.cpp -o build/src/x.o --dep build/src/x.o.d
    tools/dk.sh python3 tools/cc.py src/x.cpp -E                     # the preprocessed text
    options: --profile ID, --flags "..." (replaces the profile's cflags), --add "..." (appended to
             all flags), --no-cache, --list (the profiles and whether they can run here)

config/compiler.json:
  default   id of the profile of every C/C++ file
  by_ext    {".s": profile} for other kinds of files
  profiles  {id: {
     path     compiler directory under tools/compilers/ ("" = tools of the container)
     cppflags, cflags, asflags   strings
     steps    a list, run in order, the output of one is the input of the next:
              {"name": "cpp"|"cc1plus"|"as"|..., "run": "native"|"wibo"|"host", "cmd": [...],
               "ext": extension of the output, "stdout": true when the tool writes there}
              native = Linux program (also 32-bit), wibo = Windows program, host = container tool.
              In cmd: {dir} {in} {out} and, as whole items, {cppflags} {cflags} {asflags}.
              The first step is the preprocessor; it must keep its `# 1 "file"` lines (no -P):
              the depfile comes from them. The last one writes the object.
     tested   false = written from memory, no such compiler has run here yet }}
  units     {"src/x.cpp": {"profile": id, "cflags": replaces, "add": appended,
             "images": {name: appended for that program}}}   (the game has one program, main)
  -O level of a file in src/: the column opt of config/units.csv (s, 1, 2) when it is filled in, else what cflags
  says. "cflags" of a unit replaces all.
  Without optimisation __OPTIMIZE__ is not defined.
  -D -U -I words (written in one piece) always go to the preprocessor, all others to the compiler.

Cache: build/cache/<2>/<key>.o, and behind it the store that all working copies share (tools/store.py).
The key covers the preprocessed text without its line markers,
the files that `.include` / `.incbin` lines in it name, the commands of the later steps, and the
digest of the compiler's programs, of this script with those it uses, and of the container's programs.
An unchanged input is never compiled twice; warnings are kept with the object and shown again.
"""
import argparse
import collections
import csv
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import ps2as  # noqa: E402
import store  # noqa: E402

CONFIG = os.environ.get("CC_CONFIG") or os.path.join(ROOT, "config", "compiler.json")
CACHE = os.environ.get("CC_CACHE") or os.path.join(ROOT, "build", "cache")
VERSION = "2"       # part of every key: raise it when the meaning of a key changes
TIMEOUT = 300
WAITS = (60, 120, TIMEOUT)     # a step that does not end is stopped and started again
Result = collections.namedtuple("Result", "obj key cached pre deps log profile")
MARK = re.compile(r'^#(?:line)?[ \t]+\d+[ \t]+"((?:[^"\\]|\\.)*)"[^\n]*$', re.M)
INCL = re.compile(r'\.inc(?:lude|bin)\s+\\?"([^"\\]+)\\?"')
_CFG = {}


class CompileError(Exception):
    pass


def config():
    if CONFIG not in _CFG:
        with open(CONFIG, encoding="utf-8") as f:
            _CFG[CONFIG] = json.load(f)
    return _CFG[CONFIG]


def rel(path):
    """repo-relative with forward slashes (absolute when outside the repo)."""
    p = os.path.relpath(os.path.abspath(path), ROOT)
    return os.path.abspath(path) if p.startswith("..") else p.replace(os.sep, "/")


@functools.lru_cache(None)
def opt_levels():
    """{unit: "s", "1" or "2"} from config/units.csv, for the files that have a level of their own."""
    with open(os.path.join(ROOT, "config", "units.csv"), encoding="utf-8", newline="") as f:
        return {r["unit"]: r["opt"].rstrip("?") for r in csv.DictReader(f) if r.get("opt")}


def settings(src, profile=None, flags=None, image=None, add=""):
    """(profile id, profile, {cppflags, cflags, asflags}) for one source file."""
    cfg = config()
    unit = cfg.get("units", {}).get(rel(src), {})
    pid = profile or unit.get("profile") or cfg.get("by_ext", {}).get(os.path.splitext(src)[1]) or cfg.get("default")
    if pid not in cfg["profiles"]:
        raise CompileError("no profile %r in %s" % (pid, rel(CONFIG)))
    prof = cfg["profiles"][pid]
    images = unit.get("images", {})
    if images and image is None:
        image = next(iter(images))
    more = " ".join(x for x in (unit.get("add", ""), images.get(image, ""), add) if x)
    cflags = flags if flags is not None else unit.get("cflags", prof.get("cflags", ""))
    if flags is None and "cflags" not in unit and rel(src).startswith("src/"):
        level = opt_levels().get(os.path.splitext(os.path.basename(src))[0])
        if level:
            cflags = re.sub(r"(^|\s)-O\w\b", r"\g<1>-O" + level, cflags)
    words = shlex.split(cflags) + shlex.split(more)
    if "-O0" in words:                                      # as the compiler's driver does it
        words.append("-U__OPTIMIZE__")
    pre = [w for w in words if w[:2] in ("-D", "-U", "-I")]
    out = {"cppflags": shlex.split(prof.get("cppflags", "")) + pre,
           "cflags": [w for w in words if w not in pre], "asflags": shlex.split(prof.get("asflags", ""))}
    return pid, prof, out


def missing(prof):
    """Why this profile cannot run here ('' = it can)."""
    d = os.path.join(ROOT, "tools", "compilers", prof.get("path", ""))
    if prof.get("path") and not os.path.isdir(d):
        return "tools/compilers/%s is not there" % prof["path"]
    for s in prof["steps"]:
        exe = s["cmd"][0].replace("{dir}", d)
        if not (os.path.isfile(exe) or shutil.which(exe)):
            return "%s is not there" % rel(exe)
    return ""


@functools.lru_cache(None)
def tool_digest(path, hosts):
    """Digest of the programs: every file of the compiler's directory except headers and manuals,
    the programs named by their path in the repo, and the container tools used. Contents are remembered by size and time."""
    memo_p = os.path.join(CACHE, "tools.json")
    try:
        memo = json.load(open(memo_p))
    except (OSError, ValueError):
        memo = {}
    h, new = hashlib.sha256(), False
    todo = []
    if path:
        for top, dirs, files in os.walk(os.path.join(ROOT, "tools", "compilers", path)):
            dirs[:] = sorted(x for x in dirs if x not in ("include", "doc", "man", "info", "share"))
            todo += [os.path.join(top, f) for f in sorted(files)]
    todo += [os.path.join(ROOT, x) if x.startswith(("tools/", "build/")) else os.path.realpath(shutil.which(x)) for x in hosts]
    for p in todo:
        st = os.stat(p)
        k = "%s|%d|%d" % (rel(p), st.st_size, st.st_mtime_ns)
        if k not in memo:
            with open(p, "rb") as f:
                memo[k] = hashlib.sha256(f.read()).hexdigest()
            new = True
        h.update((os.path.basename(p) + memo[k]).encode())
    if new:
        put(memo_p, json.dumps(memo).encode())
    return h.hexdigest()


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def run_limited(cmd, waits):
    """Runs cmd, at most waits[0] seconds, then once more for each further limit. Stops it with its children."""
    # always the same environment: SN's assembler leaves a few bytes of its stack in the debug section
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8"}
    for wait in waits:
        p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True)
        try:
            out, err = p.communicate(timeout=wait)
            return subprocess.CompletedProcess(cmd, p.returncode, out, err)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
    raise subprocess.TimeoutExpired(cmd, waits[-1])


def run_step(step, prof, fl, src, dst):
    d = os.path.join(ROOT, "tools", "compilers", prof.get("path", "")).rstrip("/")
    cmd = []
    for a in step["cmd"]:
        if a in ("{cppflags}", "{cflags}", "{asflags}"):
            cmd += fl[a[1:-1]]
        else:
            cmd.append(a.replace("{dir}", d).replace("{in}", src).replace("{out}", dst))
    if step["run"] == "wibo":
        cmd.insert(0, "wibo")
    try:
        p = run_limited(cmd, WAITS)
    except OSError as e:
        raise CompileError("%s: cannot run %s (%s)" % (step["name"], cmd[0], e.strerror))
    except subprocess.TimeoutExpired:
        raise CompileError("%s: no end after %d s" % (step["name"], TIMEOUT))
    log = p.stderr.decode("latin-1")
    if step.get("stdout"):
        with open(dst, "wb") as f:
            f.write(p.stdout)
    else:
        log = p.stdout.decode("latin-1") + log
    if p.returncode or not os.path.exists(dst):
        raise CompileError("%s: exit %d\n%s" % (step["name"], p.returncode, log.strip()))
    return log


def asm_includes(text, seen):
    """Files that .include / .incbin lines name, recursively (they are not in the preprocessed text)."""
    for name in INCL.findall(text):
        for base in ("", "include"):
            p = os.path.join(ROOT, base, name)
            if os.path.isfile(p) and rel(p) not in seen:
                with open(p, "rb") as f:
                    data = f.read()
                seen[rel(p)] = data
                asm_includes(data.decode("latin-1"), seen)
                break
    return seen


def shift_jis(text):
    """The Japanese strings of a source file (UTF-8, here read as latin-1) as the original had them."""
    if text.isascii():
        return text
    try:
        return text.encode("latin-1").decode("utf-8").encode("cp932").decode("latin-1")
    except UnicodeError as e:
        raise CompileError("text that is not Shift-JIS: %s" % e)


def compile(src, profile=None, flags=None, image=None, add="", cache=True, only_pre=False):
    """Compile one file. -> Result(obj = path of the object in the cache, key, cached, pre = the
    preprocessed text without line markers, deps, log, profile). Raises CompileError."""
    pid, prof, fl = settings(src, profile, flags, image, add)
    why = missing(prof)
    if why:
        raise CompileError("profile %s: %s" % (pid, why))
    stem = os.path.splitext(os.path.basename(src))[0]
    steps = prof["steps"]
    with tempfile.TemporaryDirectory(prefix="cc_") as tmp:
        ii = os.path.join(tmp, stem + steps[0].get("ext", ".ii"))
        log = run_step(steps[0], prof, fl, rel(src), ii)
        with open(ii, encoding="latin-1", newline="") as f:
            raw = f.read().replace("\r\n", "\n")
        sjis = shift_jis(raw)
        if sjis != raw:
            raw = sjis
            with open(ii, "w", encoding="latin-1", newline="\n") as f:
                f.write(raw)
        deps = [rel(src)]
        for m in MARK.finditer(raw):
            n = m.group(1).replace("\\\\", "\\").replace("\\", "/")
            if n and n[0] != "<" and os.path.isfile(os.path.join(ROOT, n)) and rel(os.path.join(ROOT, n)) not in deps:
                deps.append(rel(os.path.join(ROOT, n)))
        pre = re.sub(r"\n{2,}", "\n", MARK.sub("", raw))
        if only_pre:
            return Result(None, None, False, pre, deps, log, pid)
        inc = asm_includes(pre, {})
        h = hashlib.sha256()
        text = raw if any(re.match(r"-g(?!0)", f) for f in fl["cflags"]) else pre
        for part in [VERSION, store.scripts("cc"), store.container(), stem, text, json.dumps(steps), json.dumps([fl["cflags"], fl["asflags"]]),
                     tool_digest(prof.get("path", ""), tuple(x for s in steps for x in
                                 ([s["cmd"][0]] if s["run"] == "host" else []) + [y for y in s["cmd"] if y.startswith(("tools/", "build/"))])),
                     ] + [k + hashlib.sha256(v).hexdigest() for k, v in sorted(inc.items())]:
            h.update(part.encode("latin-1", "replace") + b"\0")
        key = h.hexdigest()[:40]
        deps += [k for k in sorted(inc) if k not in deps]
        obj = os.path.join(CACHE, key[:2], key + ".o")
        logp = obj[:-2] + ".log"
        if cache and os.path.exists(obj):
            later = store.read(logp) if os.path.exists(logp) else b""
            if store.SHARE and store.home() and not store.has("cc", key):      # made by tools/try.py
                store.put("cc", key, store.pack({"obj": store.read(obj), "log": later}))
            return Result(obj, key, True, pre, deps, log + later.decode(), pid)
        made = []

        def make():
            made.append(1)
            cur, later = ii, ""
            for n, s in enumerate(steps[1:]):
                out = os.path.join(tmp, stem + s.get("ext", ".o" if n == len(steps) - 2 else ".s"))
                if out == cur:
                    out = os.path.join(tmp, str(n), os.path.basename(out))  # ps2as.py needs the source file's name
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                later += run_step(s, prof, fl, cur, out)
                cur = out
            data = store.read(cur)
            if data[:4] != b"\x7fELF":
                raise CompileError("%s: the last step did not write an ELF object" % pid)
            return store.pack({"obj": data, "log": later.replace(tmp + "/", "").encode()})
        parts = store.unpack(store.result("cc", key, make) if cache else make())
        if parts["log"]:
            put(logp, parts["log"])
        put(obj, parts["obj"])
        return Result(obj, key, not made, pre, deps, log + parts["log"].decode(), pid)


def glue(argv, names=("--flags", "--add", "--grid")):
    """argparse takes a value like -Os for an option: write `--flags -Os` as `--flags=-Os`."""
    out = []
    for a in argv:
        if out and out[-1] in names:
            out[-1] += "=" + a
        else:
            out.append(a)
    return out


def dumps(source, src, flags=None, options=()):
    """The compiler's own account of its passes, for tools/lreg.py and loops.py. source: the text of a C++
    file; src: the file whose settings it gets; flags: in place of its cflags. -> {"lreg": text of x.i.lreg, ...},
    None = it does not compile."""
    _, prof, fl = settings(src, None, flags)
    step = next(s for s in prof["steps"] if s["name"] == "cc1plus")
    exe = step["cmd"][0].replace("{dir}", os.path.join(ROOT, "tools", "compilers", prof["path"]))
    with tempfile.TemporaryDirectory(prefix="dump_") as d:
        p = os.path.join(d, "x.cpp")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(source)
        try:
            text = compile(p, flags=" ".join(fl["cflags"]), add="-I" + (os.path.dirname(rel(src)) or "."), only_pre=True).pre
        except CompileError:
            return None
        with open(os.path.join(d, "x.i"), "w", encoding="latin-1", newline="\n") as f:
            f.write(text)
        r = subprocess.run((["wibo"] if step["run"] == "wibo" else []) + [exe, "-quiet"] + fl["cflags"] + list(options) +
                           ["-dumpbase", "x.i", "x.i", "-o", "x.s"], cwd=d, capture_output=True)
        if r.returncode:
            return None
        out = {}
        for n in os.listdir(d):
            if n.startswith("x.i."):
                with open(os.path.join(d, n), errors="replace") as f:
                    out[n[4:]] = f.read()
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?")
    ap.add_argument("-o", "--out")
    ap.add_argument("--dep", help="write a depfile for ninja (deps = gcc)")
    ap.add_argument("--image")
    ap.add_argument("--same", default="", help="other images whose settings must be the same (configure.py)")
    ap.add_argument("--profile")
    ap.add_argument("--flags")
    ap.add_argument("--add", default="")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("-E", dest="pre", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(glue(sys.argv[1:]))
    if a.list:
        for k, p in config()["profiles"].items():
            print("%-24s %-8s %s%s" % (k, "" if p.get("tested") else "untested", missing(p) or "ready",
                                        "  (default)" if k == config().get("default") else ""))
        return 0
    if not a.src or not (a.out or a.pre):
        ap.error("SRC and -o OUT (or -E) are needed")
    try:
        for x in a.same.split():
            if settings(a.src, a.profile, a.flags, x, a.add)[::2] != settings(a.src, a.profile, a.flags, a.image, a.add)[::2]:
                raise CompileError("%s and %s have different settings now: run configure.py" % (a.image, x))
        r = compile(a.src, a.profile, a.flags, a.image, a.add, not a.no_cache, a.pre)
    except CompileError as e:
        print("%s: %s" % (a.src, e), file=sys.stderr)
        return 1
    if r.log.strip():
        print(r.log.rstrip(), file=sys.stderr)
    if a.pre:
        sys.stdout.write(r.pre)
        return 0
    data = open(r.obj, "rb").read()
    if not (os.path.exists(a.out) and open(a.out, "rb").read() == data):   # restat: same object, no relink
        put(os.path.abspath(a.out), data)
    if a.dep:
        put(os.path.abspath(a.dep), ("%s: %s\n" % (a.out, " \\\n  ".join(d.replace(" ", "\\ ") for d in r.deps))).encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
