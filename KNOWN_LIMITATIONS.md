# Known Limitations (summary)

The full list, with detail, is `docs/KNOWN_LIMITATIONS.md`. This page is the
short version for someone deciding whether the system can be used yet.

**Release 0.1.0 is not ready for a graded examination.** It has been built and
exercised on one Windows 11 development machine. The following must happen
first, in this order:

1. **Run the execution sandbox.** The `isolate` runner and its break-out
   self-test have never executed (no Linux host was available). All compile and
   run testing used a development runner with no isolation.
2. **Run on PostgreSQL and Redis.** Everything was verified on SQLite and an
   in-process Redis stand-in. The migration's PostgreSQL parts, row locking
   under real concurrency and multi-process operation are unverified.
3. **Bring up the deployment.** The Dockerfiles, Compose files, nginx
   configuration, backup scripts and CI workflows were written and never run.
4. **Check the client by hand on each platform** students will use. Only Windows
   11 was run, and there the real full-screen mode, capture exclusion and a
   paste from the real clipboard were not exercised. macOS and Linux were never
   run. The Windows installer builds but has not been installed; nothing is
   code-signed.
5. **Run a supervised pilot** with real students and invigilators.

Things that will not change, because they follow from running without
administrator rights on laptops the students own:

- Switching to another application is **detected, not prevented**, and a very
  quick switch may be recorded only at low confidence.
- On Linux under Wayland the application that took focus cannot be identified.
- Screen capture cannot be blocked on Linux, and only partly on macOS.
- A second device, notes, or a neighbour are invisible to the software.
- A deliberately modified client can suppress its own reports. It cannot obtain
  hidden tests, other students' work, extra time or a second submission.
- Similarity results are advisory.

Performance: see `docs/PERFORMANCE_REPORT.md`. Measured on one laptop with one
server process, SQLite and simulated workers: 300 simultaneous students served
with every save and submission acknowledged; at 400 and 500 nothing was lost but
the server was too slow to use. The production configuration has **never been
measured**, and 500 students needs several server processes, which have never
been run together.

Also undecided or absent: no licence has been chosen, the Git repository is
local only (no remote, nothing published), and there is no automatic update for
the client.
