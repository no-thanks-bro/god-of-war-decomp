#!/usr/bin/env bash
# Run a command inside this checkout's toolchain container.
#
#   tools/dk.sh <cmd> [args...]        e.g. tools/dk.sh python3 tools/x.py ; tools/dk.sh ninja
#   tools/dk.sh -i <cmd> [args...]     the same with stdin connected (needed for a heredoc or a pipe)
#   tools/dk.sh --build                build the image            tools/dk.sh --versions
#   tools/dk.sh --reset [--wipe]       remove this checkout's container (--wipe: its asm/ and build/ too)
#   tools/dk.sh --ps                   every container of this project
#
# How it is built, and why:
#  - Every checkout (the clone and each git worktree of it) has ONE container that stays up,
#    so a call costs about 0.1 s instead of a container start each time.
#  - asm/ and build/ are Docker volumes, not shared folders: thousands of small files are
#    about 100 times faster there. They are therefore visible only from inside the container
#    (tools/dk.sh cat build/x.map), not to host tools.
#  - The volume godofwar-cache is mounted as /cache in every container: finished results that all checkouts
#    share (tools/store.py). It may be removed at any time when no container of the project exists.
#  - A container made by an older version of this file is made anew by the first call that finds
#    nothing running in it. Its volumes stay as they are and its /tmp is taken along.
#  - disc/ and tools/compilers/ exist once, in the clone, and are mounted read-only
#    into its worktrees.
#  - `ninja` and configure.py work in build/tree/, a copy of the source on the fast side that
#    tools/tree.py brings up to date first; verify.sh does the same.
#  - A container gets MEMORY and no more. Over it the kernel ends the largest program in this container, and the call says so;
#    without a limit one call could take the memory of everything that runs in Docker. Heavy work of all checkouts
#    together is kept in bounds by tools/heavy.py.
#  - stdin is closed unless -i is given, and every command has a time limit, so that a
#    command that waits for input can never hang.
#
# Env: DK_TIMEOUT seconds (default 900).
#      DK_PREFIX  first part of the names of image, containers and volumes (default godofwar). A second clone on the same
#                 PC needs one of its own, or it would use the container of the first.
set -euo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'

PREFIX="${DK_PREFIX:-godofwar}"
IMAGE="$PREFIX-decomp-toolchain:latest"
SETUP=3                 # raise it when start() changes in a way that existing containers need
MEMORY=3g               # raise SETUP with it
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
common="$(cd "$ROOT" && cd "$(git rev-parse --git-common-dir)" && pwd -P)"
MAIN="$(dirname "$common")"
if [ "$ROOT" = "$MAIN" ]; then ID=main; else ID="lane-$(basename "$ROOT")"; fi
NAME="$PREFIX-$ID"
host() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }

STDIN=()
case "${1:-}" in
ninja)      set -- python3 /work/tools/tree.py "$@" ;;      # the build works on its own copy of the source
--build)    shift; exec docker build -t "$IMAGE" -f "$(host "$ROOT/docker/Dockerfile")" "$@" "$(host "$ROOT/docker")" ;;
--ps)       exec docker ps -a --filter "name=^$PREFIX-" --format '{{.Names}}\t{{.Status}}' ;;
--reset)    docker rm -f "$NAME" "$NAME-old" "$NAME-new" >/dev/null 2>&1 || true
            [ "${2:-}" = "--wipe" ] && { docker volume rm "$NAME-asm" "$NAME-build" >/dev/null 2>&1 || true; }
            echo "container $NAME removed"; exit 0 ;;
--versions) set -- cat /opt/toolchain-versions.txt ;;
-i)         shift; STDIN=(-i) ;;
-h|--help|"") sed -n '2,32p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

