# State

**Where we are: 0.00% (25 December 2026): set up, nothing decompiled yet.** 3,933 distinct game functions, 1,345,932 bytes (with their
repeats 5,685 functions, 1,472,292 bytes). The whole program is rebuilt byte for byte from assembly.

**Next steps**
1. Phase 0 of `process/queue.md` (foundation): F1 to F5 side by side. No research first: it is done and built into these files.
2. Then the pilots (phase 1), then mass work.

## What is known (measured during the set-up)

- One program, `SCUS_973.99` (1,911,580 bytes). Nothing else on the disc is code for the main processor (the whole image was searched).
- **The game was compiled as ONE source file** (0x100200-0x26b6d0). None of its 1,031 texts exists twice, and some are used by functions more than 256 KB apart; there is one
  global constructor entry (0x26b6b0, its body 0x2345e0); `.rodata` holds all constants in the order of the code, then all 541 virtual tables. What we call files are
  pieces that one main file included. Behind 0x2345e0 stand 1,835 functions (212 KB), probably mostly inline functions written out at the end.
- **No names at all**: no symbols, no type information. Sources of names: `process/notes/names_evidence.md` (61 script functions, about 30 engine parts, settings that name members, the data archive).
- **Compiler**: SN GCC 2.95.3 build 1.36, C++, `-Os -G0 -fno-exceptions -fno-rtti -mvu0-use-vf0-vf31`: 23 of 31 samples match, the next best build 13 (`docs/compiler.md`). Open: the other eight.
- **Vector code**: 664 distinct game functions with 532 KB (40%) hold VU0 instructions. The compiler chose the registers, so they are inline helpers, not functions in assembly. **None matches
  yet**: part F2 is the most important one (`process/notes/vector_blocks.md`).
- The linker removed unused functions in units of 8 bytes: 694 leftovers in the game (`process/notes/removed.csv`).
- Pieces: borders are not proven; 29 likely, 161 guesses, perhaps 60 to 190 pieces (`process/notes/file_borders.csv`).
- 541 virtual tables, 4,682 slots, 19 families, 320 tables alone (`process/notes/vtables.csv`). 17 functions have more than 1,000 instructions, the largest 4,230 (0x111760).
- 283 groups of equal functions with 1,752 repeats. 24 programs of the vector units in `.data` (0x2a6208-0x2b0fb0).
- Libraries behind 0x26b6d0 (989snd, Sony SDK, gcc, newlib; 834 functions): 335 names certain, 91 likely. They stay assembly and do not count.

## Decisions

- **One file, many pieces.** While the work runs, each piece is compiled alone and its functions go to their place, so lanes do not wait for each other. At every checkpoint all pieces are
  also compiled as one file, as the original was; a function that matches alone but not there is reported and repaired. At the end only that one file is built.
- Every distinct game function counts once. Every lane lands its own work. Parts of 20 to 30 KB, groups of near-copies first, headers before the parts that need them (`process/playbook.md` §4).
- Agents stop at 240,000 to 300,000 tokens of context; `.claude/hooks/agent_guard.py` enforces it and refuses waiting loops.

## Approvals by the user

| what | state |
| --- | --- |
| Publishing on GitHub, every landing at once | allowed |
| Compiler builds in `tools/compilers/` | there already, nothing to download |
| Small assembly helpers that the original programmers wrote themselves (here: the vector helpers) | only when certain: the four conditions of `CLAUDE.md` §4; none so far |

## Progress log (one line per checkpoint)

- 2026-12-25: set up; the program is identical from assembly.
