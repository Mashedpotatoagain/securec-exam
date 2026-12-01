#!/usr/bin/env bash
# Small observations on the validation host that docs/SANDBOX_VALIDATION.md refers to.
# Each command is printed before its output. Nothing here changes the host.
set -u
run() { printf '\n$ %s\n' "$*"; "$@" 2>&1; echo "(exit status $?)"; }
T="$(mktemp -d)"
PY=/opt/securec-worker/venv/bin/python
W=/home/securec/src/services/execution-worker

echo "### 1. The self-test's network probe as first written (struct timeval without <sys/time.h>), compiled by this GCC under -std=c17"
cat > "${T}/timeval-without.c" <<'EOF'
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
int main(void){struct timeval t={1,0};return (int)t.tv_sec;}
EOF
sed 's|#include <sys/socket.h>|#include <sys/time.h>\n#include <sys/socket.h>|' "${T}/timeval-without.c" > "${T}/timeval-with.c"
run gcc -std=c17 -Wall -Wextra -fsyntax-only "${T}/timeval-without.c"
run gcc -std=c17 -Wall -Wextra -fsyntax-only "${T}/timeval-with.c"

echo
echo "### 2. With no sandbox at all, an unprivileged compiler is refused /etc/shadow but reads /etc/passwd"
printf '#include "/etc/shadow"\n' > "${T}/shadow.c"
printf '#include "/etc/passwd"\n' > "${T}/passwd.c"
run gcc -E "${T}/shadow.c"
run sh -c "gcc -E '${T}/passwd.c' 2>/dev/null | grep -c '^root:'"

echo
echo "### 3. Metadata directories of the worker left in /tmp after everything that ran since the reboot"
run sh -c "ls -d /tmp/securec-meta-* 2>/dev/null | wc -l"

echo
echo "### 4. A fork bomb held to 8 processes, run in box 884 until one run ends at the memory limit"
printf '\n$ %s - <<EOF ... EOF   (the program below)\n' "${PY}"
(cd "${W}" && "${PY}" - <<'EOF'
import sys
sys.path.insert(0, "tests")
import host_programs as programs
from worker.config import WorkerConfig
from worker.sandbox import base, create_sandbox

sandbox = create_sandbox(WorkerConfig(env="test", sandbox="isolate", first_box_id=884, concurrency=1))
limits = base.normalise_limits({"max_processes": 8, "cpu_time_ms": 3000, "wall_time_ms": 10000})
for attempt in range(1, 9):
    box = sandbox.open(0)
    try:
        assert box.compile(programs.FORK_BOMB, "c17", limits).ok
        run = box.run("", limits)
    finally:
        box.close()
    print(f"run {attempt}: {run.outcome} (cpu {run.cpu_time_ms} ms, wall {run.wall_time_ms} ms)")
    if run.outcome == base.RUN_MLE:
        break
EOF
)
echo "(exit status $?)"

sudo dmesg > "${T}/dmesg.txt"
last="$(grep -n 'oom_memcg=/isolate.slice/isolate.service/box-884' "${T}/dmesg.txt" | tail -n 1 | cut -d: -f1)"
if [ -n "${last}" ]; then
  first="$(awk -v n="${last}" 'NR < n && /invoked oom-killer/ { s = NR } END { print s }' "${T}/dmesg.txt")"
  printf '\n$ sudo dmesg   (the last out-of-memory report for box 884, lines %s to %s, without the stack trace and the page counters)\n' "${first}" "${last}"
  sed -n "${first},${last}p" "${T}/dmesg.txt" \
    | grep -E 'invoked oom-killer|memory: usage|swap: usage|Memory cgroup stats|\] (anon|file|kernel|kernel_stack|pagetables|shmem|slab_unreclaimable|slab) [0-9]+$|Tasks state|\[ +pid +\]|\] +608[0-9][0-9] |oom-kill:'
else
  echo "no out-of-memory report for box 884 in the kernel log: none of the runs above ended at the memory limit"
fi
rm -rf "${T}"
