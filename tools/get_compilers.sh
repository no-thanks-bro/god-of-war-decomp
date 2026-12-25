#!/usr/bin/env bash
# Fetch the compiler into tools/compilers/<id>/ (ignored by git). Run once,
# on the host: tools/get_compilers.sh
#   --candidates   also other builds of the same family, to compare (ids after the first below)
# Source: the public collection github.com/decompme/compilers. Every archive is checked by sha256.
set -euo pipefail
URL=https://github.com/decompme/compilers/releases/download/compilers
LIST="
3b6ae6897229ad005aaf1b0afaa1f3cb46e74b4c21a42e01130c07c0c598067f ee-gcc2.95.3-136.tar.gz
ad2ea68afff2be25d21a1d51a75e8a0eea8f259018e6580622355cd01b95676b ee-gcc2.9-990721.tar.xz
ed684fd98f89d36b0121caab311052089103e3b36241fcef4338cc9ea41c75b8 ee-gcc2.9-991111-01.tar.xz
99cb5db603cd985b50fc6851157020ad69489f2227309ccf825bd43ac7bc19dd ee-gcc2.9-991111.tar.xz
f07d1f38afa847197fb816237dbce64e79b2d37b738cb93fa4df3ac7aa1d16f3 ee-gcc2.9-991111a.tar.xz
ee9d9a7fccb59aebfa78a5587f6f8059660b91f705acddbc292ad2243c8e562e ee-gcc2.95.2-273a.tar.gz
dbc2c8c764631788d4cbb4c848c3cb0002fded0f4a95bae39e6d8b794391a6cb ee-gcc2.95.3-114.tar.gz
0590d2ca9da8f5903889d66761220d14b47a8d14ba987ca53db84a1650a1fd0a ee-gcc2.96.tar.xz
"
[ "${1:-}" = --candidates ] || LIST="$(echo "$LIST" | sed -n 2p)"
cd "$(dirname "${BASH_SOURCE[0]}")/.."
cd "$(git rev-parse --git-common-dir)/.."          # the clone: its worktrees share its compilers
mkdir -p tools/compilers
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "$LIST" | while read -r sum file; do
    [ -n "$file" ] || continue
    id="${file%.tar.*}"
    [ -d "tools/compilers/$id" ] && { echo "$id: already there"; continue; }
    curl -sSfL -o "$tmp/$file" "$URL/$file"
    echo "$sum  $tmp/$file" | sha256sum -c - >/dev/null || { echo "$id: wrong sha256, not unpacked" >&2; exit 1; }
    mkdir "$tmp/$id" && tar xf "$tmp/$file" --no-same-owner -C "$tmp/$id"
    mv "$tmp/$id" "tools/compilers/$id"
    echo "$id: ok"
done
