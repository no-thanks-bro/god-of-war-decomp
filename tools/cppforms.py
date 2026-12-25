#!/usr/bin/env python3
"""A C++ function as a tree, and small steps that write the same function in another way: the library
under tools/permute.py. No command of its own.

Function(text, context)   parses one definition; .text() writes it again. What the parser does not
                          know (a macro block, `new`, a declaration in a condition) stays as it is
                          and nothing is moved over it.
STEPS                     {name: function(tree, random) -> what was done, or None when it found no place}
ODD                       the same for steps that no programmer would take

A step keeps the meaning as far as the text shows it: two statements change places only when neither
writes what the other reads or writes. Two pointers with different names count as different objects
unless the same member is used through both. A result has to be read before it is used.
"""
import re

TOKEN = re.compile(r"""(?P<c>//[^\n]*|/\*.*?\*/)|(?P<pp>(?m:^)[ \t]*\#(?:\\\n|[^\n])*)|(?P<ws>\s+)
 |(?P<n>(?:0[xX][0-9a-fA-F]+|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?)[a-zA-Z]*)|(?P<i>[A-Za-z_]\w*)
 |(?P<s>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
 |(?P<o><<=|>>=|->\*|\.\.\.|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|::|[-+*/%&|^~!<>=?:;,.(){}\[\]])""", re.S | re.X)
BASIC = set("void bool char short int long float double signed unsigned u8 s8 u16 s16 u32 s32 u64 s64 f32 f64 BOOL".split())
QUAL = set("const volatile static register struct class enum union extern".split())
WORDS = set("if else for while do switch case default return break continue goto new delete sizeof this true false throw try catch asm".split())
PREC = {"*": 13, "/": 13, "%": 13, "+": 12, "-": 12, "<<": 11, ">>": 11, "<": 10, ">": 10, "<=": 10, ">=": 10,
        "==": 9, "!=": 9, "&": 8, "^": 7, "|": 6, "&&": 5, "||": 4}
ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="}
FLIP = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
NOT = {"<": ">=", ">": "<=", "<=": ">", ">=": "<", "==": "!=", "!=": "=="}
INTS = ["int", "u32", "s16", "u16", "u8", "s8", "s32"]
PURE = {"fabsf", "sqrtf", "sinf", "cosf", "RAD", "IS_SCREEN_PARTS", "STA_CK"}


class No(Exception):
    pass


class N:
    __slots__ = ("k", "v", "c", "com")

    def __init__(self, k, v=None, c=(), com=""):
        self.k, self.v, self.c, self.com = k, v, list(c), com

    def copy(self):
        return N(self.k, self.v, [x.copy() for x in self.c], self.com)

    def __reduce__(self):
        return N, (self.k, self.v, self.c, self.com)

    def put(self, o):
        self.k, self.v, self.c = o.k, o.v, o.c

    def walk(self):
        yield self
        for x in self.c:
            yield from x.walk()


def ident(n):
    return N("id", n)


def tokens(text):
    out, com, k = [], [], 0
    while k < len(text):
        m = TOKEN.match(text, k)
        if not m:
            raise No("character %r" % text[k])
        k = m.end()
        if m.lastgroup == "ws":
            continue
        if m.lastgroup == "c":
            com.append(m[0])
            continue
        out.append((m.lastgroup, m[0], "\n".join(com), m.start(), k))
        com = []
    return out


# ------------------------------------------------------------------ parser
class Parser:
    def __init__(self, text, types):
        self.text, self.types, self.t, self.p = text, types, tokens(text), 0

    def at(self, k=0):
        return self.t[self.p + k][1] if self.p + k < len(self.t) else ""

    def kind(self, k=0):
        return self.t[self.p + k][0] if self.p + k < len(self.t) else ""

    def take(self, want=None):
        x = self.at()
        if not x or (want is not None and x != want):
            raise No("%r instead of %r" % (x, want))
        self.p += 1
        return x

    def type(self):
        """The text of a type at this place, or None (nothing is taken)."""
        start, words, named = self.p, [], False
        while self.kind() == "i":
            w = self.at()
            if w in QUAL:
                words.append(w)
            elif w in BASIC and (not named or words[-1] in BASIC):
                words.append(w)
                named = True
            elif not named and (w in self.types or words[-1:] in (["struct"], ["class"], ["enum"])):
                self.p += 1
                while self.at() == "::" and self.kind(1) == "i":
                    self.p += 1
                    w += "::" + self.take()
                if self.at() == "<":
                    q, depth = self.p, 0
                    while self.at():
                        depth += (self.at() == "<") - (self.at() == ">")
                        self.p += 1
                        if not depth:
                            break
                    w += "<" + ", ".join(x for x in "".join(y[1] for y in self.t[q + 1:self.p - 1]).split(",")) + ">"
                words.append(w)
                named = True
                continue
            else:
                break
            self.p += 1
        if not named:
            self.p = start
            return None
        return " ".join(words)

    def stars(self):
        s = ""
        while self.at() in ("*", "&") or (self.at() == "const" and s):
            s += " const " if self.at() == "const" else self.at()
            self.p += 1
        return s

    # expressions
    def expr(self):
        e = self.assign()
        while self.at() == ",":
            self.take()
            e = N("bin", ",", [e, self.assign()])
        return e

    def assign(self):
        e = self.binary(4)
        if self.at() == "?":
            self.take()
            a = self.expr()
            self.take(":")
            return N("tern", None, [e, a, self.assign()])
        if self.at() in ASSIGN:
            return N("as", self.take(), [e, self.assign()])
        return e

    def binary(self, low):
        e = self.unary()
        while PREC.get(self.at(), 0) >= low:
            op = self.take()
            e = N("bin", op, [e, self.binary(PREC[op] + 1)])
        return e

    def unary(self):
        x = self.at()
        if x in ("-", "+", "!", "~", "*", "&", "++", "--"):
            self.take()
            return N("un", x, [self.unary()])
        if x == "sizeof":
            q = self.p
            self.take()
            self.skip()
            return N("raw", self.raw(q))
        if x == "(":
            q = self.p
            self.take()
            t = self.type()
            if t:
                t += self.stars()
                if self.at() == ")" and (self.kind(1) in "ins" and self.kind(1) or self.at(1) in ("(", "-", "*", "&", "!", "~", "+")):
                    self.take()
                    return N("cast", t, [self.unary()])
            self.p = q
        return self.postfix()

    def skip(self):
        depth = 0
        while True:
            x = self.take()
            depth += (x in "([{") - (x in ")]}")
            if not depth:
                return

    def raw(self, q):
        return self.text[self.t[q][3]:self.t[self.p - 1][4]]

    def postfix(self):
        k, x = self.kind(), self.at()
        if x == "(":
            self.take()
            e = self.expr()
            self.take(")")
        elif k in ("n", "s"):
            v = self.take()
            while k == "s" and self.kind() == "s":
                v += " " + self.take()
            e = N("num" if k == "n" else "str", v)
        elif k == "i" and (x not in WORDS or x in ("this", "true", "false")) or x == "::":
            v = self.take()
            while v.endswith("::") or self.at() == "::":
                v += self.take()
            e = N("id", v)
        else:
            raise No("no expression at %r" % x)
        while True:
            x = self.at()
            if x == "(":
                self.take()
                a = []
                while self.at() != ")":
                    a.append(self.assign())
                    if self.at() != ")":
                        self.take(",")
                self.take()
                e = N("call", None, [e] + a)
            elif x == "[":
                self.take()
                e = N("idx", None, [e, self.expr()])
                self.take("]")
            elif x in (".", "->"):
                self.take()
                v = self.take()
                while self.at() == "::":
                    v += self.take() + self.take()
                e = N("mem", (x, v), [e])
            elif x in ("++", "--"):
                e = N("post", self.take(), [e])
            else:
                return e

    # statements
    def decl(self):
        """[decl nodes] or None. One node for each variable: v = (type, stars, name, array, style)."""
        q = self.p
        t = self.type()
        if not t:
            return None
        out = []
        while True:
            st = self.stars()
            if self.kind() != "i" or self.at() in WORDS:
                self.p = q
                return None
            name, arr = self.take(), ""
            while self.at() == "[":
                r = self.p
                self.skip()
                arr += self.raw(r)
            style, kids = "", []
            if self.at() == "=":
                self.take()
                style = "="
                if self.at() == "{":
                    r = self.p
                    self.skip()
                    kids = [N("raw", self.raw(r))]
                else:
                    kids = [self.assign()]
            elif self.at() == "(":
                self.take()
                style = "("
                while self.at() != ")":
                    kids.append(self.assign())
                    if self.at() != ")":
                        self.take(",")
                self.take()
            out.append(N("decl", (t, st, name, arr, style), kids))
            if self.at() == ",":
                self.take()
                continue
            if self.at() != ";":
                self.p = q
                return None
            self.take()
            return out

    def block(self):
        if self.at() != "{":
            return N("block", None, self.statement())
        self.take()
        out = []
        while self.at() != "}":
            out += self.statement()
        com = self.t[self.p][2]
        self.take()
        if com:
            out.append(N("raw", com))
        return N("block", None, out)

    def statement(self):
        q, com = self.p, self.t[self.p][2] if self.p < len(self.t) else ""
        try:
            s = self.stmt()
        except (No, IndexError):
            self.p = q                          # as it is, to the `;` or the closing bracket
            depth = 0
            while True:
                x = self.take()
                depth += (x in "([{") - (x in ")]}")
                if not depth and (x == ";" or x == "}" and self.at() != "else" or self.t[self.p - 1][0] == "pp"):
                    break
            s = [N("raw", self.raw(q))]
        if s:
            s[0].com = com
        return s

    def stmt(self):
        x = self.at()
        if self.kind() == "pp":
            return [N("raw", self.take())]
        if x == "{":
            return [self.block()]
        if x == ";":
            self.take()
            return [N("raw", ";")]
        if x == "if":
            self.take()
            self.take("(")
            c = self.expr()
            self.take(")")
            kids = [c, self.block()]
            if self.at() == "else":
                self.take()
                kids.append(self.block())
            return [N("if", None, kids)]
        if x == "while":
            self.take()
            self.take("(")
            c = self.expr()
            self.take(")")
            return [N("while", None, [c, self.block()])]
        if x == "do":
            self.take()
            b = self.block()
            self.take("while")
            self.take("(")
            c = self.expr()
            self.take(")")
            self.take(";")
            return [N("do", None, [b, c])]
        if x == "for":
            self.take()
            self.take("(")
            if self.at() == ";":
                self.take()
                i = N("none")
            else:
                d = self.decl()
                if d:
                    if len(d) > 1:
                        raise No("two variables in a for")
                    i = d[0]
                else:
                    i = self.expr()
                    self.take(";")
            c = N("none") if self.at() == ";" else self.expr()
            self.take(";")
            s = N("none") if self.at() == ")" else self.expr()
            self.take(")")
            return [N("for", None, [i, c, s, self.block()])]
        if x == "switch":
            self.take()
            self.take("(")
            c = self.expr()
            self.take(")")
            return [N("switch", None, [c, self.block()])]
        if x in ("case", "default"):
            q = self.p
            while self.at() != ":":
                self.take()
            self.take()
            return [N("label", self.raw(q))]
        if x == "return":
            self.take()
            kids = [] if self.at() == ";" else [self.expr()]
            self.take(";")
            return [N("ret", None, kids)]
        if x in ("break", "continue"):
            self.take()
            self.take(";")
            return [N("jump", x)]
        if x == "goto":
            self.take()
            v = self.take()
            self.take(";")
            return [N("jump", "goto " + v)]
        if self.kind() == "i" and self.at(1) == ":" and x not in WORDS:
            self.take()
            self.take()
            return [N("label", x + ":")]
        d = self.decl()
        if d:
            return d
        e = self.expr()
        self.take(";")
        return [N("ex", None, [e])]


