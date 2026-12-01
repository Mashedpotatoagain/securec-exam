#!/usr/bin/env bash
# Validate the isolate sandbox on this worker host and keep the evidence.
#
#   scripts/sandbox/run-sandbox-validation.sh
#
# Run it as the ordinary user that will run the worker, not as root, after
# scripts/sandbox/setup-worker-host.sh. It changes nothing on the host. It
#
#   1. checks how isolate is installed
#   2. records the kernel, cgroup, GCC, C library, Python and isolate versions
#   3. runs isolate's official environment check (isolate-check-environment)
#   4. checks that the worker refuses to start when it could not isolate
#   5. runs the worker's break-out self-test (python -m worker.selftest)
#   6. runs the worker's unit tests that need no compiler
#   7. runs the host test suite (tests/test_isolate_host.py)
#
# and writes everything to docs/evidence/sandbox/sandbox-validation-<UTC time>-<host>.txt.
# Every step is run even if an earlier one failed. The exit status is 0 only if
# every step passed; a skipped test counts as a failure.
#
# Environment:
#   SECUREC_VENV_DIR                 Python environment (default /opt/securec-worker/venv)
#   SECUREC_ISOLATE_PATH             isolate (default /usr/local/bin/isolate)
#   SECUREC_GCC_PATH                 gcc (default /usr/bin/gcc)
#   SECUREC_HOST_TEST_FIRST_BOX_ID   first of the six boxes the host suite uses (default 900)
#
# The self-test uses box 890 and the host suite boxes 900 to 905, so a worker
# that is running on this host with boxes from 0 is not disturbed.
#
# STATUS: run on 2026-11-26 on one host, a KVM guest with Ubuntu 24.04.5 and
# kernel 6.8 set up by setup-worker-host.sh. See docs/SANDBOX_VALIDATION.md for
# the results. Not run on any other host, and it cannot run inside the worker
# container (no systemd there; see that document).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY="$(cd "${SCRIPT_DIR}/../.." && pwd)"
WORKER_DIR="${REPOSITORY}/services/execution-worker"
EVIDENCE_DIR="${REPOSITORY}/docs/evidence/sandbox"
VENV_DIR="${SECUREC_VENV_DIR:-/opt/securec-worker/venv}"
PYTHON="${VENV_DIR}/bin/python"
ISOLATE="${SECUREC_ISOLATE_PATH:-/usr/local/bin/isolate}"
GCC="${SECUREC_GCC_PATH:-/usr/bin/gcc}"
EXPECTED_ISOLATE="The process isolator 2.7"
SELFTEST_BOX_ID=890

case "${1:-}" in
  -h|--help) sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  "") ;;
  *) echo "unknown option: $1 (see --help)" >&2; exit 64 ;;
esac

if [ "$(uname -s 2>/dev/null)" != "Linux" ]; then
  echo "run-sandbox-validation: this is $(uname -s 2>/dev/null), not Linux. The sandbox cannot be validated here. Nothing was run." >&2
  exit 2
fi
if [ "$(id -u)" = "0" ]; then
  echo "run-sandbox-validation: run this as the ordinary user that will run the worker, not as root." >&2
  echo "For root, file permissions prove nothing and isolate may act on any user's boxes. Nothing was run." >&2
  exit 2
fi
if [ ! -x "${PYTHON}" ]; then
  echo "run-sandbox-validation: no Python at ${PYTHON}. Run scripts/sandbox/setup-worker-host.sh first, or set SECUREC_VENV_DIR. Nothing was run." >&2
  exit 2
fi

mkdir -p "${EVIDENCE_DIR}" || exit 2
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
EVIDENCE_FILE="${EVIDENCE_DIR}/sandbox-validation-${STAMP}-$(hostname -s 2>/dev/null || echo host).txt"

STEP_NAMES=()
STEP_RESULTS=()

record() {  # record "<step name>" <exit status>
  STEP_NAMES+=("$1")
  if [ "$2" -eq 0 ]; then STEP_RESULTS+=("Passed"); else STEP_RESULTS+=("Failed"); fi
  printf '\n-- %s: %s\n' "$1" "${STEP_RESULTS[-1]}"
}

heading() { printf '\n======================================================================\n%s\n======================================================================\n' "$*"; }
show()    { printf '\n$ %s\n' "$*"; "$@" 2>&1; }

# ----- 1 ----------------------------------------------------------------------------------------

