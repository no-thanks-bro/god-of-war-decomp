#!/usr/bin/env python3
"""Update the progress display of README.md: the row of blocks and the sentence under it.

    tools/progress_svg.py "<progress line>" ["<apart line>"]

The two lines are what tools/progress.py / tools/verify.sh print:

    progress: 25.000% of game code in matching C (635,162 / 2,540,648 bytes; 1589 / 6356 functions)
    apart: 1 / 2 functions that are as a whole assembly (100 / 200 bytes), not in the number above

Writes
  - docs/progress-dark.svg and docs/progress-light.svg (README.md picks one by the
    reader's colour scheme): 50 blocks and nothing else - no frame, no text, transparent
    background - so that the image stretches to the width of the README's text. One
    block = 2 % of the game's code bytes; the block in progress is drawn half-lit;
  - the sentences between the `progress:begin` / `progress:end` markers of README.md: the progress,
    and the functions that are assembly in the original too and are not part of the number.

The output depends only on the numbers, so running it twice changes nothing.
Do not edit the two images or that sentence by hand.
"""
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
THEMES = {
    "dark": dict(track="#21262d", fill="#3fb950"),
    "light": dict(track="#e1e6eb", fill="#1a7f37"),
}
W, H, BLOCKS, GAP, RX = 1000, 18, 50, 4, 3
BEGIN, END = "<!-- progress:begin -->", "<!-- progress:end -->"


def parse(line):
    m = re.search(r"\(\s*([\d,]+)\s*/\s*([\d,]+)\s*bytes;\s*([\d,]+)\s*/\s*([\d,]+)\s*functions\s*\)", line)
    if not m:
        sys.exit("progress_svg.py: cannot read the progress line: %r" % line)
    return [int(g.replace(",", "")) for g in m.groups()]


def parse_apart(line):
    m = re.match(r"apart: ([\d,]+) / ([\d,]+) functions .*\(([\d,]+) / ([\d,]+) bytes\)", line)
    if not m:
        sys.exit("progress_svg.py: cannot read the line of the functions counted apart: %r" % line)
    return [int(g.replace(",", "")) for g in m.groups()]


def draw(t, frac):
    step = 100.0 / BLOCKS
    full = int(frac * 100 // step)
    part = (frac * 100 - full * step) / step
    bw = (W - (BLOCKS - 1) * GAP) / BLOCKS
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" '
           'aria-label="%.2f%% of the game code is matching C">' % (W, H, W, H, frac * 100)]
    for i in range(BLOCKS):
        x = i * (bw + GAP)
        if i < full:
            fill, extra = t["fill"], ""
        elif i == full and part > 0:
            out.append('<rect x="%.2f" y="0" width="%.2f" height="%d" rx="%d" fill="%s"/>' % (x, bw, H, RX, t["track"]))
            fill, extra = t["fill"], ' opacity="%.2f"' % (0.25 + 0.6 * part)
        else:
            fill, extra = t["track"], ""
        out.append('<rect x="%.2f" y="0" width="%.2f" height="%d" rx="%d" fill="%s"%s/>' % (x, bw, H, RX, fill, extra))
    out.append("</svg>")
    return "\n".join(out) + "\n"


def sentence(nbytes, tbytes, nfuncs, tfuncs):
    return ("**%.2f%%** of the game's code is matching C: {:,} of {:,} functions, {:,} of {:,} bytes."
            % (nbytes * 100.0 / tbytes)).format(nfuncs, tfuncs, nbytes, tbytes)


def sentence_apart(nfuncs, tfuncs, nbytes, tbytes):
    return ("Not part of this number: {:,} functions ({:,} bytes) that are written in assembly in the original game "
            "too, for the vector unit of the PS2, not in C++. {:,} of them ({:,} bytes) are done.").format(tfuncs, tbytes, nfuncs, nbytes)


def update_readme(line):
    path = os.path.join(ROOT, "README.md")
    with open(path, encoding="utf-8", newline="") as f:
        s = f.read()
    a, b = s.find(BEGIN), s.find(END)
    if a < 0 or b < a:
        sys.exit("progress_svg.py: README.md has no progress:begin / progress:end markers")
    nl = "\r\n" if "\r\n" in s else "\n"
    new = s[:a] + BEGIN + nl + line.replace("\n", nl) + nl + s[b:]
    if new != s:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    nbytes, tbytes, nfuncs, tfuncs = parse(sys.argv[1])
    text = sentence(nbytes, tbytes, nfuncs, tfuncs)
    apart = parse_apart(sys.argv[2]) if len(sys.argv) == 3 and sys.argv[2] else [0, 0, 0, 0]
    if apart[1]:
        text += "\n\n" + sentence_apart(*apart)
    for name, t in THEMES.items():
        path = os.path.join(ROOT, "docs", "progress-%s.svg" % name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(draw(t, nbytes / tbytes))
    update_readme(text)
    print("README progress updated: docs/progress-dark.svg docs/progress-light.svg and the sentence (%.2f%%)"
          % (nbytes * 100.0 / tbytes))


if __name__ == "__main__":
    main()