# ------------------------------------------------------------------ writing
def show(e, low=0):
    k = e.k
    if k in ("id", "num", "str", "raw"):
        return e.v
    if k == "none":
        return ""
    if k == "bin":
        if e.v == ",":
            s, p = show(e.c[0], 1) + ", " + show(e.c[1], 2), 1
        else:
            p = PREC[e.v]
            a, b = show(e.c[0], p), show(e.c[1], p + 1)
            for i, x in enumerate(e.c):                # brackets where a reader wants them
                if x.k == "bin" and (e.v == "||" and x.v == "&&" or e.v in ("&", "|", "^", "<<", ">>") and x.v != e.v and x.v != ","):
                    if not (a if i == 0 else b).startswith("(") or show(x) == (a if i == 0 else b):
                        a, b = ("(" + show(x) + ")", b) if i == 0 else (a, "(" + show(x) + ")")
            s = "%s %s %s" % (a, e.v, b)
    elif k == "as":
        s, p = "%s %s %s" % (show(e.c[0], 4), e.v, show(e.c[1], 2)), 2
    elif k == "tern":
        s, p = "%s ? %s : %s" % (show(e.c[0], 4), show(e.c[1], 2), show(e.c[2], 2)), 3
    elif k == "un":
        x = show(e.c[0], 14)
        s, p = e.v + (" " if x[0] == e.v[-1] and e.v in "+-&" else "") + x, 14
    elif k == "cast":
        s, p = "(%s)%s" % (e.v, show(e.c[0], 14)), 14
    elif k == "post":
        s, p = show(e.c[0], 15) + e.v, 15
    elif k == "call":
        s, p = "%s(%s)" % (show(e.c[0], 15), ", ".join(show(x, 2) for x in e.c[1:])), 15
    elif k == "idx":
        s, p = "%s[%s]" % (show(e.c[0], 15), show(e.c[1])), 15
    elif k == "mem":
        s, p = show(e.c[0], 15) + "".join(e.v), 15
    else:
        raise No("cannot write " + k)
    return "(" + s + ")" if p < low else s


def declared(d):
    t, st, name, arr, style = d.v
    s = "%s%s %s%s" % (t, st.rstrip(), name, arr)
    if style == "=":
        s += " = " + show(d.c[0], 2)
    elif style == "(":
        s += "(%s)" % ", ".join(show(x, 2) for x in d.c)
    return s


def lines(s, ind, out):
    pad = "    " * ind
    if s.com:
        out += [pad + x.strip() for x in s.com.split("\n")]
    k = s.k

    def body(b):
        for x in b.c:
            lines(x, ind + 1, out)
    if k == "block":
        out.append(pad + "{")
        body(s)
        out.append(pad + "}")
    elif k == "if":
        out.append("%sif (%s) {" % (pad, show(s.c[0])))
        body(s.c[1])
        while len(s.c) > 2:
            e = s.c[2]
            if len(e.c) == 1 and e.c[0].k == "if" and not e.c[0].com:
                s = e.c[0]
                out.append("%s} else if (%s) {" % (pad, show(s.c[0])))
                body(s.c[1])
                continue
            out.append(pad + "} else {")
            body(e)
            break
        out.append(pad + "}")
    elif k == "for":
        i = declared(s.c[0]) if s.c[0].k == "decl" else show(s.c[0])
        out.append(("%sfor (%s; %s; %s) {" % (pad, i, show(s.c[1]), show(s.c[2]))).replace("; ;", ";;").replace("; )", ";)"))
        body(s.c[3])
        out.append(pad + "}")
    elif k in ("while", "switch"):
        out.append("%s%s (%s) {" % (pad, k, show(s.c[0])))
        body(s.c[1])
        out.append(pad + "}")
    elif k == "do":
        out.append(pad + "do {")
        body(s.c[0])
        out.append("%s} while (%s);" % (pad, show(s.c[1])))
    elif k == "ret":
        out.append(pad + ("return %s;" % show(s.c[0]) if s.c else "return;"))
    elif k == "decl":
        out.append(pad + declared(s) + ";")
    elif k == "ex":
        out.append(pad + show(s.c[0]) + ";")
    elif k == "jump":
        out.append(pad + s.v + ";")
    elif k == "label":
        out.append("    " * (ind - 1) + s.v)
    elif s.v.startswith("#"):
        out.append(s.v)
    else:
        out.append(pad + s.v)


# ------------------------------------------------------------------ what a piece of code reads and writes
class Use:
    """reads / writes: paths such as ("esp", "->", "x") or ("poly", 0, "x"); None in a path = not known."""

    def __init__(self):
        self.r, self.w, self.call, self.wall = set(), set(), False, False


def path(e):
    """The path of a place in memory, or None when it does not begin with a name."""
    if e.k == "id":
        return (e.v,)
    if e.k == "mem":
        p = path(e.c[0])
        return p and p + (("->",) if e.v[0] == "->" else ()) + (e.v[1],)
    if e.k == "idx":
        p = path(e.c[0])
        return p and p + (int(e.c[1].v, 0) if e.c[1].k == "num" and re.fullmatch(r"\d+|0x\w+", e.c[1].v) else None,)
    if e.k == "un" and e.v == "*":
        p = path(e.c[0])
        return p and p + ("->", None)
    if e.k == "cast":
        return path(e.c[0])
    return None


def use(n, u=None, taken=frozenset()):
    u = u or Use()
    k = n.k

    def place(e, write):
        p = path(e)
        (u.w if write else u.r).add(p or ("?", "->", None))
        if p and "->" in p:
            u.r.add(p[:p.index("->")])
        for x in e.walk():                         # indexes, and whatever stands under a pointer
            if x.k == "idx":
                use(x.c[1], u, taken)
            elif p is None and x.k == "id":
                u.r.add((x.v,))
            elif x.k == "call":
                use(x, u, taken)
                break
    if k == "as":
        place(n.c[0], True)
        if n.v != "=":
            place(n.c[0], False)
        use(n.c[1], u, taken)
    elif k == "post" or k == "un" and n.v in ("++", "--"):
        place(n.c[0], True)
        place(n.c[0], False)
    elif k == "un" and n.v == "&":
        p = path(n.c[0])
        if p and "->" in p:
            u.r.add(p[:p.index("->")])
        for x in n.c[0].walk():
            if x.k == "idx":
                use(x.c[1], u, taken)
    elif k == "un" and n.v == "*" or k in ("id", "mem", "idx"):
        place(n, False)
    elif k == "call":
        f = n.c[0]
        if not (f.k == "id" and f.v in PURE):
            u.call = True
        if f.k == "mem":
            use(f.c[0], u, taken)
        for x in n.c[1:]:
            use(x, u, taken)
    elif k == "decl":
        u.w.add((n.v[2],))
        if n.v[4] == "(" or re.match(r"(?:const |struct )*c[A-Z]", n.v[0]) and not n.v[1]:
            u.call = True
        for x in n.c:
            use(x, u, taken)
    elif k in ("ret", "jump", "label", "raw"):
        u.wall = u.wall or n.v != ";" and not (k == "raw" and re.match(r"\{[^(]*$|sizeof|//|/\*", n.v))
        for x in n.c:
            use(x, u, taken)
    else:
        inner = Use() if k in ("for", "while", "do", "switch") else u
        for x in n.c:
            use(x, inner, taken)
        if inner is not u:                          # break and continue stay inside
            u.r |= inner.r
            u.w |= inner.w
            u.call |= inner.call
            u.wall |= inner.wall and any(x.k == "ret" or x.k == "raw" and x.v != ";" or x.k in ("jump", "label") and (
                x.v.startswith("goto") or x.k == "label" and not re.match(r"case|default", x.v)) for x in n.walk())
    return u


