# flow: other branches, blocks or targets

`bnel` / `beql` have the first instruction of their target in the slot. Loops: loops.md. Equal calls joined or not: calls.md.

## Returns

- `bltz` where the game has `bgez` over a shared `return false`; or `bnez x,L; b end; li v0,0; L:` where the game has `beqz x,L` and `return 0` at the very end ->
  turn it round. Guards first (`if (!p) return 0;`), the last test positive: `if (ok) { ...; return 1; } return 0;`.
- `beq` to a block at the end that loads 0 -> the early return first: `if (type != 1) return 0.0f; return x;`.
- `bnel v0; b end; li v0,0` for a failed call -> `if (f()) { ...; return true; } else { return false; }`.
- A block `return 0` in the middle that later tests jump back to -> `if (ok) { ... } else { return 0; } return ret;`; or guard clauses in place of nested `if`s
  with one `return -1` at the end.
- `if (a || b) return 0;` whose first test jumps over a second `return 0` -> two statements: `if (a) return 0; if (b) return 0;`.
- `if (a >= MAX) return 0; if (!b) return 0; ...` jumps to the end, the game into the last `return 0` -> `if (a < MAX) { if (!b) return 0; ... } else { return 0; }`.
- `return 0` keeps a block of its own while another condition goes straight to the end -> only that one sets a result variable (`else { ret = 0; }`).
- `return true` in the middle where ours jumps to the one at the end -> each branch in front of it has its own `return true`.
- `b` to the very next instruction, both with `li v0,1` -> `if (!call()) { return 1; } return 1;`.
- `bnel v0,zero; li v0,X; jr ra; nop` at the end where ours makes `movz` -> the `return 0;` at the end is missing in the source.
- A second `return 1;` seems to need `goto found` -> turn the tests round: each failure returns 0, one `return 1;` at the end.

## Tests

- Error test first or good case first: `beqz` with the good case first and the error last = `if (no >= MAX) { return -1; } ...; return 0;`.
- `bne` over the body with `return 0` as the last block, ours begins with `beql` -> early return of the wrong case first.
- `beq 5; beq 6; bne 7` to one body, ours a range test or `movz` -> the member through its getter in each test: `getStep() == 5 || getStep() == 6 || getStep() == 7`.
  Same cause for `a == 9 && f >= 0 || a == 10 && f >= 0` that becomes one test.
- `a < N && (a != 0 && t[a])`: the brackets keep two tests of `a` from becoming one range test.
- `beql v0,zero` and then `bnel v0,4` to the same place, ours only the second -> `if ((x = f()) && x == 4)`.
- `sltu; bnez L; b M; move v0,zero; L: lw v0` for an element with its number -> an inline getter with `if (no >= num) return NULL; return list[no];`, not `? :`.
- A member tested twice behind each other: ours skips the second test -> the second stands in an inline function with a narrow parameter, or a local with a first value
  stands between and is set in the second block: `int isOn = 0; if (x == 1) { isOn = g(); ... }`.
- A failed test jumps into the `else` of a later `if` (looks like `goto`) -> the test is kept in a local and asked twice:
  `bool cancel = ck(A); if (cancel || ck(B)) { if (!cancel && ok) { .. } else { .. } }`.
- `(A && x) || (B && y)` with one body: ours reads the flag word once, the game each time -> `if (A && x) f(); else if (B && y) f();`, joined by the compiler.
- `if (p && p->x > 0) A else B` where the game loads `p` a second time at A -> three arms: `if (p) { if (p->x <= 0) B else A } else B`.
- `if (a || b) X;` and a global is loaded again at X -> the test stood the other way round with something in the first arm that is gone:
  `if (!(a || b)) { ... } else { X; }`. A label with two jumps ends what the compiler knows.
- `xori; andi; bnez` over the whole body -> `bool off = !(flag & BIT); if (!off)`, no early return.
- `sltiu x,1` / `xori 1` for bit 0: `!(flag & 1)` gives `xori v0,v0,1; andi`, `(flag & 1) == 0` the plain branch.
- Both arms of an `if` jump to one A and one B -> `if (a ? x > 1.0f : x > 0.0f) A else B`.
- `li v0,1; bnez v0` (a test whose result is known) -> a variable that only ever gets 1 (`int ok = 1;` at the top, tested later): it gets no register, its stores vanish.

## Branch or conditional move (`movn` / `movz` / `sltu`)

- Two `li` with a branch where ours makes `movn`: the choice stands in an inline function with a small return type and two `return`s,
  `inline char kind(p) { if (!x) return 5; return 4; }`; or a `switch` with cases written out in front of `default:`; or the other value is set in each arm of an `if / else`.
