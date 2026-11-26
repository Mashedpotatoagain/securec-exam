#!/bin/sh
# Restore the SecureC Exam database from a backup made by backup.sh.
#
#   ./infrastructure/backup/restore.sh /srv/securec-backups/securec-20270115T101500Z.dump
#
# THIS REPLACES THE DATABASE THE APPLICATION USES. Run it from the repository
# root on the server host. It refuses to run unless you type the confirmation
# it asks for, and it refuses while an examination is running, or when it
# cannot find out whether one is, unless FORCE=1 is set.
#
# What it does, in order:
#   1. verifies the checksum, checks for running examinations, asks for confirmation;
#   2. stops api, scheduler and internal (everything that writes to the database);
#   3. restores the dump into a NEW, empty database named securec_restore;
#   4. checks that the result is a SecureC Exam database, then swaps names in
#      one transaction:  securec -> securec_replaced_<time>,  securec_restore -> securec;
#   5. applies migrations with a one-off container, so a dump from an older
#      version is brought to the current schema before anything uses it;
#   6. starts api and internal. It starts the scheduler only when the restored
#      data has no ACTIVE examination: a scheduler that starts after deadlines
#      have passed submits those sessions within a second
#      (docs/BACKUP_AND_RECOVERY.md, sections 6 and 7).
#
# Until step 4 the current database is not touched, so a restore that fails
# (damaged dump, full disk, wrong file) leaves the service as it was. After
# step 4 the previous database still exists under its new name. It holds
# personal data and uses disk space: drop it once the restore is accepted.
#
# Environment:
#   FORCE=1                   restore although an examination is ACTIVE or PAUSED,
#                             or although that could not be determined
#   RESTORE_CONFIRM=RESTORE   answer the confirmation without a terminal
#   START_SCHEDULER           auto (default), yes or no; see step 6
#   SECUREC_ENV_FILE          Compose environment file (default .env)
#   SECUREC_COMPOSE_FILE      Compose file (default infrastructure/deployment/docker-compose.prod.yml)
#   SECUREC_COMPOSE_PROJECT   Compose project name (default: the "name:" in the Compose file)
#
# STATUS: written but not run during development. Rewritten after a review by
# reading (docs/DEPLOYMENT_VALIDATION.md); the new version has not been run.
set -eu

FILE="${1:?usage: restore.sh <backup-file>}"
ENV_FILE="${SECUREC_ENV_FILE:-.env}"
COMPOSE_FILE="${SECUREC_COMPOSE_FILE:-infrastructure/deployment/docker-compose.prod.yml}"
START_SCHEDULER="${START_SCHEDULER:-auto}"

SCRATCH_DB="securec_restore"
# Lower case, digits and underscores only: usable as an SQL identifier without quoting.
REPLACED_DB="securec_replaced_$(date -u +%Y%m%dt%H%M%Sz)"

die() {
  echo "restore: $*" >&2
  exit 1
}

compose() {
  if [ -n "${SECUREC_COMPOSE_PROJECT:-}" ]; then
    docker compose -p "${SECUREC_COMPOSE_PROJECT}" --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
  else
    docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
  fi
}
# The same command as text, for the instructions this script prints.
if [ -n "${SECUREC_COMPOSE_PROJECT:-}" ]; then
  COMPOSE_TEXT="docker compose -p ${SECUREC_COMPOSE_PROJECT} --env-file ${ENV_FILE} -f ${COMPOSE_FILE}"
else
  COMPOSE_TEXT="docker compose --env-file ${ENV_FILE} -f ${COMPOSE_FILE}"
fi

# db_psql <database> <psql arguments...>
# Standard input is /dev/null so that "docker compose exec" can never swallow
# the confirmation typed (or piped) into this script.
db_psql() {
  database="$1"
  shift
  compose exec -T db psql --username securec --dbname "${database}" \
    --no-psqlrc --quiet --tuples-only --no-align --set ON_ERROR_STOP=1 "$@" < /dev/null
}

# db_value <database> <query>: one value with white space removed; fails if the query fails.
db_value() {
  value="$(db_psql "$1" --command "$2")" || return 1
  printf '%s' "${value}" | tr -d '[:space:]'
}

