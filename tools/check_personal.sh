#!/usr/bin/env bash
# Refuses commits that contain personal details. Run from Git Bash on the host.
#
# Everything in this repository is published, the notes and the working files included.
# So no tracked file and no commit message may contain:
#   - a user-profile path (a drive or home-folder path with a user name in it) -
#     write paths relative to the repo root instead;
#   - an e-mail address (noreply addresses are allowed);
#   - any string listed in .git/personal_patterns, one per line (real name, e-mail,
#     user name, machine name). That file lives inside .git: it is local to one PC and
#     can never be committed.
#
#   tools/check_personal.sh                  full check: all tracked files, every commit
#                                            that is not pushed yet (files, message,
#                                            author, time zone). Run it before a push.
#   tools/check_personal.sh --staged         the files about to be committed (pre-commit)
#   tools/check_personal.sh --message FILE   a commit message (commit-msg)
#   tools/check_personal.sh --commit REV     one commit: its files, their names, its message (tools/land.sh)
#   tools/check_personal.sh --install-hooks  write the local git hooks
#
# Last line: "PERSONAL CHECK OK" (exit 0) or "PERSONAL CHECK FAIL ..." (exit 1), with
# the reasons above it (file:line, never the offending text itself).
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."

USERPATH='[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9]|/Users/[A-Za-z0-9]|/home/[A-Za-z0-9]|/mnt/[a-z]/Users/[A-Za-z0-9]'
MAILRE='[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
MAILOK='noreply|git@github\.com|@example\.(com|org)'
PATFILE="$(git rev-parse --git-common-dir)/personal_patterns"

bad=0
say() { echo "FAIL: $*"; bad=1; }
finish() {
    if [ $bad -eq 0 ]; then echo "PERSONAL CHECK OK"; exit 0; fi
    echo "PERSONAL CHECK FAIL - remove what is named above (paths: write them relative to the repo root), then commit again"
    exit 1
}

pat="$(mktemp)"; trap 'rm -f "$pat"' EXIT
if [ -s "$PATFILE" ]; then
    tr -d '\r' < "$PATFILE" | grep -v '^[[:space:]]*$' > "$pat"
fi

# git grep that cannot fail silently: an exit status above 1 is an error and counts as a FAIL
gg() {
    local out rc
    out="$(git grep "$@" 2>&1)"; rc=$?
    if [ $rc -gt 1 ]; then say "git grep failed: $(printf '%s' "$out" | head -1)"; return 0; fi
    printf '%s\n' "$out"
}
# "rev:file:line:text" or "file:line:text"  ->  "file:line", a few of them, on one line
where() { sed -E 's/^[0-9a-f]{40}://' | cut -d: -f1,2 | grep -v '^$' | sort -u | head -12 | tr '\n' ' '; }

# File contents. PRE = git grep options before the pattern, POST = revisions / paths after it.
PRE=(); POST=()
check_content() {
    local label="$1" hits
    hits="$(gg "${PRE[@]}" -I -n -E "$USERPATH" "${POST[@]}" | where)"
    [ -z "$hits" ] || say "user-profile path in $label: $hits"
    hits="$(gg "${PRE[@]}" -I -n -o -E "$MAILRE" "${POST[@]}" | grep -v -E "$MAILOK" | where)"
    [ -z "$hits" ] || say "e-mail address in $label: $hits"
    if [ -s "$pat" ]; then
        hits="$(gg "${PRE[@]}" -I -n -i -F -f "$pat" "${POST[@]}" | where)"
        [ -z "$hits" ] || say "personal string (see $PATFILE) in $label: $hits"
    fi
}

