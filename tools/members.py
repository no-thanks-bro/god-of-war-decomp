#!/usr/bin/env python3
"""Members of the classes by their use in the source, and a safe way to rename them.

  members.py --top [-n 40]        the classes by the uses of their members without a name (field_0x..)
  members.py CLASS [-n 40]        its members without a name: uses, writes, reads, functions, type
  members.py CLASS.MEMBER [-n 30] what a namer needs: every use as its statement, equal ones joined, with the functions
                                  they stand in, and how the other code calls what is put in and what it is compared with
  members.py --rename CLASS.OLD=NEW ...     in the declaration and at every use, of this class only
  members.py --rename -f LIST     the same from a file, one `CLASS OLD NEW   # what it is` to a line: the text goes
                                  into the comment of the declaration, behind the offset
       --dry   only say what would change
       --done  for a list that others have applied: where the declaration has the new name already, only the uses that still have
               the old one are changed
  members.py --index              read everything again (done by itself for what has changed)

CLASS is the class that declares the member; a class of one .cpp is written like that too, and FILE:CLASS when several
files have one of that name; a struct without a name inside of another one is Outer::member.

How a use finds its class: the compiler says it. Every use gets a name of its own (field_0x10__o77) in a copy of the source; the
compiler complains that `class cObj' has no member of that name; the declarations say which base of cObj has it. What stands
behind a use that is not known yet comes in the next round (a->field_0x10->field_0x20). Uses that no compilation
sees (code taken out by #if, a macro that nobody uses) are named at the end (LOOK), never changed.
Parked functions (process/parked/) are compiled in the place of their INCLUDE_ASM line.
Comments: `Class::field_0x10`, and field_0x10 alone when everything around it means the same member.
"""
import argparse
import bisect
import collections
import concurrent.futures as cf
import glob
import hashlib
import os
import pickle
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cc            # noqa: E402
import cppscan       # noqa: E402

TOOL = hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest()
FIELD = r"field_0x[0-9a-f]+\w*"
TREE = os.path.join(ROOT, "build", "members")
INDEX = os.path.join(ROOT, "build", "members.pkl")
SHARED = "/cache/members.pkl"        # the last index of any working copy: a new one begins from it
NOTE = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)
CLASS = re.compile(r"(?:^|[\s>])(class|struct|union)\s+(?:\w+::)*(\w+)?\s*(?::([^{;(]*))?$")
ATTR = re.compile(r"\b__attribute__\s*\(\(.*?\)\)", re.S)
PARKED = "process/parked/"
Decl = collections.namedtuple("Decl", "path owner name pos stmt")
Use = collections.namedtuple("Use", "path pos name owner")


def blank(t, directives=False):
    """The text without comments and strings (and #-lines), every other character in its place."""
    t = NOTE.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), t)
    if directives:
        t = re.sub(r"^[ \t]*#(?:[^\n\\]|\\.|\\\n)*", lambda m: re.sub(r"[^\n]", " ", m.group()), t, flags=re.M | re.S)
        t = ATTR.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), t)
    return t


def files():
    out = []
    for d, exts in (("include", ("h", "hpp", "inc")), ("src", ("c", "cpp", "h", "hpp", "inc")), (PARKED, ("cpp",))):
        for e in exts:
            out += glob.glob(os.path.join(ROOT, d, "**", "*." + e), recursive=True)
    return sorted(os.path.relpath(p, ROOT).replace(os.sep, "/") for p in out)


def load():
    names = files()
    with cf.ThreadPoolExecutor(32) as ex:
        def rd(p):
            with open(os.path.join(ROOT, p), encoding="utf-8", newline="") as f:
                return f.read()
        return dict(zip(names, ex.map(rd, names)))