make() {          # a container that does not run yet: make NAME
    docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "dk.sh: no image - run: tools/dk.sh --build" >&2; exit 1; }
    mkdir -p "$MAIN/disc" "$MAIN/tools/compilers" "$ROOT/asm" "$ROOT/build"
    local args=(--init --name "$1" --label "godofwar.setup=$SETUP" --cpu-shares=256 --memory "$MEMORY" --memory-swap "$MEMORY" -w /work -v "$(host "$ROOT"):/work"
                -v "$NAME-asm:/work/asm" -v "$NAME-build:/work/build" -v "$PREFIX-cache:/cache")
    if [ "$ID" != main ]; then
        mkdir -p "$ROOT/disc" "$ROOT/tools/compilers"
        args+=(-v "$(host "$MAIN/disc"):/work/disc:ro" -v "$(host "$MAIN/tools/compilers"):/work/tools/compilers:ro")
    fi
    # All containers of the project share the same cores; four stay free for the rest of the PC.
    local n; n="$(nproc)"; [ "$n" -gt 8 ] && args+=(--cpuset-cpus "0-$((n - 5))")
    docker create "${args[@]}" "$IMAGE" sleep infinity >/dev/null 2>&1
}
start() { make "$NAME" || true; docker start "$NAME" >/dev/null; }     # a second caller may have won the race
look() { docker inspect -f '{{.State.Running}} {{index .Config.Labels "godofwar.setup"}}' "$NAME" 2>/dev/null || true; }

# Only its own two processes (docker-init and sleep) run in it. When in doubt: something runs.
idle() { [ "$(docker top "$NAME" 2>/dev/null | tail -n +2 | wc -l)" -eq 2 ]; }

# A container of an older version. Whoever starts something in the old one keeps the lock for two seconds more, so that
# the next caller sees it running.
LOCK="$common/$NAME.renew"
renew() {
    local i=0
    until mkdir "$LOCK" 2>/dev/null; do
        [ -n "$(find "$LOCK" -maxdepth 0 -mmin +2 2>/dev/null)" ] && rmdir "$LOCK" 2>/dev/null
        i=$((i + 1)); [ $i -le 600 ] || { echo "dk.sh: waited too long for $LOCK" >&2; exit 1; }
        sleep 0.2
    done
    case "$(look)" in
    "true $SETUP") rmdir "$LOCK"; return ;;             # another caller has done it
    "true "*) if ! idle; then ( sleep 2; rmdir "$LOCK" ) >/dev/null 2>&1 & return; fi ;;
    esac
    # The new one gets the /tmp of the old one and then its name. The old one goes when the new one runs.
    local new="$NAME-new" old="$NAME-old"
    docker inspect "$old" >/dev/null 2>&1 && old="$old-$(date +%s)"
    docker rm "$new" >/dev/null 2>&1 || true            # never started: left by a call that was stopped
    if make "$new" && { docker cp "$NAME:/tmp" - | docker cp - "$new:/"; } >/dev/null 2>&1 &&
       docker rename "$NAME" "$old" && docker rename "$new" "$NAME" && docker start "$NAME" >/dev/null; then
        docker rm -f "$old" >/dev/null
    else
        echo "dk.sh: $NAME could not be made anew" >&2
        docker inspect "$old" >/dev/null 2>&1 && { docker rename "$NAME" "$new" 2>/dev/null; docker rename "$old" "$NAME"; } || true
    fi
    rmdir "$LOCK"
}
case "$(look)" in
"true $SETUP") ;;
"")      for _ in $(seq 100); do [ -d "$LOCK" ] || break; sleep 0.2; done      # just now between two names
         start ;;
"false $SETUP") docker start "$NAME" >/dev/null ;;
"false "*) docker start "$NAME" >/dev/null; renew ;;
*)       renew ;;
esac

WD=/work
cwd="$(pwd -P)"
case "$cwd/" in "$ROOT"/*) [ "${cwd#"$ROOT"/.lanes}" = "$cwd" ] && WD="/work${cwd#"$ROOT"}" ;; esac
rc=0
docker exec ${STDIN[@]+"${STDIN[@]}"} -e DK_NAME="$NAME" -w "$WD" "$NAME" timeout -k 5 "${DK_TIMEOUT:-900}" "$@" || rc=$?
[ $rc -ne 124 ] || echo "dk.sh: stopped after ${DK_TIMEOUT:-900} seconds (DK_TIMEOUT)" >&2
[ $rc -eq 0 ] || docker exec "$NAME" sh -c 'n="$(sed -n "s/^oom_kill //p" /sys/fs/cgroup/memory.events)"; [ "${n:-0}" = "$(cat /tmp/.oom_kill 2>/dev/null || echo 0)" ] ||
    { echo "$n" > /tmp/.oom_kill; echo "dk.sh: OUT OF MEMORY: a program was ended because the container $1 reached its limit of $2; give it less work at once" >&2; }' - "$NAME" "$MEMORY" || true
exit $rc
