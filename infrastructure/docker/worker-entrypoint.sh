#!/bin/sh
# Worker container entry point.
#
#   run        prepare control groups, then start the worker (default)
#   selftest   prepare control groups, run the sandbox probes, and exit with their status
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
# STATUS: not executed during development (no Linux host was available). The
# previous version of this script started isolate-cg-keeper instead; reading
# isolate's source showed that it cannot work in a container (see isolate.conf).
set -eu

CGROUP_FS=/sys/fs/cgroup
WORKER_CG="${CGROUP_FS}/worker"
ISOLATE_CG="${CGROUP_FS}/isolate"
ISOLATE_CONFIG=/usr/local/etc/isolate

fail() {
  echo "worker-entrypoint: $*" >&2
  exit 2
}

mode="${1:-run}"
case "${mode}" in
  run|selftest) ;;
  *)
    echo "usage: worker-entrypoint.sh [run|selftest]" >&2
    exit 64
    ;;
esac

[ "$(id -u)" = "0" ] \
  || fail "must start as root: it prepares control groups and then drops to the worker user itself"
[ -f "${CGROUP_FS}/cgroup.controllers" ] \
  || fail "cgroup v2 is not mounted at ${CGROUP_FS}; isolate 2 needs the unified hierarchy"
# With the host's cgroup namespace the paths below would be the HOST's root
# control group. Refuse instead of rearranging the host.
grep -qx '0::/' /proc/self/cgroup \
  || fail "this container does not have a private cgroup namespace at its root (start it with 'cgroup: private' / --cgroupns=private)"
[ -w "${CGROUP_FS}/cgroup.subtree_control" ] \
  || fail "${CGROUP_FS} is read-only; the container must be privileged"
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

mkdir -p /run/isolate/locks /var/local/lib/isolate

# isolate 2.3 and later can check their own configuration file.
/usr/local/bin/isolate --check-config > /dev/null \
  || fail "isolate rejected ${ISOLATE_CONFIG} (this image expects isolate 2.3 or later)"

export HOME=/home/worker
case "${mode}" in
  selftest)
    exec setpriv --reuid=worker --regid=worker --init-groups python3 -m worker.selftest
    ;;
  run)
    exec setpriv --reuid=worker --regid=worker --init-groups python3 -m worker
    ;;
esac
