# Security Review

Release 0.1.0. A record of the security review carried out during development:
what was looked at, what was found and fixed, what the tests do and do not
establish, and what remains open.

**This is a self-review by the system's own developer, with no independent
reviewer and no penetration test.** It should be read as a list of what was
checked, not as assurance. An independent review is recommended before any
graded use; section 6 says where it should look first.

All testing was against local development instances on one machine. No testing
was done against any third-party or production system.

## 1. Scope and method

| Area | How it was reviewed |
| --- | --- |
| Server authorisation (roles, examination access, group restriction, object ownership) | Automated tests that attempt each forbidden access; code reading of every endpoint that filters by group |
| Session state machine, deadlines, submission | Automated tests including races (double submission, submission against the deadline sweep), replays and late data |
| Authentication | Automated tests for token expiry and forged tokens, refresh rotation and reuse, credential binding, rate limits; OIDC against a fake provider (forged or replayed state, the PKCE-bound hand-off code, wrong audience, issuer, nonce or expiry, an unknown signing key, redirect allow-list, takeover of an existing email by another identity) |
| Hidden test data and questions before the start | Automated tests on every student-facing response |
| Client hardening (Electron) | Unit tests of the allow-list, CSP, IPC validation; end-to-end assertions in the real application on Windows |
| Paste protection and focus classification | Unit tests including an exhaustive property test; end-to-end on Windows |
| Privacy (what the client reads and sends) | Code reading of every platform probe and every event payload; tests that payloads carry lengths and labels, not content |
| Execution worker | Unit tests of command construction, result classification and the self-test logic with a fake sandbox. **The real sandbox was not run** |
| Deployment files | Read through twice. **Never executed** |
| Dependencies | `npm audit` and `pip-audit` on 2026-11-26 |

**Test strength.** `tests/security/mutation_check.py` removes twelve guards
from the source one at a time and confirms that the test meant to protect each
then fails. All twelve were caught. This shows those tests have teeth; it says
nothing about guards that have no test.

## 2. Findings fixed during development

Severity is the reviewer's own judgement of the impact had the defect shipped.

### Confidentiality and authorisation

| # | Finding | Severity | Fix | Test |
| --- | --- | --- | --- | --- |
| 1 | Staff limited to one group received whole-examination counters over the live channel, and alerts about students who belong to no group | Medium | The delivery filter matches the group exactly; counters are published per audience | `test_group_scope.py`; mutation check |
| 2 | The extensions, preflight-waiver and announcement lists were not narrowed to the caller's group; a group-limited invigilator's announcement went to the whole examination; they could answer another group's assistance request | Medium | Lists filtered; announcements carry a target group; `403 OUTSIDE_ASSIGNED_GROUP` | `test_group_scope.py` |
| 3 | A group-limited invigilator could issue a new examination credential (releasing the device binding) for a student in another group | Medium | Group check before issue | `test_load_findings.py` |
| 4 | A production server would give student code to any worker holding the worker token, including one started with the non-isolating development runner | High (misconfiguration) | In production only a worker reporting the `isolate` sandbox and a passed self-test receives jobs or counts as available | `test_jobs.py` |
| 5 | Demonstration accounts with known passwords could sign in whenever they existed in the database | High | They are refused unless demonstration mode is on, and demonstration mode is refused in production | `test_cli_and_demo.py` |

### Availability

| # | Finding | Severity | Fix | Test |
| --- | --- | --- | --- | --- |
| 6 | Argon2id verification ran inside an open database transaction, so a class signing in together queued behind one another (found by the load test) | Medium | Hashing happens outside any transaction, on a bounded number of threads; credential binding re-reads the row under a lock | `test_load_findings.py` |
| 7 | Sign-in was limited to 30 attempts a minute per client address. A class behind one address (campus NAT, a lab gateway) would have been locked out | High | Separate, larger per-address limit (600 a minute by default); the per-account limit stays at 10 | `test_review_findings.py` |
| 8 | With Redis configured, a Redis outage made every authenticated request fail, including saving and submitting | High | The limiter falls back to counting per process and retries Redis | `test_review_findings.py` |
| 9 | The private listener for workers never connected to the realtime hub, so "your job finished" pushes were dropped in the production topology (clients still got results by polling) | Low | The listener starts the hub | Not tested (needs Redis and two processes) |
| 9c | A final submission from a session the server had marked "temporarily disconnected" was refused. Under load, delayed heartbeats put sessions in that state, so a slow server turned into refused submissions | High | A submission from the session's owner resumes the session and is then processed; suspended and recovery-pending sessions remain non-submittable | `test_load_findings.py` |
| 9b | Authentication left a database transaction open across the hand-off from the authentication step to the endpoint. With more simultaneous requests than worker threads, threads and database connections waited on each other until time-outs fired: in the 500-student load run saving stalled and no final submission was confirmed. Not specific to SQLite | High | The authentication step ends its transaction before returning | `test_load_findings.py` (300 simultaneous requests; fails without the fix) |

### Integrity and correctness

| # | Finding | Severity | Fix | Test |
| --- | --- | --- | --- | --- |
| 10 | An examination that had not started could be "ended", producing an ended examination with no sittings | Low | Only a running or paused examination can be ended; otherwise it is cancelled with a reason | `test_group_scope.py` |
| 11 | Saving marks without notes erased existing notes | Low | Only fields that are present are changed | `test_group_scope.py` |
| 12 | Similarity regions paired unrelated line ranges | Low (misleading evidence) | Regions are built from matching fingerprints | `test_group_scope.py` |

