#!/usr/bin/env bash
# Run the production load experiments one after another against PostgreSQL (Linux).
# The counterpart of run_experiments.ps1; the experiments are the same.
#
#   tests/load/run_experiments.sh [--steady SECONDS] [--only E1,E4,...] [--python PATH]
#
# Reads SECUREC_TEST_DATABASE_URL (required; THE DATABASE IT NAMES IS EMPTIED before
# every experiment) and SECUREC_TEST_REDIS_URL (optional; without it each dashboard
# sees only what its own API process handled, and rate limits are per process, so
# the result does not describe the production configuration).
#
#   E1  1 process    50 students        E5  2 processes  300 students
#   E2  1 process   100 students        E6  4 processes  300 students
#   E3  1 process   200 students        E7  4 processes  500 students
#   E4  2 processes 200 students        E8  4 processes  500 students, all submitting at the same instant
#   B1  1 process   200 students signing in within 10 s
#   B2  4 processes 500 students signing in within 15 s
#   I1  4 processes 300 students, one API process killed for 20 s during the examination
#   S1  6 processes 500 students        S2  8 processes 500 students
#   S3  8 processes 500 students, all submitting at the same instant
#   S4  8 processes 500 students signing in within 15 s
#   S5  8 processes 500 students, one API process killed for 20 s
#
# Execution workers are simulated. Results: tests/load/results/load-<label>-<time>.json;
# tests/load/summarise_experiments.py prints the tables.

set -uo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
python="${repo}/.venv/bin/python"
steady=120
only=""
while [ $# -gt 0 ]; do
  case "$1" in
    --steady) steady="$2"; shift 2 ;;
    --only) only=",$2,"; shift 2 ;;
    --python) python="$2"; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[ -n "${SECUREC_TEST_DATABASE_URL:-}" ] || { echo "SECUREC_TEST_DATABASE_URL is not set" >&2; exit 2; }
[ -x "$python" ] || { echo "no Python at $python (pass --python)" >&2; exit 2; }

# label processes students extra-arguments
experiments=(
  "E1 1 50"
  "E2 1 100"
  "E3 1 200"
  "E4 2 200"
  "E5 2 300"
  "E6 4 300"
  "E7 4 500"
  "E8 4 500 --submit-window 0"
  "B1 1 200 --ramp 10"
  "B2 4 500 --ramp 15"
  "I1 4 300 --interrupt api-1:40:20"
  # Added after E7 and E8 showed that four processes do not carry 500 students on the
  # measured hardware: the same load on more processes.
  "S1 6 500"
  "S2 8 500"
  "S3 8 500 --submit-window 0"
  "S4 8 500 --ramp 15"
  "S5 8 500 --interrupt api-1:40:20"
)

cd "$repo" || exit 2
failed=0
for experiment in "${experiments[@]}"; do
  read -r label processes students extra <<<"$experiment"
  if [ -n "$only" ] && [[ "$only" != *",$label,"* ]]; then continue; fi
  arguments=(tests/load/loadtest.py --database-url "$SECUREC_TEST_DATABASE_URL" --label "$label"
             --api-processes "$processes" --students "$students" --steady "$steady" --workers 8 --invigilators 5)
  # shellcheck disable=SC2206
  [ -z "$extra" ] || arguments+=($extra)
  [ -z "${SECUREC_TEST_REDIS_URL:-}" ] || arguments+=(--redis-url "$SECUREC_TEST_REDIS_URL")
  printf '\n##### %s  %s\n' "$label" "$(date -u +%FT%TZ)"
  "$python" "${arguments[@]}" || failed=$((failed + 1))
done
exit "$((failed > 0))"