check_installation() {
  local failed=0 line mode
  line="$("${ISOLATE}" --version 2>/dev/null | head -n 1)"
  show "${ISOLATE}" --version || failed=1
  if [ "${line}" != "${EXPECTED_ISOLATE}" ]; then
    echo "FAIL: expected '${EXPECTED_ISOLATE}', found '${line}'"; failed=1
  fi
  mode="$(stat -c '%U %a' "${ISOLATE}" 2>/dev/null)"
  echo "owner and mode of ${ISOLATE}: ${mode}"
  if [ "${mode}" != "root 4755" ]; then echo "FAIL: expected 'root 4755'"; failed=1; fi
  show sha256sum "${ISOLATE}" || failed=1
  show cat /opt/securec-worker/isolate.installed || echo "(no record of the installed tag and commit: isolate was not installed by setup-worker-host.sh)"
  show "${ISOLATE}" -vv --check-config || { echo "FAIL: isolate rejected its configuration"; failed=1; }
  show systemctl is-active isolate.service || { echo "FAIL: isolate.service is not active"; failed=1; }
  show "${ISOLATE}" --print-cg-root || { echo "FAIL: isolate cannot find its control-group root"; failed=1; }
  if ! command -v isolate-check-environment >/dev/null 2>&1; then
    echo "FAIL: isolate-check-environment (the official environment check) is not installed"; failed=1
  fi
  return "${failed}"
}

# ----- 2 ----------------------------------------------------------------------------------------

record_versions() {
  local failed=0 cgroup_type kernel major rest minor root
  echo "date (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "user: $(id -un) (uid $(id -u))"
  echo "repository: ${REPOSITORY}"
  if command -v git >/dev/null 2>&1 && git -C "${REPOSITORY}" rev-parse HEAD >/dev/null 2>&1; then
    echo "repository commit: $(git -C "${REPOSITORY}" rev-parse HEAD)"
    echo "files differing from that commit: $(git -C "${REPOSITORY}" status --porcelain 2>/dev/null | wc -l)"
  else
    echo "repository commit: not a git checkout (the checksums below identify the code that was tested)"
  fi
  show uname -a
  show cat /etc/os-release
  kernel="$(uname -r)"; major="${kernel%%.*}"; rest="${kernel#*.}"; minor="${rest%%.*}"
  case "${major}${minor}" in *[!0-9]*|"") major=0; minor=0 ;; esac
  if [ "${major}" -lt 5 ] || { [ "${major}" -eq 5 ] && [ "${minor}" -lt 19 ]; }; then
    echo "FAIL: kernel ${kernel} is older than 5.19"; failed=1
  fi
  cgroup_type="$(stat -fc %T /sys/fs/cgroup 2>/dev/null)"
  echo "file system type of /sys/fs/cgroup: ${cgroup_type}"
  if [ "${cgroup_type}" != "cgroup2fs" ]; then echo "FAIL: not cgroup v2 alone"; failed=1; fi
  show cat /sys/fs/cgroup/cgroup.controllers
  root="$("${ISOLATE}" --print-cg-root 2>/dev/null)"
  if [ -n "${root}" ]; then
    show cat "${root}/cgroup.controllers"
    show cat "${root}/cgroup.subtree_control"
  fi
  show "${GCC}" --version || failed=1
  show ld --version
  show ldd --version
  show "${PYTHON}" --version || failed=1
  show "${PYTHON}" -m pip freeze --disable-pip-version-check
  show nproc
  show free -m
  show swapon --show
  show findmnt -M /var/local/lib/isolate
  show sysctl kernel.core_pattern fs.protected_hardlinks fs.protected_symlinks kernel.dmesg_restrict kernel.randomize_va_space
  show systemctl --version
  echo
  echo "checksums of the code under test:"
  (cd "${REPOSITORY}" && find services/execution-worker/worker services/execution-worker/tests scripts/sandbox \
      -type f \( -name '*.py' -o -name '*.sh' \) -print0 | sort -z | xargs -0 sha256sum) || failed=1
  return "${failed}"
}

# ----- 3 ----------------------------------------------------------------------------------------

# The official check judges two different things: whether isolate can work at all, and whether
# timings will be reproducible in a programming contest. Lines of the first kind must say PASS.
# Lines of the second kind are recorded and do not decide the result (see the document).
REQUIRED_CHECKS=(
  "cgroup support for cpuset.cpus" "cgroup support for cpuset.mems" "cgroup support for cpu.stat"
  "cgroup support for cgroup.procs" "cgroup support for memory.events" "cgroup support for memory.max"
  "swap" "core file pattern" "hard link protection"
)

