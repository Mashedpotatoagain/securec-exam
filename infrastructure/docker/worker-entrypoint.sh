#!/bin/sh
# Worker container entry point.
#
#   run                 check the host, prepare control groups, start the worker (default)
#   selftest            the same preparation, then the sandbox probes; exits with their status
#   check-environment   the same preparation, then isolate's own check of the host (read-only)
#   host-suite [ARGS]   validation image only: the sandbox host suite
#                       (tests/test_isolate_host.py), with ARGS passed to pytest
#
# What it refuses, in every mode, and why
# ---------------------------------------
# These are properties of the worker HOST that a container cannot give itself
# and must not change (the settings are not per container: changing them from
# here would change the host). scripts/deploy/prepare-worker-host.sh sets them.
#   - kernel.core_pattern is a pipe: a program that crashes in the sandbox would
#     start the host's core-dump helper (apport, systemd-coredump) OUTSIDE the
#     sandbox, as root, on data the program controls. isolate's limit on core
#     files does not apply to a pipe.
#   - swap is on: the memory limit of a box does not cover swapped-out data.
#   - fs.protected_hardlinks is off: isolate relies on it when it changes the
#     owner of files in a box.
#   - the box directory is not a size-limited tmpfs owned by root, mode 0755:
#     on a disk a program could fill the host; a directory others can write
#     to invites symlink attacks on a setuid-root program.
#   - no cgroup v2, no private cgroup namespace, or a read-only cgroup tree.
#
# The container is not "privileged". docker-compose.worker.yml lists the eight
# capabilities and the two security options it is given, and why.
#
# Why this script prepares control groups itself
# ----------------------------------------------
# isolate runs in control-group mode (--cg). It needs one control group of its
# own (cg_root in isolate.conf) in which the memory controller is enabled for
# children, so that it can create a child group per box and set memory.max on
# it. On a normal host systemd delegates such a group to isolate.service and
# isolate-cg-keeper keeps it alive. A container has no systemd, and isolate's
# manual says that for containers "you are on your own".
#
# cgroup v2 refuses to enable a controller for the children of a group that
# still has member processes (the "no internal processes" rule; the write to
# cgroup.subtree_control fails with EBUSY). In a container with a private
# cgroup namespace this script, as process 1, is a member of the container's
# root group. So, in order:
#
#   1. move every process of the container's root group into  <root>/worker
#   2. enable the memory controller for the children of       <root>
#   3. enable it again for the children of                    <root>/isolate
#
# isolate then creates <root>/isolate/box-N for each box. The worker stays in
# <root>/worker for its whole life. This is the same sequence the Docker
# project's own "dind" script uses for nested control groups.
#
# After that the worker runs as the unprivileged "worker" user. isolate is
# setuid root and switches to a per-box UID for each program.
#
# A worker that refuses to start is not restarted for ever
# ---------------------------------------------------------
# The worker exits with status 2 when its configuration is unacceptable or its
# self-test fails. With a restart policy that would mean running the hostile
# probes again every half minute, for ever, on a host that has already failed
# them. Instead this script then stays alive doing nothing ("parked"): the
# container is up but unhealthy, its log says why, and the server sees no
# worker. Fix the cause and recreate the container. A worker that crashes
# (any other status) does end the container, and the restart policy applies.
#
# STATUS: docs/DEPLOYMENT_VALIDATION.md says where this script was run.
set -eu

CGROUP_FS=/sys/fs/cgroup
WORKER_CG="${CGROUP_FS}/worker"
ISOLATE_CG="${CGROUP_FS}/isolate"
ISOLATE_CONFIG=/usr/local/etc/isolate
BOX_ROOT=/var/local/lib/isolate
PID_FILE=/run/securec-worker.pid
REFUSED_FILE=/run/securec-worker.refused
REFUSED_STATUS=2
# Where the validation image keeps the worker's tests (worker.Dockerfile, target "validation").
SUITE_DIR=/opt/securec/services/execution-worker

fail() {
  echo "worker-entrypoint: $*" >&2
  exit 2
}

mode="${1:-run}"
[ "$#" -gt 0 ] && shift
case "${mode}" in
  run|selftest|check-environment|host-suite) ;;
  *)
    echo "usage: worker-entrypoint.sh [run|selftest|check-environment|host-suite [pytest arguments]]" >&2
    exit 64
    ;;
esac
rm -f "${PID_FILE}" "${REFUSED_FILE}"

[ "$(id -u)" = "0" ] \
  || fail "must start as root: it prepares control groups and then drops to the worker user itself"

# ----- the host --------------------------------------------------------------------

core_pattern="$(cat /proc/sys/kernel/core_pattern)"
case "${core_pattern}" in
  "|"*)
    fail "kernel.core_pattern on the worker host is a pipe (${core_pattern}): a crashing program would start a core-dump helper outside the sandbox. Run scripts/deploy/prepare-worker-host.sh on the host (it also disables apport, which sets the pipe again at boot)."
    ;;
esac
if [ -n "$(sed 1d /proc/swaps)" ]; then
  fail "swap is on on the worker host: a box's memory limit does not cover swapped-out data. Run scripts/deploy/prepare-worker-host.sh on the host (swapoff -a, and remove swap from /etc/fstab)."
fi
[ "$(cat /proc/sys/fs/protected_hardlinks)" = "1" ] \
  || fail "fs.protected_hardlinks is not 1 on the worker host; isolate relies on it. Run scripts/deploy/prepare-worker-host.sh on the host."

# ----- the box directory -------------------------------------------------------------

