#!/usr/bin/env python3
"""The game's assembler: runs SN's ps2eeas and makes up for its differences to the game's code.

    tools/dk.sh python3 tools/ps2as.py PS2EEAS.EXE [ps2eeas options] -o OUT.o IN.s

tools/cc.py calls it as the last step of a compile.

1. Nops. The assembler at hand puts a nop between an `mtc1` and an instruction that uses the register, also in the
   lui, ori, mtc1 that it makes of `li.s`, and up to two between a `div.s`, `sqrt.s` or `rsqrt.s` and a label or a
   conditional branch beside it. The game has none of them (mtc1: 2,068 places against 2; li.s: 401 against 0; divisions:
   41 behind a label and 69 right in front of a conditional branch). So these instructions go to it as plain words.
   All else, also the nops that fill up a short loop to 7 instructions, stays as this assembler makes it.
2. Names. The compiler ends the names of a file's static constructor and destructor functions with
   random letters (`_GLOBAL_$I$...cpp8Mbaaa`): they are cut off, so that the same source always gives the same object.
   The function that both call has the same name in every file: it gets the file's name behind it,
   `__static_initialization_and_destruction_0$<file>`.

The assembler reads its source file with an overlapped read, which wibo 1.2.0 gives to a thread of its own.
wibo stores the result of such a read without the lock that the waiting side holds. Now and then, mostly
when the PC is busy, the end of the read is therefore missed and the assembler waits forever, or it sees the end
before the size and says "Could not read file". When wibo cannot open what its threads need, it reads the
file directly, and nothing can be missed: run() allows only as many open files as the assembler itself needs.
"""
import os
import re
import resource
import struct
import subprocess
import sys

FILES = 4                                                 # stdin, stdout, stderr and one file at a time
MTC1 = re.compile(r"mtc1\s+\$(\d+),\s*\$f(\d+)")
LI_S = re.compile(r"li\.s\s+\$f(\d+),\s*([-+.\deE]+)")
DIV = re.compile(r"(div|sqrt|rsqrt)\.s\s+\$f(\d+),\s*\$f(\d+)(?:,\s*\$f(\d+))?")
LINE = re.compile(r"^([ \t]*)((?:mtc1|li\.s|div\.s|sqrt\.s|rsqrt\.s)[ \t][^#;\n]*?)([ \t]*(?:#.*)?)$", re.M)
CTOR = re.compile(r"(_GLOBAL_\$([IDFN])\$\d?[\w.$]*?([^_./\\]\w*\.(?:cpp|cc|c|C)))[A-Za-z0-9]{6}(?![\w.$])")


def rename(text, stem):
    text = re.sub(r"(__static_initialization_and_destruction_0)(?![\w.$])", lambda m: m[1] + "$" + stem, text)
    return CTOR.sub(lambda m: m[1], text)


def encode(text):
    """The words of one instruction that the assembler may not see; [] = it is written in a way that this does not know."""
    m = MTC1.fullmatch(text)
    if m:
        return [0x44800000 | int(m[1]) << 16 | int(m[2]) << 11]
    m = LI_S.fullmatch(text)
    if m:                                                 # zero comes from $0, everything else goes through $1
        x, = struct.unpack("<I", struct.pack("<f", float(m[2])))
        via = [0x3C010000 | x >> 16] + ([0x34210000 | x & 0xFFFF] if x & 0xFFFF else []) if x else []
        return via + [0x44800000 | bool(x) << 16 | int(m[1]) << 11]
    m = DIV.fullmatch(text)
    if m and (m[4] is None) == (m[1] == "sqrt"):
        fd, fs, ft = int(m[2]), 0 if m[4] is None else int(m[3]), int(m[4] or m[3])
        return [0x46000000 | ft << 16 | fs << 11 | fd << 6 | {"div": 3, "sqrt": 4, "rsqrt": 22}[m[1]]]
    return []


def words(text):
    def line(m):
        w = encode(m[2])
        return "%s.word %s # %s" % (m[1], ",".join("0x%08x" % x for x in w), m[2]) if w else m[0]
    return LINE.sub(line, text)


def few_files():
    resource.setrlimit(resource.RLIMIT_NOFILE, (FILES, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))


def run(exe, opts, src, dst):
    p = subprocess.run(["wibo", exe, *opts, "-o", dst, src], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, preexec_fn=few_files)
    log = "\n".join(x for x in p.stdout.decode("latin-1").split("\n")
                    if x.strip() and not re.match(r"ps2eeas version|First pass|Second pass", x))
    if p.returncode or not os.path.exists(dst):
        sys.exit("%s\nps2eeas: exit %d" % (log, p.returncode))
    return log


def main(argv):
    exe, rest = argv[0], argv[1:]
    k = rest.index("-o")
    dst, src = rest[k + 1], rest[k + 2]
    opts = rest[:k] + rest[k + 3:]
    with open(src, encoding="latin-1", newline="") as f:
        text = f.read().replace("\r\n", "\n")
    tmp = src + ".fixed.s"
    with open(tmp, "w", encoding="latin-1", newline="\n") as f:
        f.write(words(rename(text, os.path.splitext(os.path.basename(src))[0])))
    log = run(exe, opts, tmp, dst)
    os.unlink(tmp)
    if log:
        print(log.replace(tmp, src), file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
