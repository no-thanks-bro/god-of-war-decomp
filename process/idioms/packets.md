# Packets, 128 bits, vector unit, hardware registers

A block of vector instructions is a named `inline` function with one `asm` in `include/vu0*.h`; `tools/check_rules.py` lists what is allowed. New helpers need a yes of the main session.

- `pcpyld` / `pextlw`, `sq`, `addiu 16`, `sw` = one inline helper that puts two 64-bit halves into a packet. Find it once; it is on the member itself (`putQuad(m_pPacket, lo, hi)`), not on a copy.
- `addiu v0,v0,16; daddu v1,v0,zero; sw v1,0(sp); sw v1,0xC(a1)` after a `sq` -> asm output `"=&r"` on a member with input `"0"`.
- `"m"(*v)` when the offset is in the `lqc2` itself, `"r"(v)` with `"memory"` when it is 0 behind an `addiu`. `mfc1 $t0` inside the block = `"f"` and `$8`. A `lui at,0x7000` = the same helper with a scratchpad address.
- The addresses for a vector block stay inside a loop, ours takes them out -> copy the parameters first inside the inline: `register const cVec *from = pos;`.
- A value that dies in an asm takes the register the packet pointer should have -> the order of the asm's input operands; a value behind `"0"(p)` gets no wish from it.
- The packet pointer lies on two stack places and ours exchanges them -> the first asm helper called inside another inline function gets a place of its own, later ones the common one. So the group with the odd
  place comes first among the nested ones; what stands before it calls the helper straight from the body.
- A zero loaded long before its quadword, or `li 0xE` before the long number of a GIF tag -> it is a variable: `u64 z = 0;`, `u32 nop = 0;`.
- `VIF_DIRECT(n)` is loaded before the packet's address -> the size is a variable: `u32 num = ..;`. A constant loaded alone and joined with `or` was one too (`u32 fbp = 0x70;`).
- `ori v0,zero,0x8000; or` in a tag -> the tag is made in an inline function with `eop` as parameter.
- `disp->a[i].b.c = x`: one base and all offsets in the store -> the store goes through the member's address: `*(u32 *)&disp->a[i].b.c = x`. Better a macro or inline on that address, `SET_POINT(&disp->a[i].pos[0], xy, z)`.
  A macro works out the address first, an inline function its arguments first.
- A colour or tag that is set as a bit field by its members keeps `ld; and; or; sd` for each.
- `ld v1; or v0,v1,a0; movn; sd` for a bit that depends on a flag -> both values in variables: `u64 z = *p; u64 hidden = z | BIT; if (flag) z = hidden; *p = z;`.
- `or a2,s6,v0` puts constants together in a loop, ours loads each whole -> they are made from an `int` set once in front of the loop.
- A float goes from its register into a packet by `mfc1` and a pointer is loaded again near it -> `*(u32 *)&x` on the local itself as the argument.
- Constants of the scratchpad: one pointer for all of it (`VEC *spad = (VEC *)0x70000000;`, `spad[1]`) keeps the address in a register for one block; a cast at each use makes it anew.
- Hardware registers: `*(volatile u32 *)0x10009020` loads the address into a register; a struct pointer cast to the block gives `$at`.
- `while (*REG & BIT) { }`: loops.md. `ei`, `di`, `sync`, stack changes: the compiler cannot make them; report it (`MAIN: yes`).
- `lq` twice, then `ld`, for a struct that needs 8 bytes -> `memcpy(to, &from, sizeof(X))` with pointers to types aligned to 16.
- 0x30 zeros in front of a packet table and a start at a multiple of 0x40 -> `aligned(64)`.
- Texture coordinates `li 2` before the addresses of s and t -> `u64 reg = ..;` and a helper with `const f32 &` parameters.
