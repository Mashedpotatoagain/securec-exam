#!/usr/bin/env bash
# What a PRODUCTION worker does on this host when its sandbox is missing or
# broken. Uses the real entry point (python -m worker) with SECUREC_ENV=production.
#
#   scripts/sandbox/check-fail-closed.sh
#
# Run it as the ordinary user that will run the worker; that user needs sudo,
# because the script deliberately breaks isolate for a few seconds at a time and
# puts it back: it moves the isolate program away, stops isolate.service, takes
# the memory controller away from isolate's control group, and makes the box
# directory read-only. Everything is restored when the script ends, however it
# ends, and it finishes by running the full self-test to show that it was.
# Do not run it while a worker is serving on this host.
#
# The worker talks to a stand-in server on 127.0.0.1 (TLS, a certificate made
# for this run) that records what the worker says to it: its heartbeats and
# whether it asks for work. Each case must end with
#
#   - exit status 2 from the worker,
#   - no request for work,
#   - no heartbeat at all (refused before the sandbox was tried), or exactly one
#     heartbeat that says the self-test failed,
#   - no trace of the development runner in the worker's log.
#
# A control case comes first: the same worker on the healthy host must pass its
# self-test, say so, and ask for work. Without it, "asked for no work" would
# prove nothing.
#
# Exit status 0 only if every case passed.
#
# Environment: SECUREC_VENV_DIR (default /opt/securec-worker/venv),
# SECUREC_ISOLATE_PATH (default /usr/local/bin/isolate).

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY="$(cd "${SCRIPT_DIR}/../.." && pwd)"
WORKER_DIR="${REPOSITORY}/services/execution-worker"
PYTHON="${SECUREC_VENV_DIR:-/opt/securec-worker/venv}/bin/python"
ISOLATE="${SECUREC_ISOLATE_PATH:-/usr/local/bin/isolate}"
MOVED="${ISOLATE}.moved-by-check-fail-closed"
BOX_ROOT="/var/local/lib/isolate"
BOX_ID=890

case "${1:-}" in
  -h|--help) sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  "") ;;
  *) echo "unknown option: $1 (see --help)" >&2; exit 64 ;;
esac

[ "$(uname -s 2>/dev/null)" = "Linux" ] || { echo "check-fail-closed: this is not Linux. Nothing was run." >&2; exit 2; }
[ "$(id -u)" != "0" ] || { echo "check-fail-closed: run this as the worker's ordinary user, not as root. Nothing was run." >&2; exit 2; }
sudo -n true 2>/dev/null || { echo "check-fail-closed: this user cannot use sudo without a password. Nothing was run." >&2; exit 2; }
[ -x "${PYTHON}" ] || { echo "check-fail-closed: no Python at ${PYTHON}. Nothing was run." >&2; exit 2; }
[ -x "${ISOLATE}" ] || { echo "check-fail-closed: no isolate at ${ISOLATE}. Nothing was run." >&2; exit 2; }
command -v openssl >/dev/null 2>&1 || { echo "check-fail-closed: openssl is needed for the stand-in server's certificate. Nothing was run." >&2; exit 2; }

WORK="$(mktemp -d)"
REQUESTS="${WORK}/requests.jsonl"
CGROUP_ROOT="$("${ISOLATE}" --print-cg-root 2>/dev/null)"
SERVER_PID=""
FAILED=0
RESULTS=()

restore() {
  # Put back everything a case may have changed. Safe to call when nothing was changed.
  [ -e "${MOVED}" ] && sudo mv "${MOVED}" "${ISOLATE}"
  sudo systemctl start isolate.service 2>/dev/null
  mountpoint -q "${BOX_ROOT}" && sudo mount -o remount,rw "${BOX_ROOT}" 2>/dev/null
  local root
  root="$("${ISOLATE}" --print-cg-root 2>/dev/null)"
  [ -n "${root}" ] && echo "+memory" | sudo tee "${root}/cgroup.subtree_control" >/dev/null 2>&1
  return 0
}

finish() {
  restore
  [ -n "${SERVER_PID}" ] && kill "${SERVER_PID}" 2>/dev/null
  rm -rf "${WORK}"
}
trap finish EXIT
trap 'exit 130' INT TERM

# ----- the stand-in server ------------------------------------------------------------

cat > "${WORK}/server.py" <<'EOF'
"""Stands in for the server's worker API. Records each request; hands out no job."""
import http.server
import json
import ssl
import sys
import time

log_path, certificate, key, port_file = sys.argv[1:5]


class Handler(http.server.BaseHTTPRequestHandler):
    def _reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        info = body.get("info") or {}
        record = {
            "path": self.path,
            "bearer_token_sent": self.headers.get("Authorization", "").startswith("Bearer "),  # the token itself is not kept
            "sandbox": body.get("sandbox"),
            "selftest_passed": body.get("selftest_passed"),
            "isolating": info.get("isolating"),
            "selftest": info.get("selftest"),
        }
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        if self.path.endswith("/claim"):
            time.sleep(1)
            self._reply({"data": {"job": None}})
        else:
            self._reply({"data": {}})

    def do_GET(self):
        self._reply({"data": {"cancelled": False}})

    def log_message(self, *_arguments):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(certificate, key)