def same_place(a, b):
    if a[0] == b[0]:
        for x, y in zip(a, b):
            if x is None or y is None:
                return True
            if x != y:
                return False
        return True
    if "->" in a and "->" in b:
        return a[-1] is None or b[-1] is None or a[-1] == b[-1]
    return False


def clash(a, b, local, taken):
    if a.wall or b.wall or a.call and b.call:
        return True
    for x, y in ((a, b), (b, a)):
        if x.call and any(p[0] not in local or p[0] in taken or "->" in p for p in y.w):
            return True
        if x.call and any((p[0] not in local or p[0] in taken) or "->" in p for p in y.r):
            return True
        if any(same_place(p, q) for p in x.w for q in y.w | y.r):
            return True
    return False


# ------------------------------------------------------------------ the function
class Context:
    """What the text in front of the function says about names: types, members, results of functions."""

    def __init__(self, text):
        self.types = set(BASIC) | set(re.findall(r"\b(?:class|struct|union|enum)\s+(\w+)", text))
        self.types |= set(re.findall(r"\btypedef\b[^;{}]*?(\w+)\s*(?:__attribute__\s*\(\(.*?\)\)\s*)?(?:\[[^\]]*\]\s*)*;", text)) | set(re.findall(r"\}\s*(?:__attribute__\s*\(\(.*?\)\)\s*)?(\w+)\s*(?:__attribute__\s*\(\(.*?\)\)\s*)?;", text))
        self.member, self.result = {}, {}
        for t, st, n, tail in re.findall(r"(?<![\w>])((?:unsigned |signed |struct )?[A-Za-z_]\w*)(\s*\*+\s*|\s+)(\w+)\s*([;,(\[=:])", text):
            if t.split()[-1] in self.types and tail != ":":
                (self.result if tail == "(" else self.member).setdefault(n, set()).add((t + "*" * st.count("*") if tail != "[" else ""))


class Function:
    def __init__(self, text, ctx):
        self.ctx = ctx
        p = Parser(text, ctx.types)
        depth, k = 0, 0
        while not (p.t[k][1] == "{" and not depth):
            depth += (p.t[k][1] == "(") - (p.t[k][1] == ")")
            k += 1
        self.head = text[:p.t[k][3]].rstrip()
        self.params = {}
        a = [x[1] for x in p.t[:k]]
        for m in re.finditer(r"((?:const |unsigned |struct )*[\w:]+) ?((?:[*&] ?)*)(\w+) ?(?:\[[^\]]*\] ?)?(?=[,)])", " ".join(a)):
            self.params[m[3]] = (m[1], m[2].replace(" ", ""))
        p.p = k
        self.body = p.block()
        self.log = []

    def __getstate__(self):
        return {"head": self.head, "params": self.params, "body": self.body, "log": self.log}

    def __setstate__(self, d):
        self.__dict__.update(d)
        self.ctx = None

    def copy(self):
        f = Function.__new__(Function)
        f.ctx, f.head, f.params, f.body, f.log = self.ctx, self.head, self.params, self.body.copy(), list(self.log)
        return f

    def text(self):
        out = [self.head, "{"]
        for x in self.body.c:
            lines(x, 1, out)
        return "\n".join(out + ["}"]) + "\n"

    # helpers of the steps
    def blocks(self):
        return [x for x in self.body.walk() if x.k == "block"]

    def decls(self):
        """{name: [decl nodes]}"""
        out = {}
        for x in self.body.walk():
            if x.k == "decl":
                out.setdefault(x.v[2], []).append(x)
        return out

    def scan(self):
        """(names of locals and parameters, those whose address is used or that are arrays or references)"""
        local, taken = set(self.params), {n for n, t in self.params.items() if "&" in t[1]}
        for n, d in self.decls().items():
            local.add(n)
            if any(x.v[3] or "&" in x.v[1] or not x.v[1] and x.v[0].split()[-1] not in BASIC for x in d):
                taken.add(n)
        for x in self.body.walk():
            if x.k == "un" and x.v == "&":
                p = path(x.c[0])
                if p and "->" not in p:
                    taken.add(p[0])
        return local, taken

    def names(self):
        return {x.v for x in self.body.walk() if x.k == "id"} | set(self.decls()) | set(self.params)

    def typ(self, e):
        """Type of an expression as text, or None."""
        k = e.k
        if k == "num":
            return "float" if re.search(r"[.\d]f$|\.\d*$", e.v) and not e.v.startswith("0x") else "int"
        if k == "id":
            if e.v in self.params:
                return "".join(self.params[e.v])
            d = self.decls().get(e.v)
            if d:
                return None if d[0].v[3] or len({x.v[:2] for x in d}) > 1 else (d[0].v[0] + d[0].v[1].replace("&", "")).replace("static ", "")
            t = self.ctx.member.get(e.v, ())
        elif k == "mem":
            t = self.ctx.member.get(e.v[1], ())
        elif k == "call":
            f = e.c[0]
            t = self.ctx.result.get(f.v if f.k == "id" else f.v[1] if f.k == "mem" else "", ())
        elif k == "cast":
            return e.v
        elif k == "un" and e.v in ("-", "~"):
            t = self.typ(e.c[0])
            return "float" if t == "float" else "int" if t in BASIC else None
        elif k == "un" and e.v == "&":
            t = self.typ(e.c[0])
            return t + "*" if t else None
        elif k == "un" and e.v == "*":
            t = self.typ(e.c[0])
            return t[:-1] if t and t.endswith("*") else None
        elif k == "idx":
            t = e.c[0]
            d = self.decls().get(t.v) if t.k == "id" else None
            if d and d[0].v[3].count("[") == 1:
                return d[0].v[0] + d[0].v[1]
            t = self.typ(t)
            return t[:-1] if t and t.endswith("*") else None
        elif k == "bin" and e.v in ("+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>"):
            a, b = self.typ(e.c[0]), self.typ(e.c[1])
            if not a or not b or a not in BASIC or b not in BASIC:
                return a if a and a.endswith("*") and b in BASIC else None
            return "float" if "float" in (a, b) else "u32" if "u32" in (a, b) and e.v not in ("<<", ">>") else "int"
        else:
            return None
        t = {x for x in t}
        t = next(iter(t)) if len(t) == 1 else None
        return t if t and t != "void" else None


def order(n):
    return [x for x in n.walk() if x.k in ("id", "decl")]


def count(n, name):
    return sum(1 for x in n.walk() if x.k == "id" and x.v == name)


def writes(n, name):
    return sum(1 for x in n.walk() if x.k == "as" and x.c[0].k == "id" and x.c[0].v == name
               or (x.k == "post" or x.k == "un" and x.v in ("++", "--", "&")) and x.c[0].k == "id" and x.c[0].v == name)


def first_is_write(n, name):
    """The first thing that happens to a variable in n is that it gets a value (as far as the text shows it)."""
    if n.k == "as" and n.v == "=" and n.c[0].k == "id" and n.c[0].v == name:
        return not count(n.c[1], name)
    if n.k == "decl" and n.v[2] == name:
        return bool(n.c)
    if n.k == "id":
        return None if n.v != name else False
    if n.k == "call":                                   # a function fills it
        for x in n.c[1:]:
            if x.k == "un" and x.v == "&" and x.c[0].k == "id" and x.c[0].v == name:
                return True
    kids = n.c
    if n.k == "as":
        kids = [n.c[1], n.c[0]]
    if n.k == "for":
        kids = [n.c[0], n.c[1], n.c[3], n.c[2]]
    if n.k == "if":
        r = first_is_write(n.c[0], name)
        if r is not None:
            return r
        rs = [first_is_write(x, name) for x in n.c[1:]]
        return False if False in rs else None if None in rs or len(rs) < 2 else True
    for x in kids:
        r = first_is_write(x, name)
        if r is not None:
            return r
    return None


def first_call_fills(n, name):
    """The array is first of all given to a function."""
    c = next((x for x in n.walk() if x.k in ("call", "idx") and any(y.k == "id" and y.v == name for y in x.c)), None)
    return c is not None and c.k == "call"


