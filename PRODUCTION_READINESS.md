# Production Readiness Tracker

Last updated: 2026-12-01. Branch `production-readiness`; the baseline is tag `v0.1.0`.

**Classification: NOT READY FOR GRADED EXAMINATIONS.**

Six of the fifteen mandatory release gates are not met, and none of them can be
met by more automated work: the application has not been tried by a person on a
real machine, no independent security review has taken place, the institution
has not approved its policies, and no supervised pilot has been held. What has
changed in this cycle is everything below those: the server, the database, the
sandbox and the deployment have now run for real, and the defects that exposed
are fixed.

This file is the summary. Each line names the document that holds the
commands, the environment and the observed output.

## 1. Status words

Used exactly as follows, here and in the documents this file points to.

| Status | Meaning here |
| --- | --- |
| Not implemented | The code or the document does not exist |
| Implemented but untested | Written; never run |
| Tested using mocks or simulation | Run against a stand-in (a fake Redis, a stand-in window, simulated students) |
| Tested in development | Run for real on a development machine: the Windows machine or the Linux workstation |
| Tested in production-like deployment | Run in the shape production will have, on real Linux with the real components, in throwaway virtual machines; not on the institution's server |
| Validated on physical hardware | Observed by a person on a real machine with a real screen, keyboard and clipboard |
| Blocked by external requirements | Cannot proceed without something only the owner or the institution can provide |
| Failed | Run, and the result was not acceptable |
| Passed | Run, and the result was as required (the row says where) |

## 2. Where things ran

Four environments. A result belongs to the environment it was obtained in and
is never summed with another.

| Environment | What it is | Status its results carry |
| --- | --- | --- |
| Windows development machine | Windows 11 Pro 10.0.26200, Core i7-12700T, 15.7 GB. Python 3.13.5; PostgreSQL 18.1 (portable, loopback, no service). No Redis, WSL or Docker. C compiler: `zig cc` | Tested in development |
| Linux workstation | The owner's HP Z840, Xeon E5-2630 v4, 15 GB, Ubuntu 24.04.5, kernel 7.0.0-38. Python 3.12.3, GCC 13.3.0. PostgreSQL 18.7 and Redis 8.12.0, unpacked or built without root, loopback only. The application runs as plain processes | Tested in development |
| Sandbox guest | A KVM guest on the owner's second workstation: Ubuntu 24.04.5, kernel 6.8.0-147, cgroup v2, GCC 13.3.0, isolate 2.7 under systemd (the host route) | Tested in production-like deployment |
| Deployment guests | Two more KVM guests there, Docker Engine 29.10.1 and Compose 5.8.0: the server stack of `docker-compose.prod.yml`, and the worker container. User-mode networking, throw-away certificates, no DNS name | Tested in production-like deployment |

Nothing has run on the institution's server, behind its firewall, under its
DNS name or with its certificate. The guests were created without root on the
workstations by `scripts/sandbox/dev-vm.sh` and change nothing on them outside
one directory.

## 3. Release gates

