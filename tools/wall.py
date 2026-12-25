#!/usr/bin/env python3
"""The class of a miss: what to work on first. Used by tools/try.py; no command of its own.

classify(orig, comp, rows, orefs, crefs) looks for the differences in this order and gives the
first one it finds, because a later class cannot be judged while an earlier one differs:

  referent  a wrong callee, global or constant: the source names something else. Also when every
            operation and register is right and only an immediate differs (member offset, constant).
  calls     other callees are called, or the same ones in another order.
  flow      other branches: their number, kind, or the block they go to.
  code      instructions added or missing, with the same calls and the same flow.
  regs      the same operations in the same order, other registers (or stack slots).
  order     the same operations in another order.
"""
import collections

CLASSES = ["referent", "calls", "flow", "code", "regs", "order"]
SHIFTS = {0x00, 0x02, 0x03, 0x38, 0x3A, 0x3B, 0x3C, 0x3E, 0x3F}
SP = 29


def split(w):
    """(operation, register fields, immediate fields) of one R5900 instruction word."""
    op = w >> 26
    if op == 0:
        f = w & 0x3F
        regs, imm = (0x001FF800, 0x7C0) if f in SHIFTS else (0x03FFF800, 0)
        if f in (8, 9, 0x0C, 0x0D, 0x0F):
            regs = 0x03FFF800
        if f in (0x0C, 0x0D):
            regs, imm = 0, 0x03FFFFC0
    elif op == 1:
        regs, imm = 0x03E00000, 0xFFFF
    elif op in (2, 3):
        regs, imm = 0, 0x03FFFFFF
    elif op == 0x11:
        fmt = (w >> 21) & 31
        regs, imm = (0, 0xFFFF) if fmt == 8 else (0x001FFFC0, 0) if fmt >= 16 else (0x001FF800, 0)
    elif op == 0x10:
        regs, imm = (0, 0xFFFF) if (w >> 21) & 31 == 8 else (0x001FF800, 0)
    elif op == 0x12:
        fmt = (w >> 21) & 31
        regs, imm = (0, 0xFFFF) if fmt == 8 else (0x001FFFC0 if (w & 0x3F) < 0x3C else 0x001FF800, 0) \
            if fmt >= 16 else (0x001FF800, 0)
    elif op == 0x1C:
        f = w & 0x3F
        regs, imm = (0x001FF800, 0x7C0) if f in (0x34, 0x36, 0x37, 0x3C, 0x3E, 0x3F) else (0x03FFF800, 0)
    else:
        regs, imm = 0x03FF0000, 0xFFFF
    return w & ~(regs | imm) & 0xFFFFFFFF, w & regs, w & imm


def branch(w):
    """'b' | 'cond' | 'likely' for a PC-relative branch, else None."""
    op = w >> 26
    if op == 4 and not (w >> 16) & 0x3FF:
        return "b"
    if op in (4, 5, 6, 7):
        return "cond"
    if op in (0x14, 0x15, 0x16, 0x17):
        return "likely"
    if op == 1 and ((w >> 16) & 31) & 0x0C == 0:
        return "likely" if (w >> 17) & 1 else "cond"
    if op in (0x10, 0x11, 0x12) and (w >> 21) & 31 == 8:
        return "likely" if (w >> 17) & 1 else "cond"
    return None


def target(w, i):
    d = w & 0xFFFF
    return i + 1 + (d - 0x10000 if d & 0x8000 else d)


def is_call(w):
    return w >> 26 == 3 or (w >> 26 == 0 and w & 0x3F == 9)


def flow(ws):
    """[(kind of transfer, number of the block it goes to)] in code order, and the block count."""
    lead = {0}
    for i, w in enumerate(ws):
        if branch(w):
            lead.update((target(w, i), i + 2))
        elif w >> 26 == 2 or w & 0xFC00003F == 8:
            lead.add(i + 2)
    lead = sorted(x for x in lead if 0 <= x < len(ws))
    num = {x: n for n, x in enumerate(lead)}
    out = []
    for i, w in enumerate(ws):
        if branch(w):
            out.append((split(w)[0], num.get(target(w, i), -1)))
        elif w >> 26 == 2:
            out.append(("j", None))
        elif w & 0xFC00003F == 8:
            out.append(("return" if (w >> 21) & 31 == 31 else "jr", None))
    return out, len(lead)