def negate(c):
    if c.k == "un" and c.v == "!":
        return c.c[0].copy()
    if c.k == "bin" and c.v in ("==", "!=") or c.k == "bin" and c.v in NOT and not any(x.k == "num" and "." in x.v for x in c.c):
        return N("bin", NOT[c.v], [x.copy() for x in c.c])
    if c.k == "bin" and c.v in ("&&", "||"):
        return N("bin", "&&" if c.v == "||" else "||", [negate(x) for x in c.c])
    return N("un", "!", [c.copy()])


def is_const(e):
    return e.k == "num" or e.k == "un" and e.v == "-" and e.c[0].k == "num"


def assign_of(s):
    """(place, value) of a statement `place = value;`"""
    if s.k == "ex" and s.c[0].k == "as" and s.c[0].v == "=":
        return s.c[0].c


def quiet(e):
    """Nothing happens when it is calculated once more or not at all."""
    return not any(x.k in ("as", "post", "raw") or x.k == "un" and x.v in ("++", "--") or
                   x.k == "call" and not (x.c[0].k == "id" and x.c[0].v in PURE) for x in e.walk())


# ------------------------------------------------------------------ the steps
STEPS, WEIGHT, ODD = {}, {}, {}


def step(weight=1, odd=False):
    def reg(f):
        (ODD if odd else STEPS)[f.__name__] = f
        WEIGHT[f.__name__] = weight
        return f
    return reg


def exprs(f, test):
    return [x for x in f.body.walk() if test(x)]


@step(8)
def move(f, rnd):
    """a statement, or two or three together, over others that do not depend on it"""
    bs = [b for b in f.blocks() if len(b.c) > 1]
    if not bs:
        return
    b = rnd.choices(bs, [len(x.c) for x in bs])[0]
    n = rnd.choice((1, 1, 1, 1, 2, 3))
    i = rnd.randrange(len(b.c))
    part = b.c[i:i + n]
    local, taken = f.scan()
    u = [use(x) for x in part]
    if any(x.wall for x in u):
        return
    d, far = rnd.choice((-1, 1)), rnd.choice((1, 1, 2, 3, 5, 8, 20))
    j = i
    while far:
        k = j - 1 if d < 0 else j + len(part)
        if not 0 <= k < len(b.c) or any(clash(use(b.c[k]), x, local, taken) for x in u):
            break
        j, far = j + d, far - 1
        b.c = [x for x in b.c if not any(x is y for y in part)]
        b.c[j:j] = part
    if j != i:
        return "moved: " + brief(part[0])


@step(4)
def decl_order(f, rnd):
    """the declarations at the top of a block in another order"""
    bs = [b for b in f.blocks() if sum(x.k == "decl" and not x.c for x in b.c) > 1]
    if not bs:
        return
    b = rnd.choice(bs)
    at = [i for i, x in enumerate(b.c) if x.k == "decl" and not x.c]
    i, j = rnd.sample(at, 2)
    x = b.c.pop(i)
    b.c.insert(j, x)
    if not legal(b):
        return
    return "declaration %s to another place" % x.v[2]


def legal(b):
    """No variable of the block is used in front of its declaration."""
    for i, x in enumerate(b.c):
        if x.k == "decl" and any(count(y, x.v[2]) for y in b.c[:i]):
            return False
    return True


@step(3)
def scope(f, rnd):
    """a declaration into the only block that uses the variable, or out of it"""
    bs = f.blocks()
    if rnd.random() < 0.5:                                      # inwards
        todo = [(b, d) for b in bs for d in b.c if d.k == "decl" and (not d.c or is_const(d.c[0]) and not writes(b, d.v[2]))
                and "static" not in d.v[0]]
        rnd.shuffle(todo)
        for b, d in todo:
            users = [x for x in b.c if x is not d and count(x, d.v[2])]
            if len(users) != 1:
                continue
            inner = [x for x in users[0].walk() if x.k == "block" and count(x, d.v[2]) == count(users[0], d.v[2])]
            if not inner or not d.c and any(x.k in ("for", "while", "do") for x in users[0].walk()) and first_is_write(inner[-1], d.v[2]) is not True:
                continue
            b.c = [x for x in b.c if x is not d]
            rnd.choice(inner).c.insert(0, d)
            return "declaration of %s into the block" % d.v[2]
    else:
        todo = []
        dd = f.decls()
        for b in bs:
            for s in b.c:
                for x in s.walk():
                    if x.k == "block":
                        todo += [(b, s, x, d) for d in x.c if d.k == "decl" and len(dd[d.v[2]]) == 1 and (not d.c or is_const(d.c[0]))]
        if todo:
            b, s, x, d = rnd.choice(todo)
            if d.c and writes(x, d.v[2]):
                return
            x.c = [y for y in x.c if y is not d]
            b.c.insert(rnd.choice((0, next(i for i, y in enumerate(b.c) if y is s))), d)
            return "declaration of %s out of the block" % d.v[2]


@step(3)
def split_decl(f, rnd):
    """T x = e;  <->  T x; ... x = e;"""
    dd = f.decls()
    if rnd.random() < 0.5:
        todo = [(b, d) for b in f.blocks() for d in b.c if d.k == "decl" and d.v[4] == "=" and d.c[0].k != "raw" and not d.v[3]
                and "&" not in d.v[1] and "const" not in d.v[0] and "static" not in d.v[0]]
        if not todo:
            return
        b, d = rnd.choice(todo)
        i = next(k for k, x in enumerate(b.c) if x is d)
        b.c[i] = N("ex", None, [N("as", "=", [ident(d.v[2]), d.c[0]])], d.com)
        new = N("decl", d.v[:4] + ("",))
        if len(dd[d.v[2]]) == 1 and rnd.random() < 0.4:
            b = f.body
        at = [k for k, x in enumerate(b.c[:i + 1]) if k == 0 or x.k == "decl" or b.c[k - 1].k == "decl"] if b is not f.body else \
            [k for k, x in enumerate(b.c) if x.k == "decl" and not x.c or k == 0]
        b.c.insert(rnd.choice(at), new)
        return "declaration and value of %s apart" % d.v[2]
    todo = [(b, d) for b in f.blocks() for d in b.c if d.k == "decl" and not d.v[4] and not d.v[3]]
    rnd.shuffle(todo)
    for b, d in todo:
        n = d.v[2]
        for t in f.blocks():                                    # the first statement with it is `n = e;`
            us = [k for k, x in enumerate(t.c) if count(x, n)]
            a = us and assign_of(t.c[us[0]])
            if a and a[0].k == "id" and a[0].v == n and sum(count(x, n) for x in t.c) == count(f.body, n) and not count(a[1], n):
                new = N("decl", d.v[:4] + ("=",), [a[1]], t.c[us[0]].com)
                t.c[us[0]] = new
                b.c = [x for x in b.c if x is not d]
                return "declaration of %s with its value" % n


@step(2)
def chain(f, rnd):
    """a = b = 1.0f;  <->  a = 1.0f; b = 1.0f;  and other orders"""
    def flat(e):
        out = []
        while e.k == "as" and e.v == "=":
            out.append(e.c[0])
            e = e.c[1]
        return out, e

    def make(ps, v):
        for p in reversed(ps):
            v = N("as", "=", [p, v])
        return N("ex", None, [v])
    todo = [(b, i) for b in f.blocks() for i, s in enumerate(b.c) if assign_of(s) and assign_of(s)[1].k == "as" and assign_of(s)[1].v == "="]
    joins = [(b, i) for b in f.blocks() for i in range(len(b.c) - 1) if assign_of(b.c[i]) and assign_of(b.c[i + 1])
             and show(flat(b.c[i].c[0])[1]) == show(flat(b.c[i + 1].c[0])[1])
             and (is_const(flat(b.c[i].c[0])[1]) or flat(b.c[i].c[0])[1].k == "id")]
    if todo and (not joins or rnd.random() < 0.6):
        b, i = rnd.choice(todo)
        ps, v = flat(b.c[i].c[0])
        if rnd.random() < 0.5:
            x, y = rnd.sample(range(len(ps)), 2)
            ps[x], ps[y] = ps[y], ps[x]
            b.c[i] = make(ps, v)
            return "other order in a chain of assignments"
        k = rnd.randrange(1, len(ps))
        if rnd.random() < 0.5 and (is_const(v) or v.k == "id"):
            ps2 = ps[::-1] if rnd.random() < 0.5 else ps
            b.c[i:i + 1] = [make([p], v.copy()) for p in ps2]
        elif is_const(v) or v.k == "id":
            b.c[i:i + 1] = [make(ps[:k], v), make(ps[k:], v.copy())]
        else:
            return
        return "chain of assignments taken apart"
    if joins:
        b, i = rnd.choice(joins)
        p1, v = flat(b.c[i].c[0])
        p2, _ = flat(b.c[i + 1].c[0])
        b.c[i:i + 2] = [make(p1 + p2 if rnd.random() < 0.6 else p2 + p1, v)]
        return "assignments joined to a chain"


