#!/bin/sh
# Run in a separate container with the backup volume mounted read-only.
set -eu
umask 077
base=$1
point=$2
dest=$3
case "$point" in
    ''|*[!a-zA-Z0-9_-]*) echo "Invalid restore point name" >&2; exit 1 ;;
esac
test -f "$base.verified"
pg_verifybackup "$base"
# mkdir must fail if the destination already exists.
mkdir -m 700 "$dest"
cp -R "$base/." "$dest/"
wal=${4:-/backup/wal}
case "$wal" in *[!a-zA-Z0-9_./-]*) exit 1 ;; esac
cat >> "$dest/postgresql.auto.conf" <<EOF

archive_mode = off
restore_command = 'cp "$wal/%f" "%p"'
recovery_target_name = '$point'
recovery_target_timeline = 'current'
recovery_target_action = 'promote'
EOF
touch "$dest/recovery.signal"
