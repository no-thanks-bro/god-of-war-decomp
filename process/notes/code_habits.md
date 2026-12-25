# Habits of the programmers

- Heap: `Heap* current()` 0x13e090 (a stack of heaps), `alloc(heap, size, align)` 0x13dc78 (sizes in words, boundary tags). `operator new` is inline:
  `alloc(current(), n, 16)` (0x22c5d8, 0x2447f8, 0x25d558). 0x13d630 is the same with alignment 8.
- Pools: take 0x13da10, give back 0x13db18 (free list at +16). Classes have their own `operator delete` that gives back to a global pool (0x20c2e0, 0x228ea8, 0x1a1488).
- Lists: doubly linked, circular, head inside the owner; 12-byte nodes {next, prev, item} from the pool at 0x2c7910 (0x206910, 0x12aad0, 0x239468).
- Inline accessors for flag bits: `!((flags >> n) & 1)` gives `sra; xori 1; andi 1` (0x15d560, 0x2026a0); 64-bit tests returned as int (0x13f4e0).
- Arrays of members with constructors (0x2242a0). Functions registered by pointer in tables (0x1937c8, 0x1a6c18).

Hard: the order of two independent instructions (0x13f4e0, 0x159a10), `new` with a null check (0x122ab0), all vector code.
