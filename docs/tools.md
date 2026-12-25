# Tools

All run in the container (`bash tools/dk.sh python3 tools/<name>.py`) unless it says otherwise ("on the host"). The full description of each stands
at the top of its file. FUNC is an address (0x121118), func_00121118, or a name that was given to the function, as the
compiler writes it (`update__3Foof`) or as one reads it (`Foo::update`).

The game has no symbol table and no type information. Our names stand in `config/symbols.csv` and `config/symbols/<unit>.csv` (image,addr,name);
`given.py` reads and checks them, and all tools show them. `demangle.py --mangle "Foo::update(float)"` prints a name in the form for these tables.
They need the game's files; [building.md](building.md) says how to get there. A "working copy" is the clone or a `git worktree` of it: each has a container and a
build of its own, and all share one store of finished results.

## Build and check

| tool | what it does |
| --- | --- |
| `dk.sh` | the container: builds the image, runs a command in it (on the host). A container gets 3 GB; a call that needs more ends with the line "OUT OF MEMORY" |
| `get_compilers.sh` | fetches the compiler (on the host) |
| `extract.py` | takes the code files out of the disc image (on the host) |
| `verify.sh` | the full check: rules, build, hashes, every function (on the host) |
| `configure.py` | writes `build.ninja`; `tree.py` keeps the build's own copy of the source; `store.py` keeps the finished results and the texts of functions that match, for all working copies |
| `heavy.py` | shares out 7 GB of memory between the tools that need much of it, over all working copies, so that together they do not take more; without arguments it shows who has some now (`test_heavy.py` tests it) |
| `split.py` | the executable -> assembly |
| `cc.py` | the one place that runs the compiler; with `ps2as.py` (its assembler) |
| `fit.py` | a compiled file before it is linked: is it the game's; and the game's code in the place of functions that are not written yet (`INCLUDE_ASM`) and of the rests of removed functions |
| `check_files.py`, `progress.py`, `check_rules.py` | hashes of the executable; every function against the original; rules for the source |
| `progress_svg.py` | the progress display in `README.md` |
| `selftest.py`, `test_image.py`, `test_cppforms.py` | tests of the tools themselves |

## Look something up

| tool | what it shows |
| --- | --- |
| `card.py FUNC` | everything about one function: declaration, its class, callers, callees, data, similar functions, assembly. Start here |
| `funcasm.py FUNC` | its assembly with names, or a first C draft by m2c |
| `refs.py X` | who calls, reads or points to something |
| `classes.py [NAME]` | the virtual tables, or one class: size, base, virtual functions, constructors, members and who uses them, as the code shows them. A class is `Class_002B8DD0` (the address of its table) until the table or the constructor has a given name; classes without virtual functions cannot be seen |
| `similar.py FUNC` | the functions most like it; `--text` prints the source of the nearest one that matches, in any working copy; `--clusters` the groups of near-copies, `--order` what to write next |
| `nearest.py NAME` | the known names nearest to one that does not exist (the other tools print them by themselves) |
| `cppscan.py NAME` | where the source defines and declares it |
| `abi.py`, `demangle.py` | arguments and return value from the code; C++ names in both directions |
| `image.py`, `inventory.py`, `units.py` | an original file, the list of all functions, the source files of the game; they check the tables in `config/` |

## Improve a function

| tool | what it does |
| --- | --- |
| `try.py SRC -f FUNC` | compiles and compares; names the kind of difference to work on first (`wall.py`; `objcmp.py` compares), and the nearest real names for an unknown one |
| `sisters.py FUNC` | writes the near-copies of a function that matches, compiles them and reports the exact ones; a near-copy without a name is taken for a member of the same class |
| `variants.py` | many spellings of one function from a template, for `try.py --variants` |
| `permute.py` | searches for a form that matches better (`cppforms.py` has the steps) |
| `lreg.py`, `loops.py` | why a variable got its register, and what the compiler takes out of a loop |
| `members.py` | uses of a class member, and a safe way to rename it everywhere |
| `bakeoff.py` | compares compilers and flags on a folder of sample functions |

## First versions from the assembly

`newunit.py` makes a source file with one `INCLUDE_ASM` line per function. `headers.py CLASS` makes the first version of the declaration of a class
with virtual functions from its table, its constructors and the given names; members and most types are to be corrected by hand. `check_headers.py`
compares the classes in `include/` with the game: size, place of the table pointer, number, order and names of the virtual functions.

`cap.py` keeps the output of these tools short: what is left out is in `build/last/<tool>.txt`.