# ----- checks that change nothing -------------------------------------------

[ -f "${FILE}" ] || die "no such file: ${FILE}"
[ -s "${FILE}" ] || die "the file is empty: ${FILE}"
[ -f "${COMPOSE_FILE}" ] || die "${COMPOSE_FILE} not found. Run this from the repository root."
[ -f "${ENV_FILE}" ] || die "${ENV_FILE} not found. Run this from the repository root, or set SECUREC_ENV_FILE."
case "${START_SCHEDULER}" in
  auto|yes|no) ;;
  *) die "START_SCHEDULER must be auto, yes or no" ;;
esac

if [ -f "${FILE}.sha256" ]; then
  # Compare the digests themselves: the name recorded in the checksum file may
  # carry a directory that no longer exists on this host.
  expected="$(cut -d' ' -f1 < "${FILE}.sha256")"
  actual="$(sha256sum "${FILE}" | cut -d' ' -f1)"
  [ -n "${expected}" ] && [ "${expected}" = "${actual}" ] \
    || die "checksum mismatch for ${FILE}: the backup is damaged or is not the file the checksum was made for"
  echo "checksum verified"
else
  echo "warning: no checksum file found beside the backup; its integrity was not checked" >&2
fi

compose exec -T db pg_isready --username securec --dbname postgres --quiet < /dev/null \
  || die "the db service is not accepting connections. Nothing was changed."

have_current="$(db_value postgres "SELECT count(*) FROM pg_database WHERE datname = 'securec'")" \
  || die "could not list the databases. Nothing was changed."

# Number of ACTIVE or PAUSED examinations in the current database, or "unknown".
# A database without the table (never migrated) has none.
running_examinations() {
  [ "${have_current}" = "1" ] || { echo 0; return 0; }
  has_table="$(db_value securec "SELECT to_regclass('public.examinations') IS NOT NULL")" || { echo unknown; return 0; }
  case "${has_table}" in
    f) echo 0 ;;
    t) db_value securec "SELECT count(*) FROM examinations WHERE status IN ('ACTIVE','PAUSED')" || echo unknown ;;
    *) echo unknown ;;
  esac
}
RUNNING="$(running_examinations)"
case "${RUNNING}" in
  0) ;;
  ''|*[!0-9]*)
    # "unknown", or anything else that is not a number: never read as "none".
    [ "${FORCE:-0}" = "1" ] \
      || die "UNABLE_TO_VERIFY: could not find out whether an examination is running. Nothing was changed. Set FORCE=1 to restore anyway."
    echo "warning: could not find out whether an examination is running; continuing because FORCE=1" >&2
    ;;
  *)
    [ "${FORCE:-0}" = "1" ] \
      || die "refusing: ${RUNNING} examination(s) are ACTIVE or PAUSED. Nothing was changed. Read docs/BACKUP_AND_RECOVERY.md section 7, then set FORCE=1 to restore anyway."
    echo "warning: ${RUNNING} examination(s) are ACTIVE or PAUSED; continuing because FORCE=1" >&2
    ;;
esac

if [ "${RESTORE_CONFIRM:-}" = "RESTORE" ]; then
  echo "confirmation taken from RESTORE_CONFIRM"
else
  [ -t 0 ] || die "no terminal to confirm on. Nothing was changed. Set RESTORE_CONFIRM=RESTORE to run unattended."
  printf 'This will REPLACE the database of the running service with %s.\nType RESTORE to continue: ' "${FILE}"
  read -r ANSWER
  [ "${ANSWER}" = "RESTORE" ] || die "cancelled. Nothing was changed."
fi

# ----- from here on things change ---------------------------------------------

WERE_RUNNING=""
for service in api scheduler internal; do
  if [ -n "$(compose ps --status running --quiet "${service}" 2> /dev/null || true)" ]; then
    WERE_RUNNING="${WERE_RUNNING} ${service}"
  fi
done

