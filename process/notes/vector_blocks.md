# Vector code: the most frequent blocks

Counted over all of .text. A block is one instruction, or a chain through ACC or Q. Operands are numbered by first use.
"registers" = different sets of VF registers over all places; "unbroken" = places where no other instruction stands inside.

| places | functions | registers | unbroken | first at | instructions |
| ---: | ---: | ---: | ---: | --- | --- |
| 336 | 66 | 122 | 138 | 0x102864 | `vmulax.xyzw $ACCxyzw,%0.xyzw,%1.x`; `vmadday.xyzw $ACCxyzw,%2.xyzw,%1.y`; `vmaddaz.xyzw $ACCxyzw,%3.xyzw,%1.z`; `vmaddw.xyzw %1.xyzw,%4.xyzw,%1.w` |
| 980 | 323 | 16 | 980 | 0x101cb8 | `vaddy.x %0.x,%1.x,%1.y` |
| 956 | 320 | 14 | 956 | 0x101cc0 | `vaddz.x %0.x,%0.x,%1.z` |
| 741 | 229 | 29 | 741 | 0x102798 | `vmulx.xyzw %0.xyzw,%0.xyzw,%1.x` |
| 678 | 156 | 1 | 678 | 0x102820 | `vnop` |
| 674 | 278 | 9 | 674 | 0x102734 | `qmtc2 v0,%0` |
| 337 | 155 | 3 | 337 | 0x102814 | `vrsqrt $Q,$vf0.w,%0.x`; `vwaitq` |
| 633 | 266 | 8 | 633 | 0x102a78 | `qmtc2 v1,%0` |
| 565 | 293 | 9 | 565 | 0x101cc8 | `qmfc2 v1,%0` |
| 492 | 197 | 10 | 492 | 0x103464 | `qmfc2 v0,%0` |
| 491 | 226 | 27 | 491 | 0x101c9c | `vmul.xyzw %0.xyzw,%1.xyzw,%1.xyzw` |
| 476 | 172 | 47 | 476 | 0x102ab4 | `vadd.xyzw %0.xyzw,%0.xyzw,%1.xyzw` |
| 441 | 334 | 8 | 441 | 0x102738 | `vsub.xyzw %0.xyzw,$vf0.xyzw,$vf0.xyzw` |
| 426 | 197 | 40 | 426 | 0x102228 | `vsub.xyzw %0.xyzw,%0.xyzw,%1.xyzw` |
| 397 | 166 | 145 | 397 | 0x10246c | `vsub.xyzw %0.xyzw,%1.xyzw,%2.xyzw` |
| 93 | 56 | 42 | 5 | 0x10992c | `vmulax.xyzw $ACCxyzw,%0.xyzw,%1.x`; `vmadday.xyzw $ACCxyzw,%2.xyzw,%1.y`; `vmaddaz.xyzw $ACCxyzw,%3.xyzw,%1.z`; `vmaddw.xyzw %4.xyzw,%4.xyzw,%1.w` |
| 327 | 149 | 10 | 327 | 0x10281c | `vmulq.xyz %0.xyz,%0.xyz,$Q` |
| 311 | 132 | 8 | 311 | 0x1030c8 | `qmfc2 a0,%0` |
| 279 | 178 | 11 | 279 | 0x103618 | `qmtc2 a0,%0` |
| 274 | 142 | 34 | 274 | 0x10343c | `vmulx.xyzw %0.xyzw,%1.xyzw,%0.x` |

## What this shows

- 685 functions hold cop2 instructions; only 10 of them consist of them for more than 60 %.
- The same block stands in many functions with many register sets (the matrix product: 336 places, 122 sets). The compiler
  therefore chose the registers: inline helpers with VU0 register operands (constraint `j`, 128-bit type), not fixed registers.
- In 198 of the 336 matrix products other instructions (mostly `sqc2`) stand between the parts of the chain. So its parts were
  separate asm statements which the scheduler could move apart, or the compiler's own; one asm block of four lines cannot give this.
- `lqc2`, `sqc2`, `qmtc2` and `qmfc2` are made by the compiler itself when a 128-bit value moves between memory, general and VU0 registers.
- The compiler never makes `vadd`, `vmul`, `vsub`, `vmadd`, `vopmula`, `vrsqrt`, `vwaitq`, `vnop`, `vftoi`... from C++ operators.
  Whether it makes `vmove` for a register copy as well as from a helper is seen in tests (it does: 0x23f010), so not every `vmove` is a helper.

## NOT proven

- **No function with vector code matches yet** (six tried, scratch only). The form with `j` compiles and gives the right instructions; what
  differs is the register order and how a float reaches a VU0 register (game: `lui v0; qmtc2 v0`, 0x21a1a8, 0x242738).
  Next: the exact operands of the zero, add-to-one-field and dot helpers.
- Whether any function is assembly as a whole. 0x108b80, 0x121e58, 0x162488, 0x16eb40, 0x185270, 0x20d350, 0x2229a0 and others are dense, but
  nothing shows yet that they were not inline helpers. They stay open.
