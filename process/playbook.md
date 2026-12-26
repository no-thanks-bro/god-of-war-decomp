# Playbook of the main session

How the loop is run. `CLAUDE.md` has the user's rules, `STATE.md` where we are,
`process/queue.md` the work, `process/agent_brief.md` what every agent follows. Change
this file by replacing text, not by adding history.

## 1. Start or resume

1. Read `CLAUDE.md`, `STATE.md`, this file, `process/queue.md`. Nothing else in full.
2. `docker info` answers? If not, start Docker Desktop and wait. No image
   `godofwar-decomp-toolchain`: `tools/dk.sh --build`. No `disc/`: `python tools/extract.py`.
   No `tools/compilers/`: `tools/get_compilers.sh` (a download; allowed? `STATE.md`).
3. Ask the app to keep the PC awake while work runs, if it has a tool for that.
4. `tools/lane.sh status`. A lane with changed files or commits ahead was cut off: its files are
   usually good. Launch its part again with "Your lane holds unfinished work: look at it first."
5. New PC or fresh clone: `git config --local user.name / user.email` (public identity, noreply
   address), `.git/personal_patterns` (one personal string per line),
   `tools/check_personal.sh --install-hooks`.
6. Launch. No question first.

## 2. Launching and receiving

`subagent_type: "decomp-worker"` (effort medium) for normal parts, `"decomp-wall"` (effort high) for the
foundation, studies, large functions and functions that stalled; always `model: "opus"`, in the background, a few lines:

> Lane 4 (its folder: <full path of `.lanes/4`>). Part C12 of `process/queue.md`. Follow `process/agent_brief.md`.
> Other lanes work on: <units in one line>. Headers you own: <names>.

- Before the launch: `tools/lane.sh new 4` (the first time) or `tools/lane.sh sync 4`.
- Every launch is a **fresh agent**; a finished one is not continued (its context is what costs).
  Exception: one cut off by a limit or an error is woken with `SendMessage`.
- On a report: read its `RESULT:` and `MAIN:` lines, tick the part, launch the next in the same turn.
  **A lane never waits for the main session.** Keep two parts per lane written in advance.
- No plan display per agent, no message to the user per agent, no queue commit per agent: the main session's own calls cost too.
- Queue and state edits go in one commit about every hour: `tools/land.sh --main "<what>" process STATE.md`.
- `.claude/hooks/agent_guard.py` tells an agent to finish at 240,000 tokens and refuses comparisons at 300,000. Stopping earlier costs more than it saves: the next agent reads the same piece again. If agents often end there
  with unfinished files, the parts are too large: cut them, do not raise the limit.

## 3. How many lanes: by the stage

More than 12 lanes give no more progress per hour, and landing takes three times as long. Usage is not a
reason for fewer lanes and is not looked at; the user says when it runs short. Docker has 15.5 GB in all: with other heavy work
in it (`docker stats --no-stream`) start with 6 to 8 lanes and add the rest when there is room.

| stage | lanes |
| --- | --- |
| foundation (phase 0) | 5 |
| pilots and shared headers (phase 1) | 4 to 6 |
| mass work | 10 to 12 |
| the hard functions (begun while mass work runs) | 3 to 5 of them |

## 4. Choosing work

1. **Order**: the one-file build, the vector helpers and the compiler first, then pieces, classes and names, shared headers, one pilot per kind of piece, then mass work.
2. **Parts of 20 to 30 KB**: whole pieces, several small ones of one family, or a large one cut at function borders. Owners of shared types first. One agent keeps a class until it is
   complete; do not cut a piece into slices for agents that all have to read the same class. The launch names more work than fits, in order.
   **Headers before the part that needs them**: a part whose classes have no header yet is not handed out; the headers of a whole family are one part.
   Order inside a part: what is most similar to something finished times its size (`tools/similar.py --order`), not the smallest first: large functions are in the mix from the start.
3. **Shared headers**: each has one owner at a time (named in the launch); the others ask for a change through `process/leads/<header>.md` or add
   only at the end of it. A type, `enum` or global is declared in one header only. This is where most refused landings come from.
