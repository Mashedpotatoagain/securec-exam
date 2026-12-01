#!/usr/bin/env bash
#
# Validation of the execution worker CONTAINER on its own, dedicated Linux
# virtual machine. Run it on the worker host, in a checkout of this repository.
# Every step records its commands, their output and their exit status in
# docs/evidence/deployment/worker-validation-<UTC time>.txt.
#
#   scripts/deploy/validate-worker.sh                       host, build, refusals, self-test, environment, host suite
#   scripts/deploy/validate-worker.sh --privileges          also show that each capability and option is needed
#   scripts/deploy/validate-worker.sh --connect             also start the worker against the server named in .env
#   scripts/deploy/validate-worker.sh --help
#
# What it runs, and in which shape
#   The self-test runs through the Compose file, so exactly as the worker is
#   deployed: eight capabilities, no AppArmor profile, a writable cgroup tree,
#   a private cgroup namespace and a size-limited tmpfs for the boxes (not
#   "privileged"). The sandbox host suite (services/execution-worker/tests/
#   test_isolate_host.py) needs pytest and the tests, which the deployed image
#   does not carry; it runs in the "validation" target of the same Dockerfile,
#   started with the same properties (CAPABILITIES and SECURITY_OPTIONS below;
#   the static suite checks that they and the Compose file agree).
#
# What it never does
#   - It never uses the production project name: its containers belong to the
#     Compose project "securec-validate-worker".
#   - It refuses a host that has containers of the server stack (securec-exam,
#     securec-validate) or of a production worker (securec-exam-worker): the
#     worker has a machine to itself.
#   - It never changes the host. scripts/deploy/prepare-worker-host.sh does
#     that, deliberately as a separate step; this script only checks.
#   - It never prints the worker token.
#
# --connect needs a file .env in the repository root with the three variables
# the worker Compose file requires (SECUREC_INTERNAL_API_URL, SECUREC_WORKER_TOKEN,
# SECUREC_WORKER_ID) and leaves the worker RUNNING. Stop it with:
#   scripts/deploy/validate-worker.sh --only stop
#
# Exit status: 0 no check failed, 1 at least one failed, 2 usage or a refusal.
#
# STATUS: docs/DEPLOYMENT_VALIDATION.md says where this script was run.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROJECT="securec-validate-worker"
WORKER_COMPOSE="infrastructure/deployment/docker-compose.worker.yml"
DOCKERFILE="infrastructure/docker/worker.Dockerfile"
IMAGE="securec/worker:0.1.0"
VALIDATION_IMAGE="securec/worker-validation:0.1.0"
BOX_TMPFS="/var/local/lib/isolate:size=1g,exec,mode=0755"
# The shape docker-compose.worker.yml gives the worker, for "docker run".
CAPABILITIES="SYS_ADMIN NET_ADMIN SYS_CHROOT SETUID SETGID CHOWN FOWNER DAC_OVERRIDE"
SECURITY_OPTIONS="apparmor=unconfined writable-cgroups=true"
TREE=""
ONLY=""
CONNECT=0
PRIVILEGES=0
declare -a ADD_HOSTS=()
ALL_STEPS="host build refusals selftest environment suite"

usage() {
  cat <<'USAGE'
Usage: scripts/deploy/validate-worker.sh [options]

  --tree ID               the Git tree the source was taken from (recorded in the evidence)
  --privileges            also run the self-test with each capability and option taken away in turn,
                          and once "privileged", and record what happens
  --connect               also start the worker against the server named in .env, and leave it running
  --add-host NAME:ADDR    with --connect: make NAME resolve to ADDR inside the worker container
                          (for a server that has no DNS name; may be given more than once)
  --only LIST             run only these steps (comma-separated): host build refusals selftest
                          environment suite privileges connect stop
  --help                  this text
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --tree) TREE="${2:?--tree needs an id}"; shift ;;
    --privileges) PRIVILEGES=1 ;;
    --connect) CONNECT=1 ;;
    --add-host) ADD_HOSTS+=("${2:?--add-host needs NAME:ADDR}"); shift ;;
    --only) ONLY="${2:?--only needs a list}"; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

STEPS="${ALL_STEPS}"
[ "${PRIVILEGES}" = "1" ] && STEPS="${STEPS} privileges"
[ "${CONNECT}" = "1" ] && STEPS="${STEPS} connect"
if [ -n "${ONLY}" ]; then
  STEPS="$(printf '%s' "${ONLY}" | tr ',' ' ')"
  for step in ${STEPS}; do
    case " ${ALL_STEPS} privileges connect stop " in
      *" ${step} "*) ;;
      *) echo "unknown step: ${step}" >&2; exit 2 ;;
    esac
  done
