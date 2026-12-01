#!/usr/bin/env bash
#
# Probes a running SecureC Exam server stack from ANOTHER machine: what does a
# computer outside the server see? Prints every command, what it printed and
# its exit status, then PASS / FAIL / UNABLE_TO_VERIFY per check. It changes
# nothing, writes no file and needs only bash and curl.
#
#   CA_PEM="$(cat validation-ca.pem)" bash probe-from-outside.sh \
#       --server 203.0.113.10 --public-host exam.example.edu
#
#   --server ADDR          address to connect to (default 127.0.0.1)
#   --public-host NAME     name in the public certificate (default exam.validation.test)
#   --internal-host NAME   name in the worker listener's certificate (default exam-internal.validation.test)
#   --https-port N         port that reaches the server's 443 (default 443)
#   --http-port N          port that reaches the server's 80 (default 80)
#   --internal-port N      port that reaches the server's 8443 (default 8443)
#   --expect-internal closed|open
#                          closed (default): this machine must NOT reach the worker listener.
#                          open: this machine is the worker host and must reach it.
#   --closed-ports LIST    ports that must not answer at all (default "5432 6379 8000 8080 8100 9090";
#                          give "" when only forwarded ports can be tried)
#
# The certificate authority is taken from the environment variable CA_PEM (the
# text of the PEM file), so that nothing has to be written on the probing
# machine. Without it the system's trust store is used.
#
# Exit status: 0 no check failed, 1 at least one failed, 2 usage.
#
# STATUS: run during the deployment validation from the virtual machine's host
# through forwarded ports; see docs/DEPLOYMENT_VALIDATION.md.

set -uo pipefail

SERVER=127.0.0.1
PUBLIC_HOST=exam.validation.test
INTERNAL_HOST=exam-internal.validation.test
HTTPS_PORT=443
HTTP_PORT=80
INTERNAL_PORT=8443
EXPECT_INTERNAL=closed
CLOSED_PORTS="5432 6379 8000 8080 8100 9090"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --server) SERVER="$2"; shift ;;
    --public-host) PUBLIC_HOST="$2"; shift ;;
    --internal-host) INTERNAL_HOST="$2"; shift ;;
    --https-port) HTTPS_PORT="$2"; shift ;;
    --http-port) HTTP_PORT="$2"; shift ;;
    --internal-port) INTERNAL_PORT="$2"; shift ;;
    --expect-internal) EXPECT_INTERNAL="$2"; shift ;;
    --closed-ports) CLOSED_PORTS="$2"; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
case "${EXPECT_INTERNAL}" in closed|open) ;; *) echo "--expect-internal takes closed or open" >&2; exit 2 ;; esac

FAILED=0
OUTPUT=""
STATUS=0
pass() { echo "  PASS              $*"; }
fail() { echo "  FAIL              $*"; FAILED=1; }
unable() { echo "  UNABLE_TO_VERIFY  $*"; }

# The certificate authority through a file descriptor: no file is written.
request() {
  if [ -n "${CA_PEM:-}" ]; then
    curl --silent --show-error --max-time 15 --cacert <(printf '%s\n' "${CA_PEM}") \
      --resolve "${PUBLIC_HOST}:${HTTPS_PORT}:${SERVER}" --resolve "${PUBLIC_HOST}:${HTTP_PORT}:${SERVER}" \
      --resolve "${INTERNAL_HOST}:${INTERNAL_PORT}:${SERVER}" "$@"
  else
    curl --silent --show-error --max-time 15 \
      --resolve "${PUBLIC_HOST}:${HTTPS_PORT}:${SERVER}" --resolve "${PUBLIC_HOST}:${HTTP_PORT}:${SERVER}" \
      --resolve "${INTERNAL_HOST}:${INTERNAL_PORT}:${SERVER}" "$@"
  fi
}
run() {
  { printf '\n$ curl'; printf ' %q' "$@"; printf '\n'; }
  OUTPUT="$(request "$@" 2>&1)"
  STATUS=$?
  printf '%s\n[exit status %s]\n' "${OUTPUT}" "${STATUS}"
}
expect_code() {
  local what="$1" expected="$2"
  shift 2
  run "$@" --output /dev/null --write-out '%{http_code}'
  if [ "${OUTPUT}" = "${expected}" ]; then pass "${what} (HTTP ${expected})"; else fail "${what}: expected HTTP ${expected}, got '${OUTPUT}'"; fi
}

