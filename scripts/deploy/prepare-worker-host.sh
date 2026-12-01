#!/bin/sh
# Prepare a dedicated Linux virtual machine to run the execution worker
# CONTAINER (infrastructure/deployment/docker-compose.worker.yml).
#
#   sudo sh scripts/deploy/prepare-worker-host.sh --check   report; change nothing; exit 1 if something is wrong
#   sudo sh scripts/deploy/prepare-worker-host.sh           set what is wrong, then report
#
# The worker container refuses to start on a host where these do not hold
# (infrastructure/docker/worker-entrypoint.sh says why for each). They are
# settings of the host's kernel, shared by every container on it, so the
# container cannot and must not set them for itself.
#
#   kernel.core_pattern = core     not a pipe to apport or systemd-coredump: a program that
#                                  crashes in the sandbox must not start a helper outside it
#   apport.service disabled        on Ubuntu it sets the pipe again at every boot
#   swap off, also in /etc/fstab   a box's memory limit does not cover swapped-out data
#   fs.protected_hardlinks = 1     isolate relies on it
#   fs.protected_symlinks = 1
#   kernel.dmesg_restrict = 1      the kernel log is not for student programs
#   cgroup v2                      checked only: isolate 2 needs the unified hierarchy
#
# What it changes: /etc/sysctl.d/60-securec-worker-container.conf; the state of
# apport.service; swap (swapoff -a) and the swap lines of /etc/fstab, whose
# original is kept as /etc/fstab.before-securec-worker. Nothing else. Docker is
# installed separately (scripts/deploy/install-docker.sh).
#
# These are the same settings scripts/sandbox/setup-worker-host.sh makes for a
# host that runs the worker without a container.
#
# STATUS: docs/DEPLOYMENT_VALIDATION.md says where this script was run.
set -eu

CHECK_ONLY=0
case "${1:-}" in
  --check) CHECK_ONLY=1 ;;
  "") ;;
  *) echo "usage: prepare-worker-host.sh [--check]" >&2; exit 64 ;;
esac

SYSCTL_FILE=/etc/sysctl.d/60-securec-worker-container.conf
PROBLEMS=0

[ "$(uname -s)" = "Linux" ] || { echo "prepare-worker-host: this is for a Linux host" >&2; exit 1; }
if [ "${CHECK_ONLY}" = "0" ] && [ "$(id -u)" != "0" ]; then
  echo "prepare-worker-host: run this with sudo (or with --check to look only)" >&2
  exit 1
fi

if [ "${CHECK_ONLY}" = "0" ]; then
  cat > "${SYSCTL_FILE}" <<'EOF'
# Written by scripts/deploy/prepare-worker-host.sh for the SecureC Exam execution worker container.
kernel.core_pattern = core
fs.protected_hardlinks = 1
fs.protected_symlinks = 1
kernel.dmesg_restrict = 1
EOF
  if command -v systemctl > /dev/null 2>&1 && systemctl list-unit-files apport.service 2> /dev/null | grep -q '^apport\.service'; then
    systemctl disable --now apport.service > /dev/null 2>&1 || true
  fi
  sysctl --quiet --load "${SYSCTL_FILE}"
  if [ -n "$(sed 1d /proc/swaps)" ] || grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab 2> /dev/null; then
    swapoff -a
    if grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab 2> /dev/null; then
      [ -e /etc/fstab.before-securec-worker ] || cp -p /etc/fstab /etc/fstab.before-securec-worker
      sed -i -E 's/^([^#].*[[:space:]]swap[[:space:]].*)$/# disabled for the SecureC Exam worker: \1/' /etc/fstab
    fi
  fi
fi

report() {
  # report <ok|bad> <text>
  if [ "$1" = "ok" ]; then
    echo "  ok       $2"
  else
    echo "  NOT OK   $2"
    PROBLEMS=$((PROBLEMS + 1))
  fi
}

echo "worker host: $(uname -n), kernel $(uname -r)"
core_pattern="$(cat /proc/sys/kernel/core_pattern)"
case "${core_pattern}" in
  "|"*) report bad "kernel.core_pattern is a pipe: ${core_pattern}" ;;
  *) report ok "kernel.core_pattern is not a pipe (${core_pattern})" ;;
esac
if command -v systemctl > /dev/null 2>&1 && systemctl is-enabled --quiet apport.service 2> /dev/null; then
  report bad "apport.service is enabled and will set kernel.core_pattern to a pipe at boot"
else
  report ok "apport.service is not enabled"
fi
if [ -n "$(sed 1d /proc/swaps)" ]; then report bad "swap is on: $(sed 1d /proc/swaps | awk '{print $1}' | tr '\n' ' ')"; else report ok "swap is off"; fi
if grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab 2> /dev/null; then report bad "/etc/fstab still turns swap on at boot"; else report ok "/etc/fstab has no swap"; fi
for setting in fs/protected_hardlinks fs/protected_symlinks kernel/dmesg_restrict; do
  value="$(cat "/proc/sys/${setting}")"
  name="$(echo "${setting}" | tr '/' '.')"
  if [ "${value}" = "1" ]; then report ok "${name} = 1"; else report bad "${name} = ${value}"; fi
done
if [ -f /sys/fs/cgroup/cgroup.controllers ]; then
  if grep -qw memory /sys/fs/cgroup/cgroup.controllers; then report ok "cgroup v2 with the memory controller"; else report bad "cgroup v2 without the memory controller"; fi
else
  report bad "cgroup v2 is not mounted at /sys/fs/cgroup (isolate 2 cannot work; boot with systemd.unified_cgroup_hierarchy=1)"
fi

if [ "${PROBLEMS}" = "0" ]; then
  echo "the host meets the worker container's requirements"
  exit 0
fi
echo "${PROBLEMS} requirement(s) not met"
exit 1