PHASE=stopping
on_exit() {
  status=$?
  trap - EXIT
  if [ "${status}" -ne 0 ]; then
    case "${PHASE}" in
      stopping)
        echo "restore: FAILED before the database was replaced. The current database is unchanged." >&2
        db_psql postgres --command "DROP DATABASE IF EXISTS ${SCRATCH_DB} WITH (FORCE)" > /dev/null 2>&1 || true
        if [ -n "${WERE_RUNNING}" ]; then
          echo "restore: starting again:${WERE_RUNNING}" >&2
          # shellcheck disable=SC2086  # a list of service names, split on purpose
          compose start ${WERE_RUNNING} >&2 || echo "restore: could not start them; start them by hand" >&2
        fi
        ;;
      swapped)
        echo "restore: FAILED after the database was replaced." >&2
        echo "restore: 'securec' now holds the restored data; the previous database is '${REPLACED_DB}'." >&2
        echo "restore: api, scheduler and internal are stopped. Fix the cause and finish by hand" >&2
        echo "restore: (migrate, then start api and internal, then the scheduler), or swap the names back." >&2
        ;;
    esac
  fi
  exit "${status}"
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Stop everything that writes to the database.
compose stop api scheduler internal

# A scratch database left behind by an earlier failed attempt is discarded.
db_psql postgres --command "DROP DATABASE IF EXISTS ${SCRATCH_DB} WITH (FORCE)"
# From template0, as the pg_restore documentation asks, so the new database is empty.
db_psql postgres --command "CREATE DATABASE ${SCRATCH_DB} TEMPLATE template0"

compose exec -T db pg_restore --username securec --dbname "${SCRATCH_DB}" --no-owner --exit-on-error < "${FILE}"

revision="$(db_value "${SCRATCH_DB}" "SELECT version_num FROM alembic_version")" \
  || die "the restored data has no alembic_version table: this is not a SecureC Exam backup."
[ -n "${revision}" ] || die "the restored data has an empty alembic_version table: this is not a usable SecureC Exam backup."
echo "dump restored into ${SCRATCH_DB} (schema revision ${revision})"

# Swap. Renaming needs the databases to have no sessions; the writers are
# stopped, and anything else still connected (a monitoring exporter, a psql
# someone left open) is disconnected. Both renames happen or neither does.
if [ "${have_current}" = "1" ]; then
  db_psql postgres --single-transaction \
    --command "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname IN ('securec', '${SCRATCH_DB}') AND pid <> pg_backend_pid()" \
    --command "ALTER DATABASE securec RENAME TO ${REPLACED_DB}" \
    --command "ALTER DATABASE ${SCRATCH_DB} RENAME TO securec" > /dev/null
else
  db_psql postgres --command "ALTER DATABASE ${SCRATCH_DB} RENAME TO securec"
fi
PHASE=swapped
echo "database replaced"

# Bring an older dump to the current schema before any service uses it.
compose run --rm --no-deps -T api python -m app.cli migrate < /dev/null

compose up -d --no-deps api internal

active="$(db_value securec "SELECT count(*) FROM examinations WHERE status = 'ACTIVE'")" || active=unknown
case "${START_SCHEDULER}" in
  yes) start_scheduler=yes ;;
  no) start_scheduler=no ;;
  *) if [ "${active}" = "0" ]; then start_scheduler=yes; else start_scheduler=no; fi ;;
esac

if [ "${start_scheduler}" = "yes" ]; then
  compose up -d --no-deps scheduler
  echo "scheduler started"
else
  echo ""
  echo "THE SCHEDULER WAS NOT STARTED (ACTIVE examinations in the restored data: ${active})."
  echo "Deadlines in the restored data may already have passed, and the scheduler"
  echo "submits such sessions as soon as it starts. Pause the examination in the"
  echo "portal, give time back, and only then start it:"
  echo "  ${COMPOSE_TEXT} up -d --no-deps scheduler"
fi

echo ""
echo "restore complete: 'securec' holds the data of ${FILE}"
if [ "${have_current}" = "1" ]; then
  echo "The previous database was kept as '${REPLACED_DB}'. It holds personal data and"
  echo "uses disk space. When the restore has been accepted, remove it:"
  echo "  ${COMPOSE_TEXT} exec -T db \\"
  echo "    psql --username securec --dbname postgres --command \"DROP DATABASE ${REPLACED_DB}\""
fi
echo "Run the retention task before returning to service if the dump is old"
echo "(docs/BACKUP_AND_RECOVERY.md, section 8)."