fi
if [ "$(uname -s)" != "Linux" ]; then
  echo "refusing: this script validates a Linux worker host; this is $(uname -s)." >&2
  exit 2
fi
cd "${ROOT}" || exit 2

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
EVIDENCE_DIR="${ROOT}/docs/evidence/deployment"
mkdir -p "${EVIDENCE_DIR}" || exit 2
EVIDENCE="${EVIDENCE_DIR}/worker-validation-${STAMP}.txt"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/securec-validate-worker.XXXXXX")" || exit 2
trap 'rm -rf "${WORK_DIR}"' EXIT

declare -a SECRETS=()
declare -A RAN=() PASSES=() FAILS=() UNABLES=()
CURRENT="start"
LAST_OUTPUT=""

redact() {
  local -a expressions=(-e 's/(SECUREC_WORKER_TOKEN=)[^ ]*/\1[redacted]/g')
  local secret
  for secret in ${SECRETS[@]+"${SECRETS[@]}"}; do
    [ -n "${secret}" ] && expressions+=(-e "s/${secret}/[redacted]/g")
  done
  sed -E "${expressions[@]}"
}
say() { printf '%s\n' "$*" | redact | tee -a "${EVIDENCE}"; }
record() {
  local what="$1" status
  shift
  { printf '\n$'; printf ' %q' "$@"; printf '\n'; } | redact >> "${EVIDENCE}"
  LAST_OUTPUT="$("$@" 2>&1 < /dev/null)"
  status=$?
  printf '%s\n' "${LAST_OUTPUT}" | redact >> "${EVIDENCE}"
  printf '[exit status %s] %s\n' "${status}" "${what}" | redact >> "${EVIDENCE}"
  return "${status}"
}
begin() {
  CURRENT="$1"
  RAN[$1]=1
  PASSES[$1]=0
  FAILS[$1]=0
  UNABLES[$1]=0
  say ""
  say "=== ${1}: ${2}"
}
pass() { PASSES[${CURRENT}]=$(( ${PASSES[${CURRENT}]:-0} + 1 )); say "  PASS              $*"; }
fail() { FAILS[${CURRENT}]=$(( ${FAILS[${CURRENT}]:-0} + 1 )); say "  FAIL              $*"; }
unable() { UNABLES[${CURRENT}]=$(( ${UNABLES[${CURRENT}]:-0} + 1 )); say "  UNABLE_TO_VERIFY  $*"; }
note() { say "  note              $*"; }

# shape_flags [capability or option to leave out]: the "docker run" options of the deployed shape, one per line.
shape_flags() {
  local without="${1:-}" item
  printf '%s\n' --cgroupns=private --tmpfs "${BOX_TMPFS}" --tmpfs /tmp --cap-drop ALL
  for item in ${CAPABILITIES}; do
    [ "${item}" = "${without}" ] || printf '%s\n' --cap-add "${item}"
  done
  for item in ${SECURITY_OPTIONS}; do
    [ "${item}" = "${without}" ] || printf '%s\n' --security-opt "${item}"
  done
}

# as_deployed <image> <arguments...>: one container with the deployed shape.
as_deployed() {
  local -a flags
  mapfile -t flags < <(shape_flags)
  docker run --rm "${flags[@]}" "$@"
}

# An environment file for the Compose file. For everything but "connect" the
# values are placeholders: the self-test contacts nobody.
placeholder_env() {
  local file="${WORK_DIR}/placeholder.env"
  printf 'SECUREC_INTERNAL_API_URL=https://not-contacted.invalid:8443\nSECUREC_WORKER_TOKEN=%s\nSECUREC_WORKER_ID=validation-selftest\n' \
    "$(printf 'x%.0s' 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40)" > "${file}"
  echo "${file}"
}

# ----- preliminaries ---------------------------------------------------------------

{
  echo "SecureC Exam execution worker: container validation"
  echo "started (UTC): ${STAMP}"
  echo "project: ${PROJECT}    steps: ${STEPS}"
  echo "source tree (git write-tree, given by the caller): ${TREE:-not given}"
} > "${EVIDENCE}"

for tool in docker sed grep awk; do
  command -v "${tool}" > /dev/null 2>&1 || { say "refusing: ${tool} is missing"; exit 2; }