4. **Return types and base classes first**: a wrong return type or a missing small getter in a shared header holds up functions in many files.
   After a landing that changes such a thing, all parked drafts are compiled again (part F7's script).
5. **Near-copies without an agent**: after every landing the script of part F7 writes, compiles and lands the exact copies of the new functions.
   What it cannot do is grouped by `tools/similar.py --clusters`; one agent takes one group. **Groups with a finished member are the cheapest work there is and go out first.**
   If the script brings little for its load, run it only at checkpoints.
6. **Hard functions**: large ones that others depend on early, by `decomp-wall`; isolated misses of registers late. At most 15 forms or two excluded
   causes per agent, then a fresh agent: a new reader often finds in minutes what the last one did not see. The best score so far says little about
   how hard a parked function is. Every parked function is tried again after big header work.
7. Names, enums and marks are done with the function, not in a pass at the end: at each landing the agent reads its file once as a stranger.

## 5. Checkpoint (about every 2 hours)

1. `tools/verify.sh` in the main folder (every fourth time with `--clean`), and all pieces compiled as one file (part F1): what matches alone but not there goes to the front of the queue.
2. Read the notes only of parts that said `MAIN: yes`.
3. Read three landed functions at random, as a reviewer: is it code a person would write? Are names there?
   `tools/check_rules.py --list` for the `FAKE` and `GUESS` places. Send back what is not honest.
   Every new assembly helper since the last checkpoint: do the four conditions of `CLAUDE.md` §4 hold? If not, it goes out again and its functions count as not done.
4. Measure: `python process/tools/agent_cost.py <folder with this chat's agent transcripts>`. Wanted in mass work: 12 KB or more landed per agent, 15 KB per lane and hour, less than a tenth of an agent's usage before its first comparison. Below that change the parts at this checkpoint, not later.
   A new way of working is tried on two lanes first and stays only if it measures better. Change one thing also if cost per KB got worse, landings are
   refused more than one time in five, or a tool fails often. Ask the last lanes which tool they missed.
5. Prune: `process/idioms/` (merge duplicates), `STATE.md` under 150 lines. Refill the queue, land, report to the user.
6. A new chat when this one's context nears 200,000 tokens, at a moment when little is running, not before.

## 6. Nothing stands still

- **Usage limit:** agents stop with an error that names the reset time. Note it in `STATE.md`. Set a wake-up for 3 minutes after the reset
  ("continue") and wake the cut-off agents with `SendMessage`, lane by lane; do not start new ones over them.
- **Restart of the app:** wake-ups inside a session die with it. While work runs, keep one scheduled task of the app itself, every 30 minutes, if there is
  a tool for that and the user agreed once: it sends this chat "continue" only when nothing runs. Remove it at the stop.
- **Docker answers 500 or 502, calls hang:** the Docker machine is full. `docker stats --no-stream`; stop leftover
  calls in our own `godofwar-` containers only, start no new lane until it is under 10 GB.
- **Lost connection, HTTP 403 or 5xx:** the same with 5, 10, 20 minutes. More than an hour: tell the user in one line that it may be the
  network or a VPN.
- If nothing of that works, say so plainly at the end of the turn: "the work stands still until you write continue".

## 7. Stop = handoff

1. Launch nothing new; let running parts land, or have them save and stop.
2. `tools/lane.sh status`: nothing valuable unlanded, or it is named in `STATE.md`.
3. `STATE.md`: where we are, what is half-done and in which lane, the next steps in order, the user's decisions.
4. This file, the brief and the queue say how we work now.
5. `tools/verify.sh` passes; `git status` is clean. Final report.

At 100%: `tools/verify.sh --clean`, tell the user, and propose the finish: a copy with all working files into the archive folder (`CLAUDE.local.md`),
removal of `process/`, `CLAUDE.md`, `STATE.md` and `.claude/`, a README that the
user sees before it is published. The project folder keeps the disc image, `disc/`, `asm/` and the built game in `build/`
(copy both out of the Docker volumes).
