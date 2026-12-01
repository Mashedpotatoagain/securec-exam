# Sandbox Validation

What was done to validate the execution sandbox on a real Linux host, what it
showed, and how to repeat it on another host. Written 2026-11-26 for release
0.1.0; the results below are from that day.

**In short.** On 2026-11-26 the sandbox ran for the first time. On one host, a
throwaway KVM virtual machine with Ubuntu 24.04.5, all fifteen validation items
passed in the final run. The first run did not pass, and the runs in between
found three defects in the worker and several wrong or weak tests that reading
the code had not (section 10). This is evidence about that one machine, set up the way this
document describes. It is not evidence about the worker container in
`infrastructure/`, which has still never been built or run, and it is not
evidence about any other kernel or host (section 9).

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
4. [Setting the host up and running the validation](#4-setting-the-host-up-and-running-the-validation)
5. [How isolate is installed, and what upstream says](#5-how-isolate-is-installed-and-what-upstream-says)
6. [Versions recorded](#6-versions-recorded)
7. [Validation items and results](#7-validation-items-and-results)
8. [Fail-closed behaviour](#8-fail-closed-behaviour)
9. [What this validation does and does not show](#9-what-this-validation-does-and-does-not-show)
10. [What was found](#10-what-was-found)
11. [Evidence](#11-evidence)
12. [What was checked online, and what was not](#12-what-was-checked-online-and-what-was-not)

## 1. Current status

**Where it ran.** One KVM guest named `worker` on one of the project owner's
Ubuntu workstations: the Ubuntu 24.04.5 LTS cloud image, kernel
6.8.0-147-generic, 6 virtual processors, 6 GB of memory, a 30 GB disk, no swap,
network through QEMU's user-mode networking. It was created for this purpose
with `scripts/sandbox/dev-vm.sh`, rebuilt once from the fresh image so that the
final run started from nothing, and is to be thrown away. It was set up by
`scripts/sandbox/setup-worker-host.sh`: the worker directly on the machine,
isolate under systemd. This document calls that the **host route**. The other
route, the worker container of `infrastructure/`, was not used for the runs in
this document; it was built and run separately, on another guest, and that is
reported in `docs/DEPLOYMENT_VALIDATION.md` (sections 10 and 15). It no longer
needs to be privileged.

"Tested in production-like deployment" below means exactly that and no more:
the intended operating system release, a real kernel, real isolate and real GCC,
on a machine dedicated to the purpose and set up by the documented procedure.
It was not the machine that will serve an examination, it was not in that
machine's network, no server was connected to it, and it carried no real load.

| Part | Status | What that rests on |
| --- | --- | --- |
| `worker/sandbox/isolate.py` against real isolate, host route | Tested in production-like deployment | Items 5 to 15 below: 47 tests. All passed in the final run, and in the ten recorded runs before it since the corrections (section 7) |
| The break-out self-test (`worker/selftest.py`) | Tested in production-like deployment | 19 of 19 probes on that host in the final run and in every recorded run before it. Two probes were made stricter after the first run (section 10.2, B and C) |
| Production fails closed | Tested in production-like deployment | The real entry point in production mode on that host, with isolate removed, its service stopped, its memory controller taken away and its box directory made read-only (section 8). Also Tested in development: `tests/test_fail_closed.py` on Windows |
| `scripts/sandbox/setup-worker-host.sh` | Tested in production-like deployment, for the Ubuntu 24.04 cloud image only | A first run on a fresh image (twice: the machine was built two times), a second run that changed nothing, a run that repaired a host on which apport had been switched back on, and four reboots (one of the first build, three of the second). Never run: Ubuntu 26.04, a machine with swap (that step has not executed), `--any-os` |
| `run-sandbox-validation.sh`, `check-host-state.sh`, `check-fail-closed.sh`, `record-evidence.sh`, `show-isolate-reports.py` | Tested in production-like deployment | Each ran on that host; their output is the evidence of section 11 |
| How a run or compile is judged from isolate's report; box creation, removal and recovery | Tested using mocks or simulation, and Tested in production-like deployment | `tests/test_isolate_unit.py`: isolate replaced by a stand-in, with reports written by hand from isolate's source and reports recorded from the real run. 140 unit tests pass on Windows and on the host |
| The C programs of the self-test and the host suite | Tested in development, and Tested in production-like deployment | Cross-compiled on Windows with clang against glibc 2.36 and 2.39 headers; compiled by GCC 13.3 and run inside isolate on the host |
| The worker container (`infrastructure/docker`, `infrastructure/deployment`) | Tested in production-like deployment, but not by this document | Built and run on a second guest by the deployment validation: self-test 19 of 19, the host suite of section 7 inside the container 47 passed, connected to a server stack and ran real jobs (`docs/DEPLOYMENT_VALIDATION.md`, sections 10 and 15) |
| Any other host: Ubuntu 26.04, another kernel, the real worker machine in its network | Implemented but untested | Not run |
| The Hyper-V, VirtualBox and WSL2 instructions of section 3 | Implemented but untested | Written from memory; not used |

A pass says that these checks held on that kernel, with that isolate and that
code. It does not say that no escape exists. Run the validation again on every
new host, and after every change of kernel, of isolate or of `worker/sandbox/`.

## 2. What the worker host needs

### Operating system and kernel

- **Ubuntu Server 24.04 LTS, x86-64**, freshly installed, is what the setup
  script was run on. It also accepts 26.04 LTS, on which it has never run.
  Upstream builds isolate packages for exactly these two Ubuntu releases
  (`noble` and `resolute`; section 12).
- **cgroup v2 alone** (the unified hierarchy): `stat -fc %T /sys/fs/cgroup`
  must print `cgroup2fs`. From isolate's manual: "This version of Isolate
  requires v2". Ubuntu 24.04 has it without any change (observed).
- **Kernel 5.19 or later.** From isolate's manual: "Reporting memory usage
  requires Linux kernel 5.19 or newer." The validation ran on 6.8.
- **systemd.** The setup follows what isolate's manual describes for systemd
  hosts: `isolate.service` is given a control group by systemd.
- GCC, binutils and the C library come from the distribution. Which GCC the
  students get matters to them: newer releases turn some long-standing warnings
  into errors (stated from memory, not checked). Rehearse and examine on the
  same release. The validation used GCC 13.3.0 (section 6).

### Size, for N jobs at once

N is `SECUREC_WORKER_CONCURRENCY` (worker default 2; the worker Compose file
sets 4). Throughput has not been measured. The figures below are estimates
worked out from the limits in `worker/sandbox/base.py`; the last column of the
note under the table is what was actually seen.

| Resource | Rule | N = 4 | N = 8 |
| --- | --- | --- | --- |
| CPU | One core for each box, plus 1 for the system and the worker. A program with several processes can use more than one core for a moment, within its CPU-time limit | 5 | 9 |
| Memory | 1 GB for the system and the worker, plus N times the largest memory limit a job can have. With the default limits that is the compiler's 512 MB; an examination that raises limits can reach the ceilings (compiler 1 GB, program 512 MB) | 3 GB (5 GB at the ceilings) | 5 GB (9 GB at the ceilings) |
| Box storage | In memory, not on disk (below). It is inside the per-job memory figure above, not on top of it | - | - |
| Disk | The system, GCC and Python only. Boxes do not use it | 20 GB | 20 GB |

Seen on the validation host: compiling a small program peaked at 6 to 7 MB in
its control group, compiling a 1600-function source at 31 MB; the small
programs themselves used under 2 MB. The whole validation, which runs up to four
jobs at once, ran on 6 processors and 6 GB. So the memory row is a ceiling that
the small programs of this suite came nowhere near; it is what a hostile job
can take.

Give the virtual machine fixed memory, not ballooning or "dynamic" memory:
the memory limits are meaningless if the host can take the memory away.

**Why boxes are in memory.** isolate limits the size of each file a program
writes (`--fsize`) and nothing in the worker limits how many files. The setup
script therefore puts isolate's box directory on a size-limited `tmpfs`. Every
page a program writes there is charged to that program's control group, so its
files count against its own memory limit, and all boxes together cannot exceed
the size of the `tmpfs` (1 GB by default) or fill the disk. On the validation
host a program that tried to write 768 MB of files under a 64 MB memory limit
was killed for memory after 56 MB (item 7). On a host where the box directory
is on a disk that test fails.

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
  yours, and it is outside what this validation checks. The validation host had
  no firewall of its own and no server to talk to.

### Privileges, and why each is needed

| What | Privilege | Why it cannot be less |
| --- | --- | --- |
| `setup-worker-host.sh`, once | root | Installs packages, a setuid program, two systemd units and a sysctl file |
| `/usr/local/bin/isolate` | owned by root, setuid (mode 4755) | It creates namespaces, mounts the box's view of the file system, sets up the control group and then switches to the box's own user. isolate's manual: "Isolate is designed to run setuid to root. The sub-process inside the sandbox then switches to a non-privileged user ID (different for each --box-id)." |
| `isolate.service` (`isolate-cg-keeper`) | root, with `Delegate=true` | It holds the control group that systemd hands to isolate. It does nothing else |
| The worker (`python -m worker`) | an ordinary user. No `sudo`, no membership of `docker` or any other privileged group | It only starts `isolate` and talks to the server |
| A student's program or the compiler | a per-box user that exists nowhere else (60000 + box number), no capabilities | Observed: user 60880 in box 880, capability sets all zero |
| `check-fail-closed.sh` | the worker's user, with `sudo` | It breaks isolate on purpose and restores it. It is a test, not part of running the worker; a production worker's user needs no `sudo` |

**Two routes, and never weaken the main server.** `infrastructure/` runs the
worker in a container on the dedicated virtual machine. isolate's manual says of
that: "Running Isolate in containers is not recommended, since container
managers usually do not delegate control groups properly. [...] If you still
want to use containers, you are on your own and you probably have to make them
privileged." The deployment validation found that it does not have to be
privileged: eight capabilities, an unconfined AppArmor profile and writable
control groups are enough on Docker 29, and removing any one makes the self-test
fail (`docs/DEPLOYMENT_VALIDATION.md`, section 10). The host route needs no
container at all and is the arrangement upstream documents. Both have now run
and passed the same host suite. Which of the two goes to production is the
project owner's decision; either way the worker never runs on the server host,
and the server host never gets `isolate`, a container with those capabilities
or student code.

## 3. Creating the virtual machine

### What was used on 2026-11-26

A KVM guest on an Ubuntu workstation, created without root by
`scripts/sandbox/dev-vm.sh` (written by the project's coordinator for this
validation; read it before using it): QEMU unpacked into a directory, the
Ubuntu 24.04 cloud image with its signature checked, 6 processors, 6144 MB,
a 30 GB disk, SSH forwarded to a port on 127.0.0.1 of the workstation.

Two things about a cloud image differ from an installation from the server ISO
and matter here. It has no swap, so the setup script's swap step had nothing to
do and has never executed. And it has apport enabled, so core dumps go through
a pipe until the setup script changes that (observed; section 4).

### Other ways, none of them used

None of the commands in the rest of this section has been run for this project.
They were written from memory, not checked against vendor documentation. They
change the machine they are run on; decide before you run them.

4 virtual CPUs, 4 GB of fixed memory and a 30 GB disk should be enough for the
validation. For the examination itself, size the machine from section 2.

**Hyper-V (Windows 11 Pro, administrator PowerShell).**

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

**VirtualBox.** A 64-bit Ubuntu machine with 4 CPUs, 4096 MB of memory, a 30 GB
disk and the same ISO. Nothing about isolate depends on the hypervisor.

**A cloud virtual machine.** Any provider's Ubuntu Server 24.04 LTS x86-64
image. It must be a real virtual machine, not a container-based instance. Allow
inbound SSH from your address only.

**WSL2: for development only, not a substitute.** A pass on WSL2 is "Tested in
development", never more: its kernel is Microsoft's and is shared with every
other WSL distribution and with Docker Desktop. By default WSL2 mounts cgroup v1
and v2 together, which isolate 2 refuses; the reported remedy is
`kernelCommandLine = cgroup_no_v1=all` under `[wsl2]` in
`%UserProfile%\.wslconfig`, then `wsl --shutdown` (from search-result summaries;
not tried). systemd must be enabled with `[boot]` `systemd=true` in
`/etc/wsl.conf` (from memory; not tried). The setup script refuses to go on if
`/sys/fs/cgroup` is not `cgroup2fs` or systemd is not running. WSL is not
installed on the development machine, and installing it is for its owner to
decide.

## 4. Setting the host up and running the validation

Everything in this section ran on the validation host as written, unless it
says otherwise.

### 4.1 Copy the code to the host

Two directories are enough: `services/execution-worker` and `scripts/sandbox`.
Keep them in a home directory, with the same layout as the repository. Do not
put them under `/usr`: every sandboxed program can read the host's `/usr`,
`/bin` and `/lib` (section 9), and the setup script and one of the tests refuse
a copy that lives there. From the repository root on the development machine
(PowerShell; replace `user@worker`; this `scp` form was not what the validation
used, which piped `git archive` through SSH):

```powershell
ssh user@worker "mkdir -p ~/securec/services ~/securec/scripts"
scp -r services/execution-worker user@worker:~/securec/services/
scp -r scripts/sandbox           user@worker:~/securec/scripts/
```

A copy made from Windows does not carry the executable bit, so the commands
below start the scripts with `bash`.

### 4.2 Read the plan, then run the setup

On the host, as your login user:

```sh
cd ~/securec
sudo bash scripts/sandbox/setup-worker-host.sh --plan     # prints everything it would change; changes nothing
sudo bash scripts/sandbox/setup-worker-host.sh            # prints the plan again, asks, then does it (--yes: no question)
```

On the fresh image this took under two minutes. What it does:

1. Installs with `apt-get install --no-install-recommends`: `gcc libc6-dev make
   git ca-certificates pkg-config libcap-dev libseccomp-dev libsystemd-dev
   python3 python3-venv util-linux`. On the validation host Ubuntu's
   `needrestart` then restarted several services, `ssh.service` among them
   (`02-setup-first-run.txt`). Expect that on a machine other people are
   logged in to.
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
   it is enabled.
7. Turns swap off and comments its lines out of `/etc/fstab`, keeping the
   original as `/etc/fstab.before-securec-worker` (`--keep-swap` skips this).
   **This step has never executed**: the validation host had no swap.
8. Creates a Python environment in `/opt/securec-worker/venv` with
   `services/execution-worker/requirements.txt` and pytest 9.2.0.

It does not touch the firewall, user accounts, SSH, address-space randomisation
or CPU settings, and it does not install or start the worker. A second run
reported every step as already done and changed nothing.

Two of these steps deserve their reason:

- **Core dumps (step 6).** A fresh Ubuntu sends core dumps through a pipe to
  apport, a helper that runs as root outside every sandbox: on the validation
  host `kernel.core_pattern` was `|/usr/share/apport/apport ...` before the
  setup. A student program that crashes would start that helper on data the
  program controls, and isolate's core-size limit does not prevent it.
  isolate's manual: "If you have systemd-coredump installed, please keep in
  mind that it records core files even for processes inside the sandbox. As it
  configures the kernel to deliver core dumps using a pipe, it is not affected
  by the --core limit." When apport was switched back on, the pipe came back at
  once; `check-host-state.sh` reported it and a further run of the setup script
  repaired it. This is a host setting, so it applies equally to the container
  route.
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
A skipped test counts as a failure. On the validation host it took under a
minute.

The self-test uses box 890 and the host suite boxes 900 to 905, so a worker
already running on the host with boxes from 0 is not disturbed. One test binds a
listening socket to all addresses of the host for a few seconds, to prove that
a sandboxed program cannot reach it.

### 4.4 The other scripts

| Script | What it is for | Needs |
| --- | --- | --- |
| `check-host-state.sh` | Is the host still as the setup left it? Run it after a reboot, after an upgrade, before an examination. Reads only. The validation script runs it as its first step | the worker's user |
| `check-fail-closed.sh` | What a production worker does when isolate is missing or broken (section 8). It breaks isolate on purpose and restores it. Not while a worker is serving | the worker's user, with `sudo` |
| `record-evidence.sh FILE COMMAND...` | Runs one command and keeps its output with the command, the date and the environment in front | - |
| `show-isolate-reports.py` | Prints isolate's raw report for each of the suite's programs and how the worker judged it. For reading, when a test fails on a new host, before changing any test or code | the worker's user |

## 5. How isolate is installed, and what upstream says

**Release.** isolate publishes tags and a `NEWS` file; its GitHub "Releases"
page is empty. The newest tag on 2026-11-26 was `v2.7` (`NEWS`: "Version 2.7
[2026-08-24]"), at commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3`. The setup
script and `infrastructure/docker/worker.Dockerfile` pin the same tag and
commit. On the validation host the build succeeded with Ubuntu's GCC 13.3, its
output shows no warning, and `isolate --version` printed "The process
isolator 2.7 [...] Built on 2026-11-26 from Git commit v2.7".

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
setup script runs exactly that, and systemd found the units there (observed).

**Upstream's instructions for control groups** (manual page, INSTALLATION):

> If you are using systemd, you need to start the `isolate.service` (see service
> files in the `systemd` directory in Isolate's source tree). It establishes
> `isolate.scope` whose cgroup subtree is delegated to Isolate by systemd. The
> service runs a simple daemon isolate-cg-keeper(8) to keep the scope alive.

On the validation host the control group was
`/sys/fs/cgroup/isolate.slice/isolate.service`, with `cpuset memory` enabled
for its children.

**Where the setup departs from upstream's defaults, and why.**

- *Box users.* Upstream's default configuration since 2.3 takes the box users
  from `/etc/subuid` for a user named `isolate`, which `make install` does not
  create. The other documented way is used instead: `first_uid = 60000`,
  `first_gid = 60000`, `num_boxes = 1000`, the same values as
  `infrastructure/docker/isolate.conf`. The setup script stops if any account
  already exists in that range.
- *Reproducibility settings.* The manual's REPRODUCIBILITY section and the
  environment check ask for address-space randomisation off, a fixed CPU
  frequency and no transparent huge pages. Those make timings repeatable in a
  programming contest. They are not needed to contain a program, and switching
  address-space randomisation off weakens the host, so they are left alone. The
  official check therefore exits with 1 on a host set up this way; the
  validation script records those lines and does not let them decide the result
  (item 3).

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
not stated by upstream. The package was not chosen because it installs to
different places (`/usr/bin/isolate`, mode 4754 for group `isolate`,
configuration in `/etc/isolate`, boxes in `/var/lib/isolate`), and the worker's
defaults and the container follow the source layout. That path is Not
implemented here.

## 6. Versions recorded

Item 2. From `docs/evidence/sandbox/10-validation-after-reboot.txt`, where the
commands that printed them are shown.

| What | Value on the validation host |
| --- | --- |
| System | Ubuntu 24.04.5 LTS, x86-64, a KVM guest |
| Kernel | 6.8.0-147-generic (`#147-Ubuntu SMP PREEMPT_DYNAMIC Thu Sep 24 11:33:16 UTC 2026`) |
| cgroup | v2 alone: `/sys/fs/cgroup` is `cgroup2fs`. isolate's control group `/sys/fs/cgroup/isolate.slice/isolate.service`, controllers for boxes `cpuset memory` |
| GCC | `gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0` |
| binutils, C library | GNU ld 2.42; glibc 2.39 (`Ubuntu GLIBC 2.39-0ubuntu8.12`) |
| isolate | "The process isolator 2.7", built from tag `v2.7`, commit `8f185bb37f3f23e29b33b0c7727c91c13429abe3`; SHA-256 of the installed program `2dea26fe1071f994c4dfcc48db99416e1f1fbbaa6ff4efd41c6a3fc2dff22f38`; configuration as isolate prints it: `first_uids=60000 first_gid=60000 num_boxes=1000`, `restricted_init=0 syscall_flags=65535` |
| systemd | 255 (255.4-1ubuntu8.19) |
| Python, pytest | 3.12.3; 9.2.0 |
| Machine | 6 processors, 5923 MB, no swap |

The same file ends its second section with checksums of every file under
`worker/`, `tests/` and `scripts/sandbox/`. They were compared with the working
tree after the run: all 29 match.

To record the versions by hand on another host:

```sh
uname -r ; cat /etc/os-release ; stat -fc %T /sys/fs/cgroup
isolate --print-cg-root ; cat "$(isolate --print-cg-root)/cgroup.subtree_control"
gcc --version | head -n 1 ; ldd --version | head -n 1
isolate --version ; cat /opt/securec-worker/isolate.installed ; sha256sum /usr/local/bin/isolate
```

## 7. Validation items and results

Every row is from the final run: the validation host rebuilt from the fresh
image, set up, rebooted, and then `bash scripts/sandbox/run-sandbox-validation.sh`
as user `securec` on 2026-11-26 at 17:49 UTC. "Where" is the same for every
row: the KVM guest of section 1, host route. Items 5 to 15 are
`tests/test_isolate_host.py`, 47 tests, which use only synthetic C programs
(`tests/host_programs.py`): nine of the kind students write and hostile ones.
pytest prints only "PASSED" for a test that passes, so the figures quoted under
"Observed" (times, sizes, messages) are from `17-isolate-raw-reports.txt`, which
put the same programs through the same runner two minutes later.

| # | Item | Command or tests | Observed | Status |
| --- | --- | --- | --- | --- |
| 1 | Install a maintained isolate by its official instructions | `setup-worker-host.sh` (build of tag `v2.7` at the pinned commit, upstream's `make install`, `isolate.service`); validation step 1: `isolate --version`, owner and mode, `isolate -vv --check-config`, `systemctl is-active isolate.service`, `isolate --print-cg-root` | "The process isolator 2.7"; `root 4755`; configuration accepted; service `active`; control group printed | Passed |
| 2 | Record exact kernel, cgroup, GCC and isolate versions | Validation step 2 | The values of section 6, in the evidence file | Passed |
| 3 | Run the official environment check | Validation step 3: `isolate-check-environment` | `PASS` on the six control-group lines, on `swap`, `core file pattern` and `hard link protection`, and on multithreading and asymmetric cores. `FAIL` on address-space randomisation and transparent huge pages, which are timing settings left alone on purpose; three CPU-frequency lines `SKIPPED (not detected)`. The check's own exit status is therefore 1 | Passed |
| 4 | Run the existing sandbox self-test | Validation section 5 (verdict line 4b): `python -m worker.selftest`; and section 4 (verdict line 4a): `python -m worker` in five configurations that must be refused | `sandbox: isolate`, 19 lines `[PASS]`, "19/19 probes passed", exit status 0. Exit status 2 five times | Passed |
| 5 | Compilation inside the boundary | `test_05_compiler_is_seen_from_the_host_as_the_box_user_in_the_box_group`, `test_05_compile_limits_stop_the_compiler`, `test_05_compiler_cannot_read_files_of_the_host`, `test_05_compiler_cannot_copy_a_host_file_into_the_program`, `test_05_a_program_with_very_many_warnings_still_builds` | 5 passed. Seen from the host, `cc1` is in the box's control group and runs neither as root nor as the worker's user; a compile that needs gigabytes is stopped by its 256 MB memory limit in 0.17 s, and one that needs seconds, given 0.3 s, is stopped at 0.9 s; `#include` and `.incbin` of host files any user may read fail with "No such file" and "file not found" (the same `.incbin` of a file inside the box works, as a control); a source with thousands of warnings builds | Passed |
| 6 | Execution inside the boundary | `test_06_program_is_unprivileged_and_in_its_own_namespaces`, `test_06_running_program_is_seen_from_the_host_as_the_box_user_in_the_box_group`, `test_06_student_program_gives_its_expected_output_in_the_sandbox` (9 programs) | 11 passed. The program is user 60000 + box number with no capabilities, process 2 of its own process namespace, in `/box`; `setuid`, `mount`, `chroot`, `sethostname` are refused; `/usr` is read-only, `/etc` and `/home` are absent; each student program prints exactly its expected output | Passed |
| 7 | CPU, memory, wall-clock, filesystem, output and process limits | The thirteen `test_07_...` tests: `cpu_limit_stops_a_busy_loop_and_reports_the_time_used`, `cpu_limit_counts_every_process_of_the_job`, `memory_limit_stops_a_program_that_keeps_allocating`, `memory_limit_counts_every_process_of_the_job`, `one_huge_allocation_is_not_honoured`, `a_run_after_a_memory_kill_is_judged_on_its_own`, `wall_clock_limit_stops_a_program_that_only_waits`, `a_background_child_can_neither_outlive_nor_hold_up_the_run`, `file_size_limit_stops_one_file_from_growing`, `all_the_files_of_a_job_together_are_bounded`, `a_box_full_of_files_and_special_files_is_still_removed`, `output_limit_applies_to_both_streams_and_the_box_can_still_be_used`, `process_limit_contains_a_fork_bomb` | 13 passed. A 1.0 s CPU limit stops a busy loop at 1.6 s; a 1.5 s wall limit at 1.6 s; a 64 MB limit kills an allocating program at 60 MB and a program writing files at 56 MB; a 1 MB file limit stops a file at exactly 1024 KB; 16 384 bytes of output are kept and no more; a fork bomb never has more than 8 processes and ends at its time limit or its memory limit | Passed |
| 8 | Network isolation | `test_08_a_program_has_no_network_and_cannot_reach_the_host` | Passed. The program sees only `lo`; it cannot connect to listeners the test opened on the host (tried over the host's loopback, over a host address and over an abstract UNIX socket; the loopback and UNIX listeners are first reached from outside the box, as a control), nor to a public address; it cannot open raw or packet sockets; the host's TCP, UDP and UNIX listeners receive nothing | Passed |
| 9 | Host file isolation | `test_09_host_files_and_other_processes_are_out_of_reach`, `test_09_nothing_of_the_worker_lives_where_programs_can_read` | 2 passed. None of 41 host paths can be opened or listed, among them `/etc/passwd`, `/etc/shadow`, the worker's source, a made-up environment file readable by every host user, other boxes, `/proc/1/environ`, disks, `/dev/mem`, `/dev/kmsg`; three paths a program is meant to see (`/usr`, `/box/main.c`, `/dev/null`) are reported, as a control; the program sees no more than three processes; the worker's environment is not readable through `/proc` | Passed |
| 10 | Isolation between different student jobs | `test_10_a_job_finds_nothing_that_an_earlier_job_left` | Passed. A first job leaves a file with a marker in `/box` and in `/tmp`, and a background process; it could not write to `/var/tmp`, `/run`, `/dev` or `/usr/local`. A second job, in the same box and then in another, finds none of it (`found=0`). Control: a second run of the first job itself does find the files in `/box` and `/tmp`; shared memory and `/dev/shm` are fresh even then, and the background process is gone | Passed |
| 11 | No application credentials or secrets exposed | `test_11_nothing_of_the_workers_environment_reaches_the_program_or_the_compiler` | Passed. The program's environment is exactly `PATH`, `TMPDIR`, `HOME`, `LANG`, `LC_ALL` and isolate's own `LIBC_FATAL_STDERR_`; a made-up worker token, API address and worker name appear nowhere; the compiler did not see the worker's environment either (control: outside the box the same GCC did) | Passed |
| 12 | Cancellation | `test_12_cancelling_stops_a_running_program_and_all_its_children`, `test_12_cancelling_during_compilation_stops_the_compiler` | 2 passed. A program that ignores signals, and its three children, are gone; the result says `CANCELLED`; the box is removed and the slot works at once. A compile is cancelled sooner than the same compile takes when left alone. In `17-isolate-raw-reports.txt` isolate had stopped less than 0.01 s after it was asked | Passed |
| 13 | Worker failure and restart | `test_13_a_killed_worker_leaves_a_box_that_the_next_start_resets` | Passed. After `SIGKILL` of a stand-in worker, isolate and the program are still running, the box still exists and the worker's metadata directory is still in `/tmp`; the reset a starting worker performs waits for the run to end at its own limit, removes every box and that directory, and the slot holds nothing of the interrupted job | Passed |
| 14 | Cleanup after each job | `test_14_nothing_is_left_after_a_job_however_it_ended` (8 endings: success, compile error, non-zero exit, segmentation fault, time, memory, output, files left behind) | 8 passed. After each: no box directory, no control group, no process, no metadata directory | Passed |
| 15 | Simultaneous jobs stay isolated | `test_15_simultaneous_jobs_see_nothing_of_each_other`, `test_15_hostile_neighbours_do_not_disturb_another_students_job` | 2 passed. Four jobs running at the same moment, each as a different user and each listening on its own loopback, see none of the others' files, memory, sockets or processes. A student program gives its correct output, repeatedly, while a fork bomb, a memory hog and an output flood run beside it | Passed |

Totals of the final run: the host suite **47 passed**, none failed, none
skipped, in 45 s; the self-test 19 of 19; the unit tests that need no compiler
140 passed on the host; all ten checks of `check-fail-closed.sh` Passed
(section 8).

How it got there. The first run of the host suite, on the first build of the
machine at 15:24 UTC, ended **45 passed, 1 failed** out of 46
(`first-run/first-validation-run-console.txt`). The failure and the weaknesses
hidden behind some of the 45 passes are in section 10. After the corrections
the suite (47 tests) passed in the second validation run and in six further
runs in a row on that build. The machine was then rebuilt from the fresh image.
There the suite passed before any reboot (file 07) and, after two more
corrections (section 10.2, D and I), twice after the second reboot and twice
after the third; the last two are files 10 and 13. A validation run after the
first reboot is the one that showed the leftover directories of 10.2 D; its
output is not among the files kept, so no result is claimed for it here.

To run the host suite alone, on the host:

```sh
cd ~/securec/services/execution-worker
SECUREC_REQUIRE_ISOLATE_HOST=1 /opt/securec-worker/venv/bin/python -m pytest -p no:cacheprovider -vv -rs tests/test_isolate_host.py
```

## 8. Fail-closed behaviour

Two requirements: production fails closed when the sandbox cannot be started or
does not pass its self-test, and the development runner is never selected
automatically in production.

### On the validation host

`scripts/sandbox/check-fail-closed.sh` runs the real entry point,
`python -m worker`, with `SECUREC_ENV=production`, a made-up token and a
stand-in server on 127.0.0.1 that records every request the worker makes. The
development runner logs "USING THE DEVELOPMENT RUNNER" whenever it is
constructed; that line is looked for in every case. Results of the run after
the last reboot (`15-fail-closed-after-reboot.txt`); the run before the first
reboot (`08-fail-closed-before-reboot.txt`) gave the same result in every case.

| Case | What was done to the host | Worker exit status | What the server saw | Development runner | Status |
| --- | --- | --- | --- | --- | --- |
| Control | nothing: the healthy host | 0, after `SIGTERM` | one heartbeat with `selftest_passed: true`, then a request for work | not started | Passed |
| 1 | `SECUREC_SANDBOX=dev-unsafe` and `SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1` | 2 | nothing | not started | Passed |
| 2 | the switch alone, sandbox `isolate` | 2 | nothing | not started | Passed |
| 3 | isolate missing: the program moved away | 2 | nothing | not started | Passed |
| 3b | the same, with the sandbox setting left at its default | 2 | nothing | not started | Passed |
| 4 | isolate present, its control group gone (`isolate.service` stopped) | 2 | one heartbeat, `selftest_passed: false`, 19 of 19 probes failed; no request for work | not started | Passed |
| 5 | isolate present, the memory controller taken from its control group | 2 | one heartbeat, `selftest_passed: false`, 19 of 19 failed; no request for work | not started | Passed |
| 6 | isolate present, the box directory read-only | 2 | one heartbeat, `selftest_passed: false`, 19 of 19 failed; no request for work | not started | Passed |
| 7 | `isolate.service` stopped **and** both development settings | 2 | nothing | not started | Passed |
| Afterwards | everything restored | - | the self-test passes, 19 of 19 | - | Passed |

In cases 4 to 6 the worker's log names the cause in isolate's own words, for
example "Cannot write /sys/fs/cgroup/isolate.slice/isolate.service/box-890/memory.max:
No such file or directory". The control case matters: without it, "asked for no
work" would prove nothing.

The validation script repeats five refusals without breaking anything (its
section 4): the development runner asked for with and without its switch, isolate's
path wrong, GCC's path wrong, and `SECUREC_ENV=Production`. Exit status 2 each
time.

### In the unit tests

`tests/test_fail_closed.py` (32 tests) and parts of `tests/test_units.py` drive
the real entry point, configuration check, factory and start-up sequence on any
machine. Status: Tested in development for the entry point, the configuration
and the factory; Tested using mocks or simulation where a stand-in sandbox
supplies the failing self-test. They also pass on the validation host.

| Situation | What happens | Code |
| --- | --- | --- |
| The development runner, or its switch, in production | Exit status 2 before any sandbox is created or any connection made | `WorkerConfig.problems` in `worker/config.py`; `main` in `worker/__main__.py` |
| `SECUREC_ENV` not exactly `development`, `test` or `production` | Exit status 2 | `ENVIRONMENTS` in `worker/config.py` |
| isolate not installed, not Linux, or GCC missing | `IsolateSandbox` raises; exit status 2; `python -m worker.selftest` exits with 2 | `IsolateSandbox.__init__` in `worker/sandbox/isolate.py` |
| isolate unavailable while the development runner would be available | The factory raises. It returns the development runner only when `SECUREC_SANDBOX=dev-unsafe` was set by name | `create_sandbox` in `worker/sandbox/__init__.py` |
| A box cannot be opened; a probe fails; a box cannot be removed; the self-test cannot be completed | One heartbeat saying the self-test failed, no request for work, exit status 2 | `run_probes` in `worker/selftest.py`; `Worker.serve` and `Worker.run_selftest` in `worker/scheduler/loop.py` |
| A sandbox in which nothing can be compiled or run | No probe passes, not even those that expect "this must not compile" | the probe checks in `worker/selftest.py` |
| isolate fails or gives no report during a job | That compile or run is reported as unavailable, never as a success; isolate's message goes to the worker's log, not to the student | `classify_run`, `classify_compile`, `_log_failure` in `worker/sandbox/isolate.py` |
| A worker that reports a failed self-test, or no isolating sandbox, asks the server for work | In production the server answers `403 WORKER_NOT_ACCEPTED` | `worker_refusal` in `services/backend/app/services/jobs.py`. Its tests are in `services/backend/tests/test_jobs.py` and were not run as part of this work |

Do these tests notice when a guard is gone? On the Windows development machine
each guard above except the server's, and each correction of section 10 that
has a unit test, was removed in turn from a scratch copy of the worker (37
removals; the repository was not touched) and the unit tests were run against
the copy. The check itself found weak tests on the way: two removals went
unnoticed (the box's graceful stop of isolate, and the ownership check before a
leftover metadata directory is deleted), and one made the tests wait for ever
instead of failing. The tests were corrected, and in the final run every one of
the 37 removals made a test fail. That says the tests have teeth. It says
nothing about isolate.

Two limits of the gate itself:

- The self-test runs when the worker starts, not afterwards. If isolate breaks
  while the worker is running, each job from then on is reported as unavailable
  (never as passed), but the worker goes on claiming jobs until it is restarted.
- The server believes what a worker reports. That guards against a worker that
  is misconfigured or broken, not against someone who holds the worker token.

## 9. What this validation does and does not show

**It shows** that on one machine with Ubuntu 24.04.5, kernel 6.8.0-147, GCC
13.3 and isolate 2.7, set up by `setup-worker-host.sh`, the worker's runner
keeps the synthetic hostile programs of the suite inside their box, judges runs
correctly, cleans up, recovers from a killed worker, and refuses to serve when
the sandbox is missing or broken; and that the setup survives a reboot.

**It does not show:**

- **Anything about the container, by itself.** `infrastructure/docker/worker.Dockerfile`,
  `worker-entrypoint.sh` and `docker-compose.worker.yml` prepare control groups
  in their own way, without systemd, and install Debian 12's GCC.
  `run-sandbox-validation.sh` does not run inside that container. The container
  has had its own run, with its own script (`scripts/deploy/validate-worker.sh`),
  reported in `docs/DEPLOYMENT_VALIDATION.md`: the self-test and the host suite
  of section 7 pass there too. The sysctl settings of section 4.2 are host
  settings and are needed there as well; the container's entry point refuses a
  host without them.
- **Another kernel, another release, another host.** One kernel version, one
  GCC, a KVM guest. Not Ubuntu 26.04. Not the machine that will serve the
  examination, and not that machine's network: no firewall was involved and no
  server was connected.
- **That no escape exists.** The hostile programs are the ones someone thought
  of. A pass means those were stopped.
- **Load.** At most four jobs ran at once, for seconds. Throughput and behaviour
  over hours were not measured.
- **Timing accuracy.** The settings that make timings repeatable were not
  applied (section 5). Time limits were enforced; the same program may be
  measured a little differently from run to run.

**Seen on the host, and by design:**

- A program can read the host's `/usr`, `/bin` and `/lib` (read-only),
  including `/usr/local/etc/isolate`. Never install the worker, its Python
  environment or its environment file there. Item 9 has a test for where the
  worker lives.
- A program can learn the host's name, kernel release, number of processors and
  total memory, and the names of the devices in `/dev` (194 entries; it cannot
  open disks, `/dev/mem` or `/dev/kmsg`). isolate gives a box its own process,
  mount, IPC and network namespaces, not a host-name namespace. `/dev/pts`,
  `/dev/mqueue`, `/dev/shm` and `/tmp` are empty in a new box
  (`17-isolate-raw-reports.txt`).
- Within one job, files in `/box` and `/tmp` persist from the compile to every
  run: one job, one box. Between jobs nothing persists.
- A fork bomb is held to its process limit and still fills its box's memory
  limit with kernel memory (section 10). Both limits belong to the box, so this
  costs other jobs nothing beyond that box's allowance.
- Total file space is bounded only because the box directory is a `tmpfs`
  (section 2).

## 10. What was found

Three groups, kept apart: what reading isolate's source found before anything
had run, what the real runs then showed about those, and what only the real
runs found.

### 10.1 Found by reading, and what the real run showed

Checking the runner and the self-test against isolate's manual page and source
found fifteen defects before any run. All were corrected then.

| # | Defect found by reading | What the real run showed |
| --- | --- | --- |
| 1 | A program that flooded its output was stopped by killing isolate outright, which leaves an empty report, and an empty report was read as "service unavailable" | **Confirmed.** Killed outright, isolate exits with status -9 and its report is empty (`17-isolate-raw-reports.txt`). Asked to stop instead, it writes `status:SG`, `message:Interrupted`, `killed:1`, exactly as the source reads, and the run is judged "output limit exceeded" |
| 2 | An empty report with isolate's exit status 0 or 1 fell through to "success" | Not exercised: isolate never produced such a report. Unit tests only |
| 3 | The control group's out-of-memory flag is never reset while a box exists, so every later test case of a job would be "memory limit exceeded" | **Confirmed.** The run after a memory kill carries `cg-oom-killed:1` with `exitcode:0`; it is now judged a success (item 7) |
| 4 | `cg-mem` is the box's lifetime peak, so a run's figure would be the compiler's | **Confirmed.** A run's report repeats the compiler's 6788 KB; the figure now given is the run's own 1792 KB |
| 5 | `--extra-time` is an absolute time, so `0.5` had no effect | Consistent: with the corrected value a 1.0 s limit stops a run at 1.6 s and a 0.3 s limit stops a compile at 0.9 s. The old value was not run |
| 6 | The compiler was killed if it printed more than 256 KB | **Confirmed** that such output occurs: a 1600-function source exceeds the cap and now builds |
| 7 | A run stopped by a signal sent to isolate from outside looked like the program's own failure | The report format is confirmed (see 1). An interruption by a third party was not staged |
| 8 | A box that failed to initialise left its metadata directory behind; a failed cleanup was ignored | Consistent: after everything that ran since the last reboot, the fail-closed run with its 38 boxes that could not be opened among it, no metadata directory was left in `/tmp` (`18-observations.txt`). A failing cleanup was not staged |
| 9 | Nothing reset the boxes of a killed worker | **Confirmed**, and the correction worked (item 13), but it was incomplete: see 10.2, D |
| 10 | isolate's own error message was discarded | The correction was seen working: the worker's log names the cause in the fail-closed run |
| 11 | The self-test's `network_access` probe used `struct timeval` without `<sys/time.h>` | **Confirmed with GCC:** "variable 't' has initializer but incomplete type" (`18-observations.txt`). The self-test would have failed on every host |
| 12 | `compile_time_host_include` included only `/etc/shadow`, which is refused to any unprivileged program | **Confirmed:** without any sandbox GCC is refused `/etc/shadow` ("Permission denied") and reads `/etc/passwd` |
| 13 | A box that could not be removed, or a self-test that raised, crashed the worker instead of failing the self-test | Partly exercised: boxes that cannot be opened fail the self-test and the worker exits with 2. A self-test that raises was not staged |
| 14 | Any `SECUREC_ENV` other than exactly `production` switched the production checks off | The correction was seen working: `Production` is refused with exit status 2 |
| 15 | After a last-resort kill the exit status was not collected | Not exercised |

None of the fifteen was contradicted. The one thing most in doubt beforehand,
whether the worker's user may signal the setuid isolate process at all, is
settled: it may, and isolate had stopped less than 0.01 s later.

### 10.2 Found only by running

| | What | Kind | What was wrong | Correction |
| --- | --- | --- | --- | --- |
| A | A fork bomb can end at its memory limit | Test expectation | Two tests expected "time limit" only. A fork bomb held to 8 processes fills its box's 128 MB memory limit with kernel memory. The kernel's report in `18-observations.txt`: usage 131 072 kB of 131 072 kB, `slab_unreclaimable` 133 245 840 bytes, the processes' own memory under 1 MB, 8 tasks of 32 to 320 pages. In the five runs recorded in files 17 and 18 it ended at the memory limit twice and at the time limit three times. It was contained either way. This was the one failing test of the first run | Both endings are accepted, with the reason written where the tests stand |
| B | The self-test's `compile_bomb` probe | Worker code | Its source called a macro with the wrong number of arguments, so it was an ordinary error as well as a bomb, and the probe accepted any compile that did not succeed. It would have passed on that error alone | The source is valid C that needs gigabytes; the probe passes only if a limit stopped the compiler |
| C | The self-test's `compile_time_host_include` probe | Worker code | It passed whenever the compile "did not succeed", which includes a sandbox that cannot run the compiler at all. Seen with the memory controller taken away: 18 of 19 probes failed, this one passed | It passes only if the compiler itself refused the file. The same case now fails 19 of 19 |
| D | A killed worker's metadata directory | Worker code | A worker killed in the middle of a job left its metadata directory in `/tmp` (a 141-byte report of the last step, no student code), and the reset at the next start did not remove it. Found because a count expected to be 0 was 2 | The directory's name carries the box number; the start-up reset removes those of the worker's own boxes, and only directories belonging to the worker's user. Item 13 checks it |
| E | Two tests needed a slow compile and used the bomb | Test | The bomb is over in under 0.2 s, so "see the compiler from the host" and "cancel during compilation" depended on luck of timing | They use a large ordinary source that takes over a second; the cancellation test first shows that the same compile, left alone, takes longer |
| F | The bound on a run's memory figure | Test | "Under 16 MB" could not tell the run's own figure (under 2 MB) from the compiler's (6 to 7 MB) | 4 MB |
| G | Missing controls | Test | Five checks would have passed just the same if the program doing the looking had been broken: the assembler's `.incbin`, the list of host paths, the search for the token, the next job's search, and the compiler's environment | Each now has a control that shows the positive case |
| H | `setup-worker-host.sh` re-issued the apport change on every run | Script | Harmless, but not "does only what is missing" | It looks first |
| I | `run-sandbox-validation.sh` printed dots, not test names | Script | The worker's `pyproject.toml` asks pytest for quiet output | `-vv`; the evidence now starts with the command, date and environment, and the host state is checked first |
| J | Evidence named `*.log` | Evidence | The repository ignores `*.log` | Stored as `.txt` |

No defect was found in the sandbox's configuration: isolate's configuration
file, the systemd arrangement, the `tmpfs` and the sysctl settings worked as
written on the first run, and the setup script needed no correction to do its
job.

Also seen, and not defects: installing packages restarts system services on
Ubuntu (section 4.2); the self-test takes about six seconds.

## 11. Evidence

In `docs/evidence/sandbox/`. Each numbered file starts with the command, the UTC
date, the host, the system, the kernel, the cgroup type, GCC, and isolate's
version, tag and commit, then the command's output as printed and its exit
status. They are stored as `.txt` because the repository ignores `*.log`; on the
host they were written as `.log`, which is the name the two sequence scripts
use. They are as produced: `02-setup-first-run.txt` still has the carriage
returns of apt's progress display.

The numbered files are all from the second build of the machine on 2026-11-26.
Files 01 to 08 are from before its first reboot (started 15:48:31 to 15:51:27
UTC). Files 09 to 18 are the final run, after its third and last reboot at
17:48:52 (started 17:49:07 to 17:51:17 UTC). The runs in between (section 7)
were overwritten by the final run and are not kept.

| File | What it is |
| --- | --- |
| `00-sequence-part-a.sh`, `00-sequence-part-b.sh` | The two short scripts that ran the steps below in order |
| `01-setup-plan.txt` | `setup-worker-host.sh --plan` on the fresh image |
| `02-setup-first-run.txt` | The setup on the fresh image |
| `03-setup-second-run.txt` | The setup again: every step already done |
| `04-host-state-with-apport-switched-back-on.txt` | `check-host-state.sh` after apport was re-enabled by hand: two lines `WRONG`, exit status 1 |
| `05-setup-repair-run.txt` | The setup again: it repairs that |
| `06-host-state-before-reboot.txt` | `check-host-state.sh`: as set up |
| `07-validation-before-reboot.txt`, `08-fail-closed-before-reboot.txt` | The validation and the fail-closed check before the reboot. Both passed. They ran with the worker as it was before correction D and before the validation script printed test names; the checksums inside say exactly which files |
| `09-host-state-after-reboot.txt` | `check-host-state.sh` 15 seconds after the last reboot: as set up |
| `10-validation-after-reboot.txt` | **The final complete run** of `run-sandbox-validation.sh`: items 1 to 15 |
| `sandbox-validation-20261126T174907Z-securec-worker.txt` | The same run as the script itself wrote it |
| `11-environment-check.txt` | `isolate-check-environment` on its own (exit status 1, see item 3) |
| `12-selftest.txt` | `python -m worker.selftest` on its own |
| `13-host-suite.txt` | The host suite on its own, one line per test: 47 passed |
| `14-unit-tests-on-the-host.txt` | The unit tests that need no compiler, on the host: 140 passed |
| `15-fail-closed-after-reboot.txt` | `check-fail-closed.sh` (section 8) |
| `16-host-state-at-the-end.txt` | `check-host-state.sh` after all of it: as set up |
| `17-isolate-raw-reports.txt` | `show-isolate-reports.py`: isolate's report for each kind of program, and what a program can learn about the host |
| `18-observations.txt`, `18-observations.sh` | Four small observations cited in section 10, and the script that made them |
| `kernel-log-of-the-final-boot.txt` | `dmesg` at the end, with the kernel's out-of-memory reports |
| `first-run/first-validation-run-console.txt` | The very first validation run, on the first machine: 45 passed, 1 failed. As produced, by the first version of the script, which did not yet print the environment at the top (it is in its section 2) |
| `first-run/raw-reports-after-the-first-run.txt` | The first look at isolate's raw reports, with which the first run was understood. No header: it was an ad-hoc script, later turned into `show-isolate-reports.py` |

## 11a. Re-run on 2026-12-01 with the final code

Five days later the guest was still as the last run had left it (booted
2026-11-26 17:48:52, never restarted since). Two changes had been made to the
worker in the meantime, neither in the sandbox runner: the worker now sends its
first heartbeat before its first claim (`worker/scheduler/loop.py`), and one
control in the host suite was loosened (below). The validation was run again on
that code:

```
bash scripts/sandbox/run-sandbox-validation.sh        # as the securec user, 2026-12-01 08:31 UTC
    Passed   host is as setup-worker-host.sh left it (check-host-state.sh)
    Passed   1. isolate 2.7 installed as its documentation requires
    Passed   2. kernel, cgroup, GCC and isolate versions recorded
    Passed   3. isolate-check-environment: every required line PASS
    Passed   4a. fail-closed start-up
    Passed   4b. python -m worker.selftest: every probe passed
    Passed   unit tests on this host                       (141 passed)
    Passed   5 to 15. host test suite                      (47 passed in 44 s)
    OVERALL: Passed
```

Evidence: `docs/evidence/sandbox/19-validation-final-code-20261201.txt`.

**The loosened control.** `test_12_cancelling_during_compilation_stops_the_compiler`
first compiles a large source undisturbed, to show that a compile cancelled half
a second in was stopped by the cancellation and not by finishing. It required
the undisturbed compile to take more than 1.0 s. On this guest it takes about
1.1 s; in the worker container on the other guest it took 0.97 to 1.00 s, and
the control failed there, once on 2026-12-01 and in four of six extra runs on
2026-11-26. The bound is now 0.75 s, one and a half times the delay it guards.
Nothing about the sandbox changed. After the change the suite passed on this
guest (above) and in the container (47 passed).

## 12. What was checked online, and what was not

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

What was stated before the run from memory or from search-result summaries, and
is now observed on the validation host: Ubuntu 24.04 has kernel 6.8, GCC 13 and
cgroup v2 by default; a fresh Ubuntu pipes core dumps to apport; systemd reads
units from `/usr/local/lib/systemd/system`; `isolate --version` and
`isolate-check-environment` print what their sources say. The validation
script's reading of the official check's output, written from that check's
source, worked on the real output without change.

Still not checked:

- That `resolute` is Ubuntu 26.04, and anything else about 26.04 (summaries
  only; never run).
- The Hyper-V, VirtualBox and WSL commands and settings of section 3 (memory
  and summaries; none was run).
- That newer GCC releases reject code that GCC 13 accepts (memory).
- An installation from the Ubuntu Server ISO, which creates swap: the setup
  script's swap step has never executed.