[ "$(findmnt -n -o FSTYPE -M "${BOX_ROOT}" 2> /dev/null)" = "tmpfs" ] \
  || fail "${BOX_ROOT} is not a tmpfs mount. Start the container with a size-limited tmpfs there (--tmpfs ${BOX_ROOT}:size=1g,exec,mode=0755), as the Compose file does: on the container's disk a program could fill the host."
[ "$(stat -c '%u %a' "${BOX_ROOT}")" = "0 755" ] \
  || fail "${BOX_ROOT} must belong to root with mode 0755 (mount it with mode=0755); it is $(stat -c 'owner %u, mode %a' "${BOX_ROOT}")"
findmnt -n -o OPTIONS -M "${BOX_ROOT}" | grep -q 'size=' \
  || fail "the tmpfs on ${BOX_ROOT} has no size limit"
if findmnt -n -o OPTIONS -M "${BOX_ROOT}" | tr ',' '\n' | grep -qx 'noexec'; then
  fail "the tmpfs on ${BOX_ROOT} is mounted noexec: compiled programs could not run (add 'exec' to its options)"
fi

# ----- control groups ----------------------------------------------------------------

[ -f "${CGROUP_FS}/cgroup.controllers" ] \
  || fail "cgroup v2 is not mounted at ${CGROUP_FS}; isolate 2 needs the unified hierarchy"
# With the host's cgroup namespace the paths below would be the HOST's root
# control group. Refuse instead of rearranging the host.
grep -qx '0::/' /proc/self/cgroup \
  || fail "this container does not have a private cgroup namespace at its root (start it with 'cgroup: private' / --cgroupns=private)"
[ -w "${CGROUP_FS}/cgroup.subtree_control" ] \
  || fail "${CGROUP_FS} is read-only: the container needs a writable cgroup tree (security_opt writable-cgroups=true, Docker Engine 28 or later, as the Compose file has it)"
grep -Eq "^cg_root[[:space:]]*=[[:space:]]*${ISOLATE_CG}[[:space:]]*\$" "${ISOLATE_CONFIG}" \
  || fail "cg_root in ${ISOLATE_CONFIG} is not ${ISOLATE_CG}"

mkdir -p "${WORKER_CG}" "${ISOLATE_CG}"

# 1. Empty the container's root group. A process that has already exited by
#    the time its number is written (the "cat" below is one) is not an error.
for pid in $(cat "${CGROUP_FS}/cgroup.procs"); do
  echo "${pid}" > "${WORKER_CG}/cgroup.procs" 2>/dev/null || true
done

# 2 and 3. The write is checked by reading the file back, not by the exit
#    status of echo, which shells report differently for a failed write.
enable_memory_for_children() {
  echo "+memory" > "$1/cgroup.subtree_control" 2>/dev/null || true
  grep -qw memory "$1/cgroup.subtree_control" \
    || fail "cannot enable the memory controller for the children of $1 (available there: $(cat "$1/cgroup.controllers"); member processes: $(tr '\n' ' ' < "$1/cgroup.procs"))"
  # cpuset matters only if isolate.conf pins boxes to CPUs. Not having it is not an error.
  echo "+cpuset" > "$1/cgroup.subtree_control" 2>/dev/null || true
}
enable_memory_for_children "${CGROUP_FS}"
enable_memory_for_children "${ISOLATE_CG}"

mkdir -p /run/isolate/locks

# isolate 2.3 and later can check their own configuration file.
/usr/local/bin/isolate --check-config > /dev/null \
  || fail "isolate rejected ${ISOLATE_CONFIG} (this image expects isolate 2.3 or later)"

export HOME=/home/worker

as_worker() {
  setpriv --reuid=worker --regid=worker --init-groups "$@"
}

case "${mode}" in
  selftest)
    exec setpriv --reuid=worker --regid=worker --init-groups python3 -m worker.selftest
    ;;
  check-environment)
    # Read-only: never give this program --execute from a container, it would change the host.
    exec /usr/local/bin/isolate-check-environment
    ;;
  host-suite)
    [ -f "${SUITE_DIR}/tests/test_isolate_host.py" ] \
      || fail "this is not the validation image: build it with --target validation (see worker.Dockerfile)"
    export SECUREC_REQUIRE_ISOLATE_HOST=1
    cd "${SUITE_DIR}"
    exec setpriv --reuid=worker --regid=worker --init-groups \
      python3 -m pytest tests/test_isolate_host.py -p no:cacheprovider "$@"
    ;;
esac

# ----- run: supervise the worker -------------------------------------------------------

as_worker python3 -m worker &
child=$!
echo "${child}" > "${PID_FILE}"
# "docker stop" reaches this shell; pass it on and let the worker finish its jobs.
trap 'kill -TERM "${child}" 2>/dev/null || true' TERM INT
status=0
wait "${child}" || status=$?
while kill -0 "${child}" 2>/dev/null; do
  status=0
  wait "${child}" || status=$?
done
rm -f "${PID_FILE}"

if [ "${status}" != "${REFUSED_STATUS}" ]; then
  exit "${status}"
fi

echo "refused" > "${REFUSED_FILE}"
echo "worker-entrypoint: the worker REFUSED to start (unacceptable configuration, or a failed self-test; see the lines above)." >&2
echo "worker-entrypoint: it is not restarted. This container stays up with no worker in it, and reports unhealthy." >&2
echo "worker-entrypoint: fix the cause, then recreate the container (docker compose ... up -d --force-recreate worker)." >&2
trap 'exit 2' TERM INT
while :; do
  sleep 3600 &
  wait $! || true
done