@step(4)
def turn(f, rnd):
    """a + b  <->  b + a,  a < b  <->  b > a,  a && b  <->  b && a"""
    todo = exprs(f, lambda x: x.k == "bin" and (x.v in ("+", "*", "&", "|", "^") or x.v in FLIP or x.v in ("&&", "||"))
                 and quiet(x.c[0]) and (x.v not in ("&&", "||") or quiet(x.c[1])) and not (is_const(x.c[1]) and x.v in FLIP))
    if todo:
        x = rnd.choice(todo)
        s = show(x)
        x.c.reverse()
        x.v = FLIP.get(x.v, x.v)
        return "turned round: " + s


@step(2)
def group(f, rnd):
    """(a + b) + c  <->  a + (b + c)  <->  (a + c) + b"""
    todo = exprs(f, lambda x: x.k == "bin" and (x.v in ("+", "*", "-", "&", "|", "&&", "||")) and any(
        y.k == "bin" and (y.v == x.v or {y.v, x.v} == {"+", "-"}) for y in x.c))
    if not todo:
        return
    x = rnd.choice(todo)
    s = show(x)
    a, b = x.c
    if a.k == "bin" and (a.v == x.v or {a.v, x.v} == {"+", "-"}):
        (p, q), r = a.c, b
        if rnd.random() < 0.5 and x.v not in ("&&", "||"):      # (p.q).r -> (p.r).q
            x.c, x.v = [N("bin", x.v, [p, r]), q], a.v
        elif x.v == a.v and x.v != "-":
            x.c = [p, N("bin", x.v, [q, r])]
        elif a.v == "+":                                        # p + q - r
            x.v, x.c = "+", [p, N("bin", "-", [q, r])]
        else:                                                   # p - q + r, p - q - r
            x.c, x.v = [p, N("bin", "-" if x.v == "+" else "+", [q, r])], "-"
    elif b.v == x.v and x.v != "-":
        x.c = [N("bin", x.v, [a, b.c[0]]), b.c[1]]
    else:
        p, q = b.c
        op = {"+": x.v, "-": "-" if x.v == "+" else "+"}[b.v]
        x.c, x.v = [N("bin", x.v, [a, p]), q], op
    return "grouped another way: " + s


@step(2)
def in_place(f, rnd):
    """x = x + e  <->  x += e;  x = a + b  <->  x = a; x += b;"""
    todo = []
    for b in f.blocks():
        for i, s in enumerate(b.c):
            e = s.c[0] if s.k == "ex" and s.c[0].k == "as" else None
            if e is None:
                continue
            l, r = e.c
            if e.v == "=" and r.k == "bin" and r.v + "=" in ASSIGN:
                if show(r.c[0]) == show(l):
                    todo.append((b, i, "short"))
                elif l.k == "id" and l.v in f.decls() and not count(r.c[1], l.v):
                    todo.append((b, i, "two"))
            elif e.v != "=":
                todo.append((b, i, "long"))
                a = i and assign_of(b.c[i - 1])
                if a and show(a[0]) == show(l) and l.k == "id" and not count(r, l.v):
                    todo.append((b, i, "one"))
    if not todo:
        return
    b, i, how = rnd.choice(todo)
    e = b.c[i].c[0]
    l, r = e.c
    if how == "short":
        e.v, e.c = r.v + "=", [l, r.c[1]]
    elif how == "long":
        e.c, e.v = [l, N("bin", e.v[:-1], [l.copy(), r])], "="
    elif how == "two":
        b.c[i:i + 1] = [N("ex", None, [N("as", "=", [l, r.c[0]])], b.c[i].com), N("ex", None, [N("as", r.v + "=", [l.copy(), r.c[1]])])]
    else:
        a = assign_of(b.c[i - 1])
        b.c[i - 1:i + 1] = [N("ex", None, [N("as", "=", [l, N("bin", e.v[:-1], [a[1], r])])], b.c[i - 1].com)]
    return "%s: %s" % ({"short": "x += e", "long": "x = x + e", "two": "in two statements", "one": "in one statement"}[how], show(l))


@step(1)
def count_up(f, rnd):
    """i++  <->  ++i  <->  i += 1"""
    used = {id(x.c[0]) for x in f.body.walk() if x.k == "ex"} | {id(x.c[2]) for x in f.body.walk() if x.k == "for"}
    todo = exprs(f, lambda x: id(x) in used and (x.k == "post" or x.k == "un" and x.v in ("++", "--") or
                                                 x.k == "as" and x.v in ("+=", "-=") and x.c[1].k == "num" and x.c[1].v == "1"))
    if todo:
        x = rnd.choice(todo)
        op, p = x.v[0], x.c[0]
        new = rnd.choice([N("post", op * 2, [p]), N("un", op * 2, [p]), N("as", op + "=", [p, N("num", "1")])])
        if new.k != x.k:
            x.put(new)
            return "counted another way: " + show(p)


@step(2)
def turn_if(f, rnd):
    """if (c) A else B  <->  if (!c) B else A"""
    todo = exprs(f, lambda x: x.k == "if" and len(x.c) > 2 or x.k == "tern")
    if todo:
        x = rnd.choice(todo)
        s = show(x.c[0])
        x.c = [negate(x.c[0]), x.c[2], x.c[1]]
        return "turned round: if (%s)" % s


@step(2)
def nest(f, rnd):
    """if (a) { if (b) A }  <->  if (a && b) A"""
    todo = exprs(f, lambda x: x.k == "if" and len(x.c) == 2 and (x.c[0].k == "bin" and x.c[0].v == "&&" or
                                                                 len(x.c[1].c) == 1 and x.c[1].c[0].k == "if" and len(x.c[1].c[0].c) == 2))
    if todo:
        x = rnd.choice(todo)
        c, b = x.c
        if c.k == "bin" and c.v == "&&" and rnd.random() < 0.6:
            x.c = [c.c[0], N("block", None, [N("if", None, [c.c[1], b])])]
            return "if in an if: " + show(c)
        if len(b.c) == 1 and b.c[0].k == "if" and len(b.c[0].c) == 2:
            x.c = [N("bin", "&&", [c, b.c[0].c[0]]), b.c[0].c[1]]
            return "two ifs joined: " + show(x.c[0])


@step(1.5)
def leave_early(f, rnd):
    """if (c) { return; } REST  <->  if (!c) { REST }   and the same with continue in a loop"""
    todo = []
    ends = [(f.body, "ret", None)] + [(x.c[3 if x.k == "for" else 1], "jump", "continue") for x in f.body.walk() if x.k in ("for", "while")]
    for b, k, v in ends:
        rest = b.c[:-1] if b.c and b.c[-1].k == "ret" and k == "ret" else b.c
        if len(rest) < len(b.c) and b.c[-1].c and not is_const(b.c[-1].c[0]):
            continue
        for i, s in enumerate(rest):
            if s.k != "if" or len(s.c) > 2 or i + 1 == len(rest) and len(s.c[1].c) < 2:
                continue
            last = s.c[1].c[-1] if s.c[1].c else None
            if last and len(s.c[1].c) == 1 and last.k == k and last.v == v and [show(x) for x in last.c] == [show(x) for y in b.c[len(rest):] for x in y.c]:
                todo.append((b, i, len(rest), "in"))
            elif i + 1 == len(rest) and (k == "jump" or len(rest) < len(b.c) or re.search(r"\bvoid\b", f.head.split("(")[0])):
                todo.append((b, i, len(rest), "out"))
    if not todo:
        return
    b, i, n, how = rnd.choice(todo)
    s = b.c[i]
    if how == "in":
        if any(x.k == "decl" for x in b.c[i + 1:n]) and any(count(y, x.v[2]) for y in b.c[n:] for x in b.c[i + 1:n] if x.k == "decl"):
            return
        b.c[i:n] = [N("if", None, [negate(s.c[0]), N("block", None, b.c[i + 1:n])], s.com)]
        return "the rest inside: if (%s)" % show(b.c[i].c[0])
    out = N("jump", "continue") if b is not f.body else N("ret", None, [x.copy() for y in b.c[n:] for x in y.c])
    b.c[i:n] = [N("if", None, [negate(s.c[0]), N("block", None, [out])], s.com)] + s.c[1].c
    return "left early: if (%s)" % show(b.c[i].c[0])


@step(1)
def zero(f, rnd):
    """!x  <->  x == 0,  if (x)  <->  if (x != 0)"""
    conds = [(x, 0) for x in f.body.walk() if x.k in ("if", "while", "tern")] + [(x, i) for x in f.body.walk() if x.k == "bin" and x.v in ("&&", "||") for i in (0, 1)]
    todo = []
    for x, i in conds:
        c = x.c[i]
        t = f.typ(c.c[0] if c.k == "un" and c.v == "!" else c)
        o = "0.0f" if t == "float" else "0"
        if c.k == "un" and c.v == "!" and c.c[0].k != "bin":
            todo.append((x, i, N("bin", "==", [c.c[0], N("num", o)])))
        elif c.k == "bin" and c.v in ("==", "!=") and c.c[1].k == "num" and c.c[1].v in ("0", "0.0f"):
            todo.append((x, i, c.c[0] if c.v == "!=" else N("un", "!", [c.c[0]])))
        elif c.k in ("id", "mem", "call", "idx") or c.k == "bin" and c.v == "&":
            todo.append((x, i, N("bin", "!=", [c, N("num", o)])))
    if todo:
        x, i, n = rnd.choice(todo)
        s = show(x.c[i])
        x.c[i] = n
        return "%s for %s" % (show(n), s)