done
if ! docker compose version > /dev/null 2>&1; then
  say "refusing: 'docker compose' is not available (scripts/deploy/install-docker.sh installs it)"
  exit 2
fi
for name in securec-exam securec-validate securec-exam-worker; do
  if [ -n "$(docker ps --all --quiet --filter "label=com.docker.compose.project=${name}" 2> /dev/null)" ]; then
    say "refusing: this host has containers of the Compose project '${name}'. The worker is validated on a machine of its own."
    exit 2
  fi
done

# ----- host ---------------------------------------------------------------------------

step_host() {
  begin host "The worker host"
  record "operating system" uname -a
  record "distribution" sh -c 'head -n 4 /etc/os-release'
  record "processors and memory" sh -c 'nproc; free -m | sed -n 2p'
  record "Docker" docker version --format 'client {{.Client.Version}} server {{.Server.Version}}'
  note "Docker: ${LAST_OUTPUT}; Compose $(docker compose version --short 2> /dev/null)"
  record "cgroup driver and version" docker info --format 'cgroup v{{.CgroupVersion}}, driver {{.CgroupDriver}}, security options {{.SecurityOptions}}'
  if record "the host requirements of the worker container" sh scripts/deploy/prepare-worker-host.sh --check; then
    pass "the host meets the worker container's requirements (core dumps, swap, hard links, cgroup v2)"
  else
    fail "the host does not meet the worker container's requirements; run: sudo sh scripts/deploy/prepare-worker-host.sh"
  fi
}

# ----- build ----------------------------------------------------------------------------

step_build() {
  begin build "Build the worker image and its validation variant"
  local log="${EVIDENCE%.txt}-build.txt"
  note "the complete build output goes to ${log#"${ROOT}/"}"
  if BUILDKIT_PROGRESS=plain docker build --file "${DOCKERFILE}" --tag "${IMAGE}" . > "${log}" 2>&1 < /dev/null; then
    pass "the deployed image builds (${IMAGE})"
  else
    fail "the deployed image does not build; last lines follow"
    tail -n 30 "${log}" | tee -a "${EVIDENCE}"
    return 0
  fi
  if BUILDKIT_PROGRESS=plain docker build --file "${DOCKERFILE}" --target validation --tag "${VALIDATION_IMAGE}" . >> "${log}" 2>&1 < /dev/null; then
    pass "the validation image builds (${VALIDATION_IMAGE}: the deployed image plus pytest and the worker's tests)"
  else
    fail "the validation image does not build; see ${log#"${ROOT}/"}"
  fi
  # One image per call: "docker image ls" takes a single repository. (The first
  # real run gave it two and recorded an error instead of the identifiers.)
  record "identifier of the deployed image" docker image inspect --format "${IMAGE} {{.Id}} created {{.Created}}" "${IMAGE}"
  record "identifier of the validation image" docker image inspect --format "${VALIDATION_IMAGE} {{.Id}} created {{.Created}}" "${VALIDATION_IMAGE}"
  expect_isolate="$(sed -n 's/^ARG ISOLATE_REF=v//p' "${DOCKERFILE}")"
  record "isolate in the image" docker run --rm --entrypoint /usr/local/bin/isolate "${IMAGE}" --version
  if printf '%s' "${LAST_OUTPUT}" | grep -q "${expect_isolate}"; then
    pass "the image carries isolate ${expect_isolate}, built from the pinned commit"
  else
    fail "the image's isolate is not version ${expect_isolate}"
  fi
  record "the deployed image has no test runner" docker run --rm --entrypoint /opt/venv/bin/python "${IMAGE}" -c 'import pytest'
  if [ "$?" != "0" ]; then pass "the deployed image carries no pytest and no tests"; else fail "pytest is importable in the deployed image"; fi
}

# ----- refusals ----------------------------------------------------------------------------

# refuses "<what>" "<text expected in the message>" docker run arguments...
refuses() {
  local what="$1" message="$2"
  shift 2
  record "${what}" docker run --rm "$@" "${IMAGE}" selftest
  if [ "$?" = "2" ] && printf '%s' "${LAST_OUTPUT}" | grep -Fq -- "${message}"; then
    pass "the entry point refuses: ${what}"
  else
    fail "the entry point did not refuse: ${what}"
  fi
}

