# Matching guide

How to do one function and one file here. "(open)" = not proven for this game yet: whoever proves it removes the mark. Max 110 lines.

## The game's build

- One program, C++, SN GCC 2.95.3 build 1.36, `-Os -G0 -fno-exceptions -fno-rtti -mvu0-use-vf0-vf31` (`config/compiler.json`, `docs/compiler.md`). No gp-relative access.
- **Everything was compiled as one source file.** Our files are pieces of it: one set of flags for all; a text or constant exists once for the whole game, at the place of its first user; every static name and
  macro is unique; what a piece includes, all later ones see. A piece is compiled alone while we work and together with all others at each checkpoint: both must match.
- `-Os`: loops are neither turned round nor strength-reduced, small loops are not unrolled, functions called more than once are inlined only when they say `inline` or stand in the class.
- Types: `bool` is 4 bytes, `long` 8, `long long` 16; `float` constants need the `f`. Virtual tables: entries of 8 bytes {delta, index, function}, the first one empty (no type information).
- **No names on the disc**: a function is `func_ADDRESS` until we name it. Where names come from: `process/notes/names_evidence.md`.
- **Order in the program**: ordinary functions in source order up to 0x2345e0 (the constructor of all globals), behind it the inline functions, virtual ones included, that the compiler writes at the end.
- **The linker removed unused functions** in units of 8 bytes: one with an odd number of instructions left its last word and a zero word (`process/notes/removed.csv`).
- Libraries behind 0x26b6d0 (`kind` = `lib` in `config/functions.csv`) stay assembly and are not counted.

## One function

All tools run as `tools/dk.sh python3 tools/X.py`; each explains itself at the top of its file. FUNC = address or given name.

1. `card.py FUNC`: arguments, class, callees, data, callers, similar finished functions, assembly. Shorter: `--only asm,calls`, `--skip near,callers`. The rest of a cut output is in `build/last/card.txt`.
2. `similar.py FUNC --text`: the source of the nearest function that matches. Start from it, not from an empty page.
3. No name tells the parameters: `abi.py FUNC` (arguments and return value from the code), the callers, the member offsets, the virtual table it stands in.
4. Members: `classes.py CLASS`, `--at 0x1a0`, `--fields`. A type belongs in one header only: `cppscan.py NAME`, `headers.py --owner TYPE`.
5. Write it as a programmer would, with real names. Then `try.py src/x.cpp -f FUNC`; `--diff` side by side, `--short` only the rows that differ.
6. A miss: the class in brackets -> its file in `process/idioms.md`. Fix `referent` and `calls` first, `regs` and `order` last.
7. Several ideas at once: a file with versions behind `//== NAME` lines, `try.py src/x.cpp -f FUNC --variants scratch/v.cpp`; `variants.py T.cpp` makes such a file from a template.
   A version that does not compile gives no match: look whether all of them are listed.
8. Only registers left: calculate with `lreg.py SRC "f32 Func("`, `loops.py SRC FUNC` (constants of loops). Then `permute.py SRC -f FUNC --from F --minutes 5`.
9. `STALLED` = four runs without a better score: change the idea, not the spelling. After 8 tries save the best text in `process/parked/<unit>/` with a head comment (score, what was tried).
10. A match: `sisters.py FUNC` writes and tests its near-copies; `--write` puts the exact ones in.

## One file

1. `newunit.py UNIT` makes `src/<unit>.cpp` with one `INCLUDE_ASM(name);` per ordinary function, in address order. The build is the same after it.
2. Read the whole file first, draft all functions with their class, then compile: `try.py src/x.cpp --all`. Replace one `INCLUDE_ASM` line after the other. The order of the functions is that of the addresses.
3. `.data`, `.rodata` and `.bss` come from the game's file until all pieces are done, so any function can land alone; the constants it uses are compared by content.
4. Texts and tables: `try.py src/x.cpp --all --data`. Causes: `process/idioms/data.md`.
5. The borders of the pieces are guesses (`config/units.csv`). A wrong one costs little: the function moves to the neighbour. Signs: private variables, constants, a class or a pool end there.
6. Give a function its name with a line `main,0xADDRESS,name` (mangled as the compiler writes it) in `config/symbols/<unit>.csv` (head line `image,addr,name`); use the same name in `INCLUDE_ASM` lines and calls.
7. Land: `tools/land.sh "<what was done>"` from the lane.

## Leftovers and inline functions

- Write classes complete, with their unused inline functions: the file that defines the first ordinary virtual function of a class writes all of them, the linker removes the unused ones and
  the leftovers come out by themselves. `fit.py OBJ --unit U -v -o OUT` compares them.
- Which texts of removed functions are left, and between which functions: they are needed when all constants come from the source (phase 3).
- An inline function, a virtual one in a class too, is written once, behind 0x2345e0, in the order in which the compiler came to them. It belongs into the header of its class.
- Do not invent a removed function unless its literals are needed; mark it `/* GUESS: why */`.

## Vector code

- 664 functions hold instructions of VU0. The compiler chose the registers, so the source had a vector type (128 bits, held in VU0 registers) and small inline helpers of one or few instructions with `j` operands.
- `lqc2`, `sqc2`, `qmtc2`, `qmfc2` come from the compiler when a vector moves; never write them in a helper without proof. `vmove` can come from both.
- Use the helpers of `include/vu0*.h` only. One is missing: evidence into `process/leads/asm_<name>.md`, `MAIN: yes` (`process/agent_brief.md`).
- Frequent blocks and their operands: `process/notes/vector_blocks.md`.

## Headers

- One header per source file; a class stands in the header of the file that owns it. `headers.py UNIT` writes a first version, `--merge UNIT` adds what is missing and keeps names and bodies.
- Sure: sizes, offsets, what is virtual, which tables share slots. Not sure: names, return types, whether a constructor or destructor was written.
- Members in order with their offset: `u16 m_Parent; /* 0x88 */`, unknown stretches `u8 field_0x0c[0x58]; /* 0x0C */`, one per line. Real names when the use is read; `members.py CLASS.OLD`, `--rename CLASS.OLD=NEW`.
- After a change: `check_headers.py NAME` (sizes, places, virtual tables, inline functions). A shared header is landed at once.

## C++ to look for before anything clever

- Repeated groups of instructions are a small inline (accessor, constructor, vector operator, flag test): find it once, in the class header.
- Virtual call = load of the table, load of the entry with its `this` adjustment, `jalr`. The slot number gives the function: `classes.py CLASS`.
- An implicit constructor, destructor or copy comes from the class, not by hand.
- Struct copies: size and alignment decide between word, double and quad moves.
- `asm`: only the main session adds it, when it is certain (`CLAUDE.md` §4). A helper that exists already in `include/vu0*.h` may be used where the game has exactly its instructions.

## Before you report

`tools/verify.sh` ends with `VERIFY PASS`. `check_rules.py --list` shows the `FAKE` and `GUESS` places. What another agent can use goes to `process/leads/<unit>.md`, a general fact about the compiler to `process/idioms/`.