@step(1.5)
def number(f, rnd):
    """x * 0.5f  <->  x / 2.0f,  -(a * b)  <->  -a * b,  -a + b  <->  b - a"""
    todo = []
    for x in f.body.walk():
        if x.k == "bin" and x.v in ("*", "/") and x.c[1].k == "num" and re.fullmatch(r"[\d.]+f", x.c[1].v) and float(x.c[1].v[:-1]):
            r = 1 / float(x.c[1].v[:-1])
            if len("%.10g" % r) < 7:
                r = "%.10g" % r
                todo.append((x, N("bin", "/" if x.v == "*" else "*", [x.c[0], N("num", r + ("f" if "." in r else ".0f"))])))
        if x.k == "un" and x.v == "-" and x.c[0].k == "bin" and x.c[0].v in ("*", "/"):
            b = x.c[0]
            todo.append((x, N("bin", b.v, [N("un", "-", [b.c[0]]), b.c[1]])))
        if x.k == "bin" and x.v in ("*", "/") and x.c[0].k == "un" and x.c[0].v == "-" and x.c[0].c[0].k != "num":
            todo.append((x, N("un", "-", [N("bin", x.v, [x.c[0].c[0], x.c[1]])])))
        if x.k == "bin" and x.v == "+" and x.c[0].k == "un" and x.c[0].v == "-":
            todo.append((x, N("bin", "-", [x.c[1], x.c[0].c[0]])))
        if x.k == "bin" and x.v == "-" and x.c[1].k != "num" and quiet(x):
            todo.append((x, N("bin", "+", [N("un", "-", [x.c[1]]), x.c[0]])))
    if todo:
        x, n = rnd.choice(todo)
        s = show(x)
        x.put(n)
        return "%s for %s" % (show(x), s)


def new_name(f, e):
    base = e.v[1] if e.k == "mem" else e.v if e.k == "id" else ""
    if e.k == "un" and e.v == "&":
        return new_name(f, e.c[0])
    if e.k == "call":
        base = "ret"
    base = re.sub(r"^m_|_0x\w+$|\W", "", base).lower() or "tmp"
    used, n = f.names(), base
    k = 2
    while n in used or n in f.ctx.types or n in WORDS:
        n = "%s%d" % (base, k)
        k += 1
    return n


@step(3)
def to_local(f, rnd):
    """a value that is used once or more gets a variable of its own"""
    todo = []
    for b in f.blocks():
        for i, s in enumerate(b.c):
            top = [s.c[0]] if s.k in ("ex", "if", "switch", "ret") and s.c else s.c if s.k == "decl" else []
            for t in top:
                sub = list(t.walk())
                if t.k == "as":
                    sub = list(t.c[1].walk()) + [y for x in t.c[0].walk() if x.k == "idx" for y in x.c[1].walk()] + \
                        [x.c[0] for x in t.c[0].walk() if x.k in ("mem", "idx") and x.c[0].k in ("mem",)]
                todo += [(b, i, x) for x in sub if x.k in ("bin", "mem", "idx", "un", "call", "cast") and x.v not in ("&&", "||", "!", ",")
                         and not is_const(x)]
    if not todo:
        return
    b, i, x = rnd.choice(todo)
    t = f.typ(x)
    if not t or t not in BASIC and not t.endswith("*"):
        return
    if any(y.k == "as" for y in x.walk()) or t.count("*") > 1:
        return
    s, n, com = show(x), new_name(f, x), b.c[i].com
    calls = not quiet(x)
    all_of = not calls and rnd.random() < 0.6
    e = x.copy()
    x.put(ident(n))
    if all_of:                                       # also where it stands again, until something changes it
        local, taken = f.scan()
        want = use(e)
        for st in b.c[i:]:
            u = use(st)
            if any(same_place(p, q) for p in u.w for q in want.r) and st is not b.c[i]:
                break
            for y in list(st.walk()):
                if y.k == "as" and show(y.c[0]) == s:
                    break
                if y.k == e.k and show(y) == s:
                    y.put(ident(n))
    b.c[i].com = ""
    b.c.insert(i, N("decl", (re.sub(r"\*+$", "", t), "*" * t.count("*"), n, "", "="), [e], com))
    return "%s in the variable %s" % (s, n)


@step(3)
def no_local(f, rnd):
    """a variable that gets one value: the value itself at one place or at all"""
    dd = f.decls()
    todo = [(b, i, d) for b in f.blocks() for i, d in enumerate(b.c) if d.k == "decl" and d.v[4] == "=" and d.c[0].k != "raw" and not d.v[3]
            and "&" not in d.v[1] and len(dd[d.v[2]]) == 1 and not writes(f.body, d.v[2])]
    if not todo:
        return
    b, i, d = rnd.choice(todo)
    n, e = d.v[2], d.c[0]
    want = use(e)
    uses, ok = [], True
    for st in b.c[i + 1:]:
        got = [x for x in st.walk() if x.k == "id" and x.v == n]
        u = use(st)
        bad = want.r and any(same_place(p, q) for p in u.w for q in want.r) or want.call and (u.call or u.w)
        if ok and (not bad or st.k in ("ex", "decl")):
            uses += got
        elif got:
            ok = False
        if bad:
            ok = False
    total = sum(count(x, n) for x in b.c)
    if not uses or not quiet(e) and (len(uses) != 1 or total != 1):
        return
    if len(uses) == total and (rnd.random() < 0.6 or total == 1):
        for x in uses:
            x.put(e.copy())
        b.c = [x for x in b.c if x is not d]
        return "no variable %s" % n
    x = rnd.choice(uses)
    x.put(e.copy())
    return "one place without the variable %s" % n


@step(2)
def same_value(f, rnd):
    """a number  <->  a variable that has this number"""
    dd = f.decls()
    known = {}
    for b in f.blocks():
        for i, s in enumerate(b.c):
            a = assign_of(s)
            n, e = (s.v[2], s.c[0]) if s.k == "decl" and s.v[4] == "=" and not s.v[3] else (a[0].v, a[1]) if a and a[0].k == "id" else (None, None)
            if n and is_const(e) and n in dd and writes(f.body, n) <= (0 if s.k == "decl" else 1):
                known[n] = (b, i, e)
    todo = []
    for n, (b, i, e) in known.items():
        for st in b.c[i + 1:]:
            todo += [(x, ident(n)) for x in st.walk() if x.k == "num" and x.v == show(e)]
            todo += [(x, e.copy()) for x in st.walk() if x.k == "id" and x.v == n]
    if todo:
        x, new = rnd.choice(todo)
        s = show(x)
        x.put(new)
        return "%s for %s" % (show(x), s)


@step(2)
def copy_of(f, rnd):
    """after `a = b;`: a for b in one place, or b for a"""
    dd = f.decls()
    todo = []
    for b in f.blocks():
        for i, s in enumerate(b.c):
            a = assign_of(s)
            n, e = (ident(s.v[2]), s.c[0]) if s.k == "decl" and s.v[4] == "=" and not s.v[3] and "&" not in s.v[1] else a if a else (None, None)
            if n is None or n.k != "id" or n.v not in dd or is_const(e) or not quiet(e) or e.k == "raw":
                continue
            want, txt = use(e), show(e)
            for st in b.c[i + 1:]:
                u = use(st)
                inside = [x for x in st.walk() if show_safe(x) == txt and x.k == e.k]
                back = [x for x in st.walk() if x.k == "id" and x.v == n.v]
                simple = st.k in ("ex", "decl")
                lost = any(same_place(p, q) for p in u.w for q in want.r | {(n.v,)})
                if lost and not simple:
                    break
                left = [id(st.c[0].c[0])] if st.k == "ex" and st.c[0].k == "as" else []
                todo += [(x, n.copy()) for x in inside if id(x) not in left] + [(x, e.copy()) for x in back if id(x) not in left]
                if lost:
                    break
    if todo:
        x, new = rnd.choice(todo)
        s = show(x)
        x.put(new)
        return "%s for %s" % (show(x), s)


def show_safe(x):
    try:
        return show(x)
    except (No, KeyError, TypeError, AttributeError):
        return None


@step(3)
def width(f, rnd):
    """width and sign of a local variable"""
    todo = [d for ds in f.decls().values() for d in ds if d.v[0] in INTS + ["bool"] and not d.v[1] and not d.v[3]]
    if todo:
        d = rnd.choice(todo)
        t = rnd.choice([x for x in INTS + ["bool"] if x != d.v[0]])
        s = d.v[0]
        d.v = (t,) + d.v[1:]
        return "%s %s for %s" % (t, d.v[2], s)


