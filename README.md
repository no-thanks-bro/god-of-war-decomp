# God of War (PS2) decompilation

A matching decompilation of *God of War* (PlayStation 2, USA, `SCUS-973.99`). The goal is C and C++ source that
compiles to a byte-identical copy of the game's program. Work in progress.

## Progress

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/progress-dark.svg">
  <img src="docs/progress-light.svg" alt="Progress bar" width="100%">
</picture>

<!-- progress:begin -->
**0.00%** of the game's code is matching C: 0 of 3,933 functions, 0 of 1,345,932 bytes.
<!-- progress:end -->

## Building

This repository contains no game data. To build it you need your own copy of the game:
[docs/building.md](docs/building.md). Until a function is written in C++, the build takes it from your copy, so
that the program already comes out byte for byte.

## How it is made

The work is done by AI coding agents (Claude) under human direction. A function only counts as
matched when the build reproduces the original code byte for byte.