step_refusals() {
  begin refusals "The entry point refuses a container that is not shaped as deployed"
  local -a caps
  mapfile -t caps < <(shape_flags | sed -n '/^--cap-drop$/,$p')
  refuses "no tmpfs for the box directory" "is not a tmpfs mount" \
    --cgroupns=private --tmpfs /tmp "${caps[@]}"
  refuses "a tmpfs that is not mode 0755" "must belong to root with mode 0755" \
    --cgroupns=private --tmpfs /var/local/lib/isolate:size=1g,exec --tmpfs /tmp "${caps[@]}"
  refuses "the host's cgroup namespace" "does not have a private cgroup namespace" \
    --cgroupns=host --tmpfs "${BOX_TMPFS}" --tmpfs /tmp "${caps[@]}"
  refuses "Docker's defaults (a read-only cgroup tree)" "is read-only" \
    --cgroupns=private --tmpfs "${BOX_TMPFS}" --tmpfs /tmp
  record "the sandbox host suite is not in the deployed image" as_deployed "${IMAGE}" host-suite
  if [ "$?" = "2" ] && printf '%s' "${LAST_OUTPUT}" | grep -q 'not the validation image'; then
    pass "the deployed image refuses to run the host suite"
  else
    fail "the deployed image did not refuse the host suite"
  fi
}

# ----- self-test -----------------------------------------------------------------------------

selftest_verdict() {
  # Reads LAST_OUTPUT of a self-test run. Prints "<passed>/<total>" and returns 0 when all passed.
  local line passed total
  line="$(printf '%s\n' "${LAST_OUTPUT}" | grep -E '^[0-9]+/[0-9]+ probes passed' | tail -n 1)"
  passed="${line%%/*}"
  total="$(printf '%s' "${line}" | sed -E 's#^[0-9]+/([0-9]+).*#\1#')"
  echo "${passed:-0}/${total:-0}"
  [ -n "${line}" ] && [ "${passed}" = "${total}" ] && ! printf '%s' "${LAST_OUTPUT}" | grep -q '^\[FAIL\]' \
    && ! printf '%s' "${LAST_OUTPUT}" | grep -q 'does not isolate'
}

step_selftest() {
  begin selftest "The sandbox self-test, through the Compose file (as deployed)"
  local env_file verdict
  env_file="$(placeholder_env)"
  record "docker compose run --rm worker selftest" \
    docker compose -p "${PROJECT}" --env-file "${env_file}" -f "${WORKER_COMPOSE}" run --rm --no-deps -T worker selftest
  verdict="$(selftest_verdict)"
  if selftest_verdict > /dev/null && printf '%s' "${LAST_OUTPUT}" | grep -q '^sandbox: isolate'; then
    pass "every probe passed (${verdict}) with the isolate sandbox"
  else
    fail "the self-test did not pass (${verdict}); see the evidence file"
  fi
  if [ "$(printf '%s\n' "${LAST_OUTPUT}" | grep -c '^\[PASS\] isolation ')" -ge 9 ]; then
    pass "the isolation probes ran and passed: $(printf '%s\n' "${LAST_OUTPUT}" | grep -c '^\[PASS\] isolation ') of them"
  else
    fail "fewer than nine isolation probes passed"
  fi
}

# ----- isolate's own check of the environment ---------------------------------------------------

step_environment() {
  begin environment "isolate-check-environment inside the container (read-only)"
  record "isolate-check-environment" as_deployed "${IMAGE}" check-environment
  local item
  for item in "cgroup support for memory.max" "swap" "core file pattern" "hard link protection"; do
    if printf '%s\n' "${LAST_OUTPUT}" | grep -q "Checking for ${item} \.\.\. PASS"; then
      pass "isolate's check: ${item}"
    else
      fail "isolate's check did not pass: ${item}"
    fi
  done
  if printf '%s\n' "${LAST_OUTPUT}" | grep -q 'address space randomisation is enabled'; then
    note "isolate reports that address space randomisation is ON. That check is about repeatable timings in contests; it is a protection and is deliberately left on here."
  fi
  if printf '%s\n' "${LAST_OUTPUT}" | grep -q 'transparent hugepages are enabled'; then
    note "isolate reports transparent huge pages enabled: also a matter of repeatable timings, not of isolation; left as the host has it."
  fi
}

# ----- the sandbox host suite ----------------------------------------------------------------------

