#!/usr/bin/env bash
# Lanes: one private git worktree per agent, in .lanes/<N>, on branch lane/<N>, each with its
# own index, asm/, build/ and container. Agents never share files, so they never block or
# overwrite each other; tools/land.sh brings a lane's work into main.
#
#   tools/lane.sh new N        create lane N from main (does nothing when it exists)
#   tools/lane.sh sync N       bring lane N up to main; uncommitted work stays (tools/land.sh does it after each landing)
#   tools/lane.sh status       one line per lane: ahead / behind / changed files / last landing
#   tools/lane.sh drop N       throw lane N away: worktree, branch, container, volumes
#                              (refused while it holds unlanded work; add --force after looking)
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
cd "$(git rev-parse --git-common-dir)/.."
n="${2:-}"; d=".lanes/$n"
need() { case "$n" in ''|*[!a-z0-9-]*) echo "lane name: letters, digits, '-'"; exit 2 ;; esac; }
case "${1:-status}" in
new)  need
      if [ -d "$d" ]; then echo "lane $n exists"; exit 0; fi
      git worktree prune
      if git show-ref -q --verify "refs/heads/lane/$n"; then git worktree add -q "$d" "lane/$n"
      else git worktree add -q -b "lane/$n" "$d" main; fi || exit 1
      echo "lane $n ready: $d (branch lane/$n)" ;;
sync) need
      LAND_ROOT="$d" bash tools/land.sh --sync ;;
status)
      echo "main $(git log -1 --format='%h %s' main | cut -c1-110)"
      for w in .lanes/*/; do [ -d "$w" ] || continue; x="$(basename "$w")"
          printf 'lane %-6s ahead %s behind %s changed %s | %s\n' "$x" \
              "$(git rev-list --count "main..lane/$x")" "$(git rev-list --count "lane/$x..main")" \
              "$(git -C "$w" status --porcelain | wc -l | tr -d ' ')" \
              "$(git log -1 --format='%cr %s' "lane/$x" | cut -c1-80)"
      done ;;
drop) need
      if [ "${3:-}" != --force ]; then
          [ -z "$(git -C "$d" status --porcelain)" ] && [ "$(git rev-list --count "main..lane/$n")" = 0 ] \
              || { echo "DROP: REFUSED - lane $n holds unlanded work (look at it, then --force)"; exit 1; }
      fi
      "$d/tools/dk.sh" --reset --wipe
      git worktree remove --force "$d" && git branch -q -D "lane/$n" && echo "lane $n dropped" ;;
*)    sed -n '2,12p' "${BASH_SOURCE[0]}" ;;
esac
