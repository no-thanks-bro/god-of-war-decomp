# What is where

The game's code is one program, `SCUS_973.99` (`main` in the tables and tools). Nothing else on the disc runs on the main processor.

## The program

| address | what stands there |
| --- | --- |
| `0x100000` | start-up |
| `0x100200` - `0x26b6d0` | the game |
| `0x26b6d0` - end of the code | libraries: sound (989snd), Sony's libraries, the runtime of the compiler, the C library |
| `0x29bc00` | `.data`; the 24 programs of the vector units stand at `0x2a6208` - `0x2b0fb0` |
| `0x2b1300` | `.rodata`: the constants in the order of the code, then the virtual tables |
| `0x2c7080` | `.bss` |

## One source file

The game was compiled as one source file that included all others: no text exists twice, functions far apart share one, and there is one function that prepares all global
objects (`0x2345e0`). Behind it stand the inline functions, which the compiler writes at the end. The source here is divided into pieces, one per subject; where the original pieces began is not known.

The linker took unused functions out, in units of 8 bytes. Of some the last instruction and an empty word are left.

## Folders

| folder | what is in it |
| --- | --- |
| `src/` | the source files |
| `include/` | the headers; a class stands in the header of the file that owns it. The headers for the libraries of the PS2 and for the C library declare only what the game uses |
| `config/` | the tables below |
| `tools/` | the build, the check and the tools for the work on a function: [tools.md](tools.md). |
| `docker/` | the image with all programs that the build needs |

These are made on your computer and are not in Git: `iso/`, `disc/` (the game's files), `tools/compilers/`, `asm/` (the game taken apart), `build/`.

Sony's libraries and the runtime library of the compiler are not part of the project. They are taken from your copy of the game as assembly.

## Marks in the source

- `/* FAKE: why */`: a form that a programmer would hardly have written. It stands there because only this form gives the game's code.
- `/* GUESS: ... */`: something the game does not prove, for example a member that nothing uses, or a function of which only a text is left.
- `INCLUDE_ASM(name);`: a function that is not written yet; the build puts the game's own code there.

`python3 tools/check_rules.py --list` shows every `FAKE` and `GUESS`.

## Tables in `config/`

| file | what it says |
| --- | --- |
| `checksums.sha1` | the SHA-1 of the executable |
| `compiler.json` | the compilers and their options |
| `units.csv`, `sections.csv` | the source files and where each one starts in every section |
| `functions.csv` | every function of the game once, with its address, size, name and source file; `kind` is `game` or `lib` (a library) |
| `classes.csv` | the classes, their base and size (written by `tools/classes.py --write`, once there are classes) |
| `symbols.csv`, `symbols/<unit>.csv` | names for functions and variables (the game has no symbol table), one table per source file (`tools/given.py`) |
| `vector_functions.csv` | functions that are vector unit assembly from beginning to end |

The columns are explained at the top of the tool that reads the table: `tools/units.py`, `tools/inventory.py`, `tools/classes.py`.