| # | Gate | Status | Where the evidence is | What is missing |
| --- | --- | --- | --- | --- |
| 1 | Existing functional tests pass | **Passed** (Tested in development, Windows and Linux) | `docs/PRODUCTION_TEST_REPORT.md`, section 2 | Nothing |
| 2 | PostgreSQL and real Redis integration tests pass | **Passed** (Tested in development) | `docs/POSTGRESQL_VALIDATION.md`, `docs/REDIS_VALIDATION.md`: on Linux with PostgreSQL 18.7 and Redis 8.12.0, 55 of 55; on Windows with PostgreSQL 18.1 and no Redis, 50 and 5 skipped | A run on the institution's server |
| 3 | Multiprocess session and deadline handling are validated | **Passed** (Tested in development) | The same: 15 concurrency tests on each of 1, 2 and 4 API processes; three schedulers at a real deadline; the load runs' integrity checks | The same |
| 4 | Linux sandbox initialization, compilation and execution are validated | **Passed** (Tested in production-like deployment) | `docs/SANDBOX_VALIDATION.md`, items 1 to 6; the same suite inside the worker container, `docs/DEPLOYMENT_VALIDATION.md` | The real worker machine in its network |
| 5 | Sandbox security tests pass | **Passed** (Tested in production-like deployment) | `docs/SANDBOX_VALIDATION.md`, items 7 to 15: 47 tests on the host route, 47 in the container; self-test 19 of 19 | The same; an independent look (gate 13) |
| 6 | Production cannot fall back to unrestricted execution | **Passed** (Tested in production-like deployment, and by unit tests) | `docs/SANDBOX_VALIDATION.md`, section 8: ten staged failures on the real host, each ending in a refusal with no job claimed and the development runner never constructed; the server refuses a worker that does not report isolate and a passed self-test (mutation-checked); the container's entry point refuses an unprepared host | Nothing known |
| 7 | Production deployment is successfully exercised | **Tested in production-like deployment; one item Failed; not exercised on the real server** | `docs/DEPLOYMENT_VALIDATION.md`: a complete run including destructive steps, an update of the running stack with a migration, real jobs end to end, and a check from a second computer | Failed: removing API replicas while requests flow loses about one request in forty. Missing: the institution's server, DNS name, certificate and firewall; a browser and the student application from a second computer |
| 8 | Actual clipboard protection is validated | **Not met.** Tested using mocks or simulation | Unit and end-to-end tests with constructed paste events | Tests W-09 to W-13 of `docs/MANUAL_PLATFORM_TESTS.md`, by a person |
| 9 | Actual examination-mode behaviour is validated | **Not met.** Tested using mocks or simulation | Unit tests against a stand-in window; end-to-end tests with examination mode simulated | Tests W-05 to W-08 and W-14 to W-26, by a person. The release of the real full-screen window has never been observed |
| 10 | All permitted student platforms are physically tested or have an approved alternative | **Not met** | Windows: no physical test run. macOS: Blocked by external requirements (no Mac; postponed by the owner on 2026-11-26). Linux client: Implemented but untested | The physical tests per platform, or the institution's approval of the supervised-laboratory alternative (`docs/MANUAL_PLATFORM_TESTS.md`, section 11) |
| 11 | The intended examination capacity is demonstrated | **Tested using mocks or simulation**, on the Linux workstation | `docs/PRODUCTION_LOAD_TEST_REPORT.md`: 500 simulated students on 6 and on 8 API processes within the targets, nothing acknowledged lost; a full-length run | Simulated students and simulated workers only; not through the reverse proxy; a burst of 500 sign-ins in 15 s misses its target; the real server has not been measured |
| 12 | Backup and restoration are successfully tested | **Passed** (Tested in production-like deployment) | `docs/DEPLOYMENT_VALIDATION.md` (the repository's `backup.sh` and `restore.sh` on PostgreSQL 18 in the stack, 19 checks); the same command sequence as a test on both development hosts, `docs/POSTGRESQL_VALIDATION.md` section 6 | A restore by the scripts while an examination is active; a copy kept off the server; the real server |
| 13 | No unresolved critical security findings remain after independent review | **Not met.** Blocked by external requirements | None: no independent review has taken place. `docs/RELEASE_CHECKLIST.md`, section 5, says what a reviewer should be given | A reviewer who did not write the system |
| 14 | Institution-approved privacy and examination policies are available | **Not met.** Blocked by external requirements | Drafts and templates only (`docs/PRIVACY_POLICY_TEMPLATE.md` and the pilot pack) | The institution's approval |
| 15 | A supervised pilot examination is successfully conducted | **Not met** | The pilot pack is prepared (`docs/PILOT_EXAM_PLAN.md`, `docs/pilot/`, `sample-data/pilot/`); no pilot has been held | Real participants |

## 4. Phases

| Phase | Status | Document |
| --- | --- | --- |
| P0 Version control and baseline | Passed | `PROGRESS.md`; tag `v0.1.0` |
| P1 PostgreSQL | Passed, Tested in development on two hosts | `docs/POSTGRESQL_VALIDATION.md` |
| P2 Real Redis, several processes | Passed, Tested in development (Linux) | `docs/REDIS_VALIDATION.md` |
| P3 Linux sandbox | Passed, Tested in production-like deployment | `docs/SANDBOX_VALIDATION.md` |
| P4 Windows on a physical device | **Not run.** The sequence, the build and a one-command start are ready | `docs/MANUAL_PLATFORM_TESTS.md` |
| P5 Deployment | Tested in production-like deployment; one item Failed | `docs/DEPLOYMENT_VALIDATION.md` |
| P6 Load | Tested using mocks or simulation | `docs/PRODUCTION_LOAD_TEST_REPORT.md` |
| P7 macOS and Linux clients | macOS: Blocked by external requirements. Linux: Implemented but untested | `docs/PLATFORM_COMPATIBILITY.md`, `docs/PACKAGING_GUIDE.md` |
| P8 Authentication and release hardening | Reviewed by the author; two defects fixed; not independently reviewed | `docs/PRODUCTION_TEST_REPORT.md`, section 8; `docs/RELEASE_CHECKLIST.md` |
| P9 Pilot preparation | Prepared; no pilot held | `docs/PILOT_EXAM_PLAN.md` |

## 5. What this cycle found

Running the system for real found defects that a passing test suite on SQLite,
a fake Redis and a stand-in sandbox had not. All of these are fixed, and each
fix has a test that fails without it (the mutation checks remove 24 guards one
at a time and every removal is caught).

| Area | Found | By |
| --- | --- | --- |
| Server on PostgreSQL | A first join from several requests at once answered 500; a compile racing a save answered 500; ending an examination could deadlock against submissions | Simultaneous requests against real processes |
| Server when the database is down | Every request hung for 130 s and the readiness check never answered | Stopping PostgreSQL under a running examination |
| Server with real Redis | After a Redis restart no dashboard or student received live updates until the application was restarted; publishing had no time-outs | The first run against a real Redis |
| Sign-in | A token renewal whose answer was lost on the network signed the student out in the middle of an examination | Review of the renewal path |
| Session rules | Recovered work was left out of the submission; a pass of the checks carried over to another launch; a suspended session could move to another device without a record | Tests written for the manual sequence |
| Student application | The server address could never be accepted in a packaged build; a tool or display present when examination mode starts was never reported; five more | Preparing the manual tests by reading every path |
| Worker and sandbox | Fifteen defects in the isolate runner found by reading its source, four more only by running (two self-test probes that could not fail among them) | The sandbox guest |
| Deployment | The API logged query strings, which can carry a one-time sign-in code; a removed replica held requests for 60 s; the worker container did not need to be privileged; ten more by running, fifteen by reading | The deployment guests |

The complete list, with the test for each, is in
`docs/PRODUCTION_TEST_REPORT.md`, section 9.

## 6. Open problems

Not fixed. Each is in `docs/KNOWN_LIMITATIONS.md` with its consequence.

| Problem | Consequence | What to do meanwhile |
| --- | --- | --- |
| **Failed:** removing API replicas while requests flow loses about one request in forty | A student's request fails once (the client retries) | Change the number of replicas only outside examinations |
| A burst of 500 sign-ins within 15 s takes several seconds each | Slow sign-in at the start if everyone arrives in the same seconds | Let students arrive over some minutes; sign-in happens before the examination starts |
| No physical test of the Windows application | Whether the full-screen window, the paste block and the capture exclusion behave as the code intends is unknown | Run the manual sequence |
| Virtual machine and remote-session checks run only before the examination | Not repeated when a session is recovered | The invigilator's check of the person and the machine |
| Remote-access and screen-sharing tools are matched by name only | A renamed or browser-based tool is not seen | Invigilation; stated in the capability matrix |
| Nothing is code-signed; no icon; no automatic update | Windows warns on installation; updates are manual | A signing certificate before any distribution to students |

## 7. What only the owner or the institution can do

In this order. Each unblocks a gate.

| Step | Gate | Exact start |
| --- | --- | --- |
| Try the Windows application by hand, then run the manual sequence | 8, 9, 10 | `pwsh scripts/testing/start-manual-test.ps1`, then `docs/MANUAL_PLATFORM_TESTS.md` sections 3 to 5 |
| Decide which platforms students may use, and whether the supervised-laboratory arrangement is the alternative for the others | 10 | `docs/MANUAL_PLATFORM_TESTS.md` section 11 |
| Provide a Mac, or exclude macOS | 10 | `docs/PACKAGING_GUIDE.md` section 4.2 |
| Provide the server (or a machine like it), its DNS name and certificate, and repeat the deployment validation there | 7, 11, 12 | `docs/DEPLOYMENT.md`; `scripts/deploy/validate-deployment.sh --allow-destructive` on a test instance |
| Commission an independent security review | 13 | `docs/RELEASE_CHECKLIST.md`, section 5 |
| Have the privacy notice and examination policy approved | 14 | `docs/PRIVACY_POLICY_TEMPLATE.md`, `docs/pilot/` |
| Obtain a code-signing certificate; choose a licence | release | `docs/PACKAGING_GUIDE.md`; `LICENSE` is a placeholder |
| Hold pilot A, then B, then C | 15 | `docs/PILOT_EXAM_PLAN.md` |

## 8. Decision

| Use | Decision | Why |
| --- | --- | --- |
| Graded examination | **NO-GO** | Gates 7 (on the real server), 8, 9, 10, 13, 14 and 15 are not met |
| Supervised, non-graded pilot A (5 to 10 volunteers, 30 minutes, invigilators in the room, paper fallback) | **NO-GO today; GO once three things are done** | (1) The owner has run the manual Windows sequence on at least one machine and the window released every time. (2) The server stack and a worker have been brought up on the machine the pilot will use and `validate-deployment.sh` passed there. (3) The participants have been given the pilot privacy notice. Everything else a pilot needs has been run |
| Demonstration and development use with synthetic data | GO | This is what the system has been doing |
