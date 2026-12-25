# Building

From an empty folder to a build that is compared with the game, step by step. The build needs your own copy of the game: *God of War*
for the PlayStation 2, USA, `SCUS-973.99`, as a disc image (`.iso`, 2048 bytes per sector). Another version of the game does not work.

## What you need

- Linux, or Windows with Git Bash; an x86-64 processor. All commands below are for Bash.
- Git, and Python 3 without any packages. On Windows it is often called `python` instead of `python3`.
- Docker, running, with at least 3 GB of memory for a container. All other programs are in the image that is built in step 3.
- An internet connection for steps 1 to 3, and a few GB of disk space.

## Steps

1. Get the source with `git clone` and go into its folder. A downloaded archive without `.git` is not enough: the scripts ask Git where
   the folder begins.

2. Fetch the compiler:

       bash tools/get_compilers.sh

   One archive from the public collection `decompme/compilers` on GitHub, checked by its SHA-256, goes to `tools/compilers/`. `--candidates`
   also fetches other builds of the same family, to compare; the build does not need them.

3. Make the Docker image with the tools (binutils, splat, ninja, wibo and others, all listed in `docker/Dockerfile`):

       bash tools/dk.sh --build

4. Put the disc image into a new folder `iso/` (any name that ends with `.iso`) and take the code out of it:

       python3 tools/extract.py

   Or name the image: `python3 tools/extract.py path/to/image.iso`. It is only read. The program goes to `disc/`, but only when its hash
   is that of `config/checksums.sha1`.

5. Build everything and compare it with the game:

       bash tools/verify.sh --clean

   This takes some minutes.

## The result

The last line says what came out:

    VERIFY PASS - files: 1 of 1 identical

`VERIFY PASS` means: the source keeps the rules of `tools/check_rules.py`, everything was compiled and linked, every function written in C or C++ is
the game's, and the whole program is the game's by its SHA-1. Everything else is an error and ends with `VERIFY FAIL` and the reason.

The line `progress:` above it says how much of the game's code is C or C++. The rest is taken from your copy of the game while it is built.

The files are in `build/out/`. `build/` and `asm/` are Docker volumes, so they are seen only from inside the container. To look into them or to copy the
result to the folder `scratch/`, which Git ignores:

    bash tools/dk.sh ls build/out
    mkdir -p scratch && bash tools/dk.sh cp -r build/out scratch/

## Working with it

- After a change `bash tools/verify.sh` does the same check and compiles only what is new. `bash tools/dk.sh ninja` only builds; after a new or removed file run
  `bash tools/dk.sh python3 configure.py` first.
- One source file against the game, function by function: `bash tools/dk.sh python3 tools/try.py src/<file>.cpp --all`.
- The other tools are in [tools.md](tools.md), the folders and tables in [layout.md](layout.md).

## Docker

The container `godofwar-main` stays up between the calls. `bash tools/dk.sh --reset` removes it, `--reset --wipe` its `build/` and `asm/` too. The volume `godofwar-cache`
holds finished results and may be removed when no container of the project exists: `docker volume rm godofwar-cache`. The image is called
`godofwar-decomp-toolchain`. A second clone on the same computer needs names of its own: set `DK_PREFIX`, for example `export DK_PREFIX=godofwar2`, before all of these commands.
