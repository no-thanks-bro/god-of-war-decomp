#!/usr/bin/env bash
# Land this lane's work on main: snapshot, join with main, check, commit, publish.
# The only way anything reaches main. Every lane does it for itself, so there is no separate
# "build agent" that finished work has to wait for.
#
#   .lanes/<N>/tools/land.sh "<what was done>"       from a lane
#   tools/land.sh --main "<what>" <paths...>         the main session: commits only these paths
#                                                    (docs and planning; nothing is built)
#   tools/lane.sh sync <N>                           only bring a lane up to main (calls this file with --sync)
#
# The lane may be edited while this runs. In its first second it takes a snapshot of the lane's files (the line
# "snapshot taken"); everything after that works on the snapshot:
#   - it is joined with the current main in git's store, without touching a file of the lane;
#   - the result goes into the container as a checkout of its own, build/land/, with its own build, and is checked there;
#   - that commit, and no other, goes to main, and only if main is still the one it was joined with. If main has
#     moved, it is joined and checked again. The only difference to what was checked is the progress display.
# At the end the lane is brought up to the new main, and what was edited meanwhile stays as uncommitted work. The same
# happens when the landing failed on a main that is newer than the lane. Where both sides changed the same lines, the
# files get git's conflict marks, and their names are printed.
#
# The credit line at the end of each commit is the one of process/coauthor.txt.
# Env:
#      ALLOW_PROTECTED=1                only when the task itself says to change a protected file
#
# Last line: "RESULT: LANDED <hash> | <message>"  or  "RESULT: NOT LANDED - <why>" (work stays
# in the lane; fix it and run this again).
set -u
export TZ=UTC GIT_ASK_YESNO=false
if [ -z "${LAND_COPY:-}" ]; then     # run from a copy: this file itself can change during a landing
    copy="$(mktemp)" && cat "${BASH_SOURCE[0]}" > "$copy" || { echo "RESULT: NOT LANDED - no space for a temporary file"; exit 1; }
    root="${LAND_ROOT:-$(dirname "${BASH_SOURCE[0]}")/..}"
    LAND_COPY="$copy" LAND_ROOT="$root" exec bash "$copy" "$@"
