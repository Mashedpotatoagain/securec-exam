#!/bin/sh
# Back up the SecureC Exam database.
#
#   ./infrastructure/backup/backup.sh /srv/securec-backups
#
# Writes a compressed PostgreSQL dump named securec-YYYYmmddTHHMMSSZ.dump and a
# SHA-256 file beside it, verifies that the dump can be listed, and removes
# backups older than RETENTION_DAYS (default 30).
#
# Run it from the repository root on the server host, with the production
# stack up. The dump contains student work and personal data: store it
# encrypted and restrict who can read the backup directory.
#
# STATUS: written but not run during development.
set -eu

TARGET_DIR="${1:?usage: backup.sh <target-directory>}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
COMPOSE="docker compose --env-file .env -f infrastructure/deployment/docker-compose.prod.yml"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="${TARGET_DIR}/securec-${STAMP}.dump"

umask 077
mkdir -p "${TARGET_DIR}"

# Custom format: compressed, and restorable table by table with pg_restore.
${COMPOSE} exec -T db pg_dump --username securec --dbname securec --format custom --no-owner > "${FILE}.partial"

# A dump that cannot be listed is not a backup.
${COMPOSE} exec -T db pg_restore --list < "${FILE}.partial" > /dev/null

mv "${FILE}.partial" "${FILE}"
sha256sum "${FILE}" > "${FILE}.sha256"

find "${TARGET_DIR}" -name 'securec-*.dump' -mtime "+${RETENTION_DAYS}" -delete
find "${TARGET_DIR}" -name 'securec-*.dump.sha256' -mtime "+${RETENTION_DAYS}" -delete

echo "backup written: ${FILE} ($(du -h "${FILE}" | cut -f1))"