### Privacy and honesty of the client

| # | Finding | Severity | Fix | Test |
| --- | --- | --- | --- | --- |
| 13 | The administrator's retention settings were stored and never used; retention used the server defaults | Medium | The retention job reads them (examination value, then setting, then default) | `test_review_findings.py` |
| 14 | The monitoring purge left personal messages, assistance requests, preflight waivers and per-session counters behind | Medium | All removed or reset | `test_review_findings.py` |
| 15 | The Windows virtual-machine probe read the BIOS serial number, which it did not need | Low | No longer read | Code reading |
| 16 | The consent notice said objections are recorded with the incident; the client had no way to record one | Medium | "Session records" screen: the student reads what was recorded and adds an objection | Windows end-to-end |
| 17 | Examination mode reported the window as kiosk without checking | Low | The window is checked after the request; the status says "not full screen" when it is not | Unit test |
| 18 | A local copy of answers could stay on the laptop indefinitely when a session ended without a confirmed submission | Low | Copies untouched for 30 days are removed at start-up | Unit test |
| 19 | The notice said "nothing is installed"; the application keeps settings and a recovery copy in its own folder | Low | Wording corrected | n/a |
| 20 | The privacy-notice address, which the client displays, accepted any text | Low | Must be an `https://` address | `test_review_findings.py` |

### Deployment files (fixed on paper; not executed)

The public API container had no outbound route to an identity provider; nginx
request limits were per address and too low for a class behind one address; the
continuous-integration workflow passed an empty database address to the tests;
the worker could not be given a private certificate authority. All were edited.
**None of these fixes has been run.**

## 3. What the tests establish

Stated narrowly, because a passing test is easy to over-read:

- **Established on SQLite, single process:** the authorisation rules, the state
  machine, deadline enforcement, idempotent submission, quarantine of late
  work, and the policy decision rules behave as specified when requests are
  serialised.
- **Not established:** that the same holds under PostgreSQL's concurrency. The
  design relies on `SELECT … FOR UPDATE` and unique constraints; SQLite ignores
  the former. The race tests pass because SQLite serialises everything.
- **Established on Windows 11, in the real application:** the page cannot reach
  Node.js; requests and navigation outside the examination server are refused;
  an outside paste and a drop are blocked and reported by length only; focus
  loss locks editing and is reported; work survives an outage and a crash; an
  objection reaches the reviewer.
- **Not established:** anything about the real full-screen mode, capture
  exclusion, a paste from another real application, or any behaviour on macOS,
  Linux or Windows 10.
- **Not established at all:** that the execution sandbox contains hostile code.

## 4. Dependency audit

Run on 2026-11-26.

- **Python** (`pip-audit` on both `requirements.txt` files): no known
  vulnerabilities. Transitive dependencies are not pinned, so this reflects what
  resolved on that day.
- **JavaScript runtime dependencies** (`npm audit --omit=dev`): none.
- **JavaScript build dependencies** (`npm audit`): 6 advisories of moderate
  severity, all in `electron-builder` and its dependency `minimatch`. They
  affect the packaging tool on the build machine, not the shipped application.
  Update `electron-builder` when a fixed release is available.

No licence review of dependencies was done.

## 5. Open items

Ordered by importance.

1. **The sandbox is unverified** (`worker/sandbox/isolate.py`). Until its
   self-test passes on the real worker host, student code must not be run for
   anyone who is not trusted.
2. **PostgreSQL concurrency is unverified.** See section 3.
3. **A modified client can lie about its checks and suppress its events.** This
   is inherent and is why penalties need confirmation and people. No client
   attestation is attempted.
4. **Code signing is absent.** An unsigned client can be replaced by a modified
   one more easily, and students cannot verify what they install.
5. **Preflight confirmations are partly by construction.** The server-side
   checks "authentication", "eligibility", "existing session" and "autosave
   service" always pass, because the request could not have arrived otherwise;
   the client's "focus monitoring" is a statement about the framework, not a
   probe. They are worded as such, but they are not independent evidence.
6. **The worker token is a single shared secret** with no rotation mechanism
   beyond changing it everywhere and restarting.
7. **The signing secret has no rollover.** Rotating it signs everyone out.
8. **Staff accounts have no second factor** unless the institution's single
   sign-on provides one. Use single sign-on for staff.
9. **The audit log is append-only against the application**, not against a
   database administrator. Ship it elsewhere if that matters.
10. **No rate limit on the WebSocket handshake** beyond the general ones, and no
    cap on connections per user.
11. **Uploaded roster files** (CSV or XLSX) are parsed with size and row limits
    (2,000 students) and are not otherwise scanned. Text written to exports is
    neutralised against spreadsheet formula injection; the roster preview in the
    portal renders names as text.
12. **Deployment files were never run.** Their network isolation is intended,
    not demonstrated.

## 6. Recommended independent review

Start with, in order: the `isolate` invocation and its limits on the real host;
the internal worker API and how it is exposed; every endpoint that takes an
identifier from the client (`services/backend/app/api/v1/`); the Electron main
process (`apps/student-desktop/electron/`), in particular the IPC surface and
the request filter; the OIDC hand-off; and export file naming.