is_required_check() {
  local wanted
  for wanted in "${REQUIRED_CHECKS[@]}"; do
    [ "${wanted}" = "$1" ] && return 0
  done
  return 1
}

official_environment_check() {
  local failed=0 output status name line
  printf '\n$ TERM=dumb isolate-check-environment\n'
  # TERM=dumb: the check then prints plain words, without colour codes around PASS and FAIL.
  output="$(TERM=dumb isolate-check-environment 2>&1)"; status=$?
  printf '%s\n' "${output}"
  echo "(exit status of isolate-check-environment: ${status}; it is 1 if any line at all is not PASS)"
  echo
  for name in "${REQUIRED_CHECKS[@]}"; do
    if printf '%s\n' "${output}" | grep -Fxq "Checking for ${name} ... PASS"; then
      echo "required: ${name}: PASS"
    else
      echo "required: ${name}: NOT PASS"; failed=1
    fi
  done
  while IFS= read -r line; do
    name="${line#Checking for }"; name="${name% ... *}"
    is_required_check "${name}" || echo "recorded, does not decide the result: ${line}"
  done < <(printf '%s\n' "${output}" | grep -E '^Checking for .* \.\.\. (FAIL|CAUTION|SKIPPED)')
  return "${failed}"
}

# ----- 4 ----------------------------------------------------------------------------------------

expect_refusal() {  # expect_refusal "<what>" VAR=value ... : the worker must exit with status 2
  local what="$1" status shown
  shift
  shown="$(printf '%s ' "$@" | sed -E 's/(SECUREC_WORKER_TOKEN=)[^ ]*/\1<48 random hex characters>/')"
  printf '\n%s\n$ env -i %spython -m worker\n' "${what}:" "${shown}"
  (cd "${WORKER_DIR}" && env -i PATH="${PATH}" "$@" timeout 60 "${PYTHON}" -m worker) 2>&1
  status=$?
  if [ "${status}" -eq 2 ]; then
    echo "refused with exit status 2, as required"
    return 0
  fi
  echo "FAIL: exit status ${status}, expected 2 (124 means it was still running after 60 s, that is, it started)"
  return 1
}

fail_closed_start_up() {
  local failed=0 token
  # A made-up token of the required length and an address that can never resolve: the worker
  # must refuse before it would use either.
  token="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  local production=(SECUREC_ENV=production "SECUREC_WORKER_TOKEN=${token}" SECUREC_INTERNAL_API_URL=https://worker-validation.invalid:8443)
  expect_refusal "production, development runner asked for" "${production[@]}" SECUREC_SANDBOX=dev-unsafe SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1 || failed=1
  expect_refusal "production, development runner asked for without its switch" "${production[@]}" SECUREC_SANDBOX=dev-unsafe || failed=1
  expect_refusal "production, isolate missing" "${production[@]}" SECUREC_SANDBOX=isolate SECUREC_ISOLATE_PATH=/nonexistent/isolate || failed=1
  expect_refusal "production, gcc missing" "${production[@]}" SECUREC_SANDBOX=isolate SECUREC_GCC_PATH=/nonexistent/gcc || failed=1
  expect_refusal "misspelt environment name with the development runner" SECUREC_ENV=Production SECUREC_SANDBOX=dev-unsafe SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1 || failed=1
  return "${failed}"
}

# ----- 5 ----------------------------------------------------------------------------------------

self_test() {
  local output status failed=0
  printf '\n$ SECUREC_ENV=test SECUREC_SANDBOX=isolate SECUREC_FIRST_BOX_ID=%s python -m worker.selftest\n' "${SELFTEST_BOX_ID}"
  output="$(cd "${WORKER_DIR}" && env -i PATH="${PATH}" SECUREC_ENV=test SECUREC_SANDBOX=isolate SECUREC_FIRST_BOX_ID="${SELFTEST_BOX_ID}" \
      SECUREC_ISOLATE_PATH="${ISOLATE}" SECUREC_GCC_PATH="${GCC}" "${PYTHON}" -m worker.selftest 2>&1)"; status=$?
  printf '%s\n' "${output}"
  echo "(exit status: ${status})"
  [ "${status}" -eq 0 ] || failed=1
  printf '%s\n' "${output}" | grep -q '^sandbox: isolate ' || { echo "FAIL: the self-test did not run against isolate"; failed=1; }
  if printf '%s\n' "${output}" | grep -q '^\[FAIL\]'; then echo "FAIL: at least one probe failed"; failed=1; fi
  if printf '%s\n' "${output}" | grep -q 'does not isolate'; then echo "FAIL: isolation probes were skipped"; failed=1; fi
  printf '%s\n' "${output}" | grep -Eq '^([0-9]+)/\1 probes passed$' || { echo "FAIL: not every probe passed"; failed=1; }
  return "${failed}"
}

