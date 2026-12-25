# Loops: shape, and what is taken out of them

Classes `flow`, `code`, `regs` and `order`, when the difference is in or right in front of a loop.

## Shape

- Test at the top and `b` at the bottom, ours tests at the end -> the test calls an inline function: `i < getNum()`; `i < num` gives a test at the end. Write the plain `for`.
- An endless loop not turned round in the game -> before any `goto` try `for (;;)`, `while (1)` and `do { } while (1)` with `break` (they differ), then the test the other way round:
  `if (go on) { ...; wait(1); } else { break; }`, then the result in a variable first: `bool active = p->isActive(); if (!active) break;`.
- Entered by `b` to its bottom, where the step, the exit test and the exit's own code stand -> `for (;;) { step; if (end) { ...; break; } ... }`, the exit first.
- `b` into the middle, increments and the wait at the top -> `for (;; speed += a, wait(1)) { ...; if (end) break; }`.
- `b` back to the top with the exit in the middle -> `sel = 0; while (sel == 0) { ...; if (end) { sel = 1; break; } wait(1); }`.
- A search loop: `do { if (found) break; if (end) return; i++; } while (1);`, or `do { p = next(p); if (p == NULL) break; if (ok) return p; } while (1); return NULL;`,
  or `if (p[i].isUsed()) continue; found; break;` (the block for "found" then stands in front).
- A variable declared inside the block for "found" stops the turning of the loop: declare it in front.
- `while (*REG & BIT) { }` tests once before the loop -> behind a call it does; behind an inline function count the rounds: `for (i = 0; *REG & BIT; i++) { }`.
- A state machine that starts over -> `do { next = 0; switch (..) { .. next = 1; } } while (next);`; if the constants stay inside the body it was `top:` with `goto top;`.
- `bgez` counting down in the game, ours compares addresses (or `slt ptr,end`) -> how the element is reached: `list[k]` through a reference in the block; a search in a fixed table
  is `do { ..; p++; } while (--num);`; one element address in a variable at the top of the body gives the compare with the end.
- `return x;` out of a loop that does the same as the code behind it -> `break;`.
- `p->next` : `while (p) { if (..) { p = p->next; continue; } ..; p = p->next; }` against `for (; p; p = p->next)`: the same code, but more uses count for the registers.
  Counted on in the slots of all branches = `p++` in both arms.
- An outer loop without the alignment `nop` at its label -> it was `next: ... if (p) goto next;` (FAKE).
- A copy of the loop's tests stands in front of it and the game jumps from there into the middle -> a pointer set before the loop too (`INFO *info = NULL;`) is one variable in both places.
- `li v1,2; beqz v1,end` at the top of an outer loop -> the count of the inner one is a variable declared in front of the outer loop.
- The counter is copied behind the loop -> a second variable set before the `break`: `dir = i; break;`.
- Loops of fewer than 6 instructions are filled with `nop`: `tools/ps2as.py` does it.

## What `loop.c` moves out (`loops.py SRC FUNC`)

A constant or address goes out when `T * savings * life >= instructions in the loop`; T starts at 64 (loop with calls) and falls by 3 with each one moved; two passes. So the game's
asm gives a window for the number of instructions at that time, and instructions that vanish later count. What adds some and leaves no code:

- a value read through an inline getter (+1), a getter inside a getter (`Mgr.getX(no)` -> `getElem(no)->getX()`), narrow return types (`s8`, `s16`: the widening vanishes in combine);
- `list[i].x` in place of a running pointer; `u32 kind` for a `u8`; a value in a local; `no > -1` for `no >= 0`;
- a counter raised by an inline with a reference: `static inline void add(int &size, int num) { size += num; }` (3 each);
- steps: `a -= x; a *= y; a += x;`; code that stands twice and is joined later: `if (a) { if (b) x = 1; else x = 0; } else { x = 0; }`;
- block notes of inline functions between a constant and its use lengthen its `life`.

Do not leave senseless code (`size++; size--;`, results nobody reads) as the answer: it only shows how many instructions are missing. Look for the getter.

- A constant stays inside in the game, ours takes it out: too many instructions are missing, or it is a variable set inside the body and used in another block:
  `int closed = 2; if (flag) { if (p->getStatus() == closed) ..`. Set in the branch, or as a plain number, it moves out.
- A constant is taken out in the game: a local at the top of the body, `float ofs = 1792.0f;`; two uses by `if (a) { X } else if (b) { X }` in place of `||`.
- One constant in two registers for an `int` compare and a byte store is what the build's compiler does by itself. Write the plain form with literals.
- An invariant part (`row * 8`) is computed in front in the game, inside in ours -> a variable as the first line of the body; `(w / 2)` written out at each use, also in the condition,
  gives `srl v0; daddu a3,v0` in front.
- `li s2,6; .. slt` in place of `slti` -> the count is a variable: `int num = sizeof(list) / sizeof(list[0]);` in place; in an inline function it becomes `slti`.
- The base of a table is taken out in the game -> a local pointer to the table, then the index. Address made in place -> the plain global, `obj.member` itself.
- The same address in two saved registers (`addiu s3,X+4; daddu s1,s3`) or a constant loaded anew at each use though equal -> the pointer is set twice in an inline function:
  `T *p = NULL; if (no >= 0 && no < 16) p = &tbl[no]; return p;`. `loop.c` does not join a register that is set twice.
- A loop's member pointer is loaded again at the top though the bottom has just loaded it -> it is read through a getter: `getGroup()->info[i]`.
- The part behind the last pass of an inner loop belongs into it: `while (1) { ..; j++; if (j >= 3) { ..; return; } }`; constants then stay where the game has them.

## Counters and pointers

- `mult` of 0 with a size in front of a loop -> the counter is set to 0 at its declaration at the top; the `for` has no first part.
- `daddu a0,a1,zero` for the second of two zeros -> `u32 i = 0; u32 sum = 0; for (i = 0; ..)`.
- A counter needs half its priority -> it was set to a zero that is known already: `int no = 0;` in front of the loop, `no = 0;` again before the inner one, and `no` is read somewhere.
- Several short loops with counter and pointer exchanged in all -> one `i` for all loops (try `u32`, `int`, `s16`), each with its own pointer; a loop with calls keeps its own.
- Loops behind each other have their values in the same saved registers -> the variables stand once at the top of the function and all loops fill them; otherwise each block has its own.
- `i * size` computed too early in front of a loop -> a pointer got its first value there (`parts = list[i];`) and is set anew in the loop: the load is dead, the product stays.
- In a loop over `p[i]` two registers hold the same `i * size` -> a local declared in the middle of the body: `INFO *info = p[i].info;`.
- `lh -2(a1)` where the game walks `0(a1)` over a list of structs -> a reference at the top of the body: `TAG &t = tag[i];`.
- A copy of a pointer in front of each inner loop, used only there -> an inline function takes the variable by reference.
- `for (i = 0; i < num; i++, no++)`: two counters give two groups of addresses; the second vanishes.
- Two constants of a loop in each other's saved register, uses equal -> one instruction more or less in the loop turns it (an argument taken into a variable first).
