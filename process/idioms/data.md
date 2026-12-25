# data: `.data`, `.rodata`, `.bss`, tables, leftovers

`try.py --data` compares contents; only the build (`verify.sh`: `fit.py`, `check_files.py`) sees places, sizes, order and leftovers.

## Order inside an object

- `.text`: ordinary functions in source order, then `__static_initialization_and_destruction_0`, then the inline functions, then `_GLOBAL_$I$..`. The whole game is one such object.
- `.data`: variables with values in the order of their definition; `= 0` or `= { 0 }` also puts one there. `.bss`: `static` ones by definition; a global by its **first declaration**,
  the `extern` line of a header included. So the order of `extern` lines and of `#include` can move a variable.
- `.rodata`: literals of each function in front of the function's tables, in source order; then all virtual tables. `static const` inside a function lies with its literals,
  at file scope behind them. The same table inside a function is written even if nobody uses it, at file scope it is not.
- A `static const` vector lies on 8 bytes only (`const` drops the alignment of the typedef); on 16 in the game = a struct around it, or not `const`. A table `f32 tbl[][4]` lies on 8, an array of an aligned vector type on 16.
- An equal compound literal `&(cVec){ 0.0f, 0.0f, 0.0f }` in two functions is stored once, where the first of them has its literals.
- A gap before the next file's `.bss` can come from `aligned(64)` in this one. A gap between two globals = unused statics.
- A small global without a value in a C file is a common variable; it lies behind all files.
- A static of a template or a table with an `extern` above it is defined behind the function that uses it.

## Texts of headers

- A white colour (`ff ff ff ff 0 0 0 0`), `""`, `"%d"`, path strings with `.h` = constants or assertions of inline functions in a header. So each set of first literals names a set of `#include`s, in the order
  of the includes. A header whose literals are not in the game must not be included, not even through another one: split it.
- The spelling of a path string (`Foo.h`, `foo.h`) comes from the `#include` line that was first.
- A text stands where its first user stands, for the whole game. Used again far away: the same literal, no second copy.
- A constant without a user in front of the first function = of a header too; in the middle, between the literals of two functions = of a function that the linker removed and that stood there.

## Leftovers of removed functions

The linker removed unused functions in units of 8 bytes. A function with an even number of instructions left nothing, one with an odd number its last word and a zero word.
Its literals, tables and statics stay. So, with a function in the source that the linker removes:

- Its last word must be the game's: usually `27bdNNNN` = `addiu sp,sp,NN`, the size of its frame; for a leaf the instruction in the slot of `jr ra` (`a0800417` = `sb zero`, `e5000000` = `swc1`, `ac850010` = a setter of the word at 0x10).
  `fit.py OBJ --unit U -v` prints source against game; "WRONG after F" = one leftover too many, too few or another one behind F.
- **Classes explain most leftovers behind 0x2345e0**: the compiler writes all inline functions of a class with virtual functions, used or not. In front of it a leftover is an ordinary function that nobody called.
- Write classes complete, unused inline functions included. A guessed one with an odd length where the game has nothing: shorten or lengthen it by one instruction (`bool` with `!= 0`, a `u16` parameter gives an `andi`), or it is
  a free inline function (leaves nothing) and not a member.
- A removed function with no text left: do not make it up, the build takes the leftover from the disc. One that is needed for its literals: write the simplest function that uses them, with the game's frame and an odd or even length
  as the leftover says; mark it `/* GUESS: ... */`. A gap in the middle of `.rodata` and a leftover with a large frame = a table in a local array: size of the table + saved registers = the frame.
- A row of texts without a table of pointers = a row of `strcmp` or prints. 4 bytes not aligned to 8 = `static const u32 x` inside a function.
- A static pointer that only a removed function used holds the plain offset of its text.
- The order of leftovers is that of the class definitions and of the `#include`s.

## Virtual tables, type functions, inline functions

- Entries are 8 bytes {delta, index, function}; entry 0 is empty. The tables come out in the order of the class definitions (open).
- Inline functions of a unit in another order -> the order of the class definitions: the unit's class before its manager. An empty destructor of a derived class written out (`virtual ~cFoo() {}`) is written like any other.
- An inline or a table that the game does not have: a class with virtual functions writes everything defined in it. Your own helper is a free `static inline` beside the class.
- An implicit constructor or destructor comes from the class: write none that has no name in the game. One that calls `_$_4cBar` comes from a member or base with a destructor.
- A static object (`cFoo Foo;`) makes `__static_initialization_and_destruction_0$<unit>`, `_GLOBAL_$I$..`, `_GLOBAL_$D$..`.