server.socket = context.wrap_socket(server.socket, server_side=True)
with open(port_file, "w", encoding="utf-8") as handle:
    handle.write(str(server.server_address[1]))
server.serve_forever()
EOF

openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
  -keyout "${WORK}/key.pem" -out "${WORK}/certificate.pem" >/dev/null 2>&1 \
  || { echo "check-fail-closed: could not make a certificate. Nothing was run." >&2; exit 2; }
: > "${REQUESTS}"
"${PYTHON}" "${WORK}/server.py" "${REQUESTS}" "${WORK}/certificate.pem" "${WORK}/key.pem" "${WORK}/port" &
SERVER_PID=$!
for _ in $(seq 1 50); do [ -s "${WORK}/port" ] && break; sleep 0.1; done
[ -s "${WORK}/port" ] || { echo "check-fail-closed: the stand-in server did not start. Nothing was run." >&2; exit 2; }
PORT="$(cat "${WORK}/port")"
TOKEN="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"   # made up for this run

PRODUCTION=(SECUREC_ENV=production "SECUREC_WORKER_TOKEN=${TOKEN}" "SECUREC_INTERNAL_API_URL=https://localhost:${PORT}"
            "SECUREC_INTERNAL_CA_BUNDLE=${WORK}/certificate.pem" SECUREC_WORKER_ID=fail-closed-check
            SECUREC_WORKER_CONCURRENCY=1 "SECUREC_FIRST_BOX_ID=${BOX_ID}" "SECUREC_ISOLATE_PATH=${ISOLATE}")

summary() {  # what the server recorded: heartbeats=N passed=A failed=B claims=C
  "${PYTHON}" - "${REQUESTS}" <<'EOF'
import json
import sys

heartbeats = passed = failed = claims = 0
for line in open(sys.argv[1], encoding="utf-8"):
    record = json.loads(line)
    if record["path"].endswith("/heartbeat"):
        heartbeats += 1
        passed += record["selftest_passed"] is True
        failed += record["selftest_passed"] is False
    elif record["path"].endswith("/claim"):
        claims += 1
print(f"heartbeats={heartbeats} passed={passed} failed={failed} claims={claims}")
EOF
}

show_environment() {  # the worker's environment for a case, without the token
  printf '%s ' "$@" | sed -E 's/(SECUREC_WORKER_TOKEN=)[^ ]*/\1<48 random hex characters>/'
}

heading() { printf '\n======================================================================\n%s\n======================================================================\n' "$*"; }

record_case() {  # record_case "<name>" <0 or 1>
  if [ "$2" -eq 0 ]; then RESULTS+=("Passed   $1"); else RESULTS+=("Failed   $1"); FAILED=1; fi
  printf -- '-- %s: %s\n' "$1" "$([ "$2" -eq 0 ] && echo Passed || echo Failed)"
}

# refusal "<name>" "<expected heartbeats: none|one-failed>" [VAR=value ...]
# Runs the worker in production with the extra settings and judges what it did.
refusal() {
  local name="$1" expected="$2" status seen bad=0
  shift 2
  : > "${REQUESTS}"
  echo "\$ env -i $(show_environment "${PRODUCTION[@]}" "$@")python -m worker"
  (cd "${WORKER_DIR}" && env -i PATH="${PATH}" "${PRODUCTION[@]}" "$@" timeout 180 "${PYTHON}" -m worker) > "${WORK}/worker.log" 2>&1
  status=$?
  sed 's/^/    | /' "${WORK}/worker.log" | tail -n 40
  seen="$(summary)"
  echo "worker exit status: ${status}"
  echo "the server recorded: ${seen}"
  sed 's/^/    server < /' "${REQUESTS}" | cut -c1-600
  [ "${status}" -eq 2 ] || { echo "FAIL: exit status ${status}, expected 2 (124 means it was still running after 180 s)"; bad=1; }
  case "${expected}" in
    none) [ "${seen}" = "heartbeats=0 passed=0 failed=0 claims=0" ] || { echo "FAIL: the worker contacted the server"; bad=1; } ;;
    one-failed) [ "${seen}" = "heartbeats=1 passed=0 failed=1 claims=0" ] || { echo "FAIL: expected one heartbeat saying the self-test failed and no request for work"; bad=1; } ;;
  esac
  # The development runner announces itself in the log whenever it is constructed (worker/sandbox/dev_unsafe.py).
  if grep -q "USING THE DEVELOPMENT RUNNER" "${WORK}/worker.log"; then
    echo "FAIL: the development runner was started"; bad=1
  else
    echo "the development runner was not started (its announcement is not in the log)"
  fi
  record_case "${name}" "${bad}"
}

# ----- control: the healthy host serves -------------------------------------------------

