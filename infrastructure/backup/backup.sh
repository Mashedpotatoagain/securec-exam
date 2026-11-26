#!/bin/sh
# Back up the SecureC Exam database.
#
#   ./infrastructure/backup/backup.sh /srv/securec-backups
#
# Writes a compressed PostgreSQL dump named securec-YYYYmmddTHHMMSSZ.dump and a
# SHA-256 file beside it, verifies that the whole dump can be read back, and
# removes backups older than RETENTION_DAYS (default 30). Nothing is removed
# when the new backup fails.
#
# Run it from the repository root on the server host, with the production
# stack up. The dump contains student work and personal data: store it
# encrypted and restrict who can read the backup directory.
#
# Environment:
#   RETENTION_DAYS            days to keep dumps (default 30)
#   SECUREC_ENV_FILE          Compose environment file (default .env)
#   SECUREC_COMPOSE_FILE      Compose file (default infrastructure/deployment/docker-compose.prod.yml)
#   SECUREC_COMPOSE_PROJECT   Compose project name (default: the "name:" in the Compose file)
#
# STATUS: written but not run during development. Corrected after a review by
# reading (docs/DEPLOYMENT_VALIDATION.md); the corrections have not been run.
set -eu

TARGET_DIR="${1:?usage: backup.sh <target-directory>}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
ENV_FILE="${SECUREC_ENV_FILE:-.env}"
COMPOSE_FILE="${SECUREC_COMPOSE_FILE:-infrastructure/deployment/docker-compose.prod.yml}"

case "${RETENTION_DAYS}" in
  ''|*[!0-9]*)
    echo "backup: RETENTION_DAYS must be a whole number of days, not '${RETENTION_DAYS}'" >&2
    exit 64
    ;;
esac
[ -f "${COMPOSE_FILE}" ] || { echo "backup: ${COMPOSE_FILE} not found. Run this from the repository root." >&2; exit 1; }
[ -f "${ENV_FILE}" ] || { echo "backup: ${ENV_FILE} not found. Run this from the repository root, or set SECUREC_ENV_FILE." >&2; exit 1; }

compose() {
  if [ -n "${SECUREC_COMPOSE_PROJECT:-}" ]; then
    docker compose -p "${SECUREC_COMPOSE_PROJECT}" --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
  else
    docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
  fi
}

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="securec-${STAMP}.dump"
FILE="${TARGET_DIR}/${NAME}"
PARTIAL="${FILE}.partial"

umask 077
mkdir -p "${TARGET_DIR}"

# A dump that failed half-way must not be left lying about looking like data.
cleanup() { rm -f "${PARTIAL}"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Custom format: compressed, and restorable table by table with pg_restore.
# pg_dump reads one consistent snapshot and blocks no writer.
# (--no-owner has no effect on a custom-format archive; ownership is dropped
# by the same option of pg_restore. It is kept so both commands read alike.)
compose exec -T db pg_dump --username securec --dbname securec --format custom --no-owner \
  > "${PARTIAL}" < /dev/null

[ -s "${PARTIAL}" ] || { echo "backup: pg_dump produced an empty file" >&2; exit 1; }

# A dump that cannot be read to its end is not a backup. Listing it would read
# only the table of contents at the front; converting the whole archive to SQL
# and discarding the result reads and decompresses every data block, so a
# truncated or damaged file fails here.
compose exec -T db pg_restore --file=/dev/null < "${PARTIAL}"

mv "${PARTIAL}" "${FILE}"
# The checksum file names the dump without a directory, so it still verifies
# after both files have been copied somewhere else (a restore drill).
( cd "${TARGET_DIR}" && sha256sum "${NAME}" > "${NAME}.sha256" )

# Reached only when the new backup is complete and verified.
find "${TARGET_DIR}" -maxdepth 1 -type f \
  \( -name 'securec-*.dump' -o -name 'securec-*.dump.sha256' -o -name 'securec-*.dump.partial' \) \
  -mtime "+${RETENTION_DAYS}" -delete

echo "backup written: ${FILE} ($(du -h "${FILE}" | cut -f1))"
