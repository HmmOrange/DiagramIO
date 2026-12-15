#!/bin/sh
# PostgreSQL passes %p and %f. Publish only complete, durable WAL files.
set -eu
umask 077
src=$1
dst=$2
if [ -e "$dst" ]; then
    cmp -s "$src" "$dst"
    sync
    exit 0
fi
tmp=$(mktemp "$dst.tmp.XXXXXX")
trap 'rm -f "$tmp"' EXIT
cp "$src" "$tmp"
sync
ln "$tmp" "$dst"
sync