@step(1.5)
def loop(f, rnd):
    """for  <->  while,  for (int i = 0; ...)  <->  int i; for (i = 0; ...)"""
    todo = [(b, i, s) for b in f.blocks() for i, s in enumerate(b.c) if s.k in ("for", "while")]
    if not todo:
        return
    b, i, s = rnd.choice(todo)
    r = rnd.random()
    if s.k == "for" and s.c[0].k == "decl" and r < 0.6:
        d = s.c[0]
        s.c[0] = N("as", "=", [ident(d.v[2]), d.c[0]])
        new = N("decl", d.v[:4] + ("",))
        where, k = (b, i) if rnd.random() < 0.5 else (f.body, 0)
        if any(x.k == "decl" and x.v[2] == d.v[2] for x in where.c):
            if any(x.k == "decl" and x.v[:4] == d.v[:4] for x in where.c):
                return "variable of the loop shared: " + d.v[2]
            return
        where.c.insert(k, new)
        return "variable of the loop outside: " + d.v[2]
    if s.k == "for" and s.c[0].k == "as" and s.c[0].c[0].k == "id" and r < 0.6:
        n = s.c[0].c[0].v
        d = f.decls().get(n)
        if not d or len(d) > 1 or d[0].c or d[0].v[3]:
            return
        loops = [x for x in f.body.walk() if x.k == "for" and x.c[0].k == "as" and x.c[0].c[0].k == "id" and x.c[0].c[0].v == n]
        if sum(count(x, n) for x in loops) != count(f.body, n):
            return
        for x in loops if rnd.random() < 0.7 else loops[:1]:
            x.c[0] = N("decl", d[0].v[:4] + ("=",), [x.c[0].c[1]])
        if sum(1 for x in loops if x.c[0].k == "as") == 0:
            for q in f.blocks():
                q.c = [x for x in q.c if x is not d[0]]
        return "variable of its own in the loop: " + n
    if any(x.k == "jump" and x.v == "continue" for x in s.walk()):
        return
    if s.k == "for":
        init = [] if s.c[0].k == "none" else [s.c[0] if s.c[0].k == "decl" else N("ex", None, [s.c[0]])]
        if init and init[0].k == "decl" and len(f.decls()[init[0].v[2]]) > 1:
            return
        body = N("block", None, s.c[3].c + ([] if s.c[2].k == "none" else [N("ex", None, [s.c[2]])]))
        b.c[i:i + 1] = init + [N("while", None, [s.c[1] if s.c[1].k != "none" else N("num", "1"), body])]
        return "while for a for"
    last = s.c[1].c[-1] if s.c[1].c else None
    if last and last.k == "ex" and last.c[0].k in ("post", "un", "as"):
        body = N("block", None, s.c[1].c[:-1])
        first = b.c[i - 1] if i else None
        if first and assign_of(first):
            b.c[i - 1:i + 1] = [N("for", None, [first.c[0], s.c[0], last.c[0], body])]
        else:
            b.c[i] = N("for", None, [N("none"), s.c[0], last.c[0], body])
        return "for in place of a while"


@step(2)
def own_variable(f, rnd):
    """one variable for several blocks  <->  one in each block"""
    dd = f.decls()
    if rnd.random() < 0.5:
        todo = [(b, d) for b in f.blocks() for d in b.c if d.k == "decl" and not d.c]
        rnd.shuffle(todo)
        for b, d in todo:
            n = d.v[2]
            users = [x for x in b.c if x is not d and count(x, n)]
            while len(users) == 1 and (users[0].k == "block" or users[0].k == "if" and not count(users[0].c[0], n)):
                users = [x for x in users[0].c if count(x, n)]
            filled = (lambda x: first_is_write(x, n) is True or first_call_fills(x, n)) if d.v[3] or not d.v[1] and d.v[0] not in BASIC else lambda x: first_is_write(x, n) is True
            if len(users) < 2 or not all(filled(x) for x in users):
                continue
            while rnd.random() < 0.7:                   # also in the branches of an if inside
                more = []
                for x in users:
                    y = x
                    while y.k in ("block", "if"):
                        z = [w for w in y.c if count(w, n)]
                        if len(z) != 1:
                            break
                        y = z[0]
                    more += z if y.k == "if" and not count(y.c[0], n) and len(z) > 1 and all(filled(w) for w in z) else [x]
                if len(more) == len(users):
                    break
                users = more
            into = []
            for x in users:
                bl = [y for y in x.walk() if y.k == "block" and count(y, n) == count(x, n)]
                if not bl or not filled(bl[-1]):
                    break
                into.append(bl[-1])
            else:
                for x in into:
                    x.c.insert(0, d.copy())
                b.c = [x for x in b.c if x is not d]
                return "a variable %s in each block" % n
    todo = [n for n, d in dd.items() if len(d) > 1 and len({x.v[:4] for x in d}) == 1 and "&" not in d[0].v[1] and not (d[0].v[3] and any(x.c for x in d))]
    if not todo:
        return
    n = rnd.choice(todo)
    ds = dd[n]
    if n in f.params or any(x.k == "decl" and x.v[2] == n for x in f.body.c):
        return
    for b in f.blocks():
        for i, s in enumerate(b.c):
            if any(s is d for d in ds):
                b.c[i] = N("ex", None, [N("as", "=", [ident(n), s.c[0]])], s.com) if s.c else N("raw", "")
            elif s.k == "for" and any(s.c[0] is d for d in ds):
                s.c[0] = N("as", "=", [ident(n), s.c[0].c[0]])
        b.c = [x for x in b.c if not (x.k == "raw" and not x.v)]
    f.body.c.insert(0, N("decl", ds[0].v[:4] + ("",)))
    return "one variable %s for all blocks" % n


@step(1)
def share(f, rnd):
    """a second variable of the same type that begins when the first one is finished: one for both"""
    dd = {n: d[0] for n, d in f.decls().items() if len(d) == 1 and not d[0].v[3] and "&" not in d[0].v[1] and "static" not in d[0].v[0]}
    seq = order(f.body)
    at = {}
    for k, x in enumerate(seq):
        if x.k == "id":
            at.setdefault(x.v, []).append(k)
    todo = [(a, b) for a in dd for b in dd if a != b and dd[a].v[:2] == dd[b].v[:2] and a in at and b in at and at[a][-1] < at[b][0]]
    if not todo:
        return
    a, b = rnd.choice(todo)
    tops = [x for x in f.body.c if count(x, a) or count(x, b)]
    if any(x.k in ("for", "while", "do") and count(x, a) and count(x, b) for x in tops):
        return
    if first_is_write(f.body, b) is not True:
        return
    home = next((q for q in f.blocks() if any(x is dd[a] for x in q.c)), None)
    if home is None or count(home, b) != count(f.body, b):
        return
    for q in f.blocks():
        for i, x in enumerate(q.c):
            if x is dd[b]:
                q.c[i] = N("ex", None, [N("as", "=", [ident(a), x.c[0]])]) if x.c else N("raw", "")
            elif x.k == "for" and x.c[0] is dd[b]:
                x.c[0] = N("as", "=", [ident(a), x.c[0].c[0]])
        q.c = [x for x in q.c if not (x.k == "raw" and not x.v)]
    for x in f.body.walk():
        if x.k == "id" and x.v == b:
            x.v = a
    return "%s used again for %s" % (a, b)


@step(1.5)
def choice(f, rnd):
    """x = c ? a : b;  <->  if (c) x = a; else x = b;  <->  x = b; if (c) x = a;"""
    todo = []
    for b in f.blocks():
        for i, s in enumerate(b.c):
            a = assign_of(s)
            if a and a[1].k == "tern":
                todo.append((b, i, "open"))
            if s.k == "decl" and s.c and s.c[0].k == "tern" and s.v[4] == "=":
                todo.append((b, i, "opend"))
            if s.k == "if" and all(len(x.c) == 1 and assign_of(x.c[0]) for x in s.c[1:]):
                if len(s.c) == 3 and show(assign_of(s.c[1].c[0])[0]) == show(assign_of(s.c[2].c[0])[0]):
                    todo += [(b, i, "close"), (b, i, "first")]
                p = i and assign_of(b.c[i - 1])
                if len(s.c) == 2 and p and show(p[0]) == show(assign_of(s.c[1].c[0])[0]) and quiet(p[1]):
                    todo.append((b, i, "else"))
    if not todo:
        return
    b, i, how = rnd.choice(todo)
    s = b.c[i]
    put = lambda l, r: N("block", None, [N("ex", None, [N("as", "=", [l.copy(), r])])])
    if how in ("open", "opend"):
        l, t = (ident(s.v[2]), s.c[0]) if how == "opend" else assign_of(s)
        new = [N("if", None, [t.c[0], put(l, t.c[1]), put(l, t.c[2])], s.com)]
        b.c[i:i + 1] = ([N("decl", s.v[:4] + ("",))] if how == "opend" else []) + new
        return "if for ?: " + show(l)
    l, r = assign_of(s.c[1].c[0])
    if how == "close":
        b.c[i] = N("ex", None, [N("as", "=", [l, N("tern", None, [s.c[0], r, assign_of(s.c[2].c[0])[1]])])], s.com)
        return "?: for if: " + show(l)
    if how == "first":
        if any(show_safe(x) == show(l) for x in list(s.c[0].walk()) + list(r.walk())) or not quiet(assign_of(s.c[2].c[0])[1]):
            return
        b.c[i:i + 1] = [s.c[2].c[0], N("if", None, s.c[:2], s.com)]
        return "one value first: " + show(l)
    if any(show_safe(x) == show(l) for x in list(s.c[0].walk()) + list(r.walk())):
        return
    b.c[i - 1:i + 1] = [N("if", None, s.c + [N("block", None, [b.c[i - 1]])], s.com)]
    return "both values in the if: " + show(l)