step_suite() {
  begin suite "The sandbox host suite inside the validation image, shaped as deployed"
  record "pytest tests/test_isolate_host.py (SECUREC_REQUIRE_ISOLATE_HOST=1)" as_deployed "${VALIDATION_IMAGE}" host-suite -rs
  local status=$? summary
  summary="$(printf '%s\n' "${LAST_OUTPUT}" | grep -E '(passed|failed|error|skipped)' | tail -n 1)"
  note "pytest: ${summary:-no summary line}"
  if [ "${status}" = "0" ] && printf '%s' "${summary}" | grep -q 'passed' && ! printf '%s' "${summary}" | grep -Eq 'failed|error'; then
    pass "the host suite passed in the container (${summary})"
  else
    fail "the host suite did not pass in the container (exit status ${status}; ${summary:-no summary})"
  fi
  if printf '%s' "${summary}" | grep -q 'skipped'; then
    note "some tests were skipped; their reasons are in the evidence file"
  fi
}

# ----- is every privilege needed? ---------------------------------------------------------------------

# without "<capability or option>": the self-test must NOT pass when it is taken away.
without() {
  local item="$1" reason
  local -a flags
  mapfile -t flags < <(shape_flags "${item}")
  record "self-test without ${item}" docker run --rm "${flags[@]}" "${IMAGE}" selftest
  if selftest_verdict > /dev/null; then
    fail "the self-test still passes without ${item}: the Compose file grants more than is needed"
  else
    reason="$(printf '%s\n' "${LAST_OUTPUT}" | grep -E 'isolate failed|worker-entrypoint:|setpriv:|could not open a box' | head -n 1 \
      | sed -E 's/^.*(isolate failed[^:]*: |worker-entrypoint: |setpriv: |could not open a box: )//' | cut -c1-110)"
    pass "needed: without ${item} the worker cannot run (${reason:-self-test $(selftest_verdict)})"
  fi
}

step_privileges() {
  begin privileges "Each capability and option of the deployed shape is needed; what 'privileged' adds is not"
  local item
  for item in ${CAPABILITIES} ${SECURITY_OPTIONS}; do
    without "${item}"
  done
  note "not granted, and the self-test and the host suite pass without them: KILL, SYS_RESOURCE and every other capability; the host's devices; an unfiltered system-call interface; unmasked /proc and /sys"
  record "the self-test in a container that is 'privileged' (for comparison; not what is deployed)" \
    docker run --rm --privileged --cgroupns=private --tmpfs "${BOX_TMPFS}" --tmpfs /tmp "${IMAGE}" selftest
  if selftest_verdict > /dev/null; then
    note "'privileged' passes the self-test as well ($(selftest_verdict)); it is more than is needed"
  else
    note "'privileged' did NOT pass the self-test here ($(selftest_verdict))"
  fi
}

# ----- connect to a server ------------------------------------------------------------------------------

compose_connect() {
  local -a files=(-f "${WORKER_COMPOSE}")
  if [ "${#ADD_HOSTS[@]}" -gt 0 ]; then
    {
      echo "# Written by scripts/deploy/validate-worker.sh for a server that has no DNS name."
      echo "services:"
      echo "  worker:"
      echo "    extra_hosts:"
      local entry
      for entry in "${ADD_HOSTS[@]}"; do echo "      - \"${entry}\""; done
    } > "${ROOT}/.env.${PROJECT}.hosts.yml"
  fi
  [ -f "${ROOT}/.env.${PROJECT}.hosts.yml" ] && files+=(-f "${ROOT}/.env.${PROJECT}.hosts.yml")
  docker compose -p "${PROJECT}" --env-file "${ROOT}/.env" "${files[@]}" "$@"
}

