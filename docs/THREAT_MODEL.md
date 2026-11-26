# Threat Model

Scope: a supervised, in-person C programming examination on laptops owned by
students, with an institution-run server.

## Assets

| Asset | Why it matters |
| --- | --- |
| Question papers and hidden test cases | Early or cross-group disclosure invalidates the examination |
| Student source code and submissions | The graded artefact; must not be lost, altered or read by other students |
| Examination clock and deadlines | Fairness |
| Incident records and review decisions | Feed academic-integrity proceedings; errors harm students |
| Staff credentials and sessions | Control everything above |
| Server secrets (signing key, database, OIDC client secret, worker token) | Compromise of the platform |
| Student privacy | Personal laptops hold unrelated personal data |

## Actors

| Actor | Capability |
| --- | --- |
| Student, opportunistic | Uses ordinary applications, shortcuts, clipboard, a second device |
| Student, technical | Administrator on their own laptop; can patch the client, attach a debugger, proxy traffic, run a virtual machine, craft API requests |
| Student submitting hostile code | Arbitrary C compiled and run on the worker |
| Outsider on the campus network | Can reach the server's public port, sniff unencrypted traffic |
| Curious or over-privileged staff member | Valid account, limited role |
| Compromised worker | Holds a worker token |

## Threats and mitigations

Type: P = prevented, D = detected, A = accepted (documented limitation).

### Cheating from the laptop

| Threat | Type | Mitigation |
| --- | --- | --- |
| Paste prepared code into the editor | P | Paste, drop, key chords and middle-click are intercepted before the editor; the system clipboard is never read |
| Type code read from another window | D | Focus loss is detected and classified; policy decides the response |
| Switch to a browser or AI tool | D (P on macOS kiosk) | Focus loss with foreground-application classification on Windows, macOS and X11; unknown on Wayland |
| Second monitor showing notes | D | Display count checked at preflight and on change |
| Remote helper controlling the laptop | D, partial | Known remote-access processes are checked; an active RDP session is confirmed on Windows; other tools only as "running" |
| Screen sharing to a helper | P partial, D partial | On Windows 10 2004+ the application asks the operating system to exclude the window from software capture (never observed on real hardware). On macOS the window is only marked as not shareable and the effect cannot be verified. Nothing on Linux. A camera, a capture device, a Remote Desktop client and a virtual-machine host are outside its reach. Sharing state itself cannot be verified |
| Run the client inside a virtual machine with the host free | D | Guest indicators from the operating system; easily hidden by a technical student |
| Patched client that does not report events | A | The client is untrusted. Server-side signals (heartbeats, revision growth) are advisory. Physical invigilation is the control |
| Second phone, another person, hardware KVM, external camera | A | Out of reach of software. Physical invigilation and seating |

### Attacks on the server through the API

| Threat | Type | Mitigation |
| --- | --- | --- |
| Read another student's code or submission | P | Every session and submission lookup is scoped to the caller's identity; tests cover cross-student access |
| Read questions before the start | P | The paper endpoint answers only in an active or later state |
| Read hidden test cases | P | Hidden input and expected output are never serialised to student responses; comparison is server-side |
| Extend own time (clock change, restart, replay) | P | Deadline is stored server-side; the client only displays it |
| Change own question set | P | Assignment is computed and stored by the server from a recorded seed |
| Two simultaneous sessions | P | Unique (examination, student) row bound to one client instance; other instances are refused and logged |
| Restart after finalisation or suspension | P | The state machine has no student-triggered exit from those states |
| Replay a submission | P | Idempotency key; a finalised session rejects further submissions |
| Impersonate staff or escalate role | P | Roles come from the database on each request, not from the token body alone |
| Brute-force credentials or access codes | P partial | Argon2id, rate limits per address and identifier, expiring access codes |
| Flood compile requests | P | Per-student rate limit, one job in flight per student, queue backpressure |
| Oversized bodies, hostile uploads | P | Request-size limit, roster parser accepts only CSV and XLSX with row limits, no file is stored by client-supplied name |
| SQL injection, path traversal | P | ORM with bound parameters; export names are sanitised and archive members are built from a whitelist |
| Forged security events to frame another student | P | Events are bound to the authenticated caller's own session |
| Forged events to hide own behaviour | A | A client can omit events. Documented |
| Staff limited to one group reading or acting on another group | P | Lists, live updates, counters and actions are narrowed to the assigned group on the server; a student in no group belongs to no group-limited member of staff |
| Locking a class out by exhausting a shared limit (many students behind one address) | P | Sign-in is limited per account, and separately per address with a limit sized for a class |
| Losing saves or submissions because a supporting service fails (Redis, the compile queue) | P | The rate limiter falls back to a local one; saving and submitting never depend on the compile queue |

