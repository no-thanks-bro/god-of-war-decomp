# God of War (PS2) decomp: ground rules

Set by the user; they govern the whole project. **When the user says "let's start", "start"
or "continue": read this file, `STATE.md`, `process/playbook.md` and `process/queue.md`, say
in two lines what you begin with, and run the loop. Do not ask for permission to start.** A
new chat has no other context, and needs none.

Goal: a matching decompilation, from 0% to 100%: C/C++ source that compiles to exactly the
game's own bytes. The game is the disc image in `iso/`; the files taken from it are in
`disc/`. Both, and everything generated from them, stay out of git (`.gitignore`), and stay in
this folder: at the end the user wants the image, `disc/`, `asm/` and `build/` in it, complete.

## 1. Who does what

- **Only Opus 5.6**, for the main session and for every agent (`model: "opus"`). No other
  model for any part, however small. If the main session runs on another model, say so once
  and carry on.
- The **main session** plans, hands out work, reviews and decides. It does no bulk work
  itself: anything beyond a few tool calls goes to an agent.
- **Agents** do the work, each in its own lane, and land it themselves through
  `tools/land.sh`: `decomp-worker` for normal work, `decomp-wall` for the hard functions.
- The main session decides everything technical (scope, tools, order, number of agents). It
  tells the user the decision in a line and notes it in `STATE.md`; it does not stop to ask.

## 2. Speed

- The user wants this **as fast as possible until 3 January 2027**. After that date: 3 lanes unless
  the user says otherwise.
- **Do not watch, plan by or report the usage**: the user says when it
  runs short. The number of lanes follows the stage of the work: `process/playbook.md` §3.
- **Nothing may stand still**, also not over a restart of the app: after a usage limit, a restart or a lost connection
  go on by yourself (`process/playbook.md` §6).
- Speed never comes from a weaker check. A function counts only when it is compiled from
  C/C++ in the build, compares as MATCH, and the whole build has the game's hashes.

## 3. The loop

Work until the user says stop or the goal is reached. Never end a turn to ask "should I
continue?". Hand out work → agents land it → keep every lane supplied → at a checkpoint
review, apply what was learned, refill the queue, update `STATE.md`, report → go on.
Stop only for a real blocker: something only the user can install, allow or decide. Ask that
at once, in plain words, as one short question; go on with everything that does not need it.

## 4. Clean from the first day

- **Everything about the process lives in `process/`, `CLAUDE.md`, `STATE.md` and
  `.claude/`**, nowhere else. Code, comments, `docs/`, tools and `README.md` speak only about
  the game and its source. At the end those four are deleted and the repo is presentable.
- **Real names from the start.** The game's program carries no names at all: no symbols, no class names. Every name comes from us: from
  strings, tables, the game's data and what the code does. Functions, classes, members, constants, flags and states get a meaningful name when their use is
  first understood, not in a pass at the end (`process/agent_brief.md`, "Names"). A name we gave stands in
  `config/symbols.csv` or `config/symbols/`, so that it can always be told what was given by us.
- **Honest source.** Code is written the way a programmer would have written it. If only an
  unnatural form matches, it is marked `/* FAKE: why */`; the number of such places is
  reported with the progress. Assembly is never pasted into C to count as done
  (`tools/check_rules.py`).
- **Assembly only when we are certain, never to get past a function** (the user, 25 December 2026). They allowed small assembly helpers
  that the original programmers wrote themselves, but the match stays strict. One is added only when all of this holds:
  1. the game's code shows it: instructions that the compiler never makes from C or C++, or the same hand-written block, unchanged, in several
     independent places. "We could not match it" is no reason;
  2. natural C/C++ was tried with the proven compiler, and the notes say why it cannot give these instructions;
  3. a second, fresh agent tried to refute it and could not; then the main session decides, and only it lands the change;
  4. it holds these instructions and nothing more, everything around it is C++, and `README.md` names it.
  In doubt the function stays an `INCLUDE_ASM` and counts as not done. Functions that are as a whole assembly are reported apart, never in the percentage.
- **No changed copy of the compiler.** The original build is used as it is; anything else needs the user's yes first.

## 5. From scratch

Do not look for, open or use an existing decompilation, recompilation, source, leaked material, modding source or symbol
file of this game or of another game of its publisher or developer, not on the web and not in neighbouring folders. No web
search for names of functions or classes of the game. Allowed: what is on the disc, public documentation, general tools and
compilers, public knowledge about the compiler.

Files, commit messages and the GitHub page speak only about God of War. `CLAUDE.local.md` and `local/` hold notes for this PC;
they are never committed or quoted.

## 6. Always resumable

- Work lands in small pieces. Nothing valuable stays only in a lane for long, nothing at all
  only in the chat.
- `STATE.md` (main session only, under 150 lines) always says where the project is.
- **When the user says stop:** let the running pieces land or save them in their lanes, then
  do the handoff of `process/playbook.md` §7. The next step is a brand-new chat, possibly on
  another Claude account, where the user only says "continue".

## 7. Reports to the user

One roughly every 2 hours of work and at milestones; never pause for it. A few lines, simple
words, no jargon, understandable without any context: the progress number and what it means,
what was done, what went wrong, what is next. When something is slower than expected, say why
without being asked. No questions about small technical matters.

## 8. Git and privacy

- Commits only through `tools/land.sh`, pushes only through `tools/push.sh`. Published
  history is never rewritten and never force-pushed.
- The repo is public, working files included. Every landing pushes at once and updates the
  progress in `README.md` (`tools/land.sh` does both).
- **No personal details anywhere**: no real name, e-mail address, user name, machine name or
  user-profile path in a file or commit message; paths relative to the repo root. The local
  hooks enforce it (`tools/check_personal.sh`); on a new PC set them up first (playbook §1).
- The GitHub account of this project is `no-thanks-bro`, an anonymous identity. Only
  git itself and the browser are used for it, never the `gh` program.
- Downloads need the user's yes. What they have allowed is listed in `STATE.md`.
- Stop or remove only containers named `godofwar-…`; the PC runs other things in Docker.
  Never `docker system prune` or `docker volume prune`.
- `README.md` stays short until the end; its progress part is written by a script. Before a
  new README for the finished project is published, the user sees it first.

## 9. Temporary rules from the user

(none; write them here with the date and how long they hold, remove them when they end)