fi
trap 'rm -f "$LAND_COPY"' EXIT
cd "$LAND_ROOT" || exit 1
ROOT="$(pwd -P)"; MAIN="$(cd "$(git rev-parse --git-common-dir)/.." && pwd -P)"
unset LAND_ROOT; export -n LAND_COPY
LOCK="$MAIN/.git/land.lock"; HELD=0; MINE=""; WORKDIR=""
PROTECTED='^(CLAUDE\.md|\.claude/|config/(checksums\.sha1|compiler\.json|vector_functions\.csv)|include/(vu0|eectrl)|tools/(verify|land|lane|push|check_personal|get_compilers)\.sh|tools/(check_rules|check_files|objcmp|progress|selftest|tree|fit|ps2as)\.py|docker/)'
release() { [ $HELD = 1 ] && rm -rf "$LOCK"; HELD=0; }
finish() { release; [ -z "$MINE" ] || rm -rf "$MINE"; [ -z "$WORKDIR" ] || rm -rf "$WORKDIR"; rm -f "$LAND_COPY"; }
trap finish EXIT
no() { echo "RESULT: NOT LANDED - $*"; exit 1; }
owner() { echo "$1 $(cut -d' ' -f22 "/proc/$1/stat" 2>/dev/null)"; }     # process number and start: after a restart the number can be another's
dead() {   # dead LOCK MINUTES: its owner is gone, or it does not name one and is older than that
    local p; p="$(tr -dc '0-9 ' < "$1/pid" 2>/dev/null)"
    if [ -n "${p// /}" ]; then ! kill -0 "${p%% *}" 2>/dev/null || [ "$(owner "${p%% *}")" != "$p" ]; else [ -n "$(find "$1" -maxdepth 0 -mmin "+$2" 2>/dev/null)" ]; fi
}
take() {   # one landing at a time goes to main
    local i=0
    until mkdir "$LOCK" 2>/dev/null; do
        dead "$LOCK" 30 && rm -rf "$LOCK"
        i=$((i + 1)); [ $i -le 600 ] || no "waited 10 minutes for another landing; run it again"
        sleep 1
    done; HELD=1; owner $$ > "$LOCK/pid"
}
usage() { sed -n '2,/^set -u/p' "$LAND_COPY" | sed '$d; s/^# \{0,1\}//'; no "$1"; }
case "${1:-}" in --main) case "${2:-}" in -*) usage "a message does not begin with '-'" ;; esac ;;
--sync) ;; -*) usage "this was only the description: a message does not begin with '-'" ;;
*) [ $# -le 1 ] || usage "a lane's landing takes the message alone" ;; esac
CREDIT="$(head -1 process/coauthor.txt 2>/dev/null || true)"
msgargs() { ARGS=(-m "$1"); [ -n "$CREDIT" ] && ARGS+=(-m "$CREDIT"); return 0; }

if [ "${1:-}" = --main ]; then
    [ "$ROOT" = "$MAIN" ] || no "--main is for the main folder"
    [ $# -ge 3 ] || no "usage: tools/land.sh --main \"<what>\" <paths...>"
    what="$2"; shift 2
    for p in "$@"; do case "$p" in src/*|include/*|src|include|config/*|config) no "code lands from a lane, not from the main folder ($p)" ;; esac; done
    take; git add -A -- "$@" || no "git add failed"
    msgargs "$what"
    git commit -q --only "${ARGS[@]}" -- "$@" || no "git commit failed (see above)"
    release; tools/push.sh | tail -1
    echo "RESULT: LANDED $(git rev-parse --short HEAD) | $what"; exit 0
fi

[ "$ROOT" != "$MAIN" ] || no "run a lane's own copy: .lanes/<N>/tools/land.sh"
[ $# -eq 1 ] && [ -n "$1" ] || no "usage: tools/land.sh \"<what was done>\""
what="$1"; branch="$(git rev-parse --abbrev-ref HEAD)"; lane="${branch#lane/}"
case "$branch" in lane/*) ;; *) no "this folder is on '$branch', not on a lane branch (a rebase or merge that is not finished?)" ;; esac
GD="$(git rev-parse --absolute-git-dir)"; INDEX="$GD/index.landing"
until mkdir "$GD/landing" 2>/dev/null; do
    dead "$GD/landing" 60 || no "another landing of this lane is still running; wait for its RESULT line"
    rm -rf "$GD/landing"
done; MINE="$GD/landing"; owner $$ > "$MINE/pid"

tree() { git rev-parse -q --verify "$1^{tree}"; }
commit() { git commit-tree "$@"; }
snap() {   # the files of the lane as they are now -> SNAP (a tree); INDEX fits to them. The lane's own index stays as it is.
    rm -f "$INDEX" "$INDEX.lock"; cp -p "$GD/index" "$INDEX" 2>/dev/null
    GIT_INDEX_FILE="$INDEX" git add -A && SNAP="$(GIT_INDEX_FILE="$INDEX" git write-tree)"
}
join() {   # join BASE OURS THEIRS (commits) -> JOINED (a tree), CLASH (files with conflict marks)
    local o rc
    o="$(git merge-tree --write-tree --name-only --no-messages --merge-base="$1" "$2" "$3")"; rc=$?
    [ $rc -le 1 ] || no "git merge-tree failed (see above)"
    JOINED="$(echo "$o" | head -1)"; CLASH="$(echo "$o" | tail -n +2 | grep . | sort -u | tr '\n' ' ')"
    [ $rc -eq 0 ] || [ -n "$CLASH" ] || CLASH="(unnamed files) "
}
# Bring the lane up to NEW; BASE is the commit both come from. Edits stay, as uncommitted work. "git read-tree -m -u" writes only
# the files that differ, and nothing at all when a file was changed since the snapshot: then once more from the start.
bring() {
    local i
    for i in 1 2 3 4 5 6 7 8; do
        [ $i = 1 ] || sleep 2
        snap || continue
        join "$1" "$(commit "$SNAP" -m lane)" "$2"
        GIT_INDEX_FILE="$INDEX" git read-tree -m -u "$SNAP" "$JOINED" || continue
        git update-ref "refs/heads/$branch" "$2" || continue
        for i in 1 2 3 4 5 6 7 8; do git reset -q && break; sleep 1; done      # another git call may hold the index
        rm -f "$INDEX"
        echo "lane $lane is on main $(git rev-parse --short "$2")${CLASH:+; CONFLICT MARKS in: $CLASH- keep the work of both sides and take the marks out}"
        return 0
    done
    CLASH=""; echo "lane $lane could not be brought up to main (see above); its files are as they were: tools/lane.sh sync $lane"; return 1
}

from="$(git merge-base main HEAD)"
if [ "$what" = --sync ]; then
    if bring "$from" "$(git rev-parse main)"; then echo "SYNC: OK lane $lane is on $(git rev-parse --short HEAD)${CLASH:+, with conflict marks in: $CLASH}"; exit 0; fi
    echo "SYNC: FAILED - see above"; exit 1
fi

# Files that this landing would set back to a state main had before: the sign of old files put on top
# of a newer main (after "git reset --soft main", for example), which takes back what others landed.
undone() {
    local base old; base="$1"
    old="$(git rev-parse -q --verify "$base~60" || git rev-list --max-parents=0 "$base" | tail -1)"
    { git log --raw --no-abbrev --no-renames --format= "$old..$base"; echo =; git diff --raw --no-abbrev --no-renames "$base" "$2"
    } | awk -F'\t' '/^=$/ {now = 1; next} !/^:/ {next} {split($1, x, " ")}
        !now {was[$2 "\t" x[3]] = 1; next}
        $2 !~ /^(README\.md|docs\/progress-|process\/parked\/)/ && ($2 "\t" x[4]) in was {print $2}'
}
# The commit as a checkout of its own in the container, next to the lane's: build/land/ with its own build/ and asm/.
# Its own scripts check it, so nothing that is edited in the lane meanwhile has a part in the result.
INSIDE='set -e; mkdir -p build/land; cd build/land; exec 9>/tmp/land.lock; flock 9
find . -mindepth 1 -maxdepth 1 ! -name build ! -name asm -exec rm -rf {} +
tar xf -; mkdir -p build asm; ln -s /work/disc disc; ln -s /work/tools/compilers tools/compilers
exec python3 tools/heavy.py 700 python3 tools/tree.py bash tools/verify.sh --inside'
check() {
    out="$(git -c core.autocrlf=false archive --format=tar "$1" | DK_TIMEOUT=1800 tools/dk.sh -i sh -c "$INSIDE" 2>&1)"; local rc=$?
    echo "$out" | tail -25 | cut -c1-1500
    case "$rc $(echo "$out" | tail -1)" in "0 VERIFY PASS - "*) return 0 ;; *) return 1 ;; esac
}
# The number in README.md changes only here. -> LAND: the checked commit with the progress display of its own check
display() {
    local f mode id; LAND="$1"
    prog="$(echo "$out" | grep '^progress:' | tail -1)"; apart="$(echo "$out" | grep '^apart:' | tail -1)"
    case "$prog" in *functions*) ;; *) return 0 ;; esac
    WORKDIR="$(mktemp -d)"
    tools/dk.sh sh -c 'cd build/land && python3 tools/progress_svg.py "$1" "$2" >&2 && tar cf - README.md docs/progress-dark.svg docs/progress-light.svg' \
        - "$prog" "$apart" 2>/dev/null | tar xmf - -C "$WORKDIR" || return 1
    rm -f "$INDEX"; GIT_INDEX_FILE="$INDEX" git read-tree "$1" || return 1
    for f in README.md docs/progress-dark.svg docs/progress-light.svg; do
        [ -s "$WORKDIR/$f" ] && id="$(git hash-object -w --no-filters "$WORKDIR/$f")" || return 1
        GIT_INDEX_FILE="$INDEX" git update-index --add --cacheinfo "100644,$id,$f" || return 1
    done
    rm -rf "$WORKDIR"; WORKDIR=""
    LAND="$(commit "$(GIT_INDEX_FILE="$INDEX" git write-tree)" -p "$1^" "${ARGS[@]}")" && [ -n "$LAND" ]
}

snap || no "git could not read the files of the lane (see above)"
[ "$SNAP" != "$(tree "$from")" ] || no "nothing to land"
msgargs "$what"
work="$(commit "$SNAP" -p "$from" "${ARGS[@]}")" && [ -n "$work" ] || no "git commit-tree failed (see above)"
echo "snapshot taken: the lane can be edited again"

# Optimistic: check outside the lock, land only if main has not moved meanwhile. After two
# misses the lock is held during the check, so a lane can never starve.
for try in 1 2 3; do
    [ $try = 3 ] && take
    base="$(git rev-parse main)"
    join "$from" "$work" "$base"
    if [ -n "$CLASH" ]; then
        f="$CLASH"; release; bring "$from" "$base"
        no "conflict with main in: $f(the lane is on the current main now and has git's conflict marks there: keep the work of both sides, take the marks out, land again)"
    fi
    [ "$JOINED" != "$(tree "$base")" ] || no "nothing to land: main has all of it already"
    new="$(commit "$JOINED" -p "$base" "${ARGS[@]}")" && [ -n "$new" ] || no "git commit-tree failed (see above)"
    bad="$(git diff --name-only --no-renames "$base" "$new" | grep -E "$PROTECTED" || true)"
    [ -z "$bad" ] || [ "${ALLOW_PROTECTED:-0}" = 1 ] || no "protected files changed: $(echo $bad)"
    bad="$(git diff --no-renames --no-color "$base" "$new" | awk '/^\+\+\+ / {f = substr($0, 7)} /^\+(<<<<<<<|>>>>>>>) / {print f}' | sort -u)"
    [ -z "$bad" ] || no "conflict marks (<<<<<<<) are still in: $(echo $bad)"
    tools/check_personal.sh --commit "$new" || no "a personal detail (above: the file and line)"
    u="$(undone "$base" "$new")"
    [ -z "$u" ] || [ "${ALLOW_UNDO:-0}" = 1 ] || { echo "$u" | head -20
        no "$(echo "$u" | wc -l) files (above) would go back to an older state and undo what others landed; if it is meant: ALLOW_UNDO=1"; }
    if ! check "$new"; then
        release; [ "$base" = "$from" ] && no "the check failed"
        bring "$from" "$base"
        no "the check failed on top of the current main, which the lane was behind; the lane is on it now"
    fi
    display "$new" || no "the progress display could not be made"
    [ $try = 3 ] || take
    [ "$(git rev-parse main)" = "$base" ] && break
    release; echo "main has moved: once more on top of it"
done
[ "$(git -C "$MAIN" symbolic-ref -q HEAD)" = refs/heads/main ] || no "the main folder is not on the branch main"
git -C "$MAIN" merge -q --ff-only "$LAND" || no "main could not take the commit (uncommitted changes in the main folder touch the same files?)"
release
bring "$work" "$LAND"; note="$([ $? = 0 ] && [ -z "$CLASH" ] || echo " | the lane needs a look, see above")"
tools/push.sh | tail -1
echo "RESULT: LANDED $(git rev-parse --short "$LAND") | $what | ${prog#progress: }${apart:+ | $apart}$note"
