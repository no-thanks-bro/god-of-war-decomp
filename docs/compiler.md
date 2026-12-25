# The compiler

| | |
| --- | --- |
| language | C++ |
| compiler | GCC 2.95.3, SN build 1.36 for PlayStation 2 (best of eight builds; see "Open") |
| flags | `-Os -G0 -fno-exceptions -fno-rtti -mvu0-use-vf0-vf31` |

The settings are in `config/compiler.json`.

## Evidence

31 small functions of the game were written in C++ and compiled with every build (addresses masked):

| build | -Os | -O2 | -O1 | -O3 |
| --- | ---: | ---: | ---: | ---: |
| **2.95.3, 1.36** | **23** | 18 | 4 | 18 |
| 2.95.3, 1.14 | 9 | 6 | 3 | 6 |
| 2.95.2, 2.73a | 9 | 6 | 3 | 6 |
| 2.9-991111-01 | 13 | 8 | 3 | 8 |
| 2.9-991111 | 11 | 7 | 3 | 7 |
| 2.9-990721 | 11 | 7 | 3 | 7 |

- 2.96 did not compile the samples in this test: it is not ruled out by numbers.
- `-Os`: loops are neither reversed nor strength-reduced (0x1685b8, 0x19d360).
- `-fno-rtti`: the first entry of the virtual tables is empty. `-fno-exceptions` was not varied.
- `-fno-gcse`, `-fno-strict-aliasing`, `-fno-regmove` and most others change no sample: open. `-fno-schedule-insns`,
  `-fno-schedule-insns2`, `-mno-split-addresses`, `-fcheck-new`, `-fno-inline` are wrong.
- Virtual tables: 8 bytes per entry (this offset, index, function), the first entry empty. The pointer stands behind the members of the first class with
  virtual functions. A call is `lh a0,8(v0); lw v0,12(v0); jalr v0; addu a0,obj,a0`; `delete` passes 3 to the destructor.

## The assembler

- Short loops are filled up with `nop` to 7 instructions, delay slot included: the assembler of build 1.36 does the same. GNU `as` does not fit (6 matches in place of 20).
- The assembler at hand puts a `nop` between `mtc1` and the use of the register. The game has none there (2,068 places against 2), also not
  behind a constant (`li.s`: 401 against 0).
- It also puts up to two between a `div.s`, `sqrt.s` or `rsqrt.s` and a label or a conditional branch beside it. The game has none: 41 divisions
  stand right behind a label, 69 right in front of a conditional branch.
- `tools/ps2as.py` prevents both: these instructions reach the assembler as plain words. Without the `nop` everything else is the same.

## Open

- Eight of the 31 samples differ, some only in the order of two instructions (0x13f4e0). Either the source or a build near 1.36 is the reason.
- Files with other options: `li v0,N; jr ra; nop` stands at 21 places (0x125ba8), where 1.36 fills the delay slot.
- The libraries at the end of .text were not tested. The profile of build 2.96 does not run (it stops at `::`).
