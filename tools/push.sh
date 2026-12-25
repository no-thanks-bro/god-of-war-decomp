#!/usr/bin/env bash
# Push `main` to the remote `origin` - the only way anything is pushed. Never forces.
# Without a remote it does nothing (the user decides if and where this repo is published).
# Last line: "PUSH: OK ..." | "PUSH: SKIPPED - no remote" (exit 0) | "PUSH: FAILED - <why>" (exit 1)
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."; cd "$(git rev-parse --git-common-dir)/.."
no() { echo "PUSH: FAILED - $*"; exit 1; }
git remote get-url origin >/dev/null 2>&1 || { echo "PUSH: SKIPPED - no remote"; exit 0; }
[ -f .git/hooks/pre-push ] || no "the pre-push hook is missing (tools/check_personal.sh --install-hooks)"
# One push at a time: of two at the same moment GitHub refuses one ("[remote rejected] ... cannot lock
# ref"). A push carries all of main, so whoever waited is often done when its turn comes.
LOCK="$(pwd -P)/.git/push.lock"; HELD=0
trap '[ $HELD = 1 ] && rm -rf "$LOCK"' EXIT
want="$(git rev-parse main)"
there() { git merge-base --is-ancestor "$want" refs/remotes/origin/main 2>/dev/null; }
ok() { echo "PUSH: OK $(git rev-parse --short "$want") is on origin/main"; exit 0; }
i=0
until mkdir "$LOCK" 2>/dev/null; do     # a lock older than 10 minutes belongs to a dead run
    there && ok
    [ -n "$(find "$LOCK" -maxdepth 0 -mmin +10 2>/dev/null)" ] && rm -rf "$LOCK"
    i=$((i + 1)); [ $i -le 300 ] || no "waited 5 minutes for another push; the next one carries these commits"
    sleep 1
done; HELD=1
there && ok
for wait in 2 5 10 20 0; do
    out="$(GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never timeout 300 git push origin main 2>&1 </dev/null)"; rc=$?
    echo "$out"
    [ $rc -eq 0 ] && ok
    sleep $wait                         # the network, or a lane that is just making a commit (the check sees all branches)
done
why="$(echo "$out" | grep -E '^( ! |fatal:|error:|remote: |ssh:)' | sed -E 's#[a-z+]+://[^ ]*##g' | head -2 | tr -s ' \n' ' ')"
case "$out" in
*"PERSONAL CHECK FAIL"*) no "the personal check refused it, five times: $(echo "$out" | grep '^FAIL:' | head -2 | tr '\n' ' ')- the commits are still local" ;;
*"non-fast-forward"*|*"fetch first"*|*"[rejected]"*) no "origin has commits this clone lacks; do NOT force - ask the user" ;;
esac
no "five times; git says: ${why:-nothing (exit $rc)}; the commits are safe and the next push carries them"
