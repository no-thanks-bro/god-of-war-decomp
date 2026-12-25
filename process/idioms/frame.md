# frame: "only stack offsets differ" (class regs), or another frame size

## Size of the frame

- 16 bytes more in the game with an unused place in front, all instructions right -> an object that is alive in the same statement and has only an
  inline constructor and destructor: `cAllocator<T> a; new T(a)`. Objects without a destructor leave no place.
- An empty function with a frame, and texts in `.rodata` that nothing uses -> switched off prints: `return;` with the calls behind it.
- A varargs function saves one register too many -> give the last fixed parameter a name: `log(char *format, ...)`.
- A local begins at 0x10 though only 2 bytes lie in front of it -> the one in front is an array or union larger than what is used of it.
- Two vectors in one stack slot -> one of them is in an inner block; locals of sibling blocks share places.
- A vector whose value is known only at run time is built at one place and copied by `lq; sq` to the next -> it is `const`, or has an initialiser:
  `const cVec move = { 0.0f, height, 0.0f };`.
- A group of local arrays is copied with the same registers each time and a later local lies behind them -> they stand in one common block.
- Two pointers walk over a local `f32 pos[4][4]` (`sp`, `sp + 4`), the game has one -> an array of the vector type, `VEC pos[4]`.
- `sw zero, 0x10(sp); lw; or; sw` for a value then copied byte by byte -> `union { f32 f; u8 b[4]; } value = { now };`.

## Order of kept values

At `-Os` the pass `gcse` runs in its simple form ("GCSE of ..." in the output of `cc1plus -dG`, not "PRE GCSE"). Whether kept addresses and sums get their stack places in the order of its hash table here
too is open (part F3). What moves the order in any case: the number of instructions in front (a getter more or less) and the numbers of the registers (locals declared at the top or in their block).

- An address (`obj->m_Mat`) that is set first in the loop but has the last place -> it is no variable but an expression that `gcse` keeps: write it out at each use.
- A spilled address has the number of the one behind it -> places go by the age of the variable: reuse the older variable (`work = pWork;` early and again
  in front of each loop) instead of a second one.
- Variables that find no register lie in the order of their first use of `&`, or of their declaration: let `variants.py` permute declarations with first values.
- A big function has some variables on the stack that the game has in registers -> the order of the declarations with their first values decides (life length).
- The packet pointer lies on two stack places and ours exchanges them -> the first asm helper that is called inside another inline function gets a place of its own,
  later ones share one: packets.md.