BASE="https://${PUBLIC_HOST}:${HTTPS_PORT}"
[ "${HTTPS_PORT}" = "443" ] && BASE="https://${PUBLIC_HOST}"
INTERNAL="https://${INTERNAL_HOST}:${INTERNAL_PORT}"

echo "SecureC Exam: probe from outside the server"
echo "started (UTC): $(date -u +%Y%m%dT%H%M%SZ)   from: $(uname -n) ($(uname -sr))"
echo "server ${SERVER}; https port ${HTTPS_PORT}, http port ${HTTP_PORT}, worker listener port ${INTERNAL_PORT} (expected ${EXPECT_INTERNAL})"
echo "certificate authority: $([ -n "${CA_PEM:-}" ] && echo 'given in CA_PEM' || echo 'the system trust store')"

echo ""
echo "=== the public listener"
run "${BASE}/api/v1/health"
if printf '%s' "${OUTPUT}" | grep -Eq '"status" *: *"ok"'; then pass "the API answers through the proxy, certificate verified"; else fail "no healthy answer from ${BASE}/api/v1/health"; fi
expect_code "readiness" 200 "${BASE}/api/v1/health/ready"
expect_code "the portal" 200 "${BASE}/"
expect_code "the worker API is not served by the public listener" 404 "${BASE}/internal/v1/worker/claim"
expect_code "the internal health path is not served by the public listener" 404 "${BASE}/internal/health"
expect_code "the interactive API documentation is off" 404 "${BASE}/api/v1/docs"
run --output /dev/null --write-out '%{http_code} %{redirect_url}' "http://${PUBLIC_HOST}:${HTTP_PORT}/some/path?x=1"
if [ "${OUTPUT}" = "301 https://${PUBLIC_HOST}/some/path?x=1" ]; then pass "plain HTTP redirects to https on the standard port"; else fail "plain HTTP: expected a 301 to https://${PUBLIC_HOST}/some/path?x=1, got '${OUTPUT}'"; fi
run --dump-header - --output /dev/null "${BASE}/api/v1/health"
count="$(printf '%s\n' "${OUTPUT}" | grep -ci '^strict-transport-security:')"
if [ "${count}" = "1" ]; then pass "Strict-Transport-Security is sent exactly once"; else fail "Strict-Transport-Security appears ${count} time(s)"; fi

echo ""
echo "=== the worker listener (expected: ${EXPECT_INTERNAL})"
run "${INTERNAL}/internal/health"
if [ "${EXPECT_INTERNAL}" = "closed" ]; then
  if [ "${STATUS}" != "0" ]; then
    pass "the worker listener cannot be reached from here (curl exit status ${STATUS})"
  else
    fail "the worker listener ANSWERED from a machine that is not the worker host"
  fi
else
  if printf '%s' "${OUTPUT}" | grep -Eq '"status" *: *"ok"'; then pass "the worker listener answers from the worker host, certificate verified"; else fail "the worker listener does not answer from the worker host"; fi
  expect_code "the worker listener serves nothing but /internal/" 404 "${INTERNAL}/api/v1/health"
  expect_code "the worker listener refuses a request without the worker token" 401 \
    --request POST --header 'Content-Type: application/json' \
    --data '{"worker_id":"outside-probe","sandbox":"outside-probe","selftest_passed":true}' "${INTERNAL}/internal/v1/worker/heartbeat"
fi

echo ""
echo "=== ports that must not answer"
if [ -z "${CLOSED_PORTS}" ]; then
  unable "no port list was given: on this path only the forwarded ports can be tried, so the others were not probed"
fi
for port in ${CLOSED_PORTS}; do
  if timeout 4 bash -c "exec 3<>/dev/tcp/${SERVER}/${port}" 2> /dev/null; then
    fail "port ${port} answers on ${SERVER}"
  else
    pass "port ${port} does not answer on ${SERVER}"
  fi
done

echo ""
if [ "${FAILED}" = "0" ]; then echo "result: no check failed"; else echo "result: AT LEAST ONE CHECK FAILED"; fi
exit "${FAILED}"