### Hostile source code

| Threat | Type | Mitigation |
| --- | --- | --- |
| Read host files or secrets at compile time (`#include "/etc/..."`) | P | The compiler runs inside the sandbox; the worker image holds no secrets on disk |
| Read other students' code | P | One box per job, created empty and destroyed afterwards |
| Network access | P | New network namespace with no interfaces |
| Fork bomb, memory bomb, infinite loop, output flood | P | cgroup process and memory limits, CPU and wall limits, file-size limit |
| Escape through a kernel vulnerability | A, reduced | Dedicated worker virtual machine holding only a worker token; keep the kernel patched |
| Tamper with results using the worker token | A, reduced | The token can only claim jobs and post results for jobs it claimed |
| A worker started with the wrong settings runs student code without isolation | P | The worker refuses the non-isolating runner in production; independently, a production server gives jobs only to a worker that reported the `isolate` sandbox and a passed self-test |

Status of the sandbox mitigations: implemented, with a mandatory start-up
self-test, but not yet executed on a Linux host. See `KNOWN_LIMITATIONS.md`.

### Attacks on the desktop application

| Threat | Type | Mitigation |
| --- | --- | --- |
| Renderer compromise leading to file or shell access | P | Context isolation, sandboxed renderer, no Node integration, minimal validated IPC |
| Navigation to external content | P | Navigation and window creation are denied; requests outside the server origin are cancelled |
| Malicious server address | D | The address is fixed by packaged configuration when provided; otherwise shown to the student and verified by a service identity check. TLS is required outside development |
| Tampered local recovery file | A | Encrypted with operating-system storage protection where available; the server marks restored offline revisions as unverified |

### Privacy threats created by the system itself

| Threat | Mitigation |
| --- | --- |
| Over-collection from a personal laptop | No keylogging, no clipboard reads, no screenshots, camera or microphone, no file scanning, no process inventory upload (only matches against the prohibited list) |
| Monitoring outside the examination | Detectors start on entering examination mode and stop on leaving it; the application installs no service and no start-up entry |
| Staff browsing student code without need | Access restricted to assigned examinations and written to the audit log |
| False accusation from an automated signal | Severity and confidence are separate; automatic finalisation needs a confirmed condition and a policy that asks for it; every incident has a human review record; students can contest |
| Indefinite retention | Separate retention periods for submissions and monitoring data, set by the administrator or per examination, applied by a server job. The audit log, extension reasons and group or whole-examination announcements are outside both periods (see `KNOWN_LIMITATIONS.md`) |
| A copy of answers left on the student's laptop | Removed when the server confirms the submission; otherwise removed after 30 days untouched. Encrypted where the operating system provides a key store |
| A student unable to answer a flag | The student can read the incidents recorded against their session and add an objection, which the reviewer sees |

## Residual risks

1. A technically capable student can defeat any client-side detection on their
   own machine.
2. Cheating that does not involve the laptop is invisible to the software.
3. Client-reported events are not cryptographically provable.
4. The sandbox depends on the Linux kernel; a kernel exploit plus a missing
   virtual-machine boundary would expose the worker host.

The system is an aid to physical invigilation, not a replacement for it.
