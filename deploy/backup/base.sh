#!/bin/sh
# Run inside the postgres service as the postgres OS user.
set -eu
umask 077
export PGUSER="$POSTGRES_USER" PGDATABASE="$POSTGRES_DB"
export PGHOST="${PGHOST:-/var/run/postgresql}" PGPASSWORD="$POSTGRES_PASSWORD"
test "$(psql -XAtw -c 'SHOW archive_mode')" = on
name=$(date -u +%Y%m%dT%H%M%SZ)
dest="${1:-/backup/base}/$name"
mkdir "$dest"
pg_basebackup -w -D "$dest" -X stream --checkpoint=fast
pg_verifybackup "$dest"
touch "$dest.verified"
echo "$dest"
