# Queue

Written by the main session. A part is `open`, or `lane N` while an agent works on it. Delete done parts at each checkpoint.

## Phase 0: foundation (`decomp-wall`; F1 to F5 start at once, one lane each)

**Part F1: the one-file build.** The game is one source file (`STATE.md`). Build both ways: (a) *pieces*: `src/<piece>.cpp` compiles alone, its functions go to their places, constants and
variables are taken from the game and compared by content (`tools/fit.py --partial` does this for ordinary functions); (b) *whole*: a main file includes all pieces in order and is compiled at once
(`tools/whole.py` or a target of ninja), and prints which functions match alone but not there, and why. Solve: inline functions, virtual tables and constructors, which the
compiler writes at the end (behind 0x2345e0) and not with their piece: each belongs to a piece but has its place there (`inline` in `config/units.csv` is unused so far); functions that the linker removed
(`process/notes/removed.csv`: the last word stays); `INCLUDE_ASM` in both ways; a selftest for the leftovers between functions. An inline function or a virtual table in a source stops the build so far. Prove it with one small piece that has a class with a virtual table and an inline function, end to end, through `land.sh`.

**Part F2: vector helpers.** 40% of the code depends on it. Find the vector type and the inline helpers so that natural C++ gives the exact code: start with `process/notes/vector_blocks.md` and the
smallest functions with one or two vector operations; the form is an inline function with `j` operands, one instruction per statement or chain. Open: how a float gets into a vector register
(`lui v0; qmtc2 v0`), the zero vector, dot product, matrix product. Strict (`CLAUDE.md` §4): each helper holds only instructions the compiler never makes, is seen unchanged in many
places, and is refuted by a second agent before it is accepted; loads, stores and moves stay C++. Done when 20 functions of different parts of the game match with the same small set of helpers.

**Part F3: compiler, last questions.** The eight samples that differ (0x13f4e0, 0x159a10, 0x122ab0, ...): source or flag? A copy of the compiler with SN's late-load and constant-width rules off was tried: the same 23 match, so it is no explanation. Vary `-fno-exceptions`, `-fno-gcse`, `-fno-strict-aliasing`, `-fno-schedule-*`; the order of
two independent instructions. `li v0,N; jr ra; nop` at 21 places. One compilation has one set of flags: a difference between two parts of the game cannot be a flag, unless the one-file finding is wrong; say so if you find one.
The pass `gcse` runs at `-Os` in its simple form: find out in which order it keeps values and, if it explains stack places, write a tool that prints it. Write at least 40 more samples from all parts of the game. Output: `config/compiler.json`, `docs/compiler.md` with the numbers.

**Part F4: pieces.** Output: `config/units.csv`, checked by `tools/units.py`. Where one included file ends and the next begins: groups of functions that share private variables, constants, virtual tables, pools and
settings; `process/notes/file_borders.csv`. Mark each border likely or guessed; when in doubt one larger piece, cut later. A wrong border costs little here, because all pieces end in one file. Give each piece a name for what it does
(engine parts and script functions of `process/notes/names_evidence.md`). Which inline functions behind 0x2345e0 belong to which piece: by class.

**Part F5: classes without names.** `classes.py`, `abi.py`, `headers.py`, `card.py` need classes. Feed them from the virtual tables (families and shared slots = inheritance), constructors, sizes given to
`operator new` and to pools, the flow of `this` through calls. First headers, compiling: heap, pool, list, the bases of the largest families. `tools/sisters.py` maps members wrongly for some classes (0 of 3 for 0x251690). Naming rule: `process/agent_brief.md`. A class whose use is not known yet is `Class_<address of its virtual table>`.

**Part F6: names** (after F4, F5). (a) the 61 script functions; (b) the engine parts that 0x17d0a0 registers, with their virtual tables; (c) members from the settings: `0x17db30(group, "text", &member)` names the member at that offset;
(d) `0x1b5d70` and the display names; (e) kinds of entries of the data archive; (f) sure library names into `config/symbols.csv`; (g) `tools/rename_func.py`: renames a function everywhere (symbols, src, include,
process) in one step, with a test; `check_rules.py` says clearly when a source still has the old `func_...`.

**Part F7: work without agents** (after F1). (a) `tools/sisters.py` maps names by address and adds missing members; (b) `tools/propagate.py`: after a landing, every exact copy of the new functions (283 groups, 1,752 repeats) is
written, compiled, checked and landed as one commit, started by `land.sh` in the background; (c) `tools/retry_parked.py`: compiles all of `process/parked/` again when a shared header changed, lands nothing, prints what improved.

**Part F8: landing.** In `land.sh`: before the join, a check of a few seconds for a type, `enum`, macro, global or static name that two pieces declare (in one file every static name must be unique); a second automatic try when only the join failed.
`check_rules.py`: catches words about the process in comments. Measure: landing under 90 s with 10 lanes, refused under one in five.

## Phase 1: pilots (after F1 to F5)

One piece of each kind, small, complete with names: a container or memory piece, an engine part (server), a script function with its settings, a creature or player state, the display, the camera, a piece full of vector code.
Each writes down what its kind has in common (`process/leads/<kind>.md`). Then compare `decomp-worker` with `decomp-wall` on two equal pieces and decide who does the mass work. First run of the whole build with all pilots.

## Phase 2: mass work

**First of all: groups of near-copies** (`tools/similar.py --clusters`: 290 groups hold 1,312 functions; 164 KB, 12% of the game, follow once one member of each is done). One agent takes several groups, 20 to 30 KB together, the largest gain first:
0x1107c0 (14 members, 1,660 bytes each), 0x24dc98 (45, 472), 0x254f60 (28, 640), 0x14d080 (12, 760), 0x1df140 (13, 504), 0x230ee8 (8, 748), 0x23a000 (5, 896), 0x1244b8 (5, 852), 0x2578c8 (4, 1,040), 0x181d28 (12, 268), 0x11dbd0 (6, 532), 0x225ad8 (35, 112).
Groups full of vector code wait for part F2.


Written by the main session from `tools/similar.py --clusters` and `tools/units.py --list`, in parts of 20 to 30 KB, owners of shared types first. The 17 functions of more than 1,000 instructions
(largest 0x111760) are parts of their own, begun early.

## Phase 3: one file

All pieces complete: constants, virtual tables, variables, constructor and the removed functions come from the source; the program is built from the one file only.
