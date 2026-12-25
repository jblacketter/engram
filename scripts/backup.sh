#!/bin/bash
# Dump the production database. Safe to run from cron.
#   BACKUP_DIR        where dumps go (default: backups/ in this repo)
#   BACKUP_KEEP_DAYS  delete this script's dumps older than this (default: keep all)
set -euo pipefail
cd "$(dirname "$0")/.."
BACKUP_DIR="${BACKUP_DIR:-./backups}"
FILE="$BACKUP_DIR/engram_$(date +%Y%m%d_%H%M%S).dump"
mkdir -p "$BACKUP_DIR"
umask 077
trap 'rm -f "$FILE.partial"' EXIT
docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U engram -Fc engram > "$FILE.partial"
# A dump that cannot be listed cannot be restored
docker compose -f docker-compose.prod.yml exec -T db pg_restore --list < "$FILE.partial" > /dev/null
mv "$FILE.partial" "$FILE"
echo "Backup saved: $FILE"
if [ -n "${BACKUP_KEEP_DAYS:-}" ]; then
  find "$BACKUP_DIR" -maxdepth 1 -name 'engram_*.dump' -mtime "+$BACKUP_KEEP_DAYS" -delete
fi
