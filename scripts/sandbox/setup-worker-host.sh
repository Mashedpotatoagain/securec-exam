#!/usr/bin/env bash
# Prepare a fresh Ubuntu LTS virtual machine to run and validate the SecureC
# Exam execution worker with the isolate sandbox.
#
#   sudo scripts/sandbox/setup-worker-host.sh --plan     print what would change, change nothing
#   sudo scripts/sandbox/setup-worker-host.sh            print the plan, ask, then do it
#   sudo scripts/sandbox/setup-worker-host.sh --yes      do it without asking
#
# Options:
#   --plan               print the plan and the state of this machine, then stop
#   --yes                do not ask for confirmation
#   --keep-swap          leave swap as it is (isolate's manual recommends none)
#   --tmpfs-size=SIZE    size of the memory-backed directory for boxes (default 1g)
#   --venv=DIR           Python environment for the worker (default /opt/securec-worker/venv)
#   --any-os             go on although this is not Ubuntu 24.04 or 26.04 on x86-64
#
# It can be run again: every step looks at what is there and does only what is
# missing. Run it from a copy of the repository on the worker host.
#
# STATUS: run on 2026-11-26 on one host, a fresh Ubuntu 24.04.5 cloud image in a
# KVM guest (kernel 6.8): a first run, a second run that changed nothing, a run
# that repaired a host on which apport had been switched back on, and a reboot.
# See docs/SANDBOX_VALIDATION.md. Not run on Ubuntu 26.04, on a machine with
# swap, or on any other distribution: the swap step and --any-os have never
# executed. Read the plan it prints before answering yes.
#
# What it follows: isolate's own README and manual page (INSTALLATION) at the
# pinned tag, read on 2026-11-26. docs/SANDBOX_VALIDATION.md quotes them.

set -euo pipefail

# ----- what is installed ------------------------------------------------------------

# The same release and commit as infrastructure/docker/worker.Dockerfile. The
# result is a setuid-root program and the boundary around student code, so a
# tag that has moved must stop this script, not change what is installed.
ISOLATE_REPOSITORY="https://github.com/ioi/isolate.git"
ISOLATE_TAG="v2.7"
ISOLATE_VERSION="2.7"
ISOLATE_COMMIT="8f185bb37f3f23e29b33b0c7727c91c13429abe3"

PREFIX_DIR="/opt/securec-worker"            # not under /usr: every sandboxed program can read /usr
SOURCE_DIR="${PREFIX_DIR}/src/isolate-${ISOLATE_TAG}"
STAMP_FILE="${PREFIX_DIR}/isolate.installed"
VENV_DIR="${PREFIX_DIR}/venv"
ISOLATE_BIN="/usr/local/bin/isolate"
ISOLATE_CONFIG="/usr/local/etc/isolate"
BOX_ROOT="/var/local/lib/isolate"
TMPFS_SIZE="1g"
SYSCTL_FILE="/etc/sysctl.d/60-securec-worker.conf"
FIRST_UID=60000
NUM_BOXES=1000
PYTEST_VERSION="9.2.0"                      # the version in services/backend/requirements-dev.txt

APT_PACKAGES=(gcc libc6-dev make git ca-certificates pkg-config libcap-dev libseccomp-dev libsystemd-dev
              python3 python3-venv util-linux)

PLAN_ONLY=0
ASSUME_YES=0
KEEP_SWAP=0
ANY_OS=0
for argument in "$@"; do
  case "${argument}" in
    --plan) PLAN_ONLY=1 ;;
    --yes) ASSUME_YES=1 ;;
    --keep-swap) KEEP_SWAP=1 ;;
    --any-os) ANY_OS=1 ;;
    --tmpfs-size=*) TMPFS_SIZE="${argument#*=}" ;;
    --venv=*) VENV_DIR="${argument#*=}" ;;
    -h|--help) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: ${argument} (see --help)" >&2; exit 64 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOSITORY="$(cd "${SCRIPT_DIR}/../.." && pwd)"
REQUIREMENTS="${REPOSITORY}/services/execution-worker/requirements.txt"

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
die()  { printf 'setup-worker-host: %s\n' "$*" >&2; exit 2; }

# ----- the configuration files this script writes --------------------------------------