# Plain text on stdin (a commit message, a list of file names).
check_text() {
    local label="$1" text low one
    text="$(cat)"
    printf '%s\n' "$text" | grep -q -E "$USERPATH" && say "user-profile path in $label"
    printf '%s\n' "$text" | grep -o -E "$MAILRE" | grep -v -E "$MAILOK" | grep -q . && say "e-mail address in $label"
    if [ -s "$pat" ]; then
        low="$(printf '%s\n' "$text" | tr 'A-Z' 'a-z')"
        while IFS= read -r one; do
            [ -n "$one" ] || continue
            one="$(printf '%s' "$one" | tr 'A-Z' 'a-z')"
            case "$low" in *"$one"*) say "personal string (see $PATFILE) in $label"; break ;; esac
        done < "$pat"
    fi
    return 0
}

check_staged() {
    local files=() f
    while IFS= read -r -d '' f; do files+=("$f"); done \
        < <(git diff --cached --name-only --diff-filter=ACMR -z)
    [ ${#files[@]} -gt 0 ] || return 0
    PRE=(--cached); POST=(-- "${files[@]}")
    check_content "a file of this commit"
    check_text "a file name of this commit" < <(printf '%s\n' "${files[@]}")
}

check_commit() {
    local rev files=() f
    rev="$(git rev-parse -q --verify "$1^{commit}")" || { say "--commit needs a commit"; return 0; }
    while IFS= read -r -d '' f; do files+=("$f"); done < <(git diff --name-only --diff-filter=ACMR -z "$rev^" "$rev")
    if [ ${#files[@]} -gt 0 ]; then
        check_text "a file name of this commit" < <(printf '%s\n' "${files[@]}")
        [ ${#files[@]} -le 200 ] || files=(.)           # a command line has its limits
        PRE=(); POST=("$rev" -- "${files[@]}")
        check_content "a file of this commit"
    fi
    check_text "the commit message" < <(git log -1 --format=%B "$rev")
}

case "${1:-}" in
--staged)
    check_staged; finish ;;
--message)
    [ -f "${2:-}" ] || { echo "FAIL: --message needs a file"; echo "PERSONAL CHECK FAIL"; exit 1; }
    check_text "the commit message" < <(grep -v '^#' "$2"); finish ;;
--commit)
    check_commit "${2:-}"; finish ;;
--install-hooks)
    h="$(git rev-parse --git-common-dir)/hooks"; mkdir -p "$h"
    cat > "$h/pre-commit" <<'EOF'
#!/bin/sh
# local hook (tools/check_personal.sh --install-hooks): no personal details in a commit
[ -f tools/check_personal.sh ] || { echo "tools/check_personal.sh is missing - refusing to commit unchecked"; exit 1; }
exec bash tools/check_personal.sh --staged
EOF
    cat > "$h/commit-msg" <<'EOF'
#!/bin/sh
# local hook: no personal details in a commit message
[ -f tools/check_personal.sh ] || { echo "tools/check_personal.sh is missing - refusing to commit unchecked"; exit 1; }
exec bash tools/check_personal.sh --message "$1"
EOF
    cat > "$h/post-commit" <<'EOF'
#!/bin/sh
# local hook: every new commit gets its time stored in UTC instead of the local time zone.
# The amend commits a temporary index read from the new commit's own tree: a plain
# `git commit --amend` takes the whole real index, so a `git commit --only <paths>`
# would take in what somebody else has staged.
[ -n "$ANON_FIXING_TZ" ] && exit 0
tz="$(git log -1 --format='%ad %cd' --date=format:'%z')"
[ "$tz" = "+0000 +0000" ] && exit 0
at="$(git log -1 --format=%at)"
idx="$(git rev-parse --git-dir)/index.post-commit"
rm -f "$idx"
GIT_INDEX_FILE="$idx" git read-tree HEAD || { rm -f "$idx"; exit 0; }
GIT_INDEX_FILE="$idx" ANON_FIXING_TZ=1 TZ=UTC GIT_COMMITTER_DATE="$at +0000" \
    git commit -q --amend --no-edit --no-verify --allow-empty --date="$at +0000"
rm -f "$idx"
EOF
    cat > "$h/post-rewrite" <<'EOF'
#!/bin/sh
# local hook: a rebase gives its commits the local time zone; make them anew with the same files and the times in UTC.
[ "$1" = rebase ] && [ -z "$ANON_FIXING_TZ" ] || exit 0
branch="$(git symbolic-ref -q HEAD)" || exit 0
base="$(git merge-base main HEAD)" || exit 0
git log --format='%ad %cd' --date=format:'%z' "$base..HEAD" | grep -qvx '+0000 +0000' || exit 0
[ -z "$(git rev-list --merges "$base..HEAD")" ] || exit 0
old="$(git rev-parse HEAD)"; new="$base"
for c in $(git rev-list --reverse "$base..HEAD"); do
    new="$(git log -1 --format=%B "$c" | GIT_AUTHOR_NAME="$(git log -1 --format=%an "$c")" \
        GIT_AUTHOR_EMAIL="$(git log -1 --format=%ae "$c")" GIT_AUTHOR_DATE="$(git log -1 --format=%at "$c") +0000" \
        GIT_COMMITTER_DATE="$(git log -1 --format=%ct "$c") +0000" git commit-tree "$c^{tree}" -p "$new" -F -)" || exit 0
done
[ "$(git rev-parse "$old^{tree}")" = "$(git rev-parse "$new^{tree}")" ] &&
    git update-ref -m "rebase: times in UTC" "$branch" "$new" "$old"
exit 0
EOF
    cat > "$h/pre-push" <<'EOF'
#!/bin/sh
# local hook: the full check must pass before anything is pushed
[ -f tools/check_personal.sh ] || { echo "tools/check_personal.sh is missing - refusing to push unchecked"; exit 1; }
exec bash tools/check_personal.sh
EOF
    chmod +x "$h/pre-commit" "$h/commit-msg" "$h/post-commit" "$h/post-rewrite" "$h/pre-push" 2>/dev/null
    echo "hooks installed: pre-commit, commit-msg, post-commit, post-rewrite, pre-push"; exit 0 ;;
"") ;;
*)  echo "usage: tools/check_personal.sh [--staged | --message FILE | --commit REV | --install-hooks]"; exit 1 ;;
esac

