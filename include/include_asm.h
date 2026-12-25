/* Functions and data that are not written in C++ yet.

   INCLUDE_ASM(name)   an ordinary function (mangled name, in the place of its definition): the build takes its code
                       from the game's file. For the comparison (SKIP_ASM) it is left out.
   INCLUDE_DATA        stands once in a file whose functions are all written, but not all of its data or
                       inline functions.

   A file with one of these takes its .data, .rodata and .bss from the game's file; what the
   source defines of them is compared with it (tools/fit.py). */
#ifndef INCLUDE_ASM_H
#define INCLUDE_ASM_H

#ifdef SKIP_ASM
#define INCLUDE_ASM(name)
#else
#define INCLUDE_ASM(name) \
    __asm__(".text\n\t.align 3\n\t.globl " #name "\n\t.ent " #name "\n" #name ":\n" \
            "\t.word 0x00DEC0DE\n\t.word 0\n\t.end " #name "\n\t.rdata\n\t.text")
#endif

#define INCLUDE_DATA

#endif