def count_diff(a, b, name=str, limit=4):
    """'+x -y' text: what b has more and less than a (Counters)."""
    more, less = b - a, a - b
    s = ["+%s%s" % (name(k), "" if n == 1 else " x%d" % n) for k, n in more.most_common(limit)]
    s += ["-%s%s" % (name(k), "" if n == 1 else " x%d" % n) for k, n in less.most_common(limit)]
    rest = max(0, len(more) - limit) + max(0, len(less) - limit)
    return " ".join(s) + (" ..." if rest else "")


def classify(orig, comp, rows, orefs, crefs, opname):
    """orig / comp: words; rows: [(i, j, ok, why)] of objcmp.compare; orefs / crefs: {index:
    (kind, printable target)}; opname: word -> mnemonic. -> (class, detail) or (None, '')."""
    if all(r[2] for r in rows):
        return None, ""
    so, sc = [split(w) for w in orig], [split(w) for w in comp]
    oo, oc = [s[0] for s in so], [s[0] for s in sc]

    # the same operation refers to something else, and that something is not merely elsewhere
    wrong = [(i, j) for i, j, ok, why in rows if why == "target"]
    ho = collections.Counter(t for k, t in orefs.values())
    hc = collections.Counter(t for k, t in crefs.values())
    swapped = oo == oc and ho == hc and len(wrong) > 1       # the same references, exchanged
    real = [(i, j) for i, j in wrong if (i not in orefs or j not in crefs)
            or (oo == oc and not swapped) or (not hc[orefs[i][1]] and not ho[crefs[j][1]])]
    if real:
        i, j = real[0]
        return "referent", "+0x%X: %s, the original has %s%s" % (
            4 * j, crefs.get(j, ("", "a plain number"))[1], orefs.get(i, ("", "a plain number"))[1],
            " (%d such places)" % len(real) if len(real) > 1 else "")
    if oo == oc and not wrong and [s[1] for s in so] == [s[1] for s in sc]:
        bad = [(i, j) for i, j, ok, why in rows if not ok]
        if not any(branch(orig[i]) for i, j in bad):
            i, j = bad[0]
            if all((orig[i] >> 21) & 31 == SP and orig[i] >> 26 not in (0, 1, 2, 3, 0x1C) for i, j in bad):
                return "regs", "only stack offsets differ, %d places (frame layout)" % len(bad)
            return "referent", "+0x%X: %s immediate 0x%X, the original has 0x%X: a member offset or constant%s" % (
                4 * j, opname(comp[j]), sc[j][2], so[i][2], " (%d such places)" % len(bad) if len(bad) > 1 else "")

    def callees(ws, refs):
        return [refs[i][1] if i in refs else opname(w) for i, w in enumerate(ws) if is_call(w)]
    a, b = callees(orig, orefs), callees(comp, crefs)
    if a != b:
        ca, cb = collections.Counter(a), collections.Counter(b)
        if ca != cb:
            return "calls", count_diff(ca, cb)
        k = next(n for n in range(len(a)) if a[n] != b[n])
        return "calls", "same callees, other order: call %d is %s, the original has %s" % (k + 1, b[k], a[k])
    (fa, na), (fb, nb) = flow(orig), flow(comp)
    if (fa, na) != (fb, nb):        # the same numbers with another count: a target moved to a place that was no start of a block
        nm = lambda k: k if isinstance(k, str) else opname(k)
        d = count_diff(collections.Counter(k for k, _ in fa), collections.Counter(k for k, _ in fb), nm)
        if fa == fb:
            d = "a transfer to another place"
        elif not d:
            k = next(n for n in range(len(fa)) if fa[n] != fb[n])
            d = "transfer %d: %s to block %s, the original %s to block %s" % (
                k + 1, nm(fb[k][0]), fb[k][1], nm(fa[k][0]), fa[k][1])
        return "flow", "%s; %d blocks, the original %d" % (d, nb, na)
    ca, cb = collections.Counter(oo), collections.Counter(oc)
    if ca != cb:
        return "code", count_diff(ca, cb, opname)
    bad = sum(1 for r in rows if not r[2])
    if swapped:
        return "order", "the same references, exchanged at %d places" % len(wrong)
    if oo == oc:
        return "regs", "same operations, other registers at %d places" % bad
    return "order", "same operations, other order at %d places%s" % (
        bad, "" if collections.Counter(x[:2] for x in so) == collections.Counter(x[:2] for x in sc)
        else ", also other registers")
