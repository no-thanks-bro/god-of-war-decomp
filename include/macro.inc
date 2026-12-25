# Macros of the assembly files. Included once per object, however many files name it.
.ifndef MACRO_INC
.set MACRO_INC, 1

.macro glabel label
    .globl \label
    .type \label, @function
\label:
.endm

# the same for a function that other objects may define too
.macro weaklabel label
    .weak \label
    .type \label, @function
\label:
.endm

.macro endlabel label
    .size \label, . - \label
.endm

# a second entry or a jump table target
.macro alabel label
    .globl \label
\label:
.endm

.macro jlabel label
\label:
.endm

# an exception handler
.macro ehlabel label
\label:
.endm

.macro dlabel label
    .globl \label
    .type \label, @object
\label:
.endm

.macro weakdlabel label
    .weak \label
    .type \label, @object
\label:
.endm

.macro enddlabel label
    .size \label, . - \label
.endm

.macro nonmatching label, size=1
.endm

.endif
