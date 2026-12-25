# order: the same operations in another order

GCC schedules twice: before the registers are given (within a block, over blocks only in small loops) and after. What decides: the rank of an
instruction (the longest chain behind it), then its place in the source. `cc.py`'s compiler with `-da -fsched-verbose=5` prints the table (`x.i.sched`).

## Statements

- Two constants or an `ori` one place off -> exchange the two independent statements. The scheduler turns two equal ones round.
- A row of stores of constants with one from the end moved to the front -> the store that comes first in the game was the last in the source. Try each statement as
  the last one. Members with other values are the last statements, zeros in front.
- In a block of loads from one pointer the game has another member last -> the last statement that uses the pointer is preferred: put it one earlier.
- `li v0,1; sb; li v0,2; sb` against both constants loaded first -> four plain assignments against one inline setter with parameters.
- `li v1,1; lui v0; sb` where a plain assignment gives `lui; li; sb` -> a setter with a parameter.
- Stores of an inline constructor in another order at one of its places -> the order of its statements: compare all places, each excludes some orders.
- Several bits set in an array of flags -> the order of the `or`s is that of the source, though constants of one word are joined.
- A sum of squares in the middle of a stored division -> its statement stands in front, and it goes into the variable that gets the result:
  `rate = x * x + y * y; m[i] = p / r; rate = 1.0f - rate / r;`.
- A calculation that the game shows at the top may stand far below in the source, step by step: `half = fovy * 0.5f; ... half *= PI; half /= 180.0f;`.
- `addiu a0,a0,1` before the `addu` of the second part in `tbl[id] + (n - 1) * 2 + 1` -> brackets: `tbl[id] + ((n - 1) * 2 + 1)`.
- `and x,7` before `srl x,3` in `flag[no >> 3] &= ~(1 << (no & 7))` -> `u32 idx = no >> 3;` in front of the bit.
- `a + b % 6 + c % 6` with a constant added to the second rest -> the constant first: `20 + rnd() % 6 + rnd() % 6`.
- `x++` on a parameter stands after the load next to it, the game has it before -> a local that starts with the parameter, all counting in the local.

## Around a call

- **An argument (`ori a1`) or argument copy (`daddu a0,s0`) stands before the stores in front of a call, ours has it behind them or in the slot (or the other way round) ->
  the return type.** The callee returns a value that nobody reads (`int`, not `void`), or the function itself is `return f(..);`. The end of the callee tells
  (`daddu v0,zero,zero` = returns 0); `abi.py FUNC`.
- The address of a global (`lui s0`) is made before the call whose result goes into it -> the types differ, a conversion stands between: `static u32 size; size = getSize();`
  with an `int` function, or a cast on the call, `icon = (u8 *)allocate(n);`. With equal types it comes behind the call.
- `lw s0,ptr` before a call whose result goes into `ptr->x`, ours loads after it -> an inline getter on the left side: `getWork()->m_Ang = atan2f(x, z);`.
- `lui; addiu` of a global object in front of calls that do not use it -> `cFoo *foo = &Foo;` at the top of the block and `foo->` in it.
- The result of a call is copied late (`daddu s2,v0` in the slot of the next branch) -> the pointer is one variable of two branches, declared at the top.
- `daddu s1,zero` in the slot of a call -> the assignment stands behind the call: `f(); m_Arm = 0;`.
- `i = 0` and addresses stand behind a call, ours moves them in front -> an end of a loop stood between: a macro with `do { } while (0)`.
- A sum for a call and a store in front of the same branch are exchanged -> the variable of the sum is local to its `case`.
- The address of an object (`addiu a0,Mgr`) is made behind `x < num ? p : NULL` -> the choice goes into a local first, not into the argument.

## Loads and stores

- A global is read again after a store through a pointer, or read after it: the compiler of the build does that by itself (late loads). Look for a local copy
  of the pointer or value that should not be there.
- `lui` of a flag's constant before the `lw` of the flag word, ours after -> an inline with a reference: `bool check(u32 &flag, u32 bit)`, `flagOn(work->m_Flag, bit)`.
- `addiu v1,zero,-0x11` before the `lw` of a flag word where `&= ~0x10` gives `lw; lui; ori` -> an inline with the bit as parameter: `void offFlag(int bit) { m_Flag &= ~bit; }`.
- A member such as `m_pChild` is loaded before everything else in front of a call -> an inline getter with a loop: `getParts(0)`; the loop vanishes, its mark stays.
- A load comes one place later than its rank -> an empty loop in front holds back everything behind it (a macro, else FAKE).
- All loads of a block come one place later -> the first load waits for a copy that is gone at the end: `file = data;`, with `data` set again behind it.
- A store to a hardware register stands in the slot of a call, ours in front with a `nop` -> not `volatile`: bit fields through a struct pointer, `((T_MODE *)T0_MODE)->CUE = 0`.
- One register is loaded anew with each scratchpad address and the stores keep their order -> one `register` pointer, set again for each block.

## Ends of `if` / `else`, borders of blocks

- Stores behind an `if / else` stand too early or too late, counters stand behind the last store, or the last store stands before all loads of the epilogue ->
  the statements stand at the end of **both arms**; the compiler joined them later. Try each number of statements in the arms.
- `li v0,1` of the last `return 1;` lies behind loads that should come after it -> the tail with its `return 1;` stood in two branches.
- `sh` of a flag word in the middle and `swc1` in the slot of `jr ra` -> early `return 0;` first, then the members in the order float, flags, `return 1;`.
- `x = 0;` or `sw zero` in the slot of a branch against in front of it -> it stands in both branches, not in front of the `if`.
- Two neighbours far behind an `if / else` that sets several values -> all in one statement: `c[0] = c[1] = c[2] = test ? a : b;`.
- The first `lui` of a block stands in front of the copies of the parameters -> the edge of a loop behind it: `do { } while (0);` as a macro (else FAKE).

## Divisions and addresses

- `/ n` and `% n` of one member: the test for 0 (`beql; break 7`) stands in front of the load, a constant is loaded that nobody uses -> one variable takes
  the member twice: `pos = m_No; pos %= 6; x = pos * 46; pos = m_No; pos /= 6; y = pos * 42;`. Holds for anything that is there once but is scheduled as if it stood twice.
- `lui; addiu` of one address always together, never split, 0x8000 or more behind the symbol -> the address was made 64 bits wide directly from the pointer:
  `(u64)&end << 32`, not `(u64)(u32)&end << 32`.
- `ALIGN(x, a)` = `((x) + ((a) - 1)) & ~((a) - 1)`; `& -(a)` gives another order.
- In a loop `addiu` of a walking pointer comes right behind its load -> `end = tbl; value = *end++;`. Addresses set up in one order and stepped in another ->
  they belong to two counters side by side: `for (i = 0; i < num; i++, cut++)`.
- Constants or addresses in front of a loop in another order -> the order of the loop's statements, also over a call; then `loops.py`.
- In a loop with calls an `addiu` or `lui` of a later block goes up into an earlier one, or stays -> the first scheduler moves over blocks only in loops of at most
  10 blocks and 100 lines of RTL, notes counted. Small inline functions add notes and no code. Probe: a few `{ int x; }` in the loop.
