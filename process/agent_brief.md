# Standing brief for every agent

A matching decompilation of God of War (PS2, USA; MIPS R5900, C++, SN GCC 2.95.3, `-Os`, the whole game one source file). You were
given a **lane** (`.lanes/N`) and a **part** of `process/queue.md`. No one checks your work
function by function: the scripts are the check, and you land it yourself.

**Read first, and nothing more:** this file; your part (`grep -n -A14 "Part C12:"
process/queue.md`); the headings of `process/guide.md` and the sections you need; the file
`process/leads/<unit>.md` if there is one. When something does not match: `process/idioms.md` (one page), and from it
only the file for the class of difference that `try.py` names.

## Your lane

- `.lanes/N` is your own copy of the repo with its own build. **Every file you edit and every
  tool you call is there**, whatever folder you are in: `.lanes/N/tools/dk.sh python3 tools/try.py ...`.
  Never write into the main folder or another lane.
- `asm/` and `build/` exist only inside the container: `tools/dk.sh cat build/...`. A heredoc or
  a pipe needs `tools/dk.sh -i`. Scratch files: `scratch/`.
- Tools print at most 6,000 characters; the rest is in `build/last/<tool>.txt`, and the cut says
  which lines. Read just those you need. Print one function or one class, never a whole file.
- What takes more than 100 seconds runs in the background from the start. Never a sleep loop: go on
  with the next function meanwhile, the result comes to you.
- Git: commits only through `tools/land.sh`. Never `git stash` (all lanes share it), never "wip"
  commits, never `git reset --soft main` (use `$(git merge-base main HEAD)`).

## The work

1. **Draft the whole file, then compile.** `tools/card.py FUNC` is one call for everything about a
   function. A name that was given already is used exactly (`cppscan.py`, `refs.py` know them); new ones: "Names" below.
2. One comparison: `tools/try.py SRC --all`. Do it early: a rough version of the whole file
   before you study single functions.
   After a match: `tools/sisters.py FUNC` writes and compiles its near-copies, also in other files.
3. The misses, one class after the other: `referent`, `calls`, `flow`, `code`, then `order`, `regs`.
   The last two are usually the result of something above them.
4. Change something for a reason you can name; several ideas at once with `tools/variants.py`.
5. A miss of `regs` or `order` that is left: run `tools/lreg.py`, `tools/loops.py` and
   `tools/permute.py` (5 minutes, in the background) **before** the third form by hand. What they
   find is a hint; the form you keep is one a person would write.
6. **At most 8 tries for one function** (`decomp-wall`: 15), or two causes excluded: put its `INCLUDE_ASM` line back, save
   the best version as `process/parked/<unit>/<func>.cpp`. Its head comment names the decision of the
   compiler that is stuck ("p gets $s2, needs $s0"), what is excluded and the next idea, not "tried everything".
7. **Names at once.** No function has more than an address (`func_0013DA10`). When you understand what a function does, give it its name: class (known from the
   virtual table or from `this`), a verb, the case the neighbours use, and a line in `config/symbols/<unit>.csv`. A class whose use is unknown is `Class_<address of its virtual table>`; the texts
   that the code uses are the best source (`process/notes/string_users.csv`, `names_evidence.md`). Not understood: it keeps `func_...`; a wrong name is worse than none. Rename only with the tool. Members, constants, flags and states get a meaningful name when you read
   their use (constants as `enum` in the header of the class that owns them; the cases of a `switch` too). One declaration per type, `enum` and global,
   in the header of its owner. No pointer arithmetic with offsets.
   Style: 4 spaces, an opening brace on the same line except at a function.
   Before a landing read your own diff in `src/` and `include/`: no word about matching, drafts, tools or what was tried.
8. Marks: `/* FAKE: why */` for a form nobody would write (first look for the missing helper, class or
   type; a `goto` is such a form). `/* GUESS: ... */` for what the game does not prove.
   An unused local whose space is in the game's stack frame is no FAKE (the comment `not used` is enough); an unused variable that only steers the compiler is one.

**The 15 causes behind most misses**
1. A repeated group of instructions, or a value loaded twice: a small inline getter, setter or macro. Look for the existing one.
2. Order: swap independent statements; declare in the order of first use; the constant loaded first is the first statement.
3. A block that looks shared stood twice in the source (both arms of an `if`, two `case`s). Never a `goto` first.
4. Type: sign and width of variable, member, parameter, and first of all the **return type of a called function** in its header (`s8`, `u8`, `s16`, `bool` against `int`).
5. Loop form: plain `for`; `do { } while (1)` with `break`; `for (;;)` with the exit first; `while (1)`. Try all four first.
6. `switch`: empty cases, cases with the default's body, `default:` first or last, `switch` in place of an `if` chain.
7. Early `return 0;` first and the good case last, or the other way round; one `return` per failed test.
8. One variable for the whole function, or a new one per block or loop.
9. Put a result, pointer or condition into a local before the test or call, or take the local away.
10. A constant or address in or out of a loop: a local at the top of its body.
11. Data: order of definition; `static const` inside the function; order of the classes = order of their inline functions.
12. Packets for the drawing hardware: one helper per picture of instructions.
13. `movn` / `movz` against a branch: `if` / `else` with both values, an inline with two `return`s, or a `switch`.
14. A vector aligned to 16 bytes against a plain one; struct copies; `const` initialisers.
15. `nop; nop; div.s` in the middle of a block: look at where a statement begins.

Never: change an expected hash or a check, claim a match the tool did not print, put assembly into C,
write a word about our process into code or comments, look for an existing decompilation, source or symbols of this game or of another one of its makers, search the web for names of the game.
Files and commit messages speak only about God of War.

You think that the original programmers wrote a piece in assembly? Do not add it; landing refuses it. Leave the `INCLUDE_ASM` line, write the evidence into
`process/leads/asm_<name>.md` (the instructions, every place in the game with the same block, why C++ cannot give them) and say `MAIN: yes`. Being stuck is no evidence.

## Landing

- `.lanes/N/tools/land.sh "<unit>: <what was matched>"`, in the background without a timeout of your
  own. **About two landings per part**: when the file's first round stands, and at the end; a change of a
  shared header lands at once. After its line `snapshot taken`
  go on editing; at the end the lane is brought up to main by itself.
- `RESULT: NOT LANDED - ...`: read the reason, fix it, run it again. Conflict: the files
  have git's conflict marks; keep both sides' work, take the marks out, land again.
- What others need goes to `process/leads/<unit>.md` (one file per source file); a cause that holds everywhere:
  one entry in the right file of `process/idioms/`, symptom first, three lines at most.

## When to stop

Every call reads your whole session again. At **240,000 tokens** you are told to finish; at 300,000 no comparison runs any more. Until then go on to the next function of your part: you know the piece now, a fresh agent would have to read it all again. Also stop
after 25 calls without a landing-worthy result: land what matches, park or save the rest, and end. What fills a session: whole files by `cat`, `sed` or `grep` without `head`. Print what you need.

## Report: at most 80 words, then two lines

Functions matched (number, bytes), parked, anything surprising. Then exactly:

```
RESULT: <the last line land.sh printed>
MAIN: no        (or: yes: what the main session must decide or fix, in one line)
```
