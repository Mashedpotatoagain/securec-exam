# Sandbox Validation

How to validate the execution sandbox on a real Linux host, and what has and has
not been done so far. Written 2026-11-26 for release 0.1.0.

**The sandbox has never run.** Nothing in this document reports a result from
`isolate`. The results table in [section 7](#7-validation-items) says "Not run"
in every row, and stays that way until someone runs the commands below on a
Linux host and copies the results in.

Status words used in this document, and only these: Not implemented /
Implemented but untested / Tested using mocks or simulation / Tested in
development / Tested in production-like deployment / Validated on physical
hardware / Blocked by external requirements / Failed / Passed.

Paths that begin with `worker/` or `tests/` are inside
`services/execution-worker`. (The repository root has a `tests` directory of its
own; it is not meant.)

## Contents

1. [Current status](#1-current-status)
2. [What the worker host needs](#2-what-the-worker-host-needs)
3. [Creating the virtual machine](#3-creating-the-virtual-machine)
4. [Setting the host up](#4-setting-the-host-up)
5. [How isolate is installed, and what upstream says](#5-how-isolate-is-installed-and-what-upstream-says)
6. [Recording the versions](#6-recording-the-versions)
7. [Validation items](#7-validation-items)
8. [Fail-closed behaviour](#8-fail-closed-behaviour)
9. [What this validation does not show](#9-what-this-validation-does-not-show)
10. [What reading isolate's source changed](#10-what-reading-isolates-source-changed)
11. [What was checked online, and what was not](#11-what-was-checked-online-and-what-was-not)

## 1. Current status

Student C programs are compiled and run by `services/execution-worker`. In
production that must happen inside `isolate` (ioi/isolate, cgroup v2 mode) on a
dedicated Linux virtual machine. The development machine is Windows 11 with no
Linux host, no WSL and no Docker, so none of it could be run.

| Part | Status | What that rests on |
| --- | --- | --- |
| A Linux host to run any of this | Blocked by external requirements | None exists. Creating one is the project owner's decision (section 3) |
| `worker/sandbox/isolate.py` against real `isolate` | Implemented but untested | Never executed. Its options and metadata keys were checked by reading isolate 2.7's manual page and source |
| How a run or compile is judged from isolate's report; box creation, removal and recovery; stopping isolate | Tested using mocks or simulation | `tests/test_isolate_unit.py`, `tests/test_units.py`: isolate replaced by a stand-in, metadata written by hand from the source. Run on Windows |
| The break-out self-test (`worker/selftest.py`) inside isolate | Implemented but untested | Never executed against isolate |
| The self-test's and the host suite's C programs compile for Linux | Tested in development | `tests/test_host_programs.py`: cross-compiled on Windows with `zig cc` (clang) against glibc 2.36 and 2.39 headers. Not compiled with GCC, not run |
| Student-style programs give their expected output | Tested in development | Same file, with the development runner (no isolation) on Windows |
| The worker refuses to start, or reports itself not accepted, when it cannot isolate | Tested in development for the entry point, configuration and factory; Tested using mocks or simulation for a failing self-test | `tests/test_fail_closed.py` (section 8) |
| Host test suite `tests/test_isolate_host.py` (items 5 to 15) | Implemented but untested | 46 tests, all skipped on Windows with the reason printed |
| `scripts/sandbox/setup-worker-host.sh` | Implemented but untested | Shell syntax checked; `--plan` and `--help` run under Git Bash, where it stops at "not Linux". No installation step has run |
| `scripts/sandbox/run-sandbox-validation.sh` | Implemented but untested | Shell syntax checked; it refuses to run on Windows. Its reading of the official check's output was tried against text composed from that check's source, not against real output |
| The worker container (`infrastructure/docker`, `infrastructure/deployment`) | Implemented but untested | Not built, not run, and not covered by the two scripts above (section 9) |

Expect the first real run to find mistakes in the runner, in the tests, or in
both. Fix the cause. Do not weaken a check to get a pass.

## 2. What the worker host needs

### Operating system and kernel

- **Ubuntu Server 24.04 LTS, x86-64**, freshly installed, is what the setup
  script is written for. It also accepts 26.04 LTS. Upstream builds isolate
  packages for exactly these two Ubuntu releases (`noble` and `resolute`;
  section 11), which is why they were chosen.
- **cgroup v2 alone** (the unified hierarchy): `stat -fc %T /sys/fs/cgroup`
  must print `cgroup2fs`. isolate 2 does not run on cgroup v1 or on the mixed
  layout. From isolate's manual: "This version of Isolate requires v2".
- **Kernel 5.19 or later.** From isolate's manual: "Reporting memory usage
  requires Linux kernel 5.19 or newer."
- **systemd.** The setup follows what isolate's manual describes for systemd
  hosts: `isolate.service` is given a control group by systemd.
- GCC, binutils and the C library come from the distribution. Which GCC the
  students get matters to them: newer releases turn some long-standing warnings
  into errors (stated from memory, not checked for this document). Rehearse and
  examine on the same release and record the version (section 6).

Ubuntu 24.04 was reported to ship kernel 6.8 and GCC 13, and 26.04 kernel 7.0
and GCC 15. Those figures come from search-result summaries, not from a host;
the validation script records the real ones.

### Size, for N jobs at once

N is `SECUREC_WORKER_CONCURRENCY` (worker default 2; the worker Compose file
sets 4). Nothing here has been measured, throughput included: the figures below
are estimates worked out from the limits in `worker/sandbox/base.py`.

| Resource | Rule | N = 4 | N = 8 |
| --- | --- | --- | --- |
| CPU | One core for each box, plus 1 for the system and the worker. A program with several processes can use more than one core for a moment, within its CPU-time limit | 5 | 9 |
| Memory | 1 GB for the system and the worker, plus N times the largest memory limit a job can have. With the default limits that is the compiler's 512 MB; an examination that raises limits can reach the ceilings (compiler 1 GB, program 512 MB) | 3 GB (5 GB at the ceilings) | 5 GB (9 GB at the ceilings) |
| Box storage | In memory, not on disk (below). It is inside the per-job memory figure above, not on top of it | - | - |
| Disk | The system, GCC and Python only. Boxes do not use it | 20 GB | 20 GB |

Give the virtual machine fixed memory, not ballooning or "dynamic" memory:
the memory limits are meaningless if the host can take the memory away.

**Why boxes are in memory.** isolate limits the size of each file a program
writes (`--fsize`) and nothing in the worker limits how many files. The setup
script therefore puts isolate's box directory on a size-limited `tmpfs`. Every
page a program writes there is charged to that program's control group, so its
files count against its own memory limit, and all boxes together cannot exceed
the size of the `tmpfs` (1 GB by default) or fill the disk. Item 7 has a test
for exactly this, and it fails on a host where the box directory is on a disk.

### Network placement

- A virtual machine of its own, in its own network zone. It must hold nothing
  else: no database, no API, no other service, no credentials other than the
  worker's own environment file.
- **Outbound:** only to the server's private worker listener (port 8443).
  **Inbound:** only your own administration access (SSH from the
  administrators' network). No route to the database or to Redis.
- During setup the machine also needs the Ubuntu archive, `github.com` (isolate's
  source) and `pypi.org`. Close that access again afterwards. The validation
  itself uses no network.
- The setup script does not touch the firewall. That is deliberate: it is
  yours, and it is outside what this validation checks.

### Privileges, and why each is needed

| What | Privilege | Why it cannot be less |
| --- | --- | --- |
| `setup-worker-host.sh`, once | root | Installs packages, a setuid program, two systemd units and a sysctl file |
| `/usr/local/bin/isolate` | owned by root, setuid (mode 4755) | It creates namespaces, mounts the box's view of the file system, sets up the control group and then switches to the box's own user. isolate's manual: "Isolate is designed to run setuid to root. The sub-process inside the sandbox then switches to a non-privileged user ID (different for each --box-id)." |
| `isolate.service` (`isolate-cg-keeper`) | root, with `Delegate=true` | It holds the control group that systemd hands to isolate. It does nothing else |
| The worker (`python -m worker`) | an ordinary user. No `sudo`, no membership of `docker` or any other privileged group | It only starts `isolate` and talks to the server |
| A student's program or the compiler | a per-box user that exists nowhere else (60000 + box number), no capabilities | - |

**Prefer this to a privileged container, and never weaken the main server.**
`infrastructure/` runs the worker in a privileged container on the dedicated
virtual machine. isolate's manual says of that: "Running Isolate in containers
is not recommended, since container managers usually do not delegate control
groups properly. [...] If you still want to use containers, you are on your own
and you probably have to make them privileged." Running the worker directly on
the dedicated machine, as the scripts here set it up, needs no privileged
container and is the arrangement upstream documents. Which of the two goes to
production is the project owner's decision; either way the worker never runs on
the server host, and the server host never gets `isolate`, a privileged
container or student code.

## 3. Creating the virtual machine

None of the commands in this section has been run for this project, and they
were written from memory, not checked against vendor documentation. They change
the machine they are run on; decide before you run them.

**Any of these gives a suitable host.** 4 virtual CPUs, 4 GB of fixed memory and
a 30 GB disk should be enough for the validation, whose largest test runs four
small jobs at once. For the examination itself, size the machine from the table
in section 2.

### Hyper-V (Windows 11 Pro, administrator PowerShell)

```powershell
# One-time, needs a restart. This changes Windows.
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All

# After the restart. Download the Ubuntu Server 24.04 LTS (amd64) ISO first.
$iso = "C:\path\to\ubuntu-24.04-live-server-amd64.iso"
New-VM -Name securec-worker -Generation 2 -MemoryStartupBytes 4GB `
       -NewVHDPath "C:\HyperV\securec-worker.vhdx" -NewVHDSizeBytes 30GB -SwitchName "Default Switch"
Set-VMProcessor -VMName securec-worker -Count 4
Set-VMMemory    -VMName securec-worker -DynamicMemoryEnabled $false
Set-VMFirmware  -VMName securec-worker -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
Add-VMDvdDrive  -VMName securec-worker -Path $iso
Start-VM -Name securec-worker
```

Install Ubuntu Server with the OpenSSH server and nothing else. "Default
Switch" gives the machine internet access for the setup; move it to the
worker's own network afterwards.

### VirtualBox

Create a 64-bit Ubuntu machine with 4 CPUs, 4096 MB of memory, a 30 GB disk and
the same ISO, in the graphical interface or with `VBoxManage createvm`,
`modifyvm --cpus 4 --memory 4096` and `storageattach`. Nothing about isolate
depends on the hypervisor.

### A cloud virtual machine

Any provider's Ubuntu Server 24.04 LTS x86-64 image with 4 virtual CPUs and
4 GB or more. It must be a real virtual machine, not a container-based
instance. Allow inbound SSH from your address only. Check `stat -fc %T
/sys/fs/cgroup` before going further.

### WSL2: for development only, not a substitute

WSL2 can be enough to find mistakes in the runner and in the tests early. It is
not the worker virtual machine and a pass on it is "Tested in development",
never more:

- Its kernel is Microsoft's and is shared by every WSL distribution and by
  Docker Desktop. It is not the kernel the examination will run on, and the
  machine is not dedicated.
- By default WSL2 mounts cgroup v1 and v2 together, which isolate 2 refuses.
  Reported remedy: in `%UserProfile%\.wslconfig`, under `[wsl2]`, set
  `kernelCommandLine = cgroup_no_v1=all`, then `wsl --shutdown`. (From
  search-result summaries; not tried.)
- systemd must be enabled: `[boot]` `systemd=true` in `/etc/wsl.conf` inside the
  distribution. (From memory; not checked online, not tried.)
- Swap is normally on. The setup script turns it off inside the distribution;
  WSL may bring it back at the next start unless `.wslconfig` says otherwise.
  (From memory.)
- `memory.peak` needs kernel 5.19. On an older WSL kernel isolate reports no
  control-group memory figure and some tests in item 6 are weaker.

The setup script refuses to go on if `/sys/fs/cgroup` is not `cgroup2fs` or
systemd is not running, and says which. WSL is not installed on the development
machine, and installing it is a change to that machine for its owner to decide.

## 4. Setting the host up

### 4.1 Copy the code to the host

The repository has no remote, and the files this needs are not all committed,
so copy the working tree. Two directories are enough. From the repository root
on the development machine (PowerShell; replace `user@worker`):

```powershell
ssh user@worker "mkdir -p ~/securec/services ~/securec/scripts ~/securec/docs/evidence"
scp -r services/execution-worker user@worker:~/securec/services/
scp -r scripts/sandbox           user@worker:~/securec/scripts/
```

Keep it in a home directory. Do not put it under `/usr`: every sandboxed program
can read the host's `/usr`, `/bin` and `/lib` (section 9), and the setup script
and one of the tests refuse a copy that lives there. A copy made from Windows
does not carry the executable bit, so the commands below start the scripts with
`bash`.

### 4.2 Read the plan, then run the setup

On the host, as your login user:

```sh
cd ~/securec
sudo bash scripts/sandbox/setup-worker-host.sh --plan     # prints everything it would change; changes nothing
sudo bash scripts/sandbox/setup-worker-host.sh            # prints the plan again, asks, then does it
```

It can be run again; each step looks at what is there first. What it does:

1. Installs with `apt-get install --no-install-recommends`: `gcc libc6-dev make
   git ca-certificates pkg-config libcap-dev libseccomp-dev libsystemd-dev
   python3 python3-venv util-linux`.
2. Builds isolate 2.7 from source at tag `v2.7`, refusing unless the tag is
   commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3`, and runs upstream's
   `make install` (section 5).
3. Writes `/usr/local/etc/isolate` and checks it with `isolate --check-config`.
4. Puts a 1 GB `tmpfs` on `/var/local/lib/isolate` with a systemd mount unit
   (`--tmpfs-size=` changes the size).
5. Enables and starts `isolate.service`, and checks that the memory controller
   is enabled for the control group it was given.
6. Writes `/etc/sysctl.d/60-securec-worker.conf` (`kernel.core_pattern = core`,
   `fs.protected_hardlinks = 1`, `fs.protected_symlinks = 1`,
   `kernel.dmesg_restrict = 1`), applies it, and disables `apport.service` if
   it is installed.
7. Turns swap off and comments its lines out of `/etc/fstab`, keeping the
   original as `/etc/fstab.before-securec-worker` (`--keep-swap` skips this).
8. Creates a Python environment in `/opt/securec-worker/venv` with
   `services/execution-worker/requirements.txt` and pytest 9.2.0.

It does not touch the firewall, user accounts, SSH, address-space randomisation
or CPU settings, and it does not install or start the worker.

Two of these steps deserve their reason:

- **Core dumps (step 6).** Ubuntu sends core dumps through a pipe to a helper
  program that runs as root outside every sandbox. A student program that
  crashes would start that helper on data the program controls, and isolate's
  core-size limit does not prevent it. isolate's manual: "If you have
  systemd-coredump installed, please keep in mind that it records core files
  even for processes inside the sandbox. As it configures the kernel to deliver
  core dumps using a pipe, it is not affected by the --core limit." This is a
  host setting, so it applies equally to the container deployment.
- **Swap (step 7).** isolate's manual: "Since memory limits do not affect
  swapped-out data, we recommend turning off swap completely."

### 4.3 Run the validation

On the host, as the ordinary user that will run the worker, not as root:

```sh
cd ~/securec
bash scripts/sandbox/run-sandbox-validation.sh
echo "exit status: $?"
```

It changes nothing on the host. It writes everything it prints to
`docs/evidence/sandbox/sandbox-validation-<UTC time>-<host>.txt`, runs every
step even if an earlier one failed, and exits with 0 only if every step passed.
A skipped test counts as a failure. How long it takes is not known: it has never
run.

Copy the evidence back, and fill in section 7 by hand:

```powershell
scp "user@worker:~/securec/docs/evidence/sandbox/*.txt" docs/evidence/sandbox/
```

The self-test uses box 890 and the host suite boxes 900 to 905, so a worker
already running on the host with boxes from 0 is not disturbed. One test binds a
listening socket to all addresses of the host for a few seconds, to prove that
a sandboxed program cannot reach it.

## 5. How isolate is installed, and what upstream says

**Release.** isolate publishes tags and a `NEWS` file; its GitHub "Releases"
page is empty. The newest tag on 2026-11-26 is `v2.7` (`NEWS`: "Version 2.7
[2026-08-24]"), at commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3`. The setup
script and `infrastructure/docker/worker.Dockerfile` pin the same tag and
commit.

**Upstream's instructions for building from source** (`README.md` at `v2.7`):

> To compile Isolate, you need:
> - pkg-config
> - headers for the libcap library (usually available in a libcap-dev package)
> - headers for the libseccomp library (libseccomp-dev)
> - headers for the libsystemd library (libsystemd-dev package) for compilation of isolate-cg-keeper
>
> [...] Recommended system setup is described in sections INSTALLATION and
> REPRODUCIBILITY of the manual page.

The `Makefile`'s `install` target puts `isolate` (mode 4755) and
`isolate-check-environment` in `/usr/local/bin`, `isolate-cg-keeper` in
`/usr/local/sbin`, a default configuration in `/usr/local/etc/isolate`, and
`isolate.service` and `isolate.slice` in `/usr/local/lib/systemd/system`. The
setup script runs exactly that.

**Upstream's instructions for control groups** (manual page, INSTALLATION):

> If you are using systemd, you need to start the `isolate.service` (see service
> files in the `systemd` directory in Isolate's source tree). It establishes
> `isolate.scope` whose cgroup subtree is delegated to Isolate by systemd. The
> service runs a simple daemon isolate-cg-keeper(8) to keep the scope alive.

**Where the setup departs from upstream's defaults, and why.**

- *Box users.* Upstream's default configuration since 2.3 takes the box users
  from `/etc/subuid` for a user named `isolate`, which `make install` does not
  create. The other documented way is used instead: `first_uid = 60000`,
  `first_gid = 60000`, `num_boxes = 1000`, the same values as
  `infrastructure/docker/isolate.conf`. The setup script stops if any account
  already exists in that range.
- *Reproducibility settings.* The manual's REPRODUCIBILITY section and the
  environment check ask for address-space randomisation off, simultaneous
  multithreading off, a fixed CPU frequency and no transparent huge pages. Those
  make timings repeatable in a programming contest. They are not needed to
  contain a program, and switching address-space randomisation off weakens the
  host, so they are left alone. The validation script records those lines of
  the check and does not let them decide the result.

**The alternative: upstream's package.** `README.md` at `v2.7`:

> Isolate is also available as packages for stable Debian Linux and last two LTS
> releases of Ubuntu, all on the amd64 architecture. To use them, create
> `/etc/apt/sources.list.d/isolate.sources` with the following contents:
>
>     Types: deb
>     URIs: http://www.ucw.cz/isolate/debian/
>     Suites: trixie-isolate
>     Components: main
>     Architectures: amd64
>     Signed-By: /etc/apt/keyrings/isolate.asc
>
> You also need to install the repository's public key:
>
>     curl https://www.ucw.cz/isolate/debian/signing-key.asc >/etc/apt/keyrings/isolate.asc
>
> Then invoke:
>
>     apt update && apt install isolate

The README names only the Debian suite. The repository's own listing has
`noble-isolate` and `resolute-isolate`, each with `isolate` 2.7 for amd64; that
those are the suites to use on Ubuntu 24.04 and 26.04 is read from the listing,
not stated by upstream. The package was **not** chosen for the setup script
because it installs to different places (`/usr/bin/isolate`, mode 4754 for group
`isolate`, configuration in `/etc/isolate`, boxes in `/var/lib/isolate`), and
the worker's defaults and the container follow the source layout. If you use it
instead: set `SECUREC_ISOLATE_PATH=/usr/bin/isolate`, add the worker's user to
group `isolate`, and expect to adapt the validation script's first step. That
path is Not implemented here.

## 6. Recording the versions

The validation script records them in the evidence file (step 2). To record
them by hand:

```sh
uname -r                                   # kernel
cat /etc/os-release                        # distribution
stat -fc %T /sys/fs/cgroup                 # must print cgroup2fs
cat /sys/fs/cgroup/cgroup.controllers      # controllers the kernel offers
isolate --print-cg-root                    # isolate's control group
cat "$(isolate --print-cg-root)/cgroup.subtree_control"   # must include memory
gcc --version | head -n 1                  # compiler the students get
ldd --version | head -n 1                  # C library
isolate --version                          # must begin "The process isolator 2.7"
cat /opt/securec-worker/isolate.installed  # tag and commit the setup script built
sha256sum /usr/local/bin/isolate
/opt/securec-worker/venv/bin/python --version
```

The script also records checksums of the worker's source and tests, so that an
evidence file can be matched to the code it was produced from.

## 7. Validation items

Items 1 to 4 are checked by steps of `run-sandbox-validation.sh`; items 5 to 15
by `services/execution-worker/tests/test_isolate_host.py`, which the same script
runs. To run the host suite alone, on the host:

```sh
cd ~/securec/services/execution-worker
SECUREC_REQUIRE_ISOLATE_HOST=1 /opt/securec-worker/venv/bin/python -m pytest -p no:cacheprovider -v -rs tests/test_isolate_host.py
```

Only synthetic C programs are used (`tests/host_programs.py`): nine of the kind
students write (loops, arrays, strings, structs, pointers, a linked list,
`malloc`, recursion, a file in the working directory, `<math.h>`) and hostile
ones (fork bomb, huge allocation, busy loop, endless output, sockets, reading
host files, leaving things behind for the next job).

### What each item is, how it is checked, and what must happen

| # | Item | Checked by | Expected result |
| --- | --- | --- | --- |
| 1 | A maintained isolate release is installed the way its documentation requires | Script step 1: `isolate --version`, owner and mode, `isolate -vv --check-config`, `systemctl is-active isolate.service`, `isolate --print-cg-root` | First line `The process isolator 2.7`; `root 4755`; configuration accepted; service `active`; a control-group path is printed |
| 2 | Kernel, cgroup, GCC and isolate versions are recorded | Script step 2 (the commands of section 6 and more) | Kernel 5.19 or later; `cgroup2fs`; every version is in the evidence file |
| 3 | isolate's official environment check | Script step 3: `isolate-check-environment` | `PASS` on the six control-group lines (`cpuset.cpus`, `cpuset.mems`, `cpu.stat`, `cgroup.procs`, `memory.events`, `memory.max`), on `swap`, on `core file pattern` and on `hard link protection`. Lines about timing (multithreading, CPU frequency, address-space randomisation, huge pages) are recorded and do not decide the result |
| 4 | The worker's own gate: it refuses to start when it could not isolate, and its break-out self-test passes | Script step 4: `python -m worker` in five configurations that must be refused. Script step 5: `python -m worker.selftest` | Exit status 2 five times. Self-test: `sandbox: isolate`, every line `[PASS]`, `19/19 probes passed`, exit status 0 |
| 5 | The compile stage is inside the boundary | `test_05_compiler_is_seen_from_the_host_as_the_box_user_in_the_box_group`, `test_05_compiler_cannot_read_files_of_the_host`, `test_05_compiler_cannot_copy_a_host_file_into_the_program`, `test_05_a_program_with_very_many_warnings_still_builds` | 4 passed. Seen from the host, `cc1` runs as a box user in the box's control group and is stopped by the compile limits; `#include` and `.incbin` of world-readable host files fail with "No such file"; a build with thousands of warnings succeeds with its diagnostics cut to size |
| 6 | The run stage is inside the boundary | `test_06_program_is_unprivileged_and_in_its_own_namespaces`, `test_06_running_program_is_seen_from_the_host_as_the_box_user_in_the_box_group`, `test_06_student_program_gives_its_expected_output_in_the_sandbox` (9 programs) | 11 passed. The program is an unprivileged user with no capabilities, process 2 of its own process namespace, in `/box`; `setuid`, `mount`, `chroot`, `sethostname` are refused; `/usr` is read-only, `/etc` and `/home` are absent; each student program prints exactly its expected output |
| 7 | CPU, memory, wall-clock, file-system, output-size and process-count limits | The thirteen `test_07_...` tests: `cpu_limit_stops_a_busy_loop_and_reports_the_time_used`, `cpu_limit_counts_every_process_of_the_job`, `memory_limit_stops_a_program_that_keeps_allocating`, `memory_limit_counts_every_process_of_the_job`, `one_huge_allocation_is_not_honoured`, `a_run_after_a_memory_kill_is_judged_on_its_own`, `wall_clock_limit_stops_a_program_that_only_waits`, `a_background_child_can_neither_outlive_nor_hold_up_the_run`, `file_size_limit_stops_one_file_from_growing`, `all_the_files_of_a_job_together_are_bounded`, `a_box_full_of_files_and_special_files_is_still_removed`, `output_limit_applies_to_both_streams_and_the_box_can_still_be_used`, `process_limit_contains_a_fork_bomb` | 13 passed. Each limit ends the program with the matching outcome; limits count all processes of a job together; a job's files in total stay under 192 MB with a 64 MB memory limit; never more than 8 processes in a box limited to 8 |
| 8 | No network | `test_08_a_program_has_no_network_and_cannot_reach_the_host` | Passed. The program sees only `lo`; cannot connect to listeners the test opened on the host's loopback, on a host address and on an abstract UNIX socket; cannot open raw or packet sockets; the host's listeners receive nothing |
| 9 | Host files cannot be read | `test_09_host_files_and_other_processes_are_out_of_reach`, `test_09_nothing_of_the_worker_lives_where_programs_can_read` | 2 passed. None of 41 host paths can be opened or listed, among them `/etc/passwd`, `/etc/shadow`, the worker's source, a made-up environment file readable by every host user, other boxes, `/proc/1/environ`, disks, `/dev/mem`, `/dev/kmsg`; at most 3 processes are visible; the worker's environment is not readable through `/proc` |
| 10 | One job cannot read what another wrote | `test_10_a_job_finds_nothing_that_an_earlier_job_left` | Passed. A first job leaves a marker in `/box`, `/tmp`, `/dev/shm`, shared memory, and a background process. A second job, in the same box and then in another, finds none of it |
| 11 | No application secrets in the job's environment | `test_11_nothing_of_the_workers_environment_reaches_the_program_or_the_compiler` | Passed. The program's environment is exactly `PATH`, `TMPDIR`, `HOME`, `LANG`, `LC_ALL` (and isolate's own `LIBC_FATAL_STDERR_`); a made-up worker token, API address and worker name appear nowhere; the compiler did not see the worker's environment either |
| 12 | Cancelling a running job | `test_12_cancelling_stops_a_running_program_and_all_its_children`, `test_12_cancelling_during_compilation_stops_the_compiler` | 2 passed. A program that ignores signals, and its three children, are gone within seconds; the result says `CANCELLED`; the box is removed and the slot works at once |
| 13 | A killed worker, and the next start | `test_13_a_killed_worker_leaves_a_box_that_the_next_start_resets` | Passed. After `SIGKILL` of a stand-in worker, isolate and the program are still running and the box still exists; the reset a starting worker performs waits for them (bounded by the run's own limit), removes every box, and the slot holds nothing of the interrupted job |
| 14 | Box cleanup after each job | `test_14_nothing_is_left_after_a_job_however_it_ended` (8 endings: success, compile error, non-zero exit, segmentation fault, time, memory, output, files left behind) | 8 passed. After each: no box directory, no control group, no process, no metadata directory of the worker |
| 15 | Simultaneous jobs stay isolated | `test_15_simultaneous_jobs_see_nothing_of_each_other`, `test_15_hostile_neighbours_do_not_disturb_another_students_job` | 2 passed. Four jobs running at the same moment, each as a different user, each listening on its own loopback, see none of the others' files, memory, sockets or processes. A student program gives its correct output while a fork bomb, a memory hog and an output flood run beside it |

### Results

Fill this in from an evidence file. "Passed" or "Failed" only, with the date and
the file's name. Until then every row is "Not run".

| # | Item | Status now | Result on the host | Date | Evidence file |
| --- | --- | --- | --- | --- | --- |
| 1 | isolate installed as documented | Implemented but untested | Not run | | |
| 2 | Versions recorded | Implemented but untested | Not run | | |
| 3 | Official environment check | Implemented but untested | Not run | | |
| 4 | Fail-closed start-up and self-test on the host | Implemented but untested | Not run | | |
| 5 | Compile stage inside the boundary | Implemented but untested | Not run | | |
| 6 | Run stage inside the boundary | Implemented but untested | Not run | | |
| 7 | CPU, memory, wall-clock, file-system, output and process limits | Implemented but untested | Not run | | |
| 8 | No network | Implemented but untested | Not run | | |
| 9 | Host files unreadable | Implemented but untested | Not run | | |
| 10 | Isolation between two jobs | Implemented but untested | Not run | | |
| 11 | No application secrets in the environment | Implemented but untested | Not run | | |
| 12 | Cancellation | Implemented but untested | Not run | | |
| 13 | Worker failure and restart | Implemented but untested | Not run | | |
| 14 | Box cleanup | Implemented but untested | Not run | | |
| 15 | Simultaneous jobs | Implemented but untested | Not run | | |

Versions the results apply to (from the evidence file):

| Kernel | cgroup | GCC | C library | isolate (version, commit) | Python | Host |
| --- | --- | --- | --- | --- | --- | --- |
| Not recorded | Not recorded | Not recorded | Not recorded | Not recorded | Not recorded | Not recorded |

What a pass may be called: on a dedicated Ubuntu virtual machine set up as in
section 4, "Tested in production-like deployment". On WSL2, "Tested in
development". A pass says that these checks held on that kernel, that isolate
and that code. It does not say that no escape exists. Run it again after every
change of kernel, of isolate or of `worker/sandbox/`.

## 8. Fail-closed behaviour

What production does when it cannot isolate. The first three columns are the
behaviour; the last says where it is tested and how far that test goes.

| Situation | What happens | Code | Test |
| --- | --- | --- | --- |
| The development runner is asked for in production | `python -m worker` logs the reason and exits with status 2. No sandbox is created, no connection is made | `WorkerConfig.problems` in `worker/config.py`; `main` in `worker/__main__.py` | `test_fail_closed.py`: `test_entry_point_refuses_the_development_runner_in_production`; `test_units.py`: `test_dev_runner_is_refused_without_the_explicit_flag_and_in_production`. Tested in development |
| The switch that permits the development runner is set in production | Exit status 2 | same | `test_the_explicit_switch_alone_is_refused_in_production`. Tested in development |
| `SECUREC_ENV` is not exactly `development`, `test` or `production` | Exit status 2. Before 2026-11-26 any other spelling, such as `Production`, switched the production checks off | `ENVIRONMENTS` in `worker/config.py` | `test_a_misspelt_environment_is_refused_and_never_read_as_not_production` (7 spellings). Tested in development |
| isolate is not installed, or this is not Linux, or GCC is missing | `IsolateSandbox` raises; `python -m worker` exits with status 2; `python -m worker.selftest` exits with status 2 | `IsolateSandbox.__init__` in `worker/sandbox/isolate.py` | `test_entry_point_exits_when_isolate_is_absent_and_does_not_fall_back`, `test_isolate_sandbox_refuses_on_a_platform_without_it`, `test_isolate_sandbox_refuses_when_isolate_or_gcc_is_missing`, `test_the_selftest_command_fails_when_isolate_is_absent`. Tested in development |
| isolate is unavailable and the development runner would be available | The factory raises. It never returns the development runner unless `SECUREC_SANDBOX=dev-unsafe` was set by name | `create_sandbox` in `worker/sandbox/__init__.py` | `test_the_factory_never_substitutes_the_development_runner` (5 configurations), `test_the_default_sandbox_is_isolate`. Tested in development |
| isolate is installed but cannot make a box (control group not set up, configuration rejected) | Every self-test probe fails. The worker sends one heartbeat saying its self-test failed, claims no job and exits with status 2 | `run_probes` in `worker/selftest.py`; `Worker.serve` in `worker/scheduler/loop.py` | `test_a_sandbox_that_cannot_open_a_box_fails_every_probe`. Tested using mocks or simulation (a stand-in sandbox) |
| A probe of the self-test fails, or a box cannot be removed afterwards | As above | same | `test_a_failed_isolation_probe_means_not_accepted_and_no_claims`, `test_a_failed_functional_probe_also_stops_a_production_worker`, `test_a_box_that_cannot_be_removed_fails_its_probe`; `test_units.py`: `test_worker_refuses_jobs_when_an_isolation_probe_fails`. Tested using mocks or simulation |
| The self-test cannot be completed at all | Counted as failed. Exit status 2, not a crash | `Worker.run_selftest` | `test_a_selftest_that_cannot_be_completed_counts_as_failed`. Tested using mocks or simulation |
| A sandbox that does not claim to isolate, in production | Never accepted, whatever its probes say | `Worker.run_selftest` | `test_units.py`: `test_non_isolating_sandbox_is_never_accepted_in_production`. Tested using mocks or simulation |
| A worker that reports a failed self-test, or no isolating sandbox, asks the server for work | In production the server answers `403 WORKER_NOT_ACCEPTED` and does not count it as available | `worker_refusal` in `services/backend/app/services/jobs.py` | `services/backend/tests/test_jobs.py`: `test_a_worker_that_failed_its_self_test_is_given_no_jobs`, `test_production_gives_jobs_only_to_an_isolating_worker_that_passed`. Not run as part of this work (the server suite was not to be run); `docs/TESTING_REPORT.md` reports it |
| isolate fails or gives no report during a job | That compile or run is reported as unavailable, never as a success, and isolate's own message goes to the worker's log, not to the student | `classify_run`, `classify_compile`, `_log_failure` in `worker/sandbox/isolate.py` | `test_isolate_unit.py`: `test_an_empty_report_is_a_sandbox_failure_whatever_isolate_returned`, `test_a_report_without_an_exit_status_is_not_a_success`, `test_compile_report_maps_to_one_outcome`, `test_a_sandbox_failure_is_logged_for_the_operator_and_not_shown_to_the_student`. Tested using mocks or simulation |
| All of the above, on the real host | The first five rows are repeated against the real entry point | - | `run-sandbox-validation.sh` step 4. Implemented but untested |

Do these tests notice when a guard is gone? On 2026-11-26, on the Windows
development machine, each guard in the table except the server's, and each
correction of section 10 that has a unit test, was removed in turn from a
scratch copy of the worker (31 removals; the repository was not touched) and the
worker's unit tests were run against the copy. The first attempt found two weak
tests: one removal went unnoticed, and one made a test wait for ever instead of
failing. Both tests were corrected, and in the final run every one of the 31
removals made a test fail. That says the tests have teeth on Windows. It says
nothing about isolate.

Two limits of the gate itself:

- The self-test runs when the worker starts, not afterwards. If isolate breaks
  while the worker is running, each job from then on is reported as unavailable
  (never as passed), but the worker goes on claiming jobs until it is restarted.
- The server believes what a worker reports. That guards against a worker that
  is misconfigured or broken, not against someone who holds the worker token.

## 9. What this validation does not show

- **The container.** `infrastructure/docker/worker.Dockerfile`,
  `worker-entrypoint.sh` and `docker-compose.worker.yml` prepare control groups
  in their own way, without systemd, and install Debian 12's GCC. The scripts
  here validate the worker running directly on the host. If the container is
  what goes to production it needs its own run: at least `docker compose ...
  run --rm worker selftest`, and the host suite cannot currently be run inside
  the image, which has neither pytest nor the tests. The sysctl settings of
  section 4.2 are host settings and are needed there too.
- **By design, a program can read the host's `/usr`, `/bin` and `/lib`**
  (read-only), including `/usr/local/etc/isolate`. Never install the worker, its
  Python environment or its environment file there. Item 9 has a test for where
  the worker lives.
- **By design, a program can learn the host's name and kernel version.** isolate
  creates process, mount, IPC and network namespaces, not a host-name namespace
  (read from `isolate.c`; not observed).
- **Total file space depends on the host.** It is bounded only because the box
  directory is a `tmpfs` (section 2). Item 7 fails where it is not.
- **Timing accuracy.** The settings that make timings repeatable were not
  applied (section 5). Time limits will be enforced; the same program may be
  measured a little differently from run to run.
- **Throughput.** Not measured anywhere.
- **Everything outside the sandbox**: the firewall around the host, TLS to the
  server, the worker token.

## 10. What reading isolate's source changed

Checking `worker/sandbox/isolate.py` and `worker/selftest.py` against isolate
2.7's manual page and source (and 2.0's, which the worker image pinned when the
runner was written) found the following. All were corrected in the worker on
2026-11-26 and covered by unit tests; none has been confirmed against a running
isolate. They are listed so that whoever first runs the validation knows which
parts are newest.

| What was wrong | Consequence had it run | Now |
| --- | --- | --- |
| A program that flooded its output was stopped by killing isolate outright, which leaves an empty report; an empty report was read as a sandbox failure | "Service unavailable" instead of "output limit exceeded". The self-test's own `output_flood` probe would have failed, so a production worker would have refused every job | isolate is asked to stop (`SIGTERM`), which makes it kill the program, wait and write its report; a run the worker stopped is judged by why it was stopped |
| An empty report with isolate's exit status 0 or 1 fell through to "success" | A sandbox that reported nothing could have produced a successful run | No report, or a report without an exit status, is never a success |
| The control group's out-of-memory flag is never reset while a box exists | After one test case was killed for memory, every later test case of the same job would have been reported as "memory limit exceeded" | The flag counts once per box, and afterwards only for a run that was itself killed |
| The control group's peak memory covers the whole life of the box | The memory figure of every run would have been at least the compiler's | A run reports its own figure |
| `--extra-time=0.5` was given as if it were added to `--time`; it is an absolute time | The option had no effect | Set to the CPU limit plus half a second |
| `network_access` probe used `struct timeval` without `<sys/time.h>` | Under the strict `-std=c17` the worker compiles with, the probe does not compile (shown by cross-compiling against glibc headers); the self-test would have failed | Header added |
| `compile_time_host_include` probe included only `/etc/shadow`, `host_file_access` read only root-only files among its file checks | An unprivileged program is refused those files with or without a sandbox, so those checks could not fail | `/etc/passwd`, which every host user may read, is tried first |
| The compiler was killed if it printed more than 256 KB | A program with thousands of warnings would have been reported as "unavailable" | The compiler runs to its end; its diagnostics are cut to size |
| A run stopped by a signal sent to isolate from outside (a host shutting down) looked like the program dying of that signal | A student's run would have been reported as a runtime error | Reported as unavailable |
| A box that failed to initialise left a metadata directory behind each time; a failed cleanup was ignored | Slow leak; a box left on the host unnoticed | Removed on failure; a failed cleanup is retried once, then raised, and fails the self-test probe |
| Nothing reset boxes left by a killed worker, and a run still in progress made the next start's self-test fail | A restarted worker could refuse to serve for up to half a minute, and boxes of other slots kept a job's files until reused | The worker resets all its boxes when it starts, waiting for any run still in progress |
| Any `SECUREC_ENV` other than exactly `production` switched the production checks off | `Production` plus the development settings would have run student code without isolation | Unknown names are refused |

## 11. What was checked online, and what was not

Checked on 2026-11-26 against `github.com/ioi/isolate` and isolate's package
repository, by downloading the files and reading them:

- The tag list: `v2.7` is the newest; the tag is commit
  `8f185bb37f3f23e29b33b0c7727c91c13429abe3`; the repository is not archived and
  its last push was 2026-10-26.
- At tag `v2.7`: `README.md`, `NEWS`, `Makefile`, `default.cf.in`,
  `isolate.1.txt` (the manual page), `isolate-check-environment` and its manual
  page, `isolate-cg-keeper.c` and its manual page, `systemd/isolate.service.in`,
  `systemd/isolate.slice`, `debian/control`, `debian/isolate.postinst`,
  `debian/rules`, and the sources `isolate.c`, `cg.c`, `config.c`, `rules.c`,
  `util.c`. The quotations in this document are from those files.
- The name of the official environment check: `isolate-check-environment`,
  installed by `make install` into `/usr/local/bin`. It exits with 1 if any of
  its checks is not a pass. `isolate --check-config` exists from 2.3.
- At tag `v2.0`, for comparison: the same sources. In 2.0 the CPU time of a
  second `--run` in one box included the first (corrected in 2.1), there was no
  system-call filter (added in 2.4) and `/dev/shm` was shared between boxes
  (corrected in 2.6).
- The package repository `www.ucw.cz/isolate/debian/dists/`: suites
  `bookworm-isolate`, `jammy-isolate`, `noble-isolate`, `resolute-isolate`,
  `trixie-isolate`; `isolate` 2.7 for amd64 is in `noble-isolate` and
  `resolute-isolate`.

Not checked, or checked only through search-result summaries:

- Ubuntu's kernel and GCC versions, and that Ubuntu uses cgroup v2 by default
  (summaries and memory). The validation script records the real values.
- That `resolute` is Ubuntu 26.04 (summaries).
- The Hyper-V, VirtualBox and WSL commands and settings of section 3 (memory
  and summaries; none was run).
- How the official check's output looks on a real host. The validation script's
  reading of it was written from the check's source.
- Anything about how isolate behaves when run. Every statement here about its
  behaviour comes from reading its source and manual page.
