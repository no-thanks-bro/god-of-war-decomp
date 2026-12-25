# regs: the same operations, other registers

`only stack offsets differ` = frame.md. Constants of a loop = loops.md. Compute before trying: `lreg.py SRC "f32 Func("` prints uses, lengths and priorities.

## How registers are given

1. **Within one block**: values that live in one block only, by `floor(log2(uses)) * uses / length`.
2. **For the whole function**, the same formula: everything that crosses a block. Uses in a loop count more (depth + 1), a variable set to a constant
   counts its length twice. `$s0`, `$s1`, ... go out in this order; on a tie the variable declared first gets the lower one.
3. Equal blocks are joined and repeated stores deleted **after** that. Code that stood twice in the source has counted twice, though it is gone in the end.

So ask for each wrong register: does the value live in one block or in the whole function? Did something count that is no longer seen?

## Causes to check first

- `$v1` behind a call where ours has `$v0` (`lhu v1; addiu v1; sh v1`) -> the callee returns a value nobody reads: `int`, not `void`. Correct the header; `abi.py` shows it.
- A function that only hands on to another one has its saved parameters elsewhere -> `return f(..);`.
- All scratch registers of a block are shifted -> a value lives there that leaves no code: a first value never read (`cFoo *p = NULL;`), a small getter,
  or an address in a local pointer that finds no register (`f32 (*mat)[4] = Work.m_Mat;` in front of the loops).
- A scratch value sits in the argument register of another call -> one variable `no` for the whole function that elsewhere is that argument.
- A value has the register that the one in front of it just gave up -> a variable with a second life far away: use one variable for both places.
- `lw v0,X; lw v0,n(v0); sw a,m(v0)` several times, ours has `$v1` in the middle -> one pointer variable set anew each time.
- `lui a0; sw zero,sym+0x1C(a0)` where ours uses `v0` -> the pointer variable of the other blocks is used here too.

## One variable or several

- Try one variable at the top against one in each block, for `i`, `num`, `no`, `p`, `ang`, `len`. Put combinations into one `--variants` file: one change alone can look worse.
- Declared at the top without values (`f32 x3, z3, x0, z0;`), the order of the declarations is free of the order of the loads.
- A small variable set in two branches -> one for the function, declared as the FIRST one.
- A float result one register off -> a variable is used again: `ang = ABSF(diff(..));`, later `ang` for something else. The same float in `$f0` in one block and
  in `$f1` in the next -> a variable of its own in each.
- The constant 1 sits in the register of another variable -> that variable is set to 1 there: `bit = 1;`.
- Two constants in `$v0` / `$v1` the wrong way round in front of two stores -> one of them is a variable that is set in two blocks.
- Two variables change roles: `case A: b = arg; a = tbl[b % 4]; ... case B: a = arg; b = tbl[a];`.
- A sum in another register than its operand -> a variable of its own: `f32 number = value + half;`, not `value += half;`. The other way round: the same variable.
- An extra `daddu` copy of a pointer -> declared up front with `= NULL`, set later. A copy that only ours has -> one `p`, set early and used last: `p = add(1); return p;`.
- `beql` before the last load and `v1` for its address -> `u32 ret; if (..) ret = x; else ret = y; return ret;`, while the first guard returns directly.
- A value is summed up in the register it was read into -> the member is read twice: `no -= info[k].num; int size = info[k].num;`.

## Two saved registers exchanged: more or fewer uses

- `a || b` in front of a short body -> two `if`s, the body written out in each.
- `while (p) { if (..) { p = p->next; continue; } ..; p = p->next; }` in place of `for`: more uses of `p`. `return i;` in the loop in place of `break;`: one more of `i`.
- The variable of a `switch` is too low -> each case has its own copy of the same call. `case a: case b:` with one call counts once. A variable set in each `case`: cases with
  the same value as blocks of their own, in the order of the numbers.
- A parameter tested once -> the same `if (param)` stands in both arms of the `if` in front of it.
- `if (a) { X; if (b) Y; } else { if (b) Y; }` looks in the end exactly like `if (a) X; if (b) Y;`.
- `if (hp <= 0) { X } else { X }` leaves no trace when X does not end with a call and the test uses a register that is there anyway.
- A constant that lives longer than it should -> the same store stands once more further down: `n = 2; if (x) { ..; n = 2; }`.
- A variable set to a constant twice (`int i = 0; ... for (i = 0; ..)`) is too low -> `for (; i < n; i++)`. Its address taken by an inline (`u32 &far`) makes its length single.
- `1 << n` tested twice -> one `u32 bit` for the function. A constant stored after a call from a saved register -> `int step = 1; m_State = step; f(); m_Speed = step;`.

## Two saved registers exchanged: a life longer or shorter

- A local narrower than its value or of the other sign, `s16 no = Global.m_no;`: the widening counts for the life and is gone at the end.
- An argument taken into a variable first: `u32 no = Global.m_No; off(no, ..)`.
- What `combine` removes (casts, copies) does not change the length; a block without a call that stands in both arms does.
- `(float)w` in `$f20` though no call lies between it and its `div.s` -> the division stands behind the next call in the source.
- Exactly 3 local values in a block are sorted by comparing 1-2, 2-3, 1-2: the order can come out wrong. 2 or 4 values turn it.

## Addresses

- `lui; addiu` built anew at each use, ours folds to `%lo(sym+n)` -> a local pointer at the top that found no register: `WORK *wk = &Work;`.
- `addu` with index and base exchanged -> pointer arithmetic with a variable (`u8 *from = ofs + base;`), or `table[no].x` at each place, or an array in place of a cast to `int *`.
- `return a + b` with exchanged operands -> `u16 base = f(); base += i; return base;`.
- `sll a1,i,6; addu a1,a1,base` -> `u32 list = ..; T *p = (T *)(i * sizeof(T) + list);`.
- `p->next` tested and then assigned -> no local, `p->next` written three times.
- `w = a * *p++; h = b * *p++;` with every factor in `$f0` -> the factor goes through one local: `rate = *p++; w = a * rate;`.
- `begin` / `end` of a list in other registers -> first `list = p->begin;`, then `size = p->end - p->begin;`.
- `(u64 *)buf + n` and `buf + n * 2` give the same instructions, but other registers behind them.

## Widths and unions

- `lbu` in `$v1`, the game `$v0`, near `(flag ^ 1) & 1` -> `!(flag & 1)`.
- Getters with a narrow return type (`s8`, `s16`) count more than with `int`: try all pairs in one `--variants` run.
- One parameter has the next higher register, as if one were taken -> a value is put together byte by byte in a local `union { s16 number; u8 part[2]; } half;`:
  it counts as alive from the top of the function. One union = one register further.

## When nothing fits

- `lreg.py` says `local` or too few uses for a variable -> code that stood in both arms, or a variable shared with another branch.
- A wish for `$f12` or `$a0` far from any call came over operands that die on the way: in the compiler's dumps (`-da`) `.greg` shows `preferences`, `.lreg` the `REG_DEAD` notes.
- `permute.py` for some minutes, before anything `FAKE`. It finds narrower locals and declaration orders, not missing getters or wrong return types.
- `do { } while (0)` around a statement raises its loop depth: a probe that shows which use is missing. Then look for the real cause.
