#!/bin/sh
# Daily logical backup of the nheww database (pg_dump custom format).
#
#   backup.sh         loop forever: one backup a day at BACKUP_HOUR (UTC)
#   backup.sh once    one backup now, then exit
#
# Files go to /backups as nheww-YYYY-MM-DD_HHMM.dump, or .dump.age when BACKUP_AGE_RECIPIENT
# (an age public key) is set. Files older than BACKUP_KEEP_DAYS are removed.
#
# Restore into an empty database:
#   age -d -i key.txt nheww-....dump.age > nheww.dump      (only if encrypted)
#   pg_restore --no-owner --no-acl -d "$NEW_DATABASE_URL" nheww.dump
set -eu

: "${DATABASE_URL:?DATABASE_URL is not set}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
HOUR="${BACKUP_HOUR:-6}" # 06:00 UTC = 03:00 in Brazil
DIR=/backups

# pg_dump needs a direct connection: Neon's pooled endpoint (host name ending in -pooler)
# does not support it.
URL=$(printf '%s' "$DATABASE_URL" | sed 's/-pooler\././')

backup() {
    stamp=$(date -u +%Y-%m-%d_%H%M)
    raw="$DIR/.nheww-$stamp.part"
    rm -f "$DIR"/.nheww-*.part* # leftovers of an interrupted run
    # Every step is checked by hand: `set -e` is off inside a function called as `backup || ...`.
    pg_dump --format=custom --no-owner --no-acl --file="$raw" "$URL" || {
        rm -f "$raw"
        return 1
    }
    if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
        target="$DIR/nheww-$stamp.dump.age"
        age --recipient "$BACKUP_AGE_RECIPIENT" --output "$raw.age" "$raw" || {
            rm -f "$raw" "$raw.age"
            return 1
        }
        rm -f "$raw"
        raw="$raw.age"
    else
        target="$DIR/nheww-$stamp.dump"
    fi
    mv "$raw" "$target" || return 1 # appears under its final name only when complete
    find "$DIR" -name 'nheww-*.dump*' -mtime "+$KEEP_DAYS" -delete
    echo "backup written: $target ($(du -h "$target" | cut -f1))"
}

if [ "${1:-}" = "once" ]; then
    backup
    exit 0
fi

echo "backup job started: every day at ${HOUR}:00 UTC, keeping ${KEEP_DAYS} days"
while true; do
    now=$(date -u +%s)
    next=$(($(date -u -d "$(date -u +%Y-%m-%d) 00:00:00" +%s) + HOUR * 3600))
    [ "$next" -le "$now" ] && next=$((next + 86400))
    sleep $((next - now))
    backup || echo "backup FAILED, will try again tomorrow" >&2
done