@step(1.5)
def common(f, rnd):
    """a statement that ends (or begins) both branches of an if  <->  once behind (in front of) it"""
    local, taken = f.scan()
    todo = []
    for b in f.blocks():
        for i, s in enumerate(b.c):
            if s.k != "if" or len(s.c) != 3:
                continue
            p, q = s.c[1].c, s.c[2].c
            if p and q and p[-1].k == q[-1].k == "ex" and show(p[-1].c[0]) == show(q[-1].c[0]):
                todo.append((b, i, "behind"))
            if p and q and p[0].k == q[0].k == "ex" and show(p[0].c[0]) == show(q[0].c[0]) and not clash(use(s.c[0]), use(p[0]), local, taken):
                todo.append((b, i, "front"))
            if i + 1 < len(b.c) and b.c[i + 1].k == "ex" and not any(x and x[-1].k in ("ret", "jump") for x in (p, q)):
                todo.append((b, i, "both"))
    if not todo:
        return
    b, i, how = rnd.choice(todo)
    s = b.c[i]
    if how == "behind":
        x = s.c[1].c.pop()
        s.c[2].c.pop()
        b.c.insert(i + 1, x)
    elif how == "front":
        x = s.c[1].c.pop(0)
        s.c[2].c.pop(0)
        b.c.insert(i, x)
    else:
        x = b.c.pop(i + 1)
        s.c[1].c.append(x)
        s.c[2].c.append(x.copy())
    return "%s: %s" % ({"behind": "once behind the if", "front": "once in front of the if", "both": "in both branches"}[how], brief(x))


@step(1)
def index(f, rnd):
    """&a[i]  <->  a + i,  a[i]  <->  *(a + i) for a pointer that is moved on"""
    todo = []
    for x in f.body.walk():
        if x.k == "un" and x.v == "&" and x.c[0].k == "idx":
            i = x.c[0]
            todo.append((x, i.c[0].copy() if i.c[1].k == "num" and i.c[1].v == "0" else N("bin", "+", [i.c[0], i.c[1]])))
        elif x.k == "bin" and x.v == "+" and (f.typ(x.c[0]) or "").endswith("*"):
            todo.append((x, N("un", "&", [N("idx", None, x.c)])))
        elif x.k == "un" and x.v == "*" and x.c[0].k == "bin" and x.c[0].v == "+":
            todo.append((x, N("idx", None, x.c[0].c)))
        elif x.k == "un" and x.v == "*" and x.c[0].k == "id":
            todo.append((x, N("idx", None, [x.c[0], N("num", "0")])))
        elif x.k == "mem" and x.v[0] == "->" and x.c[0].k == "un" and x.c[0].v == "&":
            todo.append((x, N("mem", (".", x.v[1]), [x.c[0].c[0]])))
    if todo:
        x, n = rnd.choice(todo)
        s = show(x)
        x.put(n)
        return "%s for %s" % (show(x), s)


@step(1)
def reference(f, rnd):
    """T* p = &x;  <->  T& p = x;"""
    dd = f.decls()
    todo = [d for ds in dd.values() for d in ds if len(ds) == 1 and d.v[4] == "=" and not d.v[3] and not writes(f.body, d.v[2]) and (
        d.v[1] == "&" or d.v[1] == "*" and d.c[0].k == "un" and d.c[0].v == "&")]
    if not todo:
        return
    d = rnd.choice(todo)
    n = d.v[2]
    if d.v[1] == "&":
        for x in list(f.body.walk()):
            if x.k == "mem" and x.v[0] == "." and x.c[0].k == "id" and x.c[0].v == n:
                x.v = ("->", x.v[1])
                x.c[0] = N("id", n + "\0")
        for x in f.body.walk():
            if x.k == "id" and x.v == n:
                x.put(N("un", "*", [ident(n + "\0")]))
        for x in f.body.walk():
            if x.k == "id" and x.v == n + "\0":
                x.v = n
        d.v, d.c = d.v[:1] + ("*",) + d.v[2:], [N("un", "&", d.c)]
        return "pointer %s for a reference" % n
    good = 0
    for x in f.body.walk():
        if x.k == "mem" and x.v[0] == "->" and x.c[0].k == "id" and x.c[0].v == n or x.k == "un" and x.v == "*" and x.c[0].k == "id" and x.c[0].v == n:
            good += 1
    if good != count(f.body, n):
        return
    for x in list(f.body.walk()):
        if x.k == "mem" and x.v[0] == "->" and x.c[0].k == "id" and x.c[0].v == n:
            x.v = (".", x.v[1])
        elif x.k == "un" and x.v == "*" and x.c[0].k == "id" and x.c[0].v == n:
            x.put(ident(n))
    d.v, d.c = d.v[:1] + ("&",) + d.v[2:], [d.c[0].c[0]]
    return "reference %s for a pointer" % n


@step(1)
def cast(f, rnd):
    """a cast between numbers left out, put in, or to another type"""
    if rnd.random() < 0.4:
        todo = exprs(f, lambda x: x.k == "cast" and x.v in BASIC)
        if todo:
            x = rnd.choice(todo)
            s = show(x)
            if rnd.random() < 0.6:
                x.put(x.c[0])
                return "no cast: " + s
            x.v = rnd.choice(["float"] + INTS)
            return "%s for %s" % (show(x), s)
    todo = []
    for x in f.body.walk():
        if x.k == "bin" and x.v != ",":
            todo += [(x, i) for i in (0, 1)]
        elif x.k == "as" or x.k == "decl" and x.v[4] == "=" and not x.v[3]:
            todo.append((x, len(x.c) - 1))
    todo = [(x, i, f.typ(x.c[i])) for x, i in todo if x.c[i].k in ("id", "mem", "idx", "call", "bin")]
    todo = [y for y in todo if y[2] in ("float", "f32") or y[2] in INTS]
    if todo:
        x, i, t = rnd.choice(todo)
        x.c[i] = N("cast", rnd.choice([y for y in (["u32", "int"] if t in ("float", "f32") else ["float", "float"] + INTS) if y != t]), [x.c[i]])
        return "cast: " + show(x.c[i])


@step(1)
def block_scope(f, rnd):
    """a declaration at the top of the function  <->  in front of its first use"""
    todo = [(b, i, d) for b in f.blocks() for i, d in enumerate(b.c) if d.k == "decl" and (not d.c or is_const(d.c[0]))]
    if not todo:
        return
    b, i, d = rnd.choice(todo)
    rest = [x for x in b.c if x is not d]
    k = next((k for k, x in enumerate(rest) if count(x, d.v[2])), None)
    if k is None:
        return
    if k == i:
        k = 0
        while k < i and rnd.random() < 0.9 and rest[k].k == "decl":
            k += 1
        k = rnd.randrange(k + 1)
    if k == i:
        return
    b.c = rest[:k] + [d] + rest[k:]
    return "declaration of %s to another place" % d.v[2]


@step(1, True)
def once(f, rnd):
    """do { ... } while (0) around a statement"""
    b = rnd.choice(f.blocks())
    todo = [i for i, x in enumerate(b.c) if x.k in ("ex", "if", "for")]
    if todo:
        i = rnd.choice(todo)
        b.c[i] = N("do", None, [N("block", None, [b.c[i]]), N("num", "0")])
        return "do { } while (0): " + brief(b.c[i].c[0].c[0])


@step(1, True)
def self_copy(f, rnd):
    """x = x;"""
    todo = [(b, d) for b in f.blocks() for d in b.c if d.k == "decl" and not d.v[3] and d.v[0] in BASIC]
    if todo:
        b, d = rnd.choice(todo)
        i = next(k for k, x in enumerate(b.c) if x is d)
        b.c.insert(rnd.randrange(i + 1, len(b.c) + 1), N("ex", None, [N("as", "=", [ident(d.v[2]), ident(d.v[2])])]))
        return "%s = %s" % (d.v[2], d.v[2])


@step(1, True)
def dead_test(f, rnd):
    """an empty test of a variable"""
    todo = [(b, d) for b in f.blocks() for d in b.c if d.k == "decl" and not d.v[3] and d.v[0] in BASIC]
    if todo:
        b, d = rnd.choice(todo)
        i = next(k for k, x in enumerate(b.c) if x is d)
        b.c.insert(rnd.randrange(i + 1, len(b.c) + 1), N("if", None, [ident(d.v[2]), N("block")]))
        return "empty test of " + d.v[2]


def brief(s):
    out = []
    lines(s, 0, out)
    return next((x for x in out if not x.startswith(("//", "/*"))), "")[:70]


def change(f, rnd, n, names):
    """A copy of f after n steps of these names; None when no step found a place."""
    g = f.copy()
    done = 0
    for _ in range(12 * n):
        name = rnd.choices(names, [WEIGHT[x] for x in names])[0]
        try:
            h = g.copy()
            what = (STEPS.get(name) or ODD[name])(h, rnd)
        except (No, IndexError):
            continue
        if what:
            h.log.append("%s: %s" % (name, what))
            g, done = h, done + 1
            if done == n:
                break
    return g if done else None
