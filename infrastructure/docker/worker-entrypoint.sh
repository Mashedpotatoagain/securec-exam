#!/bin/sh
# Worker container entry point.
#
#   run        start the control-group keeper, then the worker (default)
#   selftest   start the keeper, run the sandbox probes, and exit with their status
#
# The keeper needs root to delegate a control-group subtree to isolate. The
# worker itself then runs as the unprivileged "worker" user; isolate is setuid
# root and switches to a per-box UID for each program.
#
# STATUS: not executed during development. See the note in worker.Dockerfile.
set -eu

mkdir -p /run/isolate/locks /var/local/lib/isolate
/usr/local/sbin/isolate-cg-keeper &
KEEPER_PID=$!

# Wait for the keeper to publish the control-group path.
i=0
while [ ! -s /run/isolate/cgroup ] && [ "$i" -lt 50 ]; do
  i=$((i + 1))
  sleep 0.1
done
if [ ! -s /run/isolate/cgroup ]; then
  echo "isolate-cg-keeper did not create a control group. Is the container privileged with cgroup v2?" >&2
  kill "$KEEPER_PID" 2>/dev/null || true
  exit 2
fi

case "${1:-run}" in
  selftest)
    exec setpriv --reuid=worker --regid=worker --init-groups python3 -m worker.selftest
    ;;
  run)
    exec setpriv --reuid=worker --regid=worker --init-groups python3 -m worker
    ;;
  *)
    echo "usage: worker-entrypoint.sh [run|selftest]" >&2
    exit 64
    ;;
esac
