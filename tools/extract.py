#!/usr/bin/env python3
"""Take the files the decompilation needs out of the disc image. Runs on the host (plain
Python 3, no packages) because the image is large.

    python tools/extract.py [IMAGE]         the image (without a name: iso/*.iso) -> disc/
    python tools/extract.py [IMAGE] --list  every file on the disc and every entry of GODOFWAR.TOC

disc/    the boot ELF SCUS_973.99, which is the whole program, and SYSTEM.CNF

The image is only read. The files must have the hashes of config/checksums.sha1, else nothing is written: it is
another version of the game or a damaged image. That file is written only where there is none.
"""
import glob
import hashlib
import os
import struct
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SEC = 2048
TOC = "GODOFWAR.TOC"


class Iso:
    def __init__(self, path):
        self.f = open(path, "rb")
        pvd = self.at(16 * SEC, SEC)
        assert pvd[1:6] == b"CD001", "not an ISO9660 image"
        self.files = {}
        self._dir(struct.unpack("<I", pvd[158:162])[0], struct.unpack("<I", pvd[166:170])[0], "")

    def at(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    def _dir(self, lba, size, base):
        d, i, k = self.at(lba * SEC, size), 0, 0
        while i < len(d):
            n = d[i]
            if n == 0:
                i = (i // SEC + 1) * SEC
                continue
            r = d[i:i + n]
            i += n
            k += 1
            if k <= 2:
                continue
            name = r[33:33 + r[32]].decode("latin1").split(";")[0]
            a, s = struct.unpack("<I", r[2:6])[0], struct.unpack("<I", r[10:14])[0]
            if r[25] & 2:
                self._dir(a, s, base + name + "/")
            else:
                self.files[base + name] = (a * SEC, s)


def contents(iso):
    """[(name, part, size, sector)] of GODOFWAR.TOC: 24 bytes each, up to the first one without a name."""
    d, out = iso.at(*iso.files[TOC]), []
    for i in range(0, len(d) - 23, 24):
        name, part, size, sector = struct.unpack_from("<12s3I", d, i)
        if not name[0]:
            break
        out.append((name.split(b"\0")[0].decode("latin1"), part, size, sector))
    return out


def put(path, data):
    p = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return hashlib.sha1(data).hexdigest()


def main():
    isos = [a for a in sys.argv[1:] if not a.startswith("--")] or glob.glob(os.path.join(ROOT, "iso", "*.iso"))
    if len(isos) != 1:
        sys.exit("expected exactly one disc image, as the argument or in iso/, found %d" % len(isos))
    iso = Iso(isos[0])
    if "--list" in sys.argv:
        for n, (o, s) in iso.files.items():
            print("%12d  %s" % (s, n))
        for n, part, s, a in contents(iso):
            print("%12d  %s/%s  part %d, sector %d" % (s, TOC, n, part, a))
        return
    sums, out = [], []
    for n, (o, s) in iso.files.items():
        if n != "SYSTEM.CNF" and not n.startswith("SCUS"):
            continue
        data = iso.at(o, s)
        out.append(("disc/" + n, data))
        if n.startswith("SCUS"):
            sums.append((hashlib.sha1(data).hexdigest(), n))
    known = os.path.join(ROOT, "config/checksums.sha1")
    if os.path.exists(known):
        with open(known) as f:
            want = {tuple(x.split(None, 1)) for x in f.read().splitlines() if x.strip()}
        if want != set(sums):
            sys.exit("this is not the disc the source was made from (SCUS-973.99, USA), nothing written; different: "
                     + ", ".join(sorted({n for _, n in want ^ set(sums)})[:8]))
    for path, data in out:
        put(path, data)
    if os.path.exists(known):
        print("%d files -> disc/, the hash of the boot ELF is right" % len(out))
        return
    os.makedirs(os.path.join(ROOT, "config"), exist_ok=True)
    with open(known, "w", newline="\n") as f:
        f.write("".join("%s  %s\n" % x for x in sums))
    print("%d files -> disc/, %d hash -> config/checksums.sha1" % (len(out), len(sums)))


if __name__ == "__main__":
    main()