isolate_config() {
  cat <<EOF
# isolate configuration for the SecureC Exam worker HOST.
# Written by scripts/sandbox/setup-worker-host.sh; edit that script, not this file.
#
# Boxes and box users are the same as in infrastructure/docker/isolate.conf (the
# worker container). The one difference is cg_root. On a host with systemd,
# isolate's own service (isolate.service, started below) is given a control
# group by systemd and writes its path to the file named here; that is the
# arrangement isolate's manual describes. The container has no systemd and names
# an explicit path instead.

box_root = ${BOX_ROOT}
lock_root = /run/isolate/locks
cg_root = auto:/run/isolate/cgroup

# Each box runs under its own unprivileged UID and GID: first_uid + box id.
first_uid = ${FIRST_UID}
first_gid = ${FIRST_UID}
num_boxes = ${NUM_BOXES}
EOF
}

sysctl_config() {
  cat <<'EOF'
# Written by scripts/sandbox/setup-worker-host.sh for the SecureC Exam execution worker.

# A program that crashes inside the sandbox must not start a core-dump helper
# outside it, running as root on data the program controls. A core_pattern that
# is a pipe does exactly that, and the sandbox's core-size limit does not stop it
# (isolate(1), INSTALLATION; isolate-check-environment, "core file pattern").
kernel.core_pattern = core

# isolate relies on this: without it the user who runs isolate could make it
# change the owner of unrelated files (isolate(1), INSTALLATION).
fs.protected_hardlinks = 1
fs.protected_symlinks = 1

# /dev is visible inside a box. The kernel log is not for student programs.
kernel.dmesg_restrict = 1
EOF
}

mount_unit() {
  cat <<EOF
# Written by scripts/sandbox/setup-worker-host.sh for the SecureC Exam execution worker.
#
# isolate limits the size of each file a program writes, not how many files.
# On a memory-backed file system every page a program writes is charged to the
# program's own control group, so its files count against its memory limit, and
# all boxes together cannot exceed the size below or touch the disk.
[Unit]
Description=Size-limited, memory-backed directory for isolate boxes (SecureC Exam worker)
Before=isolate.service

[Mount]
What=tmpfs
Where=${BOX_ROOT}
Type=tmpfs
Options=size=${TMPFS_SIZE},mode=0755,nosuid,nodev

[Install]
WantedBy=local-fs.target
EOF
}

# ----- what this machine is --------------------------------------------------------------

PROBLEMS=()
problem() { PROBLEMS+=("$*"); }

os_id="unknown"; os_version="unknown"
if [ -r /etc/os-release ]; then
  os_id="$(. /etc/os-release && printf '%s' "${ID:-unknown}")"
  os_version="$(. /etc/os-release && printf '%s' "${VERSION_ID:-unknown}")"
fi
machine="$(uname -m 2>/dev/null || echo unknown)"
kernel="$(uname -r 2>/dev/null || echo unknown)"
kernel_name="$(uname -s 2>/dev/null || echo unknown)"

if [ "${kernel_name}" != "Linux" ]; then
  problem "this is ${kernel_name}, not Linux: isolate needs a Linux kernel"
