#!/usr/bin/env python3
"""Which compiler, which flags? Compiles a directory of small samples with every candidate and
ranks them by how much of the original comes out.

    tools/dk.sh python3 tools/bakeoff.py DIR --profile ee-gcc2.95.3-114,ee-gcc2.95.3-136 --flags "-Os -G0" --flags "-O2 -G0"
    tools/dk.sh python3 tools/bakeoff.py DIR --profile all --grid "-O2|-O1" --grid "|-fno-strict-aliasing"
    tools/dk.sh python3 tools/bakeoff.py DIR --profile a,b --tell 1,4      # what separates rows 1 and 4

DIR holds sources; each names its functions in comment lines `//@ FUNC [FUNC...]` (a FUNC as in
tools/try.py -f; in a .s file the line may also start with `/*@`).
--profile  ids of config/compiler.json, or all (those that can run here)

--flags    one flag set in place of the profile's cflags (repeatable; none = the profile's own)
--grid     alternatives separated by | ; every combination of the --grid options is one flag set
--flag-file F  one flag set per line       --add "..."  added to every set     --json

Table: rank, functions that match, mean score, samples that do not compile (a function of such a
sample scores 0), profile, flags; best first. Candidates with the same result for every function
are put on one row (`= ...`): no sample tells them apart yet, write one that does. Below it: the
functions on which the two best rows (or the --tell rows) differ. Objects are cached, so adding a
sample or a flag set only compiles what is new.
"""
import argparse
import concurrent.futures as cf
import importlib
import itertools
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cc  # noqa: E402
import store  # noqa: E402

try_ = importlib.import_module("try")


def samples(d):
    out = {}
    for f in sorted(os.listdir(d)):
        p = os.path.join(d, f)
        if os.path.isfile(p) and f.endswith((".c", ".cpp", ".cc", ".C", ".s")):
            with open(p, encoding="utf-8") as fh:
                fn = [x for m in re.finditer(r"(?m)^\s*(?://|/\*)@\s*([^\n]*)", fh.read())
                      for x in m[1].replace("*/", " ").split()]
            if fn:
                out[p] = fn
    return out


def run(todo):
    """One sample with one candidate -> {function: (match, score, class, detail)} or an error text."""
    p, fn, prof, flags, add = todo
    try:
        res = {}
        _, rs, _, errs = try_.evaluate(p, fn, profile=prof, flags=flags, add=add)
        res.update({r.name: (r.match, r.score, r.cls, r.detail) for r in rs})
        for e in errs:
            res[e.split(" ")[0].rstrip(":")] = (False, 0.0, "missing", e)
        return res
    except cc.CompileError as e:
        return str(e)


def table(d, profiles, flagsets, add="", jobs=None):
    """-> (samples, rows [{profile, flags, matches, mean, errors, results}] best first)."""
    smp = samples(d)
    cand = list(itertools.product(profiles, flagsets))
    todo = [(p, fn, prof, fl, add) for prof, fl in cand for p, fn in smp.items()]
    with cf.ProcessPoolExecutor(jobs or min(12, os.cpu_count() or 1)) as ex:
        got = list(ex.map(run, todo, chunksize=4))
    rows = []
    for k, (prof, fl) in enumerate(cand):
        res, errs = {}, {}
        for (p, fn, *_), g in zip(todo[k * len(smp):], got[k * len(smp):(k + 1) * len(smp)]):
            b = os.path.basename(p)
            if isinstance(g, str):
                errs[b] = g
                g = {f: (False, 0.0, "error", "") for f in fn}
            res.update({(b, f): v for f, v in g.items()})
        rows.append(dict(profile=prof, flags=fl, errors=errs, results=res, matches=sum(v[0] for v in res.values()),
                         mean=sum(v[1] for v in res.values()) / max(1, len(res)), same=[]))
    rows.sort(key=lambda r: (-r["matches"], -r["mean"]))
    out = []
    for r in rows:
        twin = next((o for o in out if o["results"] == r["results"] and len(o["errors"]) == len(r["errors"])), None)
        if twin:
            twin["same"].append(r)
        else:
            out.append(r)
    return smp, out


def main():
    store.SHARE = False
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--profile", default="all")
    ap.add_argument("--flags", action="append")
    ap.add_argument("--grid", action="append")
    ap.add_argument("--flag-file")
    ap.add_argument("--add", default="")
    ap.add_argument("--tell", default="1,2")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("-j", "--jobs", type=int)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(cc.glue(sys.argv[1:]))
    profs = cc.config()["profiles"]
    if a.profile == "all":
        ids = [k for k, p in profs.items() if not cc.missing(p) and k != "selftest"]
    else:
        ids = a.profile.split(",")
        for k in ids:
            if k not in profs or cc.missing(profs[k]):
                sys.exit("bakeoff.py: %s: %s" % (k, cc.missing(profs[k]) if k in profs else "no such profile"))
    if not ids:
        sys.exit("bakeoff.py: no compiler of config/compiler.json is installed")
    sets = list(a.flags or [])
    if a.grid:
        sets += [" ".join(" ".join(c).split()) for c in itertools.product(*[g.split("|") for g in a.grid])]
    if a.flag_file:
        with open(a.flag_file, encoding="utf-8") as f:
            sets += [x.strip() for x in f if x.strip() and x[0] != "#"]
    smp, rows = table(a.dir, ids, sets or [None], a.add, a.jobs)
    if not smp:
        sys.exit("bakeoff.py: no source with a //@ line in %s" % a.dir)
    if a.json:
        for r in rows:
            r["results"] = {"%s %s" % k: v for k, v in r["results"].items()}
            r["same"] = [(s["profile"], s["flags"]) for s in r["same"]]
        print(json.dumps(rows, indent=1))
        return 0
    n = max(len(r["results"]) for r in rows)
    fl = lambda r: "(profile's own)" if r["flags"] is None else r["flags"] or "(none)"
    print("%d samples, %d functions, %d candidates" % (len(smp), n, sum(1 + len(r["same"]) for r in rows)))
    print("rank  match   mean  errors  profile / flags")
    for k, r in enumerate(rows[:a.top], 1):
        print("%4d  %2d/%-2d %6.2f%%  %4d   %s  %s" % (k, r["matches"], n, r["mean"], len(r["errors"]), r["profile"], fl(r)))
        for s in r["same"][:6]:
            print("%31s = %s  %s" % ("", s["profile"], fl(s)))
        if len(r["same"]) > 6:
            print("%31s = %d more" % ("", len(r["same"]) - 6))
        if r["errors"] and k <= 3:
            b, e = next(iter(r["errors"].items()))
            print("%31s ! %s: %s" % ("", b, " / ".join(e.split("\n")[:2])[:120]))
    x, y = [int(v) - 1 for v in a.tell.split(",")]
    if max(x, y) < len(rows):
        print("told apart by (row %d / row %d):" % (x + 1, y + 1))
        ra, rb = rows[x]["results"], rows[y]["results"]
        tx = lambda v: "MATCH" if v and v[0] else "%.1f%% [%s]" % (v[1], v[2]) if v else "-"
        for key in sorted(set(ra) | set(rb)):
            if ra.get(key) != rb.get(key):
                print("  %-20s %-32s %s / %s" % (key[0], key[1], tx(ra.get(key)), tx(rb.get(key))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
