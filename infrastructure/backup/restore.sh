#!/bin/sh
# Restore the SecureC Exam database from a backup made by backup.sh.
#
#   ./infrastructure/backup/restore.sh /srv/securec-backups/securec-20270115T101500Z.dump
#
# THIS REPLACES THE CURRENT DATABASE. It refuses to run unless you type the
# confirmation it asks for, and it refuses while an examination is running
# unless FORCE=1 is set.
#
# STATUS: written but not run during development.
set -eu

FILE="${1:?usage: restore.sh <backup-file>}"
COMPOSE="docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml"

[ -f "${FILE}" ] || { echo "no such file: ${FILE}" >&2; exit 1; }

if [ -f "${FILE}.sha256" ]; then
  ( cd "$(dirname "${FILE}")" && sha256sum --check "$(basename "${FILE}").sha256" )
else
  echo "warning: no checksum file found beside the backup" >&2
fi

RUNNING="$(${COMPOSE} exec -T db psql --username securec --dbname securec --tuples-only --no-align \
  --command "SELECT count(*) FROM examinations WHERE status IN ('ACTIVE','PAUSED')" 2>/dev/null || echo 0)"
if [ "${RUNNING:-0}" != "0" ] && [ "${FORCE:-0}" != "1" ]; then
  echo "refusing: ${RUNNING} examination(s) are running. Set FORCE=1 to restore anyway." >&2
  exit 1
fi

printf 'This will REPLACE the current database with %s.\nType RESTORE to continue: ' "${FILE}"
read -r ANSWER
[ "${ANSWER}" = "RESTORE" ] || { echo "cancelled"; exit 1; }

# Stop everything that writes to the database, restore, then start again.
${COMPOSE} stop api scheduler internal
${COMPOSE} exec -T db pg_restore --username securec --dbname securec --clean --if-exists --no-owner --exit-on-error < "${FILE}"
${COMPOSE} start api scheduler internal
${COMPOSE} exec -T api python -m app.cli migrate

echo "restore complete"
