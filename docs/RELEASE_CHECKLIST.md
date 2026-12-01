# Release checklist

What must be true, and shown to be true, before SecureC Exam is used for a graded examination.

> **Release 0.1.0 is not ready for a graded examination**
> ([KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md)). This checklist defines the gates and the
> evidence each one needs. **It does not record whether any gate is met.** The state of every gate
> is kept in one place, the readiness record `PRODUCTION_READINESS.md`, and each gate below carries
> a placeholder line for it. Nothing in this file may be read as a claim that something was tested.
> The pilots that gate 15 refers to are planned in [PILOT_EXAM_PLAN.md](PILOT_EXAM_PLAN.md); none
> has taken place.

**Contents:** [1 The fifteen release gates](#1-the-fifteen-release-gates) ·
[2 Installer checksums](#2-installer-checksums) · [3 Code signing on Windows](#3-code-signing-on-windows) ·
[4 Code signing and notarisation on macOS](#4-code-signing-and-notarisation-on-macos) ·
[5 Independent security review](#5-independent-security-review) ·
[6 Institution approvals](#6-institution-approvals) · [7 Release decision](#7-release-decision)

---

## 1. The fifteen release gates

**Status words.** The readiness record uses exactly these, and no others: Not implemented ·
Implemented but untested · Tested using mocks or simulation · Tested in development · Tested in
production-like deployment · Validated on physical hardware · Blocked by external requirements ·
Failed · Passed.

**Rules.**

- A gate is **Passed** only when the evidence named below exists, was produced on the revision
  being released, is stored where the gate says, and the named people have signed.
- A test that was skipped is not a test that passed. A check that could not be determined is
  recorded as such, never as a pass.
- Evidence says where it was produced: which machine, which operating system, which database,
  which sandbox. "Tested" without that is not evidence.
- If the client, the server or the worker changes after a gate was passed, the gate is looked at
  again. Gates 1, 2, 5, 8 and 9 are repeated on the new revision as a matter of course.
- Raw evidence for a release is kept under `docs/evidence/<release>/` (the baseline run is in
  `docs/evidence/baseline-v0.1.0/`). Evidence that contains personal data or security detail is
  kept with the institution's records instead, and the readiness record says where.

Roles that sign: **project owner**; **technical lead** (responsible for the code); **system
administrator** (responsible for the deployment); **pilot lead**; **independent reviewer**; for the
institution, the **data protection officer** and the **examinations office**. One person may hold
two roles, except that the independent reviewer holds no other.

### Gate 1. Existing functional tests pass

- **Evidence:** the complete output of `pwsh scripts/testing/run-all-tests.ps1` on the exact
  revision to be released: server, worker, server and worker together, shared code, both clients'
  unit tests, both end-to-end suites and the mutation check, with no failure. Every skipped test is
  listed with its reason. `ruff` and the TypeScript compiler report no errors.
- **Recorded in:** `docs/evidence/<release>/`, summarised in [TESTING_REPORT.md](TESTING_REPORT.md).
- **Signed off by:** technical lead.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 2. PostgreSQL and real Redis integration tests pass

- **Evidence:** the server test suite run with `SECUREC_TEST_DATABASE_URL` naming a PostgreSQL
  server of the version used in production, including the migration test that is skipped on
  SQLite and the database-level append-only triggers; the rate-limiter and live-update tests run
  against a real Redis server, not an in-memory stand-in; the production-configuration tests in the
  repository at that revision. Versions of PostgreSQL and Redis are stated.
- **Recorded in:** `docs/evidence/<release>/`, [TESTING_REPORT.md](TESTING_REPORT.md).
- **Signed off by:** technical lead.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 3. Multiprocess session and deadline handling are validated

- **Evidence:** with at least two API processes, a separate scheduler and the worker listener, on
  PostgreSQL and Redis: simultaneous joins by one student create one session; a final submission
  racing the deadline sweep, and racing a staff finalisation, leaves exactly one current
  submission; deadlines survive a restart of each process; pause, resume and extensions reach
  every session; live updates and rate limits are shared between processes; a scheduler that
  starts late does not submit twice. At least one deadline is waited for in real time.
- **Recorded in:** `docs/evidence/<release>/`, [TESTING_REPORT.md](TESTING_REPORT.md);
  [SECURITY_REVIEW.md](../SECURITY_REVIEW.md), section 3, is brought up to date.
- **Signed off by:** technical lead.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 4. Linux sandbox initialisation, compilation and execution are validated

- **Evidence:** on the worker host that will be used (a dedicated Linux virtual machine with
  cgroup v2): the worker image builds; `isolate` creates and removes its boxes; GCC compiles; the
  functional probes of the self-test pass; every reference solution of the practice paper and of
  the pilot papers passes every test case through the real server and the real worker; time,
  memory and output limits are reported as such. Kernel, distribution, `isolate` and GCC versions
  are stated. The procedure is [SANDBOX_VALIDATION.md](SANDBOX_VALIDATION.md), which is being
  written separately and was not present when this checklist was written.
- **Recorded in:** the results section of SANDBOX_VALIDATION.md; worker logs in
  `docs/evidence/<release>/`.
- **Signed off by:** system administrator and technical lead.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 5. Sandbox security tests pass

- **Evidence:** on the same host, every isolation probe of `selftest` prints `PASS` and the summary
  names the sandbox `isolate`: wall-clock limit, memory exhaustion, fork bomb, network access,
  host file access, environment and identity, visibility of other processes, compile-time
  inclusion of host files, compile bomb; and every further hostile program that
  SANDBOX_VALIDATION.md defines. From the worker host nothing but the server's private listener
  can be reached. The run is repeated after any change of kernel, container runtime or `isolate`.
- **Recorded in:** SANDBOX_VALIDATION.md; `docs/evidence/<release>/`.
- **Signed off by:** system administrator. The independent reviewer examines it under gate 13.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 6. Production cannot fall back to unrestricted execution

- **Evidence:** shown on the built images, not only in unit tests: a production worker refuses to
  start with the sandbox `dev-unsafe` or with `SECUREC_ALLOW_UNSAFE_DEV_RUNNER` set; a production
  worker whose self-test fails, or whose `isolate` is missing, claims no job; the production
  server answers `403 WORKER_NOT_ACCEPTED` to a worker that reports another sandbox or a failed
  self-test, and does not count it as available; with no accepted worker, compile requests are
  refused and nothing is compiled anywhere else. The automated test for the server rule
  (`test_production_gives_jobs_only_to_an_isolating_worker_that_passed`) is in the mutation check.
- **Recorded in:** `docs/evidence/<release>/`, [TESTING_REPORT.md](TESTING_REPORT.md).
- **Signed off by:** technical lead and system administrator.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 7. Production deployment is successfully exercised

- **Evidence:** the stack brought up from the release revision by the documented steps
  ([INSTALLATION.md](INSTALLATION.md), section 5; [DEPLOYMENT.md](DEPLOYMENT.md), section 6);
  `check-config` reports the configuration acceptable for production; the post-install
  verification list of INSTALLATION.md, section 8, completed with names and dates; an examination
  run on it from sign-in to export; an upgrade and a rollback rehearsed; every correction made to
  the deployment files recorded.
- **Recorded in:** the completed verification list in `docs/evidence/<release>/`; DEPLOYMENT.md,
  section 15; the pilot reports.
- **Signed off by:** system administrator.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 8. Actual clipboard protection is validated

- **Evidence:** section D of
  [pilot/MANUAL_SECURITY_TEST_PROCEDURE.md](pilot/MANUAL_SECURITY_TEST_PROCEDURE.md) completed on
  physical hardware, with the release build, for every permitted platform: text copied in another
  real application is refused by every way of pasting; copy and paste inside the editor work; code
  does not leave the application; the server holds a length and no content. Controlled test CT-1
  of each pilot.
- **Recorded in:** the completed procedure forms; the "manual check pending" rows of
  [SECURITY_CAPABILITY_MATRIX.md](SECURITY_CAPABILITY_MATRIX.md) updated; the pilot reports.
- **Signed off by:** pilot lead and technical lead. The tester is not the author of the code tested.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 9. Actual examination-mode behaviour is validated

- **Evidence:** sections A, B, C, E and F of the same procedure on physical hardware for every
  permitted platform: the full-screen window is entered and confirmed; it is released on
  submission, emergency exit, a killed client and quit, with the network off as well as on; real
  switches of application are classified as documented; capture exclusion is observed where the
  platform supports it; under the Strict preset nothing is finalised without a confirmed
  condition; nothing runs after the session. Controlled tests CT-2 to CT-6 and measure M5 of each
  pilot.
- **Recorded in:** the completed procedure forms; SECURITY_CAPABILITY_MATRIX.md and
  [PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md) updated; the pilot reports.
- **Signed off by:** pilot lead and technical lead.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 10. All permitted student platforms are physically tested or have an approved alternative

- **Evidence:** the institution's written list of permitted platforms (operating system, versions,
  processor architecture). For each: an installer built on that platform, signed, and gates 8 and 9
  passed on physical hardware. For every platform not on the list, and for laptops that cannot
  run the client: the approved alternative (for example an institution laboratory machine) and
  how students are told. No platform is called supported on the strength of a build alone.
- **Recorded in:** PLATFORM_COMPATIBILITY.md and the validation matrix of
  [MANUAL_PLATFORM_TESTS.md](MANUAL_PLATFORM_TESTS.md) (a document added separately while this
  checklist was being written); the institution's decision.
- **Signed off by:** project owner and examinations office.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 11. The intended examination capacity is demonstrated

- **Evidence:** the institution states the largest number of students who will sit at once. A load
  run against the production-like deployment (PostgreSQL, Redis, the planned number of API
  processes, real workers compiling in the sandbox) at that number or above, for at least the
  length of the examination, including everyone signing in together and everyone submitting
  together: every save and every final submission acknowledged, no server error, and latency
  within limits that were written down before the run. Compile throughput per worker slot is
  measured. Observations from Pilot C support this gate and do not replace the load run.
- **Recorded in:** [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), with the configuration and the
  raw results.
- **Signed off by:** technical lead and system administrator.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 12. Backup and restoration are successfully tested

- **Evidence:** a backup taken from the production stack with its checksum; a restore drill on a
  scratch host as in [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md), section 5, with every check
  listed there passing (readiness, an administrator's sign-in, the expected number of submissions,
  a submission's code opens, a receipt code matches one a student holds, the newest audit entry,
  row counts); the time the restore took; the scratch database destroyed afterwards; backups
  scheduled and monitored, with a copy off the server host; recovery objectives decided by the
  institution.
- **Recorded in:** the drill record in `docs/evidence/<release>/` (date, dump, duration, problems).
- **Signed off by:** system administrator and project owner.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 13. No unresolved critical security findings remain after independent review

- **Evidence:** the independent reviewer's report and re-test report as specified in section 5,
  and the findings register in which every critical finding is fixed and re-tested by the
  reviewer. The open items of [SECURITY_REVIEW.md](../SECURITY_REVIEW.md), section 5, each have a
  recorded decision.
- **Recorded in:** the report and register, kept with restricted access by the institution;
  SECURITY_REVIEW.md updated.
- **Signed off by:** independent reviewer (that the critical findings are closed) and project owner.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 14. Institution-approved privacy and examination policies are available

- **Evidence:** the documents of section 6, approved, dated and given to students before the
  examination day; the support contact, the contest procedure and the address of the privacy
  notice entered in the portal's institution settings; retention periods configured to match the
  notice.
- **Recorded in:** the institution's records; the readiness record gives the references.
- **Signed off by:** data protection officer and examinations office.

Status: (filled in from PRODUCTION_READINESS.md)

### Gate 15. A supervised pilot examination is successfully conducted

- **Evidence:** the signed reports of Pilots A, B and C, each with the result Passed under the
  exit criteria of [PILOT_EXAM_PLAN.md](PILOT_EXAM_PLAN.md), section 10; every incident report of
  severity 1 or 2 closed and re-tested; the release build is the build that was piloted, or every
  difference has been re-tested.
- **Recorded in:** the pilot reports, kept with the institution's examination records.
- **Signed off by:** pilot lead, project owner and the institution's contact.

Status: (filled in from PRODUCTION_READINESS.md)

---

## 2. Installer checksums

A SHA-256 checksum lets a student confirm that the file they downloaded is, byte for byte, the file
that was published. It does not say who built the file; a signature does that (sections 3 and 4).

### Generating

Compute checksums **last**: after signing, and on macOS after stapling. Signing changes the file.

In `apps/student-desktop/release/`, in Git Bash on Windows or on Linux (macOS: `shasum -a 256`):

```sh
sha256sum SecureC-Exam-Setup-*.exe > SHA256SUMS.txt
sha256sum --check SHA256SUMS.txt
```

or in PowerShell 7, which writes the same `<hash>  <file name>` lines with Unix line endings:

```powershell
Get-ChildItem SecureC-Exam-Setup-*.exe | ForEach-Object { "{0}  {1}" -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.Name } | Join-String -Separator "`n" -OutputSuffix "`n" | Set-Content -NoNewline -Encoding ascii SHA256SUMS.txt
```

On the development machine the PowerShell command, run against the existing installer, reproduced
the checksum file byte for byte, and `sha256sum --check` accepted it. Git Bash's `sha256sum` puts
`*` in place of the second space before the file name; `--check` reads both forms. The packaging
workflow (`.github/workflows/package.yml`) writes one `<installer>.sha256` beside each installer
instead; it has never run.

### Publishing

- [ ] Record for every installer: file name, size in bytes, SHA-256, the source revision it was
      built from, when and by whom, signed or not, and the server address provisioned into it.
- [ ] Publish the checksum **beside the installer** on the institution's channel **and** by a second
      route that does not depend on the first, for example the printed or emailed instructions
      ([pilot/STUDENT_INSTALLATION.md](pilot/STUDENT_INSTALLATION.md)). A checksum that sits only
      next to the file protects against a damaged download, not against a replaced one.
- [ ] Download the published file again from the channel, as a student would, and check it against
      the recorded value.
- [ ] Never publish different bytes under a name already used. A rebuild gets a new version number
      and a new checksum.
- [ ] `apps/student-desktop/release/` is ignored by Git, so `SHA256SUMS.txt` there is not under
      version control. The record of a release is the table below and the readiness record.

### The installer that exists today

| | |
| --- | --- |
| File | `apps/student-desktop/release/SecureC-Exam-Setup-0.1.0-x64.exe` |
| Size | 123,053,401 bytes |
| SHA-256 | `00ebd9cedd013cb7354133ae2bcad78bd5edc2401f4b9b70c91f7d37197863fb` |
| Checksum file | `apps/student-desktop/release/SHA256SUMS.txt`, written 2026-11-26; verified with `sha256sum --check` |
| Built | on the development machine, from the source as committed after the client fixes of the readiness cycle; the file's time stamp is 2026-12-01 13:29 (+05:30). Rebuild and replace these values whenever the client changes |
| Signed | No. `Get-AuthenticodeSignature` reports `NotSigned` |
| Server address | None provisioned. The client asks each student for the address |
| Icon | Electron's default |
| Installed or run | The installer has never been run |

This is the value for the **unsigned 0.1.0 pilot build**, and it identifies that one file only.
Two cautions before it is handed to anyone:

1. **It predates later changes to the client.** When this checklist was written, the working tree
   contained uncommitted changes to the client's main process and examination runtime made after
   04:14 on 2026-11-26. They are not in this file. A pilot build that is meant to contain them must
   be rebuilt, and then has a different checksum.
2. **It carries no server address.** [PACKAGING_GUIDE.md](PACKAGING_GUIDE.md), section 3, says a
   build without a provisioned address should not be used for an examination. Provisioning one
   also means a rebuild and a new checksum.

After any rebuild, repeat the manual security test procedure on the new file (gates 8 and 9).

---

## 3. Code signing on Windows

**No signing identity exists.** The project has no code-signing certificate
([PROGRESS.md](../PROGRESS.md), section 4), no signed build has been produced, and nothing in this
section has been run. It describes what to obtain and how the build is configured for it.

**Nothing here bypasses an operating-system protection.** Signing is the supported way to tell
Windows who published a program. The alternatives are not acceptable for a release and are not
described: telling students to switch off SmartScreen or Smart App Control, adding antivirus
exclusions, or asking students to trust a certificate the project issued to itself.

### What to obtain

- An **Authenticode code-signing certificate** issued to the legal entity that publishes the
  client (the institution, or the owner's organisation). Certificates are sold as organisation
  validated (OV) or extended validation (EV); both require the certificate authority to verify the
  organisation, which takes days to weeks.
- Certificate authorities now issue code-signing keys only on protected hardware or in a managed
  key store, not as an exportable file. Plan for one of:
  - a **hardware token or HSM** held by a named person, with signing done on a build machine that
    has the token attached; or
  - a **managed signing service** (Microsoft's Trusted Signing in Azure, or a certificate
    authority's cloud signing service), where the key never leaves the service and each signing
    request is authenticated and logged. This suits an automated build.
- A signature does not by itself remove the SmartScreen prompt for a file Windows has rarely seen.
  It changes "Unknown publisher" to the verified name, and reputation then accumulates for that
  publisher. Check Microsoft's current documentation before promising students a silent install.

### How the build is configured

`apps/student-desktop/electron-builder.yml` has, for Windows, only the NSIS target and the
artefact name. With no signing configuration and no `CSC_LINK` in the environment, the result is
unsigned; that is how the 0.1.0 installer was made. The installed electron-builder (26.18) accepts
the following under `win`; the option names were read from its configuration schema, and none has
been tried.

Certificate in a file (older certificates only): leave the YAML as it is and supply `CSC_LINK`
(path or base64 of the `.pfx`) and `CSC_KEY_PASSWORD` in the environment. These are the variables
the packaging workflow passes through.

Certificate on a token or in the Windows certificate store:

```yaml
win:
  forceCodeSigning: true            # fail the build rather than produce an unsigned installer
  signtoolOptions:
    certificateSubjectName: "<subject name exactly as on the certificate>"
    signingHashAlgorithms: [sha256]
    rfc3161TimeStampServer: "<your certificate authority's RFC 3161 time-stamp address>"
```

Managed signing in Azure:

```yaml
win:
  forceCodeSigning: true
  azureSignOptions:
    publisherName: "<publisher name exactly as on the certificate>"
    endpoint: "<endpoint of the region of your signing account>"
    codeSigningAccountName: "<signing account>"
    certificateProfileName: "<certificate profile>"
```

with the service's credentials supplied as environment variables from the build system's secret
store, as Microsoft's documentation for the service describes. Every value in angle brackets comes
from the certificate or the account once they exist; none is known today and none should be guessed.

Rules:

- [ ] Signing material is never in the repository, in `.env` or in a build log. `.gitignore`
      already excludes `*.pfx`, `*.p12`, `*.pem` and `*.key`.
- [ ] Every signature is time-stamped, so that it stays valid after the certificate expires.
- [ ] Who may sign is a short, named list, and each signing is logged.
- [ ] The installer, the uninstaller and the application's executable are all signed.
      electron-builder does this when signing is configured; check it (below).

### Checking a signed build

```powershell
Get-AuthenticodeSignature .\SecureC-Exam-Setup-<version>-x64.exe | Format-List Status, StatusMessage, SignerCertificate, TimeStamperCertificate
```

- [ ] `Status` is `Valid`, the signer is the expected publisher and a time stamp is present. The
      same for `SecureC Exam.exe` after installation.
- [ ] On a clean Windows machine that has never seen the file, a standard user downloads it from
      the real channel and installs it. Every prompt is written down, with the publisher name shown.
- [ ] Checksums are computed after signing (section 2).
- [ ] The manual security test procedure is repeated on the signed build.

---

## 4. Code signing and notarisation on macOS

**Status: Blocked by external requirements.** On 2026-11-26 the project owner postponed macOS
testing and development until a Mac is available.

**No Apple developer identity exists, no Mac was available, and no macOS installer has been built.**
The macOS part of the client has never run ([PLATFORM_COMPATIBILITY.md](PLATFORM_COMPATIBILITY.md)).
Nothing in this section has been tried. macOS is not a permitted platform until gate 10 says so;
until then students with a Mac use an institution machine.

**Nothing here bypasses an operating-system protection.** A build that is not signed and notarised
is not distributed. Students are never told to override Gatekeeper, to remove the quarantine
attribute from a download, or to lower their security settings.

### What to obtain

- Membership of the **Apple Developer Program** for the publishing organisation.
- A **Developer ID Application** certificate, the kind used for software distributed outside the
  Mac App Store. Its private key stays in the keychain of the build Mac, or is exported once to a
  password-protected `.p12` held in the build system's secret store.
- Credentials for the notary service. An **App Store Connect API key** is preferred; an Apple ID
  with an app-specific password also works.

### How the build is configured

`electron-builder.yml` already has, under `mac`: `hardenedRuntime: true`, `notarize: true`,
`gatekeeperAssess: false`, a DMG target for `x64` and `arm64`, and no entitlements file.

- **Signing.** On a Mac, `npm run package:mac -w @securec/student-desktop` signs with the Developer
  ID Application identity it finds in the keychain, or with the one supplied as `CSC_LINK` and
  `CSC_KEY_PASSWORD`. Add `forceCodeSigning: true` under `mac` for release builds.
- **Hardened runtime** is required for notarisation and is already switched on. Because no
  entitlements file is named, electron-builder's defaults apply. Keep entitlements to the minimum
  the Electron runtime needs. The client uses neither camera nor microphone and must not ask for
  them.
- **Notarisation.** With `notarize: true`, electron-builder submits the signed application to
  Apple with `notarytool` and staples the result, when one of these sets of environment variables
  is present: `APPLE_API_KEY`, `APPLE_API_KEY_ID` and `APPLE_API_ISSUER`; or `APPLE_ID`,
  `APPLE_APP_SPECIFIC_PASSWORD` and `APPLE_TEAM_ID`; or `APPLE_KEYCHAIN` and
  `APPLE_KEYCHAIN_PROFILE`. The packaging workflow passes the second set. What the build does when
  none is present has not been observed.
- `gatekeeperAssess: false` only skips electron-builder's own assessment during the build. It has
  no effect on Gatekeeper on a student's Mac.

The same steps by hand, for understanding and for checking a build:

```sh
# once: store the notary credentials in the keychain under a profile name (prompts for the secret)
xcrun notarytool store-credentials "<profile>" --apple-id "<Apple ID>" --team-id "<team ID>"

# submit and wait for Apple's answer; read the log if it is not "Accepted"
xcrun notarytool submit "SecureC-Exam-<version>-arm64.dmg" --keychain-profile "<profile>" --wait
xcrun notarytool log <submission-id> --keychain-profile "<profile>"

# attach the ticket, so that the check also works without a network connection
xcrun stapler staple "SecureC-Exam-<version>-arm64.dmg"
```

### Checking a signed and notarised build

```sh
codesign --verify --deep --strict --verbose=2 "/Applications/SecureC Exam.app"
codesign --display --verbose=4 "/Applications/SecureC Exam.app"     # authority, team, runtime flag
xcrun stapler validate "/Applications/SecureC Exam.app"
spctl --assess --type execute --verbose=4 "/Applications/SecureC Exam.app"
```

- [ ] `codesign` reports the Developer ID Application authority and the hardened runtime.
- [ ] `spctl` reports `accepted` with the source *Notarized Developer ID*.
- [ ] On a clean Mac of each architecture, a standard user downloads the DMG from the real channel
      and opens the application. Every prompt is written down.
- [ ] Checksums are computed after stapling (section 2).
- [ ] The manual security test procedure is carried out on macOS hardware before macOS is put on
      the list of permitted platforms.

Linux packages (AppImage, DEB) are not signed by this configuration; they are published with
checksums. None has been built.

---

## 5. Independent security review

[SECURITY_REVIEW.md](../SECURITY_REVIEW.md) is a self-review by the developer. Gate 13 needs a
review by someone who did not write the system.

### The reviewer

- Independent of the development: a person or firm that wrote none of the code and does not report
  to the people who did.
- Experience with web application security, Electron desktop applications, and Linux sandboxing
  and containers.
- A written agreement before work starts: scope, dates, the systems that may be tested and that no
  others may be, confidentiality, and how findings are reported.

### Scope

In scope:

1. **Execution of student code.** `services/execution-worker/` and in particular
   `worker/sandbox/isolate.py`; `infrastructure/docker/worker.Dockerfile`, `isolate.conf` and the
   worker's entry point; the self-test; the worker host's place in the network.
2. **The worker's interface to the server.** The private listener, the single shared worker token,
   the rule that production gives jobs only to an isolating worker.
3. **Server authorisation.** Every endpoint that takes an identifier from the caller
   (`services/backend/app/api/v1/`): roles, examination access, group restriction, ownership.
   Hidden test data. Questions before the start.
4. **Sessions, deadlines and submission** under real concurrency on PostgreSQL.
5. **Authentication.** Passwords, examination credentials and their binding to an installation,
   tokens and refresh, rate limits, the institutional sign-in hand-off, the WebSocket.
6. **The student client.** The Electron main process (`apps/student-desktop/electron/`): the IPC
   surface, the preload bridge, the request filter, navigation, the packaged build's fuses and
   integrity check, the local recovery copy.
7. **Privacy.** What the client reads and sends, compared with
   [PRIVACY_POLICY_TEMPLATE.md](PRIVACY_POLICY_TEMPLATE.md), sections 3 to 5.
8. **The staff portal.** Injection through roster fields, student code, objections, messages and
   notes; exports and their file names; uploaded roster files.
9. **The deployment.** Proxy configuration, TLS, network separation, secrets, images, backups,
   logs, dependencies.
10. **Evidence.** The append-only audit log, retention and deletion.

Out of scope unless agreed in writing: the institution's identity provider and network, students'
operating systems, physical cheating, and anything about real student data.

### What the reviewer is given

- Read access to the source at the release revision, including tests and deployment files.
- These documents: [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY_MODEL.md](SECURITY_MODEL.md),
  [THREAT_MODEL.md](THREAT_MODEL.md), [SECURITY_CAPABILITY_MATRIX.md](SECURITY_CAPABILITY_MATRIX.md),
  [SECURITY_REVIEW.md](../SECURITY_REVIEW.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md),
  [DEPLOYMENT.md](DEPLOYMENT.md), [INSTALLATION.md](INSTALLATION.md),
  [API_DOCUMENTATION.md](API_DOCUMENTATION.md) with `openapi.json`,
  [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), [TESTING_REPORT.md](TESTING_REPORT.md), the results of
  SANDBOX_VALIDATION.md, the pilot reports, and this checklist.
- A **staging deployment built exactly like production** (same images, configuration and network
  rules), used for nothing else, holding synthetic data only, with a running examination.
- Shell access to the staging server and the staging worker host.
- Accounts of every kind on staging: system administrator, instructor, invigilator with and
  without a group limit, teaching assistant, and at least two students in different groups.
- The staging worker token, so that what a holder of the token can do is tested and not assumed.
- The client installers for every permitted platform, signed as they will be released, and an
  unpackaged development build.
- A named technical contact, and a private channel for findings.

The reviewer is never given access to production, to real student data or to the signing keys.

### What must be tested

At the least:

- **From inside a submitted program**, on the real worker host: reaching the network (including a
  cloud metadata address and the server's private listener), reading and writing host files,
  seeing or affecting other jobs and processes, leaving anything behind for the next job,
  exceeding each limit (processor time, wall-clock time, memory, processes, file size, output),
  attacks at compile time, obtaining the worker token, reaching the database or Redis.
- **As a holder of the worker token** from a place on the network where no worker should be.
- **As a student**: reading another student's session, code or results; reading hidden test data;
  reading questions before the start; gaining time; submitting twice or late; replaying requests;
  opening two sessions; defeating the credential's binding; subscribing to another session's live
  updates; causing an action against another student.
- **As group-limited staff**: reaching another group through lists, records, the live channel,
  exports and credential re-issue. **As a teaching assistant or invigilator**: reaching what only
  an instructor or administrator may do.
- **Without an account**: sign-in guessing, the sign-in hand-off, what the health endpoints reveal.
- **With a modified client**: confirm that access, deadlines and finalisation never depend on what
  the client says, and state plainly what a modified client can do (it can suppress its own
  reports).
- **In the client**: the IPC surface from page context, leaving the application's own origin,
  debugging switches on a packaged build, tampering with the packaged files, the recovery copy on
  disk, and a capture of the client's traffic set against the privacy notice.
- **In the portal**: stored script injection through every field a student or a roster controls;
  spreadsheet and archive exports; malformed roster files.
- **Races** on PostgreSQL: submission against the deadline sweep and against staff finalisation.
- **The deployment**: exposed ports, TLS, headers, secrets in images and logs, protection of backups.

### What the reviewer delivers

1. A **report**: scope, method, dates, the revision reviewed and the SHA-256 of each installer
   tested; every finding with an identifier, a severity and how it was rated, the affected
   component, steps to reproduce, the impact and a recommendation; what was tested and found
   sound; **what was not tested and why**.
2. **Critical findings at once**, through the private channel, without waiting for the report.
3. A **re-test report** after the fixes, finding by finding.
4. A **short statement for the institution**, in plain language, limited to what was reviewed.

### How findings are closed

A findings register is kept, one line for each finding: identifier, severity, owner, decision, the
revision that fixes it, the test that now fails without the fix, the reviewer's re-test and its
date, state.

- **Critical** findings are fixed and re-tested by the reviewer. They cannot be accepted as a risk.
  For this system, critical means at least: student code leaving the sandbox or reaching the
  network, the host or another job; a student reading hidden tests, another student's work or
  questions before the start; a student changing time, a deadline, a submission or marks; access
  to student data or staff functions without the right to it; execution of an attacker's code on
  the server, the worker, a staff browser or a student's laptop; the client collecting or sending
  what the privacy limits forbid; a student unable to leave examination mode.
- **High** findings are fixed and re-tested, or accepted in writing by the project owner and the
  institution's security contact, with the reason, a compensating measure and a date for review.
- **Medium and low** findings get a decision and a date. Those left open are listed in
  SECURITY_REVIEW.md and KNOWN_LIMITATIONS.md.
- Every fix comes with a test that fails without it, and guards are added to the mutation check
  where that is practical. A security check is never weakened to make a test pass.
- A fix that changes the client, the server or the worker reopens the gates it touches (see the
  rules in section 1).
- A later change to the sandbox, authentication or the client's IPC surface calls for a further
  review of that part.

---

## 6. Institution approvals

These are decisions of the institution. The software cannot make them, and the project does not
record them as made. For each, the readiness record gives the approver, the date and where the
approved document is kept.

| Approval | Approver (role) | Date | Reference |
| --- | --- | --- | --- |
| Privacy notice | | | |
| Data protection impact assessment, if the law requires one | | | |
| Examination policy | | | |
| Retention periods | | | |
| Permitted platforms and the alternative for other students | | | |
| Deployment and network arrangements (IT security) | | | |
| Distribution of the client to students, and the channel | | | |
| For each pilot: participant information, pilot privacy notice, pilot retention | | | |

### Privacy notice

- [ ] Written from [PRIVACY_POLICY_TEMPLATE.md](PRIVACY_POLICY_TEMPLATE.md), which is a template
      and not legal advice, and reviewed by the data protection officer or a legal adviser.
- [ ] Every bracketed placeholder replaced and every note to the institution removed.
- [ ] Section 3.4 matches each examination's policy, in particular whether the name of the program
      that took focus is recorded (it is by default).
- [ ] The legal basis for each purpose is stated.
- [ ] A real alternative to using a personal laptop is offered and described (section 12).
- [ ] Given to students before the examination day by a route other than the client, which cannot
      open web pages. Its `https://` address, the support contact and the contest procedure are
      entered in the portal's institution settings.
- [ ] The checklist at the end of the template (section 14) is complete, including the item that
      its statements were checked against a pilot on real machines.

### Examination policy

The rules under which the software is used. At the least:

- [ ] Which platforms are permitted, and what a student does whose laptop is not or cannot run the
      client.
- [ ] Which policy preset is used and what each consequence means for a student: recorded, warned,
      suspended, finalised.
- [ ] That an alert or an incident is not a finding of misconduct, who reviews incidents, how a
      student contests one and by when, and that similarity results are advisory.
- [ ] Who may grant a waiver of a check, additional time, re-entry after an emergency exit or a
      restart, and finalisation of one student; who may pause, end or cancel.
- [ ] What happens on a technical failure: pause, additional time, a paper fallback, a re-sit, and
      who decides during the examination.
- [ ] Late arrival, identity checks, what is allowed on the desk.
- [ ] Accommodations: extra time, a second display, assistive tools, and how they are recorded.
- [ ] That students install only the published, signed build and how they verify it.

### Retention periods

| Data | Decision needed | Where it is set |
| --- | --- | --- |
| Submissions, code revisions, compile and run records | days after the end of an examination (software default 365) | examination **Policy** tab, then **Institution settings**, then the server default |
| Monitoring events, incidents, reviews, objections | days after the end (software default 180) | the same |
| Audit log | never deleted by the software: how long the database is kept, and who may read it | the institution's procedure |
| Accounts, roster entries, session records, extensions, announcements | not covered by either period | the institution's procedure; an administrator can delete on request |
| Exports downloaded by staff | where they are stored and for how long | the institution's procedure |
| Backups | days a dump is kept (script default 30); deleted data stays in older dumps until they expire | the backup schedule |
| Proxy and system logs | how long | the server host |
| The copy left on a student's laptop when a session ends without a confirmed submission | removed by the client 30 days after it was last touched, at its next start; sooner by deleting the folder | told to students |
| Pilot data, the seat sheet, feedback forms | until the pilot report is signed, or as approved | the pilot's approval |

- [ ] The periods are long enough for marking, appeals and misconduct proceedings, and no longer.
      The software does not hold back data that belongs to an open case: lengthen the period first.
- [ ] The configured values equal the published ones.

Choosing a licence for the software is the project owner's decision and is not part of this
checklist ([LICENSE](../LICENSE)).

---

## 7. Release decision

A release for graded use is decided only when the readiness record shows every gate of section 1
as Passed, with its evidence and signatures.

| | Name | Signature | Date |
| --- | --- | --- | --- |
| Release, revision and installer checksums | | | |
| Project owner | | | |
| Technical lead | | | |
| System administrator | | | |
| Examinations office | | | |
| Data protection officer | | | |