- `bc1tl; li v1,1` where ours has `bc1t; li; li; movn` for `if (f(a, b) <= r) ret = 1;` -> the result into a variable first: `f32 dist = f(a, b); if (dist <= r) ret = 1;`.
- `bc1f; addiu s,1; daddu s,0` -> both ways written: `if (x < y) side = 0; else side = 1;`.
- `x = b; if (!x) x = a;` becomes `movz`, the game has `bnez; move; move` -> a third case: `if (b) x = b; else if (a) x = a; else x = 0;`.
- `beqz v0,+2; x = y` where ours makes `movn` -> the arm works its value out itself: `if (k > data->num - 1) { k = data->num - 1; }`.
- `x = p ? &p[n] : 0;` where the game works out the whole value first (`beqz` + `b`) -> the value comes from an inline function.
- Forms: `if (x & bit) return 1; return 0;` = `li v0,1; movz`; `int r = 0; if (a != 1) r = 1;` = `movn`; a ternary or the bare expression = `sltu` / `sltiu`;
  `bool b = false; if (x & BIT) b = true;` = `and; sltu $zero` (ours `sra; andi` for `!= 0`).
- `li x,2; sltiu c,r,8; movz x,3`, ours `li 3; li 7; sltu; movz` -> no `?:` and no `else`: `n = 2; if (r >= 8) n = 3;`.
- A row `x = 0; if (a == 2) x = 1; ...` gives `movn` for the first test, `movz` in the game -> it begins with the case 0: `if (a == 0) x = 0;`.
- `movz` between two values, ours `movn` -> the clamped variable is an `int`, the value cast: `int n = (s16)(x / 5 + 1); if (n >= 2) n = 2;`; or change the parameter itself.
- `slt; movn a0` on a copy of `abs(value)` -> no variable for the kept one: `limit = abs(value); if (limit > MAX) limit = MAX; ... abs(value) / top`.

## Switch

- Compare tree in ours, jump table in the game (or the other way round): the table needs enough values in a small range. `case a: case b:` with one body becomes one range;
  a text of its own for each `case N:` keeps the table. An empty case far away (`case 99: break;`) makes the range too wide: a tree.
- The table starts at 0 though the first case with code is 5 -> the empty cases are written out in front of `default:`.
- Tests `== 1`, `== 0`, `== 2` with no `slti` between -> the variable is unsigned. `slti 3; beql; bgtz` over 1, 2, 3 -> there is a `case 0: break;` too.
- Ranges (`slti 0x30`, `0x5A`) that all go to the default -> cases with the default's body written out; which test comes first tells how many there are on each side.
- `bnez state,end`, and the first call of `case 0` sets `a0` anew although it still holds it -> an empty second case: `case 1: break;`.
- `beqz x,else` with `li s0,1` in its slot long before `= 1` is stored -> `switch (x) { case 1: default: ..; break; case 0: ..; break; }`.
- Every case keeps its own `sb`, ours has one at the end -> `default:` stands last. `default` first in the asm = first in the source.
- `sll 24; sra 24` in front of the table = an `s8` variable; without = `int sel = f(); switch (sel)`.
- The tests for `case 4`, 5, 9, 6 as `beq; slti; slti` -> all values of the enum are written out, one far away.
- A `switch` behind `u32 r = rnd() % 10` with cases 0 to 4 and 5 to 9 gives `sltiu x,5; beqz; li; li`: no conditional move.

## Shared ends

- Blocks that seem to need `goto`: write the block twice; the compiler joins equal ends. It joins from the last instruction up, in front of a jump from two equal
  instructions on, in front of code from one.
- A block that stands twice is joined only from its last store on, the game joins all of it -> the short arm first: `if (a < 2) { x = 10; } else { long }`.
- Two arms share only their last store while ours stores in both -> the statement behind the outer `if` stands at the end of both of its arms.
- Two branches with the same last tests are merged in ours -> `return a < b;` as the last test in one of them.
- The address of a local is set once more in a block that ours enters with the register already right -> two jumps go to that block in the game: one body for both tests, not the body written twice.
- A store through a saved pointer in each arm with a copy of the pointer in front -> `bar = &work[N]; bar->w = x;` written out in every arm.
- `m = 0;` in the slot of `beqz` and `b end`, ours one `bnez` to the end -> it stands in both branches.

## Slots

- One `nop` too many in the slot of a branch near the end of a function that returns `$v0` -> an unconditional jump to the end stands behind the branch: look for the block that needs it.
- A row of `if (x) break;` where ours fills a slot from the target and the game does not; or a branch with an empty slot that keeps its first target -> the note of a vanished loop
  stands there: an empty `do { } while (0)` among the tests (macro, else FAKE).
- A label behind a jump is aligned to 8 (a `nop`) for no reason -> a loop note: a getter with a loop, or `do { } while (0)`.