# ---- full check ----------------------------------------------------------------------------
[ -s "$pat" ] || echo "note: $PATFILE is missing or empty - only paths and e-mail addresses are checked"
for hk in pre-commit commit-msg post-commit pre-push; do
    [ -x "$(git rev-parse --git-common-dir)/hooks/$hk" ] || echo "note: git hook $hk is not installed (tools/check_personal.sh --install-hooks)"
done

PRE=(--cached); POST=(-- .)
check_content "a tracked file"

name="$(git config --local user.name || true)"
mail="$(git config --local user.email || true)"
if [ -z "$name" ] || [ -z "$mail" ]; then
    say "no repo-local user.name / user.email (set the public identity with git config --local)"
fi

# Commits that are not on a remote yet (all of them while there is no remote).
revs="$(git rev-list --all --not --remotes 2>/dev/null)"
if [ -n "$revs" ]; then
    others="$(git log --no-walk --format='%an <%ae>%n%cn <%ce>' $revs | sort -u | grep -v -x -F "$name <$mail>" || true)"
    [ -z "$others" ] || say "unpushed commits carry another identity than the repo-local one ($(echo "$others" | wc -l) distinct)"
    tz="$(git log --no-walk --format='%ad %cd' --date=format:'%z' $revs | tr ' ' '\n' | sort -u | grep -v -x -F '+0000' || true)"
    [ -z "$tz" ] || say "unpushed commits with a time that is not in UTC: offsets $(echo $tz)"
    PRE=(); POST=($revs -- .)
    check_content "a commit that is not pushed yet"
    check_text "a commit message that is not pushed yet" < <(git log --no-walk --format='%B' $revs)
fi
finish
