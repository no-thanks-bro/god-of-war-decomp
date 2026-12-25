# referent: the source names something else

Also printed when all operations and registers are right and only an immediate differs. Settle this class before any other.

- `+0xNN: X, the original has Y` for a call or global -> wrong callee, overload or variable. `refs.py`, `card.py --only calls`.
- An immediate of a load or store differs -> member offset: `classes.py CLASS --at 0xNN`, then the header.
- A float is one unit beside the plain number (0.79999995 for 0.8, 0x3F999999 for 1.2, 0.089999996) -> the compiler worked it out
  from constants: `80.0f * 0.01f`, `120.0f * 0.01f`, `9.0f * 0.01f`, `0.2f * 0.1f`, `2.86f / 5.0f`.
- 57.295776f (0x42652EE0) = `180.0f / PI`; the literal 57.29578f is 0x42652EE1. Angles: compare `PI / 200.0f` with a macro
  `RAD(0.9f)`: they can differ by one bit, so try both.
- A float constant is loaded with its own `lui; lwc1 %lo` where ours makes `lui; ori; mtc1`, and again after each call -> look at the
  section of its address. In `.data` it is a plain `static f32 rate = 0.6f;` of the file, not a `const`.
- `lui %hi(X)` kept over calls and `addiu %lo(X)` at each use, ours `lui; lwc1 %lo` -> one of the uses reads the member into a local first:
  `f32 farClip = Global.m_Far;`.
- `lui; sw %lo(array+0x248)` and beside it the array's own `lui; addiu`, ours `0x248(reg)` -> a pointer to the element,
  `u32 *mid = &array[146]; *mid = x;`.
- A global's address is taken out of an inner loop in ours, made in place in the game -> loops.md.
- `.rodata` of a string used by a small helper stands behind that of the function -> the helper is a macro, not an inline function.
- The string of the code behind a loop stands in front of the one inside -> that code stands in the loop:
  `while (1) { x = f(); if (x <= 0) { log("end"); break; } log("found"); }`.
- `lui; addiu` of an address in the middle of another function, or in front of a table -> a table with an index that does not start at 0: `&tbl[no - 5]`.
- A jump table `jtbl_...` differs only by its place -> data.md; by its entries -> flow.md, "Switch".
- A symbol that holds a size (`_heap_size`, `_stack_size`) is made by the linker: `(u32)&_heap_size`.
