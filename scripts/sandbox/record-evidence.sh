#!/usr/bin/env bash
# Run one command and keep everything it printed, together with what is needed
# to judge the result later: the command, the date, and the environment.
#
#   scripts/sandbox/record-evidence.sh OUTPUT-FILE COMMAND [ARGUMENT...]
#
# The output file starts with the command, the UTC date, the host, the kernel,
# the cgroup file-system type, the GCC version, and isolate's version with the
# tag and commit it was built from (or "not installed" for what is not there
# yet). Then comes the command's output, standard error included, exactly as
# printed, and its exit status. Nothing is filtered or tidied.
#
# The exit status of this script is the command's.

set -uo pipefail

[ "$#" -ge 2 ] || { echo "usage: record-evidence.sh OUTPUT-FILE COMMAND [ARGUMENT...]" >&2; exit 64; }
output="$1"
shift
mkdir -p "$(dirname "${output}")" || exit 2

first_line() { "$@" 2>/dev/null | head -n 1; }

{
  printf 'command: %s\n' "$*"
  printf 'date (UTC): %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'host: %s (user %s, uid %s)\n' "$(hostname 2>/dev/null)" "$(id -un)" "$(id -u)"
  printf 'system: %s\n' "$( (. /etc/os-release 2>/dev/null && printf '%s' "${PRETTY_NAME:-unknown}") || printf unknown)"
  printf 'kernel: %s\n' "$(uname -r)"
  printf 'cgroup: %s on /sys/fs/cgroup\n' "$(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo unknown)"
  printf 'gcc: %s\n' "$( { command -v gcc >/dev/null 2>&1 && first_line gcc --version; } || echo 'not installed')"
  printf 'isolate: %s\n' "$( { command -v isolate >/dev/null 2>&1 && first_line isolate --version; } || echo 'not installed')"
  printf 'isolate tag and commit: %s\n' "$(cat /opt/securec-worker/isolate.installed 2>/dev/null || echo 'no record (not installed by setup-worker-host.sh)')"
  printf -- '----- output -----\n'
} > "${output}"

"$@" 2>&1 | tee -a "${output}"
status="${PIPESTATUS[0]}"
printf -- '----- exit status: %s -----\n' "${status}" | tee -a "${output}"
exit "${status}"