# ----- 6 and 7 ----------------------------------------------------------------------------------

run_pytest() {  # run_pytest <files...> : fails on any failure, error or skip
  local output status
  # -vv: the worker's pyproject.toml asks for quiet output, so it takes two to get one line per test.
  printf '\n$ python -m pytest -p no:cacheprovider -vv -rs %s\n' "$*"
  output="$(cd "${WORKER_DIR}" && SECUREC_ISOLATE_PATH="${ISOLATE}" SECUREC_GCC_PATH="${GCC}" SECUREC_REQUIRE_ISOLATE_HOST=1 \
      "${PYTHON}" -m pytest -p no:cacheprovider -vv -rs "$@" 2>&1)"; status=$?
  printf '%s\n' "${output}"
  echo "(exit status of pytest: ${status})"
  [ "${status}" -eq 0 ] || return 1
  if printf '%s\n' "${output}" | tail -n 1 | grep -q 'skipped'; then
    echo "FAIL: tests were skipped. On the worker host a skipped test is not a passed test."
    return 1
  fi
  return 0
}

unit_tests() { run_pytest tests/test_units.py tests/test_isolate_unit.py tests/test_fail_closed.py; }
host_suite() { run_pytest tests/test_isolate_host.py; }

# ----- run everything, keep everything ----------------------------------------------------------

main() {
  echo "SecureC Exam: sandbox validation"
  echo "command: $0"
  echo "date (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "host: $(hostname 2>/dev/null) (user $(id -un), uid $(id -u)), booted $(uptime -s 2>/dev/null || echo unknown)"
  echo "system: $( (. /etc/os-release 2>/dev/null && printf '%s' "${PRETTY_NAME:-unknown}") || printf unknown)"
  echo "kernel: $(uname -r)"
  echo "cgroup: $(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo unknown) on /sys/fs/cgroup"
  echo "gcc: $("${GCC}" --version 2>/dev/null | head -n 1 || echo 'not installed')"
  echo "isolate: $("${ISOLATE}" --version 2>/dev/null | head -n 1 || echo 'not installed')"
  echo "isolate tag and commit: $(cat /opt/securec-worker/isolate.installed 2>/dev/null || echo 'no record')"
  echo "evidence file: ${EVIDENCE_FILE}"

  heading "0. host state"
  show bash "${SCRIPT_DIR}/check-host-state.sh"; record "host is as setup-worker-host.sh left it (check-host-state.sh)" $?

  heading "1. isolate installation"
  check_installation; record "1. isolate ${EXPECTED_ISOLATE##* } installed as its documentation requires" $?

  heading "2. versions"
  record_versions; record "2. kernel, cgroup, GCC and isolate versions recorded" $?

  heading "3. official environment check"
  official_environment_check; record "3. isolate-check-environment: every required line PASS" $?

  heading "4. the worker refuses to start when it could not isolate"
  fail_closed_start_up; record "4a. fail-closed start-up" $?

  heading "5. break-out self-test"
  self_test; record "4b. python -m worker.selftest: every probe passed" $?

  heading "6. unit tests that need no compiler"
  unit_tests; record "unit tests on this host" $?

  heading "7. host test suite"
  host_suite; record "5 to 15. host test suite (tests/test_isolate_host.py)" $?

  heading "RESULT"
  local index overall=0
  for index in "${!STEP_NAMES[@]}"; do
    printf '%-8s %s\n' "${STEP_RESULTS[${index}]}" "${STEP_NAMES[${index}]}"
    [ "${STEP_RESULTS[${index}]}" = "Passed" ] || overall=1
  done
  echo
  if [ "${overall}" -eq 0 ]; then
    echo "OVERALL: Passed"
    echo "This is evidence about this host, this kernel and this code only. Copy the results into"
    echo "docs/SANDBOX_VALIDATION.md (section 7) by hand, with this file's name."
  else
    echo "OVERALL: Failed"
    echo "Do not run student code on this host. Fix the cause of each failure; do not work around a check."
  fi
  return "${overall}"
}

main 2>&1 | tee "${EVIDENCE_FILE}"
status="${PIPESTATUS[0]}"
echo "evidence written to ${EVIDENCE_FILE}"
exit "${status}"
