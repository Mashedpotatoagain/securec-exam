#!/usr/bin/env bash
# Is this worker host still set up the way setup-worker-host.sh left it?
#
#   scripts/sandbox/check-host-state.sh
#
# Run it after a reboot, after a kernel or system upgrade, and before an
# examination. It reads; it changes nothing and needs no root. It checks what
# the sandbox depends on and what a reboot or an upgrade could undo:
#
#   - isolate is installed setuid root, and accepts its configuration
#   - isolate.service is enabled and active, and has published its control group
#   - the memory controller is enabled for the boxes
#   - the box directory is a tmpfs, mounted by a unit that is enabled
#   - core dumps do not go to a helper program (kernel.core_pattern is not a pipe),
#     and apport is not enabled to put the pipe back
#   - hard-link and symbolic-link protection and the kernel-log restriction are on
#   - there is no swap
#
# Exit status 0 only if every line says "ok".

set -uo pipefail

ISOLATE="${SECUREC_ISOLATE_PATH:-/usr/local/bin/isolate}"
BOX_ROOT="/var/local/lib/isolate"
FAILED=0

[ "$(uname -s 2>/dev/null)" = "Linux" ] || { echo "check-host-state: this is not Linux. Nothing was checked." >&2; exit 2; }

check() {  # check "<what>" "<observed>" <0 if as it should be>
  if [ "$3" -eq 0 ]; then printf 'ok      %s: %s\n' "$1" "$2"; else printf 'WRONG   %s: %s\n' "$1" "$2"; FAILED=1; fi
}
is() { [ "$1" = "$2" ]; echo $?; }

echo "booted: $(uptime -s 2>/dev/null || echo unknown)   now: $(date '+%Y-%m-%d %H:%M:%S')   kernel: $(uname -r)"
echo

mode="$(stat -c '%U %a' "${ISOLATE}" 2>/dev/null || echo absent)"
check "isolate program (${ISOLATE})" "${mode}" "$(is "${mode}" "root 4755")"
version="$("${ISOLATE}" --version 2>/dev/null | head -n 1)"
check "isolate version" "${version:-none} [$(cat /opt/securec-worker/isolate.installed 2>/dev/null || echo 'no record of tag and commit')]" "$([ -n "${version}" ]; echo $?)"
"${ISOLATE}" --check-config >/dev/null 2>&1
check "isolate accepts its configuration" "isolate --check-config exit $?" "$("${ISOLATE}" --check-config >/dev/null 2>&1; echo $?)"

enabled="$(systemctl is-enabled isolate.service 2>/dev/null)"; active="$(systemctl is-active isolate.service 2>/dev/null)"
check "isolate.service" "${enabled:-unknown}, ${active:-unknown}" "$([ "${enabled}" = enabled ] && [ "${active}" = active ]; echo $?)"
root="$("${ISOLATE}" --print-cg-root 2>/dev/null)"
check "isolate's control group" "${root:-not published}" "$([ -n "${root}" ] && [ -d "${root}" ]; echo $?)"
controllers="$(cat "${root}/cgroup.subtree_control" 2>/dev/null)"
check "controllers enabled for boxes" "${controllers:-none}" "$(printf '%s\n' "${controllers}" | grep -qw memory; echo $?)"

unit="$(systemd-escape -p --suffix=mount "${BOX_ROOT}" 2>/dev/null || echo var-local-lib-isolate.mount)"
type="$(findmnt -n -o FSTYPE -M "${BOX_ROOT}" 2>/dev/null)"; options="$(findmnt -n -o OPTIONS -M "${BOX_ROOT}" 2>/dev/null)"
check "box directory (${BOX_ROOT})" "${type:-not a mount point} ${options}" "$(is "${type}" tmpfs)"
unit_enabled="$(systemctl is-enabled "${unit}" 2>/dev/null)"; unit_active="$(systemctl is-active "${unit}" 2>/dev/null)"
check "${unit}" "${unit_enabled:-unknown}, ${unit_active:-unknown}" "$([ "${unit_enabled}" = enabled ] && [ "${unit_active}" = active ]; echo $?)"

pattern="$(cat /proc/sys/kernel/core_pattern 2>/dev/null)"
check "kernel.core_pattern" "${pattern}" "$(case "${pattern}" in "|"*|"") echo 1 ;; *) echo 0 ;; esac)"
apport="$(systemctl is-enabled apport.service 2>/dev/null || true)"
check "apport.service" "${apport:-not installed}" "$([ "${apport}" != enabled ]; echo $?)"
for setting in fs.protected_hardlinks fs.protected_symlinks kernel.dmesg_restrict; do
  value="$(sysctl -n "${setting}" 2>/dev/null)"
  check "${setting}" "${value:-unreadable}" "$(is "${value}" 1)"
done
swap="$(swapon --noheadings 2>/dev/null | wc -l)"
check "swap areas in use" "${swap}" "$(is "${swap}" 0)"
cgroup="$(stat -fc %T /sys/fs/cgroup 2>/dev/null)"
check "/sys/fs/cgroup" "${cgroup}" "$(is "${cgroup}" cgroup2fs)"

echo
if [ "${FAILED}" -eq 0 ]; then echo "HOST STATE: as set up"; else echo "HOST STATE: NOT as set up. Run setup-worker-host.sh again, then the validation."; fi
exit "${FAILED}"