# ------------------------------------------------------------------ the declarations
class Types:
    """The classes of all files: their members and bases."""

    def __init__(self, texts, renamed=()):
        self.decls = {}          # (path, class) -> {member: Decl}
        self.bases = {}          # (path, class) -> [names]
        self.at = {}             # path -> [(first, last, class)] of the class bodies, the inner ones later
        self.by = collections.defaultdict(list)       # class -> [paths]
        self.renamed = set()     # {((path, class), old name)}: declared under a new name already
        for p, t in texts.items():
            if not p.startswith(PARKED) or "{" in t:
                self.scan(p, t)
        for cls, old, new in renamed:
            self.renamed |= {(k, old) for k in self.keys(cls) if old not in self.decls[k] and new in self.decls[k]}

    def scan(self, path, text):
        t = blank(text, True)
        stack, s = [], 0          # [name, first, isclass, members, bases]
        spans = self.at[path] = []

        def put(rec, seg, at):
            for name, pos in declared(seg):
                rec[3].setdefault(name, Decl(path, None, name, at + pos, re.sub(r"^(public|private|protected) ?: ?", "", " ".join(seg.split()))))
        for m in re.compile("[{};]").finditer(t):
            c, head = m.group(), t[s:m.start()]
            if c == "{":
                h = CLASS.search(re.sub(r"\b(public|private|protected)\s*:(?!:)\s*(?=[\w~])(?!.*\{)", lambda x: " " * len(x.group()), head)
                                 if not re.search(r"\b(class|struct)\s+\w+\s*:", head) else head)
                if h and "(" not in head[h.start():]:
                    b = [re.sub(r"<.*", "", x).split()[-1] for x in split(h.group(3) or "") if x.strip()]
                    stack.append([h.group(2), m.start(), True, {}, b])
                else:
                    if stack and stack[-1][2]:                       # a method with its body
                        put(stack[-1], head + ";", s)
                    stack.append(["", m.start(), False, {}, []])
                s = m.end()
            elif c == "}":
                if not stack:
                    s = m.end()
                    continue
                name, a, is_class, members, bases = stack.pop()
                if is_class:
                    e = t.find(";", m.end())
                    tail = re.match(r"\s*\**(\w+)?", t[m.end():e]).group(1)
                    up = next((x for x in reversed(stack) if x[2]), None)
                    if not name and not tail and up is not None:     # its members are those of the class around it
                        for k, d in members.items():
                            up[3].setdefault(k, d)
                    else:
                        full = name or tail or "?"
                        if up is not None and not name:
                            full = ("%s::%s" % (up[0], full)) if up[0] else full
                        self.decls.setdefault((path, full), {}).update(members)
                        self.bases[path, full] = bases
                        self.by[full].append(path)
                        spans.append((a, m.start(), full))
                    s = m.end() if up is not None and tail else (m.end() if not tail else e)
                    if up is not None and tail:
                        put(up, "struct " + t[m.end():e], m.end() - 7)
                        s = e
                else:
                    s = m.end()
            else:
                if stack and stack[-1][2]:
                    put(stack[-1], head, s)
                s = m.end()
        spans.sort()

    def keys(self, name, path=None):
        """The places of a class: the file itself first, then the headers."""
        if ":" in name and name.split(":")[0].endswith((".cpp", ".h", ".c")):
            p, name = name.split(":", 1)
            return [(p, name)] if (p, name) in self.decls else []
        ps = self.by.get(name, [])
        if path in ps:
            return [(path, name)]
        return [(p, name) for p in ps if p.startswith("include/")] or ([(p, name) for p in ps] if path is None else [])

    def owner(self, name, member, path):
        """(path, class) that declares the member of the class called name, seen from the file path."""
        todo, seen = [name], set()
        while todo:
            n = todo.pop(0)
            if n in seen:
                continue
            seen.add(n)
            for k in self.keys(n, path) or self.keys(n):
                if member in self.decls[k] or (k, member) in self.renamed:
                    return k
                todo += self.bases[k]
        return None

    def family(self, key):
        """The class, its bases and all that derive from it."""
        up, todo = set(), [key]
        while todo:
            k = todo.pop()
            if k not in up:
                up.add(k)
                todo += [x for b in self.bases[k] for x in self.keys(b, k[0])]
        down, more = {key}, True
        while more:
            more = [k for k, b in self.bases.items() if k not in down and any(set(self.keys(x, k[0])) & down for x in b)]
            down |= set(more)
        return up | down


def split(s):
    out, d, cur = [], 0, ""
    for c in s:
        d += (c in "(<[") - (c in ")>]")
        if c == "," and d == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    return out + [cur]


def declared(seg):
    """[(name, place)] that a statement in a class body declares."""
    seg0 = seg
    seg = re.sub(r"\b(public|private|protected)\s*:", lambda m: " " * len(m.group()), seg)
    if re.match(r"\s*(typedef|friend|using|enum)\b", seg) or not seg.strip():
        return []
    m = re.search(r"\(\s*\*[\s*]*(\w+)", seg)
    f = re.search(r"([~\w]+)\s*\(", seg)
    if m and (not f or m.start() <= f.end()):
        return [(m.group(1), m.start(1))]
    if f:
        return [(f.group(1), f.start(1))]
    out, at = [], 0
    for part in split(seg):
        x = re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*(?::\s*\w+\s*)?;?\s*$", part)
        if x and (out or len(re.findall(r"\w+", part[:x.start(1)])) > 0):
            out.append((x.group(1), at + x.start(1)))
        at += len(part) + 1
    assert len(seg0) == len(seg)
    return out


# ------------------------------------------------------------------ the uses
def units():
    """[(source, cppflags, cflags)], each different way in which a file is compiled."""
    out = {}
    here = {os.path.relpath(p, ROOT).replace(os.sep, "/") for p in glob.glob(os.path.join(ROOT, "src", "**", "*.cpp"), recursive=True)}
    if here - {u["src"] for u in cppscan.manifest()}:          # the list of the units is older than the source
        subprocess.run([sys.executable, "configure.py"], cwd=ROOT, stdout=subprocess.DEVNULL)
    for u in cppscan.manifest():
        for im in u["images"] or [None]:
            _, prof, fl = cc.settings(u["src"], image=im)
            if u["src"].endswith(".cpp"):
                out.setdefault((u["src"], tuple(fl["cppflags"]), tuple(x for x in fl["cflags"] if x != "-g")), prof)
    return out


NONE = [re.compile(p) for p in (
    r"`(?:const |volatile )*(?:(?:class|struct|union) )?(.+?)(?: (?:const|volatile))*' has no member named `\w+?__o(\d+)'",
    r"`(?:(?:class|struct|union) )?(.+?)' does not have any field named `\w+?__o(\d+)'",
    r"no matching function for call to `(.+)::\w+?__o(\d+) ?\(",
    r"`\w+?__o(?P<n>\d+)' is not a member of type `(?P<c>.+?)'")]
