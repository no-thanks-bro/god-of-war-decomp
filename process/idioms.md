# Idioms: what made a miss match

Causes by symptom, for this compiler (`docs/compiler.md`). `try.py` prints the class in brackets (`tools/wall.py`); load only the file of that class.
Work in this order: a later class cannot be judged while an earlier one differs. An entry reads: what the asm shows -> what to write.

| class | what it means | file |
| --- | --- | --- |
| `referent` | names another function, variable or constant; or one immediate differs | `idioms/referent.md` |
| `calls` | other callees, another number or order of calls | `idioms/calls.md` |
| `flow` | other branches, blocks, targets; `switch`; conditional moves | `idioms/flow.md` |
| `code` | instructions added or missing | `idioms/code.md` |
| `regs` | the same operations, other registers | `idioms/regs.md` |
| `regs`, "only stack offsets differ" | frame layout, or another frame size | `idioms/frame.md` |
| `order` | the same operations in another order | `idioms/order.md` |

By place, whatever the class says:

| where | file |
| --- | --- |
| in or right in front of a loop; constants moved out of it | `idioms/loops.md` |
| drawing packets, `lq` / `sq`, vector unit, scratchpad, hardware registers | `idioms/packets.md` |
| the function matches, the build does not: `.rodata`, `.data`, `.bss`, virtual tables, leftovers of removed functions | `idioms/data.md` |

## The 15 causes that most often solve a stuck function

1. **Wrong return type of a callee in a header** (`void` for `int`, `int` for `s8`): `$v1` for `$v0` behind the call, arguments in another order. `abi.py CALLEE`.
2. **A small getter or inline accessor is missing**: `getNo()`, `get(no)`, `check(flag, bit)`. It changes loads, tests, loops and register order.
3. **One variable for the whole function versus one per block** (`no`, `i`, `p`, `ang`): try both directions.
4. **A value set twice**: a first value never read (`p = NULL`), the same store again in a branch, a counter zeroed at the top and in the `for`.
5. **Equal arms of an `if`, or an empty loop** (`do { } while (0)` of a macro): gone in the code, but they counted for registers and order.
6. **An expression passed to an inline by reference**: a stack local is loaded again after a store.
7. **The body written out in each arm** (`if (a) X; else if (b) X;` for `a || b`; the last statements in both arms): joined after the registers are given.
8. **Return structure**: guards with an early `return` and the last test positive, or one result variable with one `return` at the end.
9. **Type or width of a local, parameter or member**: `u8` / `s8` / `s16` / `int`, signed or not; `int` for a flag that is 0 or 1.
10. **`list[no].x` written out versus a pointer or reference** to the element or the member object.
11. **A global through a local pointer** (`cFoo *foo = &Foo;`), or not.
12. **The form of the loop**: `for`, `while (1)`, `do`, the exit first, `p = p->next; continue;` at each exit, the bound through an inline.
13. **The order of declarations and of independent statements**: the store that comes first in the game was often the last one in the source.
14. **A setter or constructor with parameters versus plain assignments**: all constants are loaded first, or one by one.
15. **`? :`, `if / else`, or a value first and an `if` behind it**: branch, `movn`, `movz` or `sltu`.

Then, in this order: compile a parked draft again after its headers changed; calculate (`lreg.py`, `loops.py`); search (`permute.py`);
and only at the end a form marked `/* FAKE: why */`.

New entries: symptom -> cause, 2 to 6 lines, a general fact about the compiler, in the file of its class (max 200 lines each). Merge instead of repeating.