step_connect() {
  begin connect "Start the worker against the server named in .env"
  if [ ! -f "${ROOT}/.env" ]; then
    unable "there is no .env in ${ROOT} (it needs SECUREC_INTERNAL_API_URL, SECUREC_WORKER_TOKEN and SECUREC_WORKER_ID)"
    return 0
  fi
  SECRETS+=("$(sed -n 's/^SECUREC_WORKER_TOKEN=//p' "${ROOT}/.env" | head -n 1)")
  note "server: $(sed -n 's/^SECUREC_INTERNAL_API_URL=//p' "${ROOT}/.env" | head -n 1); worker name: $(sed -n 's/^SECUREC_WORKER_ID=//p' "${ROOT}/.env" | head -n 1)"
  expect_up=0
  record "docker compose up -d" compose_connect up -d && expect_up=1
  if [ "${expect_up}" = "1" ]; then pass "docker compose up -d"; else fail "docker compose up -d failed"; return 0; fi
  local id waited=0 health="starting"
  id="$(compose_connect ps --all --quiet worker | head -n 1)"
  while [ "${waited}" -lt 300 ]; do
    health="$(docker inspect --format '{{.State.Health.Status}} {{.State.Status}}' "${id}" 2> /dev/null)"
    if docker logs "${id}" 2>&1 | grep -Eq 'self-test: (passed|FAILED)|REFUSED to start'; then break; fi
    sleep 5
    waited=$((waited + 5))
  done
  sleep 20
  record "the worker's log" sh -c "docker logs '${id}' 2>&1 | tail -n 40"
  if printf '%s' "${LAST_OUTPUT}" | grep -q 'self-test: passed'; then pass "the worker ran its self-test at start and it passed"; else fail "the worker's start-up self-test did not pass"; fi
  # What counts is where the worker ended up: its LATEST request for work must
  # have been answered 200. In the first real run the worker's very first
  # request was answered 403 (it asked for work before its first heartbeat had
  # told the server about its self-test) and every later one 200; counting any
  # 403 as a failure, as this check first did, reported a connected and
  # accepted worker as failed.
  local last_claim refused_claims
  last_claim="$(printf '%s\n' "${LAST_OUTPUT}" | grep '/internal/v1/worker/claim' | tail -n 1)"
  refused_claims="$(printf '%s\n' "${LAST_OUTPUT}" | grep '/internal/v1/worker/claim' | grep -c ' 403 ')"
  if printf '%s' "${LAST_OUTPUT}" | grep -Eqi 'REFUSED to start|certificate verify failed|ConnectError| 401 '; then
    fail "the worker's log shows a refusal to start, a certificate problem, a connection error or a rejected token"
  elif printf '%s' "${last_claim}" | grep -q ' 200 '; then
    pass "the server answers the worker's requests for work (the latest one: 200)"
    [ "${refused_claims}" = "0" ] || note "${refused_claims} earlier request(s) for work were answered 403, before the worker's first heartbeat reached the server"
  else
    fail "the worker's latest request for work was not answered 200: ${last_claim:-no request for work in the log}"
  fi
  record "container state" docker inspect --format 'health {{.State.Health.Status}}, state {{.State.Status}}, restarts {{.RestartCount}}' "${id}"
  case "${LAST_OUTPUT}" in
    "health healthy, state running, restarts 0") pass "the worker container is running and healthy" ;;
    "health starting, state running, restarts 0") note "the container's health check is still in its start period (3 minutes); it is running" ;;
    *) fail "unexpected container state: ${LAST_OUTPUT}" ;;
  esac
  note "the worker is left RUNNING. Whether the server accepts it shows on the server: readiness reports the number of accepted workers."
}

step_stop() {
  begin stop "Stop and remove the worker started by --connect"
  if record "docker compose down" compose_connect down --remove-orphans; then pass "the worker container was removed"; else fail "docker compose down failed"; fi
  rm -f "${ROOT}/.env.${PROJECT}.hosts.yml"
}

# ----- summary ----------------------------------------------------------------------------------------------

result_of() {
  local step="$1"
  if [ -z "${RAN[${step}]:-}" ]; then
    echo "Not run"
  elif [ "${FAILS[${step}]:-0}" -gt 0 ]; then
    echo "Failed (${FAILS[${step}]} of $(( ${PASSES[${step}]:-0} + ${FAILS[${step}]} + ${UNABLES[${step}]:-0} )) checks)"
  elif [ "${UNABLES[${step}]:-0}" -gt 0 ]; then
    echo "Blocked by external requirements (${UNABLES[${step}]} check(s) UNABLE_TO_VERIFY, ${PASSES[${step}]:-0} passed)"
  elif [ "${PASSES[${step}]:-0}" -gt 0 ]; then
    echo "Passed (${PASSES[${step}]} checks)"
  else
    echo "Not run (no check was made)"
  fi
}

for step in ${STEPS}; do
  "step_${step}"
done

say ""
say "=== results"
say "  the worker host                               $(result_of host)"
say "  build                                         $(result_of build)"
say "  refusals of a wrongly shaped container        $(result_of refusals)"
say "  self-test as deployed                         $(result_of selftest)"
say "  isolate's own environment check               $(result_of environment)"
say "  sandbox host suite in the container           $(result_of suite)"
say "  every privilege of the shape is needed        $(result_of privileges)"
say "  connected to a server                         $(result_of connect)"
say ""
say "evidence file: ${EVIDENCE}"
failed=0
for step in "${!FAILS[@]}"; do
  [ "${FAILS[${step}]}" -gt 0 ] && failed=1
done
exit "${failed}"