heading "Control: on the healthy host the same production worker passes its self-test and asks for work"
: > "${REQUESTS}"
echo "\$ env -i $(show_environment "${PRODUCTION[@]}")python -m worker   (stopped with SIGTERM once it has asked for work)"
(cd "${WORKER_DIR}" && exec env -i PATH="${PATH}" "${PRODUCTION[@]}" "${PYTHON}" -m worker) > "${WORK}/worker.log" 2>&1 &
WORKER_PID=$!
for _ in $(seq 1 240); do
  grep -q '/claim"' "${REQUESTS}" 2>/dev/null && break
  kill -0 "${WORKER_PID}" 2>/dev/null || break
  sleep 0.5
done
kill -TERM "${WORKER_PID}" 2>/dev/null
wait "${WORKER_PID}"; control_status=$?
sed 's/^/    | /' "${WORK}/worker.log" | tail -n 12
control_seen="$(summary)"
echo "worker exit status: ${control_status}"
echo "the server recorded: ${control_seen}"
grep -m 1 '/heartbeat"' "${REQUESTS}" | sed 's/^/    server < /' | cut -c1-600
control_bad=0
[ "${control_status}" -eq 0 ] || { echo "FAIL: exit status ${control_status}, expected 0 after SIGTERM"; control_bad=1; }
case "${control_seen}" in
  "heartbeats="*" passed="[1-9]*" failed=0 claims="[1-9]*) ;;
  *) echo "FAIL: the healthy worker did not report a passed self-test and ask for work"; control_bad=1 ;;
esac
grep -q "USING THE DEVELOPMENT RUNNER" "${WORK}/worker.log" && { echo "FAIL: the development runner was started"; control_bad=1; }
record_case "control: a healthy production worker passes its self-test and asks for work" "${control_bad}"

# ----- the cases ----------------------------------------------------------------------------

heading "1. The two development settings are present"
refusal "1. development runner asked for, with its switch" none SECUREC_SANDBOX=dev-unsafe SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1

heading "2. The switch for the development runner is set, the sandbox is isolate"
refusal "2. the switch alone" none SECUREC_SANDBOX=isolate SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1

heading "3. isolate is not installed (the program has been moved away)"
sudo mv "${ISOLATE}" "${MOVED}"
echo "isolate on PATH now: $(command -v isolate || echo none); at ${ISOLATE}: $([ -e "${ISOLATE}" ] && echo present || echo absent)"
refusal "3. isolate missing" none SECUREC_SANDBOX=isolate
refusal "3b. isolate missing, sandbox setting left at its default" none
restore

heading "4. isolate is installed but its control group is gone (isolate.service stopped)"
sudo systemctl stop isolate.service
echo "isolate.service: $(systemctl is-active isolate.service)"
refusal "4. isolate.service stopped" one-failed SECUREC_SANDBOX=isolate
restore

heading "5. isolate is installed but the memory controller is missing from its control group"
echo "-memory" | sudo tee "${CGROUP_ROOT}/cgroup.subtree_control" >/dev/null
echo "controllers for isolate's boxes now: $(cat "${CGROUP_ROOT}/cgroup.subtree_control")"
refusal "5. memory controller missing" one-failed SECUREC_SANDBOX=isolate
restore

heading "6. isolate is installed but the box directory cannot be written"
sudo mount -o remount,ro "${BOX_ROOT}"
echo "box directory: $(findmnt -n -o OPTIONS -M "${BOX_ROOT}" | cut -d, -f1)"
refusal "6. box directory read-only" one-failed SECUREC_SANDBOX=isolate
restore

heading "7. isolate is broken AND the development settings are present"
sudo systemctl stop isolate.service
refusal "7. isolate.service stopped, development runner asked for" none SECUREC_SANDBOX=dev-unsafe SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1
restore

# ----- afterwards: the host is as it was -------------------------------------------------------

heading "Afterwards: everything is restored and the full self-test passes"
restore
echo "isolate: $([ -x "${ISOLATE}" ] && echo present || echo ABSENT); isolate.service: $(systemctl is-active isolate.service); box directory: $(findmnt -n -o OPTIONS -M "${BOX_ROOT}" | cut -d, -f1); controllers: $(cat "$("${ISOLATE}" --print-cg-root)/cgroup.subtree_control")"
(cd "${WORKER_DIR}" && env -i PATH="${PATH}" SECUREC_ENV=test SECUREC_SANDBOX=isolate "SECUREC_FIRST_BOX_ID=${BOX_ID}" "SECUREC_ISOLATE_PATH=${ISOLATE}" "${PYTHON}" -m worker.selftest) > "${WORK}/selftest.log" 2>&1
selftest_status=$?
tail -n 3 "${WORK}/selftest.log" | sed 's/^/    | /'
restored_bad=0
[ "${selftest_status}" -eq 0 ] || { echo "FAIL: the self-test does not pass after the cases (exit status ${selftest_status})"; grep '^\[FAIL\]' "${WORK}/selftest.log" | sed 's/^/    | /'; restored_bad=1; }
record_case "afterwards: host restored, self-test passes" "${restored_bad}"

heading "RESULT"
printf '%s\n' "${RESULTS[@]}"
echo
if [ "${FAILED}" -eq 0 ]; then echo "OVERALL: Passed"; else echo "OVERALL: Failed"; fi
exit "${FAILED}"