BARE = re.compile(r"`(\w+?)__o(\d+)' undeclared|`this' is unavailable|invalid use of `this'")


def compiled(job):
    """The complaints about one file of the tree: {(number, class)} and the numbers that are no members at all."""
    src, cpp, cflags, d, cc1 = job
    ii = os.path.join(TREE, "out", hashlib.md5(repr(job[:3]).encode()).hexdigest() + ".ii")
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8"}
    try:
        subprocess.run(["wibo", d + "/cpp.exe", "-lang-c++", *cpp, "-DSKIP_ASM", src, ii], cwd=TREE, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=120)
        with open(ii, "rb") as f:
            raw = f.read().decode("utf-8", "replace")
        with open(ii, "wb") as f:                 # as the build does it
            f.write(raw.encode("cp932", "replace"))
        p = subprocess.run(["wibo", cc1, "-quiet", "-fsyntax-only", *cflags, ii, "-o", "/dev/null"], cwd=TREE, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        log = (p.stdout + p.stderr).decode("latin-1")
    except (subprocess.TimeoutExpired, OSError) as e:
        return src, set(), set(), "%s: %s" % (src, e)
    finally:
        if os.path.exists(ii):
            os.remove(ii)
    got, bare = set(), set()
    for ln in log.split("\n"):
        if "__o" not in ln:
            continue
        for r in NONE:
            m = r.search(ln)
            if m:
                c, n = (m.group("c"), m.group("n")) if r.groupindex else m.groups()
                got.add((int(n), re.sub(r"<.*>", "", c).strip()))
                break
        else:
            m = BARE.search(ln)
            if m and m.group(2):
                bare.add(int(m.group(2)))
    return src, got, bare, "" if got or not log.strip() else log[:300]


def is_init(t, a, b):
    """Is the word from a to b an entry of a constructor's list (`: field(0), field2(0)`)?"""
    if not re.match(r"\s*\(", t[b:b + 20]):
        return False
    s = max(t.rfind(c, 0, a) for c in ";{}")
    return bool(re.search(r"\)\s*(?:const\s*)?:(?!:)[^;{}?]*$", t[s + 1:a])) and bool(re.search(r"[:,]\s*$", t[s + 1:a]))


def parked_places(texts):
    """{parked file: (source, start, end)}: the INCLUDE_ASM line that the function stands for."""
    out = {}
    for p in texts:
        if not p.startswith(PARKED):
            continue
        unit, func = p[len(PARKED):-4].split("/", 1) if "/" in p[len(PARKED):] else ("", "")
        src = next((s for s in ("src/%s.cpp" % unit,) if s in texts), None)
        f = re.escape(func)                              # the mangled name, the plain one, or Class_method
        ways = [f, f + r"__\w+"]
        if "_" in func:
            ways.append(r"%s__\d+%s\w*" % tuple(reversed(func.rsplit("_", 1))))
        m = src and next(filter(None, (re.search(r"^[ \t]*INCLUDE_ASM\(\s*%s\s*\)\s*;?" % x, texts[src], re.M) for x in ways)), None)
        if m:
            out[p] = (src, m.start(), m.end())
    return out


def resolve(texts, types, pattern, known=None, say=True):
    """[Use] for every use of a member whose name fits the pattern, and the uses nobody could resolve [(path, pos, name)]."""
    rx = re.compile(r"\b(?:%s)\b" % pattern)
    occ = []                       # [path, pos, name, bare]
    uses, lost, known = [], [], known or {}
    for p, t in texts.items():
        b = blank(t)
        own = {}                   # a parameter or local variable of that name: {name: the pieces of the file with one}
        for m in re.finditer(r"\b(?!return\b|else\b|case\b|delete\b|new\b)[A-Za-z_]\w*[*&]* (%s)\b" % pattern, b):
            if not any(x[0] < m.start(1) < x[1] for x in types.at.get(p, ())):
                own.setdefault(m.group(1), set()).add(b.count("\n}", 0, m.start(1)))
        for m in rx.finditer(b):
            a = m.start()
            if m.group() in own and b.count("\n}", 0, a) in own[m.group()] and not b[max(0, a - 40):a].rstrip().endswith((".", "->", "::")):
                continue
            inner = [x for x in types.at.get(p, ()) if x[0] < a < x[1]]
            if inner:
                k = (p, inner[-1][2])
                d = types.decls[k].get(m.group())
                if d and d.pos == a:
                    continue
            if (p, a) in known:
                uses.append(Use(p, a, m.group(), known[p, a]))
                continue
            before = b[max(0, a - 40):a].rstrip()
            bare = not before.endswith((".", "->", "::")) and not is_init(b, a, m.end())
            occ.append((p, a, m.group(), bare))
    if not occ:
        return sorted(uses), [], {}
    parked = parked_places(texts)
    un = units()
    prof = next(iter(un.values()))
    d = os.path.join(ROOT, "tools", "compilers", prof["path"], "lib", "gcc-lib", "ee", "2.95.3")
    cc1 = d + "/cc1plus.exe"
    shutil.rmtree(TREE, ignore_errors=True)
    os.makedirs(os.path.join(TREE, "out"))
    marks = collections.defaultdict(list)
    for n, o in enumerate(occ):
        marks[o[0]].append(n)
    votes = collections.defaultdict(set)
    jobs = {(s, c, f): (s, c, f, d, cc1) for s, c, f in un}
    extra = {}                     # a source with a parked function in it, under a name of its own
    for p, (src, _, _) in parked.items():
        name = "src/" + re.sub(r"\W", "_", p) + ".cpp"
        extra[name] = p
        for s, c, f in un:         # none: a source that the build does not have yet
            if s == src:
                jobs[name, c, f] = (name, c, f, d, cc1)
                break
    nobody, logs = set(), {}

    def tagged(p, left):
        t, out, at = texts[p], [], 0
        for n in marks[p]:
            if n in left:
                _, a, name, bare = occ[n]
                out += [t[at:a], "this->" if bare and n not in nobody else "", name, "__o%d" % n]
                at = a + len(name)
        return "".join(out) + t[at:]

    def put(p, text):
        q = os.path.join(TREE, p)
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    left, run = set(range(len(occ))), dict(jobs)

    def of(where):
        """The jobs that see one of these files; a header may be seen by all."""
        if any(p.startswith("include/") for p in where):
            return dict(jobs)
        return {k: v for k, v in jobs.items() if k[0] in where or extra.get(k[0]) in where}
    run = of({o[0] for o in occ})
    heads = {p: set(re.findall(r'#include\s+"([^"]+)"', t)) for p, t in texts.items()}
    for turn in range(12):
        for p in texts:
            if not p.startswith(PARKED):
                put(p, tagged(p, left))
        for name, p in extra.items():
            src, a, b = parked[p]
            need = "".join('#include "%s"\n' % h for h in re.findall(r"\b(\w+\.h)\b", " ".join(NOTE.findall(texts[p])))
                           if "include/" + h in texts and h not in heads[src])
            t = texts[src]
            i = [m.end() for m in re.finditer(r'^#include[^\n]*\n', t[:a], re.M)]
            i = i[-1] if i else 0
            put(name, t[:i] + need + t[i:a] + tagged(p, left) + t[b:])
        new = 0
        with cf.ThreadPoolExecutor(int(os.environ.get("MEMBERS_JOBS", "10"))) as ex:
            for src, got, bare, log in ex.map(compiled, run.values()):
                if log:
                    logs[src] = log
                for n, c in got:
                    new += not votes[n]
                    votes[n].add(c)
                nobody |= bare
        left = {n for n in left if not votes[n]}
        if say:
            print("round %d: %d files compiled, %d uses found, %d left" % (turn + 1, len(run), new, len(left)), file=sys.stderr)
        if not left or not new:
            break
        run = of({occ[n][0] for n in left})
    for n, (p, a, name, bare) in enumerate(occ):
        ks = set()
        for c in votes[n]:
            here = extra_src(p, parked)
            if c.endswith("::{anonymous}"):
                o = c[:-len("::{anonymous}")].split("::")[-1]
                ks |= {k for k in types.decls if k[1].startswith(o + "::") and name in types.decls[k]}
            elif c == "{anonymous}":
                ks |= {k for k in types.decls if k[0] == here and k[1].startswith("?") and name in types.decls[k]}
            else:
                k = types.owner(c, name, here) or types.owner(c.split("::")[-1], name, here)
                if k:
                    ks.add(k)
        if len(ks) == 1:
            uses.append(Use(p, a, name, ks.pop()))
        else:
            lost.append((p, a, name, sorted("%s:%s" % k for k in ks) or sorted(votes[n])))
    return sorted(uses), lost, logs


def extra_src(p, parked):
    return parked[p][0] if p in parked else p


def chunks(t):
    """{text of a function or class: [its places]}, cut behind each `}` at the beginning of a line."""
    out, a = collections.defaultdict(list), 0
    for m in re.finditer(r"^\}[^\n]*(?:\n|$)", t, re.M):
        out[t[a:m.end()]].append(a)
        a = m.end()
    out[t[a:]].append(a)
    return out


def carry(old, texts, types):
    """{(path, pos): owner} for the uses in functions and classes that are as they were."""
    otexts, ouses = old[:2]
    by = collections.defaultdict(list)
    for p, a, n, k in ouses:
        by[p].append((a, n, k))
    out = {}
    for p, us in by.items():
        if p not in texts:
            continue
        new = [(0, 0, len(texts[p]))]
        if texts[p] != otexts[p]:
            was, now = chunks(otexts[p]), chunks(texts[p])
            new = [(x, y, len(c)) for c in was if c in now and len(was[c]) == len(now[c]) for x, y in zip(was[c], now[c])]
        pos = [u[0] for u in us]
        for x, y, ln in new:
            for a, n, k in us[bisect.bisect_left(pos, x):bisect.bisect_left(pos, x + ln)]:
                if n in types.decls.get(k, ()):
                    out[p, a - x + y] = k
    return out


def index(fresh=False, renamed=()):
    """(texts, types, uses, lost) for all names field_0x.."""
    texts = load()
    types, known = Types(texts, renamed), {}
    for f in () if fresh else (INDEX, SHARED):
        try:
            with open(f, "rb") as h:
                old = pickle.load(h)
        except (OSError, ValueError, EOFError, pickle.PickleError):
            continue
        if old[0] == texts and old[3:] == (TOOL,) and not (types.renamed and old[2]):
            return texts, types, [Use(*u) for u in old[1]], old[2]
        known = carry(old, texts, types)
        break
    uses, lost, _ = resolve(texts, types, FIELD, known)
    store(texts, uses, lost)
    return texts, types, uses, lost


def store(texts, uses, lost):
    for f in (INDEX, SHARED):
        try:
            with open("%s.%d" % (f, os.getpid()), "wb") as h:
                pickle.dump((texts, [tuple(u) for u in uses], lost, TOOL), h)
            os.replace("%s.%d" % (f, os.getpid()), f)
        except OSError:
            pass


# ------------------------------------------------------------------ what a use says
WORDS = {"if", "while", "for", "switch", "return", "else", "case", "do", "sizeof", "true", "false", "NULL", "this", "float", "int", "u8",
         "u16", "u32", "s32", "s16", "s8", "bool"}
CMP = r"(==|!=|<=|>=|<|>|(?:<<|>>|[-+*/|&^%])?=)"


class View:
    """The text around the uses, and the functions they stand in."""

    def __init__(self, texts, renamed=()):
        self.texts, self.masked, self.spans, self.lines, self.params = texts, {}, {}, {}, None

    @staticmethod
    def head(t):
        """(name, parameters) of the function or class that ends the text."""
        i = t.find("\n{") + 1
        if i > 0:
            sig = t[max(t.rfind(c, 0, i) for c in (";", "}", "\n\n", "\n#")) + 1:i]
            k = sig.find("(")
            m = re.search(r"((?:~?\w+::)*(?:operator\W+|~?\w+))\s*$", sig[:k]) if k > 0 else None
            if m:
                return m.group(1), cppscan.split_params(sig[k + 1:cppscan.closing(sig, k, "(", ")")])
        m = re.search(r"^(?:class|struct|union)[ ]+(\w+)[^;{}\n]*\{", t, re.M)
        return m.group(1) if m else "", []

    def mask(self, p):
        if p not in self.masked:
            self.masked[p] = blank(self.texts[p])
            t = self.masked[p]
            self.lines[p] = [0] + [m.end() for m in re.finditer("\n", t)]
            at = [0] + [m.end() for m in re.finditer(r"^\}[^\n]*(?:\n|$)", t, re.M)]
            self.spans[p] = [(a, b) + self.head(t[a:b]) for a, b in zip(at, at[1:] + [len(t)])]
        return self.masked[p]

    def line(self, p, a):
        self.mask(p)
        return bisect.bisect_right(self.lines[p], a)

    def func(self, p, a):
        """(first, last, name, parameters) of the function around a place."""
        self.mask(p)
        return self.spans[p][bisect.bisect_right(self.spans[p], a, key=lambda x: x[0]) - 1]

    def name(self, p, a):
        return self.func(p, a)[2] or os.path.basename(p)

    def statement(self, p, a, name):
        """(the text in front of the use, behind it) up to the borders of the statement."""
        t = self.mask(p)
        b = max(t.rfind(c, 0, a) for c in ";{}") + 1
        ends = [i for i in (t.find(c, a) for c in ";{}") if i >= 0]
        return " ".join(t[b:a].split()), " ".join(t[a + len(name):min(ends or [len(t)])].split())

    def parameter(self, func, k):
        """What the function calls its parameter number k."""
        if self.params is None:
            self.params = collections.defaultdict(collections.Counter)
            for p in self.texts:
                self.mask(p)
                for _, _, name, params in self.spans[p]:
                    for i, y in enumerate(params):
                        y = re.search(r"[\w\]>*&]\s*[ *&](\w+)\s*(?:=.*)?$", y)
                        if y:
                            self.params[name.split("::")[-1], i][y.group(1)] += 1
        c = self.params[func, k]
        return c.most_common(1)[0][0] if c else None


def receiver(pre):
    """Where the expression begins whose member is used: `a = b->c[i].` -> the place of b."""
    i = len(pre)
    if not pre.endswith((".", "->", "::")):
        return i
    while i:
        if pre[i - 1] in ")]":
            d, i = 1, i - 1
            while i and d:
                i -= 1
                d += (pre[i] in ")]") - (pre[i] in "([")
        elif pre[i - 1] == "." or pre[:i].endswith(("->", "::")):
            i -= 1 + (pre[i - 1] != ".")
        elif re.match(r"\w", pre[i - 1]) and not re.match(r"[\w(]", pre[i:i + 1]) or re.match(r"\w\w", pre[i - 1:i + 1]):
            i -= 1
        elif re.match(r"\w", pre[i - 1]) and pre[i:i + 1] == "(" and not re.search(r"\b(?:return|if|while)$", pre[:i]):
            i -= 1
        else:
            break
    return i


def look(view, u):
    """(kind, the statement around the use, names it meets) of one use. kind: W written, C compared, A argument, & address, R read"""
    pre, post = view.statement(u.path, u.pos, u.name)
    front = pre[:receiver(pre)]
    met, kind = [], "R"
    m = re.match(r"((?:\[[^\]]*\]|\.\w+|->\w+)*)\s*" + CMP + r"\s*(.*)", post)
    inc = re.match(r"(?:\[[^\]]*\])?\s*(\+\+|--)", post) or re.search(r"(\+\+|--)$", front)

    def names(s):
        """The members, variables and constants at the top of an expression."""
        s = re.sub(r"\[[^\]]*\]", "", s)
        return [w for w in re.findall(r"\b([A-Za-z_]\w*)\b(?!\s*(?:->|\.\w|::))", s) if w not in WORDS and not re.fullmatch(FIELD, w)]
    if inc:
        kind = "W"
    elif m and m.group(2).endswith("=") and m.group(2) not in ("==", "!=", "<=", ">="):
        kind = "W"
        met = names(m.group(3))
    elif m:
        kind = "C"
        met = names(re.split(r"&&|\|\||\?", m.group(3))[0])
    else:
        b = re.search(r"([^=!<>()&|]+?)\s*(==|!=|<=|>=|<|>)\s*[(\-!*&]*$", front)
        w = re.search(r"([\w.>\[\]-]+)\s*(=)\s*(?:\([\w *]+\))?[-!*&(]*$", front)
        if b:
            kind = "C"
            met = names(b.group(1))
        elif w and not re.search(r"[=!<>]=$", front):
            met = names(w.group(1))
    if kind == "R" and re.match(r"(?:\[[^\]]*\])?\s*(?:[,)]|$)", post):
        d, k, i = 0, 0, len(front) - 1
        while i >= 0:                                    # the call that it is an argument of
            c = front[i]
            if c in ")]":
                d += 1
            elif c in "([":
                if d == 0:
                    break
                d -= 1
            elif c == "," and d == 0:
                k += 1
            i -= 1
        f = re.search(r"(\w+)\s*$", front[:i]) if i >= 0 and front[i] == "(" else None
        if f and f.group(1) not in WORDS:
            own = re.fullmatch(r"\s*(?:\([\w *]+\))?[*&]?\s*", re.split(r"[,(]", front)[-1])
            kind = "A"
            met = ["%s(%s)" % (f.group(1), view.parameter(f.group(1), k) or k)] if own else met
    if kind == "R" and front.endswith("&"):
        kind = "&"
    return kind, (front, "->", post), met


def crop(s, n=80, end=False):
    return s if len(s) <= n else "..." + s[-n:] if end else s[:n] + "..."


def table(view, types, us):
    """Lines about the members of one class, the most used first."""
    by = collections.defaultdict(list)
    for u in us:
        by[u.name].append(u)
    for name, xs in sorted(by.items(), key=lambda x: -len(x[1])):
        kinds, met = collections.Counter(), collections.Counter()
        for u in xs:
            k, _, m = look(view, u)
            kinds[k] += 1
            met.update(m)
        fs = collections.Counter(view.name(u.path, u.pos) for u in xs)
        d = types.decls[xs[0].owner][name]
        yield "%5d %-22s %-34s %-22s %3d functions: %s%s" % (
            len(xs), name, crop(d.stmt.replace(name, "_"), 32), " ".join("%s%d" % x for x in kinds.most_common()), len(fs),
            ", ".join(x for x, _ in fs.most_common(3)), "  | " + " ".join("%s:%d" % x for x in met.most_common(5)) if met else "")


def evidence(view, types, xs, limit):
    u = xs[0]
    d = types.decls[u.owner][u.name]
    line = view.line(d.path, d.pos)
    text = view.texts[d.path].split("\n")
    print("%s:%d  %s, %d uses" % (d.path, line, u.owner[1], len(xs)))
    for i in range(max(0, line - 3), min(len(text), line + 2)):
        print("  %s %s" % (">" if i == line - 1 else " ", text[i].strip()))
    met, fs, seen = collections.Counter(), collections.Counter(), {}
    for x in xs:
        k, (front, _, post), m = look(view, x)
        met.update(m)
        f = view.name(x.path, x.pos)
        fs[f] += 1
        s = "%s %s_%s" % (k, crop(front, 90, True), crop(post, 110))
        seen.setdefault((k, s), []).append(f)
    if met:
        print("meets: " + "  ".join("%s:%d" % x for x in met.most_common(24)))
    print("in %d functions: %s" % (len(fs), "  ".join("%s:%d" % x for x in fs.most_common(24))))
    share = {"W": 0.45, "C": 0.7, "A": 0.85, "&": 0.9, "R": 1.0}
    n, order = 0, sorted(seen.items(), key=lambda x: ("WCA&R".index(x[0][0]), -len(x[1])))
    for (k, s), f in order:
        if n >= limit * share[k]:
            continue
        n += 1
        c = collections.Counter(f)
        print("%4d %s   [%s%s]" % (len(f), s, ", ".join(list(c)[:3]), " +%d" % (len(c) - 3) if len(c) > 3 else ""))
    if n < len(order):
        print("     ... %d more forms (-n)" % (len(order) - n))


# ------------------------------------------------------------------ renaming
def find(types, cls):
    ks = types.keys(cls)
    if len(ks) != 1:
        sys.exit("members.py: %s %s" % (cls, "stands in several files, write FILE:CLASS: " + " ".join(sorted("%s:%s" % k for k in ks))
                                        if ks else "is no class of the source"))
    return ks[0]


def rename(texts, types, uses, lost, jobs, say, done, dry):
    """jobs: [(class, old, new)], say: {(class, new): what it is}. Changes the files; the index goes with them."""
    todo, bad, tells = {}, [], {}
    for cls, old, new in dict.fromkeys(jobs):
        k = find(types, cls)
        if old not in types.decls[k]:
            if (k, old) in types.renamed:
                todo[k, old] = new
            elif not done:
                bad.append("%s has no member %s" % (cls, old))
            continue
        if not re.fullmatch(r"[A-Za-z_]\w*", new):
            bad.append("%s is no name" % new)
        for f in types.family(k):
            if new in types.decls[f] and (f != k or old != new):
                bad.append("%s: %s has a member %s already" % (cls, f[1], new))
        if any(re.search(r"^[ \t]*#[ \t]*define[ \t]+%s\b" % new, t, re.M) for t in texts.values()):
            bad.append("%s is a macro" % new)
        if (k, old) in todo or (k, new) in {(a, n) for (a, o), n in todo.items() if (a, o) not in types.renamed}:
            bad.append("%s: %s or %s stands twice in the list" % (cls, old, new))
        todo[k, old] = new
        tells[types.decls[k][old].path, types.decls[k][old].pos] = say.get((cls, new), "")
    if bad:
        sys.exit("members.py: nothing changed\n  " + "\n  ".join(bad))
    named = {old for (k, old) in todo if not re.fullmatch(FIELD, old) and old in types.decls[k]}
    if named:
        more, gone, _ = resolve(texts, types, "|".join(sorted(named)))
        uses, lost = sorted(set(uses) | set(more)), lost + gone
    view, edits, notes = View(texts), collections.defaultdict(dict), []
    hits = [u for u in uses if (u.owner, u.name) in todo]
    for u in hits:
        new, t = todo[u.owner, u.name], view.mask(u.path)
        word = new
        if not t[max(0, u.pos - 40):u.pos].rstrip().endswith((".", "->", "::")) and not is_init(t, u.pos, u.pos + len(u.name)):
            f = view.func(u.path, u.pos)
            if re.search(r"(?<![\w.:>])%s\b" % new, t[f[0]:f[1]]):
                word = "this->" + new
        edits[u.path][u.pos] = (u.name, word)
    for (k, old), new in todo.items():
        d = types.decls[k].get(old)
        if not d:
            continue
        edits[d.path][d.pos] = (old, new)
    comments(view, types, uses, todo, edits, notes)
    for (k, old), new in todo.items():
        n = [u for u in hits if (u.owner, u.name) == (k, old)]
        if n or old in types.decls[k]:
            print("%s %s -> %s: %d uses in %d files" % (k[1], old, new, len(n), len({u.path for u in n})))
    olds, gone = {old for _, old in todo}, collections.Counter()
    for p, a, name, w in lost:
        if name in olds and not (w and not any("%s:%s" % k in w or k[1] in w for k, o in todo if o == name)):
            if not p.endswith(".c"):                       # a file in C has none of these classes
                gone[p, name] += 1
    for (p, n), c in sorted(gone.items()):
        notes.append("%s: %s, %d times in code that is not compiled" % (p, n, c))
    for x in sorted(notes):
        print("  LOOK " + x)
    if dry:
        return
    for p in edits:
        with open(os.path.join(ROOT, p), encoding="utf-8", newline="") as f:
            if f.read() != texts[p]:
                sys.exit("members.py: nothing changed: %s was edited while this ran; run it again" % p)
    texts, moved = dict(texts), {}
    now = load()
    newer = sorted(p for p in edits if now.get(p) != texts[p])
    if newer:
        sys.exit("members.py: nothing changed, somebody has just written %s; run it again" % ", ".join(newer))
    for p, es in edits.items():
        t, out, at, shift = texts[p], [], 0, []
        for a, (old, new) in sorted(es.items()):
            assert t.startswith(old, a), (p, a, old)
            out += [t[at:a], new]
            at, end = a + len(old), t.find("\n", a)
            shift.append((a, len(new) - len(old)))
            pad = re.match(r"[^\n]*?;( +)/\*", t[at:end]) if p.startswith("include/") or t[a - 1] in " *" else None
            if pad and re.match(r"\s*[\w<>:*, ]+[ *]$", t[t.rfind("\n", 0, a) + 1:a]) and not re.search(r"[=(]", t[at:at + pad.start(1)]):
                n = max(1, len(pad.group(1)) - len(new) + len(old))         # the comment stays in its column
                out += [t[at:at + pad.start(1)], " " * n]
                shift.append((at + pad.start(1), n - len(pad.group(1))))
                at += pad.end(1)
            tell = tells.get((p, a)) and re.compile(r"([^\n]*?/\* 0x[0-9A-Fa-f]+)[^\n]*?( \*/)").match(t, at)
            if tell and tell.end() < (end if end > 0 else len(t)) + 1:
                out += [t[at:tell.end(1)], ": ", tells[p, a]]
                shift.append((tell.end(1), 2 + len(tells[p, a]) - (tell.start(2) - tell.end(1))))
                at = tell.start(2)
        texts[p] = "".join(out) + t[at:]
        moved[p] = shift
        with open(os.path.join(ROOT, p), "w", encoding="utf-8", newline="") as f:
            f.write(texts[p])

    def place(p, a):
        return a + sum(d for x, d in moved.get(p, ()) if x < a)
    keep = [Use(u.path, place(u.path, u.pos), u.name, u.owner) for u in uses if (u.owner, u.name) not in todo and re.fullmatch(FIELD, u.name)]
    store(texts, keep, [(p, place(p, a), n, w) for p, a, n, w in lost if re.fullmatch(FIELD, n)])
    print("%d files changed; now tools/verify.sh" % len(edits))


def comments(view, types, uses, todo, edits, notes):
    """The same names in comments."""
    olds = collections.defaultdict(list)
    for (k, old), new in todo.items():
        olds[old].append((k, new))
    rx = re.compile(r"(?:\b(\w+)::)?\b(%s)\b" % "|".join(map(re.escape, olds)))
    by = collections.defaultdict(list)
    for u in uses:
        if u.name in olds:
            by[u.path, u.name].append((u.pos, u.owner))
    for p, t in view.texts.items():
        if not rx.search(t):
            continue
        ends = [0] + [m.end() for m in re.finditer(r"^\}[^\n]*(?:\n|$)", t, re.M)] + [len(t) + 1]
        for c in NOTE.finditer(t):
            if c.group()[0] != "/":
                continue
            for m in rx.finditer(c.group()):
                name, a = m.group(2), c.start() + m.start(2)
                if m.group(1):
                    k = types.owner(m.group(1), name, p)
                    ks = {k} if k else set()
                else:
                    inner = [x[2] for x in types.at.get(p, ()) if x[0] < a < x[1]]
                    k = types.owner(inner[-1], name, p) if inner else None
                    i = bisect.bisect_right(ends, a)
                    us = by[p, name]
                    ks = {k} if k else {o for x, o in us if ends[i - 1] <= x < ends[i]} or {o for _, o in us}
                new = [n for o, n in olds[name] if o in ks]
                if len(ks) == 1 and new:
                    edits[p][a] = (name, new[0])
                elif new or not ks:
                    notes.append("%s:%d: the comment names %s" % (p, view.line(p, a), name))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="*")
    ap.add_argument("--top", action="store_true")
    ap.add_argument("--index", action="store_true")
    ap.add_argument("--lost", action="store_true", help="the uses whose class is not known")
    ap.add_argument("--rename", action="store_true")
    ap.add_argument("-f", dest="list")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--done", action="store_true")
    ap.add_argument("-n", type=int, default=40)
    a = ap.parse_args()
    if not (a.what or a.top or a.index or a.lost or a.list):
        ap.error("say what: --help")
    jobs, say = [], {}
    if a.rename:
        for x in a.what:
            m = re.fullmatch(r"(.+)\.(\w+)=(\w+)", x)
            jobs.append(m.groups() if m else sys.exit("members.py: write CLASS.OLD=NEW, not " + x))
        if a.list:
            with open(a.list, encoding="utf-8") as f:
                rows = [ln.partition("#")[::2] for ln in f]
            for r, note in ((r.split(), " ".join(n.split())) for r, n in rows):
                if len(r) not in (0, 3):
                    sys.exit("members.py: write CLASS OLD NEW, not " + " ".join(r))
                if r:
                    jobs.append(tuple(r))
                    say[r[0], r[2]] = note
    texts, types, uses, lost = index(a.index, jobs if a.done else ())
    if jobs:
        return rename(texts, types, uses, lost, jobs, say, a.done, a.dry)
    view = View(texts)
    if a.lost:
        for p, x, n, w in lost:
            print("%s:%d %s %s" % (p, view.line(p, x), n, " ".join(w)))
    if a.top or a.index:
        c = collections.Counter(u.owner for u in uses)
        print("%d uses of %d members without a name in %d classes; %d uses of an unknown class (--lost)" % (
            len(uses), len({(u.owner, u.name) for u in uses}), len(c), len(lost)))
        for k, n in c.most_common(a.n if a.top else 0):
            print("%6d %4d members  %s:%s" % (n, len({u.name for u in uses if u.owner == k}), *k))
    for w in a.what:
        cls, _, mem = w.rpartition(".") if re.search(r"\.\w+$", w) and not w.endswith((".h", ".cpp")) else (w, "", "")
        k = find(types, cls)
        us = [u for u in uses if u.owner == k]
        if not mem:
            print("%s:%s  %d uses. W written, C compared, A argument, & address, R read; behind | what they meet" % (*k, len(us)))
            for ln in list(table(view, types, us))[:a.n]:
                print(ln)
            continue
        o = types.owner(cls, mem, k[0]) or sys.exit("members.py: %s has no member %s" % (cls, mem))
        if not re.fullmatch(FIELD, mem):
            uses2, _, _ = resolve(texts, types, re.escape(mem))
        else:
            uses2 = uses
        xs = [u for u in uses2 if u.owner == o and u.name == mem]
        if xs:
            evidence(view, types, xs, a.n)
        else:
            print("%s: no use" % w)


if __name__ == "__main__":
    import cap
    cap.limit('members')
    sys.exit(main())