else
  [ "$(id -u)" = "0" ] || problem "must be run as root (sudo): it installs packages and a setuid-root program"
  if [ "${ANY_OS}" = "0" ]; then
    { [ "${os_id}" = "ubuntu" ] && { [ "${os_version}" = "24.04" ] || [ "${os_version}" = "26.04" ]; }; } \
      || problem "this is ${os_id} ${os_version}; the script is written for Ubuntu 24.04 or 26.04 LTS (--any-os to go on regardless)"
    [ "${machine}" = "x86_64" ] || problem "this is ${machine}; only x86-64 was considered (--any-os to go on regardless)"
  fi
  cgroup_type="$(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo none)"
  [ "${cgroup_type}" = "cgroup2fs" ] \
    || problem "/sys/fs/cgroup is '${cgroup_type}', not cgroup2fs: isolate 2 needs cgroup v2 alone (no v1, no hybrid)"
  [ -d /run/systemd/system ] \
    || problem "systemd is not running: this script sets isolate up the way its manual describes for systemd hosts"
  kernel_major="${kernel%%.*}"; kernel_rest="${kernel#*.}"; kernel_minor="${kernel_rest%%.*}"
  case "${kernel_major}${kernel_minor}" in *[!0-9]*|"") kernel_major=0; kernel_minor=0 ;; esac
  if [ "${kernel_major}" -lt 5 ] || { [ "${kernel_major}" -eq 5 ] && [ "${kernel_minor}" -lt 19 ]; }; then
    problem "kernel ${kernel} is older than 5.19, which isolate needs to report memory use (isolate(1), INSTALLATION)"
  fi
  [ -r "${REQUIREMENTS}" ] || problem "cannot read ${REQUIREMENTS}: run this script from a copy of the repository"
  case "${REPOSITORY}/" in
    /usr/*|/bin/*|/lib/*|/lib64/*) problem "the repository is at ${REPOSITORY}: sandboxed programs can read everything under /usr, /bin and /lib; put it elsewhere" ;;
  esac
  taken="$(getent passwd 2>/dev/null | awk -F: -v first="${FIRST_UID}" -v count="${NUM_BOXES}" '$3 >= first && $3 < first + count {print $1 "(" $3 ")"}' | tr '\n' ' ' || true)"
  [ -z "${taken}" ] || problem "user accounts already exist in the range reserved for boxes (${FIRST_UID}-$((FIRST_UID + NUM_BOXES - 1))): ${taken}"
fi

# ----- the plan ----------------------------------------------------------------------------

print_plan() {
  local missing=() package
  if command -v dpkg-query >/dev/null 2>&1; then
    for package in "${APT_PACKAGES[@]}"; do
      dpkg-query -W -f='${Status}' "${package}" 2>/dev/null | grep -q "install ok installed" || missing+=("${package}")
    done
  else
    missing=("${APT_PACKAGES[@]}")
  fi

  say "SecureC Exam: preparing this machine as an execution-worker host"
  say ""
  say "This machine: ${os_id} ${os_version}, ${machine}, kernel ${kernel}"
  say "Repository:   ${REPOSITORY}"
  say ""
  say "What will be changed (each step is skipped if it is already done):"
  say ""
  say " 1. Packages, with apt-get install --no-install-recommends:"
  say "      wanted:  ${APT_PACKAGES[*]}"
  say "      missing: ${missing[*]:-none}"
  say " 2. isolate ${ISOLATE_VERSION}, built from source:"
  say "      git clone --depth 1 --branch ${ISOLATE_TAG} ${ISOLATE_REPOSITORY} ${SOURCE_DIR}"
  say "      refused unless the tag is commit ${ISOLATE_COMMIT}"
  say "      make isolate isolate-cg-keeper ; make install, which installs"
  say "        ${ISOLATE_BIN}                        (owner root, mode 4755: setuid root, as isolate requires)"
  say "        /usr/local/bin/isolate-check-environment      (the official environment check)"
  say "        /usr/local/sbin/isolate-cg-keeper"
  say "        /usr/local/lib/systemd/system/isolate.service and isolate.slice"
  say " 3. ${ISOLATE_CONFIG} (replaces the default that make install writes; a different existing file is kept as .bak):"
  isolate_config | sed 's/^/        | /'
  say " 4. /etc/systemd/system/$(mount_unit_name): a tmpfs of ${TMPFS_SIZE} on ${BOX_ROOT}, enabled and mounted"
  say " 5. isolate.service enabled and started (systemd gives it a control group; isolate creates one per box inside)"
  say " 6. ${SYSCTL_FILE}, applied now and at every boot:"
  sysctl_config | grep -v '^#' | grep -v '^$' | sed 's/^/        | /'
  say "    and apport.service disabled if it is installed (it sets core_pattern back to a pipe at boot)"
  if [ "${KEEP_SWAP}" = "1" ]; then
    say " 7. Swap: left as it is (--keep-swap). isolate's manual recommends turning it off."
  else
    say " 7. Swap turned off now (swapoff -a) and its lines in /etc/fstab commented out; the original is kept as"
    say "    /etc/fstab.before-securec-worker. isolate's manual: memory limits do not cover swapped-out data."
  fi
  say " 8. A Python environment in ${VENV_DIR} with ${REQUIREMENTS#"${REPOSITORY}"/} and pytest ${PYTEST_VERSION}"
  say ""
  say "What is NOT changed: no firewall rule, no user account, no SSH setting, no worker service, no"
  say "address-space-randomisation or CPU setting, nothing in the repository. The worker is not started."
  say "The firewall around this machine is yours to set: see docs/SANDBOX_VALIDATION.md, section 2."
}

mount_unit_name() {
  if command -v systemd-escape >/dev/null 2>&1; then
    systemd-escape -p --suffix=mount "${BOX_ROOT}"
  else
    printf '%s\n' "var-local-lib-isolate.mount"
  fi
}

print_plan

if [ "${#PROBLEMS[@]}" -gt 0 ]; then
  say ""
  say "This machine cannot be set up as it is:"
  for item in "${PROBLEMS[@]}"; do say "  - ${item}"; done
  say ""
  say "Nothing was changed."
  exit 2
fi
if [ "${PLAN_ONLY}" = "1" ]; then
  say ""
  say "--plan: nothing was changed."
  exit 0
fi
if [ "${ASSUME_YES}" = "0" ]; then
  [ -t 0 ] || die "not asking on a non-interactive input; use --yes after reading the plan"
  printf '\nMake these changes? Type yes to go on: '
  read -r answer
  [ "${answer}" = "yes" ] || { say "Nothing was changed."; exit 1; }
fi

# ----- 1. packages ---------------------------------------------------------------------------

step "1. packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends "${APT_PACKAGES[@]}"

# ----- 2. isolate -------------------------------------------------------------------------------

step "2. isolate ${ISOLATE_VERSION}"
installed_line="$("${ISOLATE_BIN}" --version 2>/dev/null | head -n 1 || true)"
if [ "${installed_line}" = "The process isolator ${ISOLATE_VERSION}" ] \
   && [ "$(cat "${STAMP_FILE}" 2>/dev/null || true)" = "${ISOLATE_TAG} ${ISOLATE_COMMIT}" ]; then
  say "already installed: ${installed_line} (${ISOLATE_COMMIT})"
else
  mkdir -p "${PREFIX_DIR}/src"
  if [ -d "${SOURCE_DIR}/.git" ] && [ "$(git -C "${SOURCE_DIR}" rev-parse HEAD 2>/dev/null || true)" = "${ISOLATE_COMMIT}" ]; then
    say "using the source already in ${SOURCE_DIR}"
  else
    rm -rf "${SOURCE_DIR}"
    git clone --depth 1 --branch "${ISOLATE_TAG}" "${ISOLATE_REPOSITORY}" "${SOURCE_DIR}"
  fi
  actual="$(git -C "${SOURCE_DIR}" rev-parse HEAD)"
  [ "${actual}" = "${ISOLATE_COMMIT}" ] \
    || die "isolate ${ISOLATE_TAG} is at commit ${actual}, expected ${ISOLATE_COMMIT}. Nothing was installed. Find out why the tag moved before changing the pin."
  make -C "${SOURCE_DIR}" isolate isolate-cg-keeper
  if [ -f "${ISOLATE_CONFIG}" ] && ! isolate_config | cmp -s - "${ISOLATE_CONFIG}"; then
    cp -p "${ISOLATE_CONFIG}" "${ISOLATE_CONFIG}.bak"   # make install overwrites it
  fi
  make -C "${SOURCE_DIR}" install
  printf '%s %s\n' "${ISOLATE_TAG}" "${ISOLATE_COMMIT}" > "${STAMP_FILE}"
fi
[ "$(stat -c '%U %a' "${ISOLATE_BIN}")" = "root 4755" ] || die "${ISOLATE_BIN} is not owned by root with mode 4755"

# ----- 3. isolate's configuration ------------------------------------------------------------------

step "3. ${ISOLATE_CONFIG}"
if isolate_config | cmp -s - "${ISOLATE_CONFIG}"; then
  say "already as wanted"
else
  isolate_config > "${ISOLATE_CONFIG}.new"
  chown root:root "${ISOLATE_CONFIG}.new"
  chmod 0644 "${ISOLATE_CONFIG}.new"
  mv "${ISOLATE_CONFIG}.new" "${ISOLATE_CONFIG}"
  say "written"
fi
"${ISOLATE_BIN}" --check-config || die "isolate rejected ${ISOLATE_CONFIG}"

# ----- 4. a memory-backed, size-limited directory for boxes ------------------------------------------

step "4. tmpfs on ${BOX_ROOT}"
unit_name="$(mount_unit_name)"
unit_file="/etc/systemd/system/${unit_name}"
mkdir -p "${BOX_ROOT}"
if mount_unit | cmp -s - "${unit_file}" 2>/dev/null; then
  say "unit already as wanted"
else
  # Either the first run, or the size changed. Boxes that exist would be hidden under the new mount
  # (first run) or lost with the old one (changed size), so stop if there are any.
  [ -z "$(ls -A "${BOX_ROOT}" 2>/dev/null)" ] \
    || die "${BOX_ROOT} is not empty; stop the worker and remove its boxes first (isolate --cg --box-id=N --cleanup)"
  if mountpoint -q "${BOX_ROOT}"; then
    systemctl stop "${unit_name}" 2>/dev/null || umount "${BOX_ROOT}"
  fi
  mount_unit > "${unit_file}"
  chmod 0644 "${unit_file}"
  say "unit written: ${unit_file}"
fi
systemctl daemon-reload
systemctl enable --now "${unit_name}"
mountpoint -q "${BOX_ROOT}" || die "${BOX_ROOT} is not a mount point after starting ${unit_name}"
[ "$(findmnt -n -o FSTYPE -M "${BOX_ROOT}")" = "tmpfs" ] || die "${BOX_ROOT} is not a tmpfs after starting ${unit_name}"

# ----- 5. isolate's control group ------------------------------------------------------------------------

step "5. isolate.service"
systemctl enable --now isolate.service
for _ in 1 2 3 4 5 6 7 8 9 10; do
  [ -s /run/isolate/cgroup ] && break
  sleep 0.5
done
[ -s /run/isolate/cgroup ] || die "isolate.service did not publish its control group in /run/isolate/cgroup (journalctl -u isolate.service)"
cgroup_root="$(head -n 1 /run/isolate/cgroup)"
grep -qw memory "${cgroup_root}/cgroup.subtree_control" \
  || die "the memory controller is not enabled for the children of ${cgroup_root}"
say "control group: ${cgroup_root}"

# ----- 6. kernel settings --------------------------------------------------------------------------------

step "6. kernel settings"
if sysctl_config | cmp -s - "${SYSCTL_FILE}" 2>/dev/null; then
  say "${SYSCTL_FILE} already as wanted"
else
  sysctl_config > "${SYSCTL_FILE}"
  chmod 0644 "${SYSCTL_FILE}"
  say "${SYSCTL_FILE} written"
fi
if systemctl list-unit-files apport.service 2>/dev/null | grep -q '^apport\.service'; then
  if systemctl is-enabled --quiet apport.service 2>/dev/null || systemctl is-active --quiet apport.service 2>/dev/null; then
    systemctl disable --now apport.service
    say "apport.service disabled"
  else
    say "apport.service already disabled"
  fi
fi
sysctl --quiet --load "${SYSCTL_FILE}"
case "$(cat /proc/sys/kernel/core_pattern)" in
  "|"*) die "kernel.core_pattern is still a pipe: $(cat /proc/sys/kernel/core_pattern). Something else sets it; find it before going on." ;;
esac

# ----- 7. swap ------------------------------------------------------------------------------------------------

step "7. swap"
if [ "${KEEP_SWAP}" = "1" ]; then
  say "left as it is (--keep-swap)"
elif [ -z "$(swapon --noheadings 2>/dev/null)" ] && ! grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab 2>/dev/null; then
  say "no swap is configured"
else
  swapoff -a
  if grep -Eq '^[^#].*[[:space:]]swap[[:space:]]' /etc/fstab; then
    [ -e /etc/fstab.before-securec-worker ] || cp -p /etc/fstab /etc/fstab.before-securec-worker
    sed -i -E 's/^([^#].*[[:space:]]swap[[:space:]].*)$/# disabled for the SecureC Exam worker: \1/' /etc/fstab
    say "swap lines in /etc/fstab commented out (original: /etc/fstab.before-securec-worker)"
  fi
  say "swap is off"
fi

# ----- 8. the worker's Python environment -------------------------------------------------------------------------

step "8. Python environment in ${VENV_DIR}"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || die "python3 is $(python3 --version 2>&1); the worker needs 3.11 or later"
[ -x "${VENV_DIR}/bin/python" ] || python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/python" -m pip install --disable-pip-version-check --quiet -r "${REQUIREMENTS}" "pytest==${PYTEST_VERSION}"
say "$("${VENV_DIR}/bin/python" --version), $("${VENV_DIR}/bin/python" -m pytest --version 2>&1 | head -n 1)"

# ----- done -----------------------------------------------------------------------------------------------------------

step "done"
say "$("${ISOLATE_BIN}" --version | head -n 1), $(gcc --version | head -n 1)"
say "Nothing has been validated yet. As the ordinary user who will run the worker (not root):"
say "    bash ${REPOSITORY}/scripts/sandbox/run-sandbox-validation.sh"
say "After any reboot or upgrade:  bash ${REPOSITORY}/scripts/sandbox/check-host-state.sh"
