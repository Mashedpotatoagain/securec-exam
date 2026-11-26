# API Documentation

The machine-readable contract is `docs/openapi.json`, generated from the running
code with:

```powershell
cd services/backend
python -m app.cli export-openapi ../../docs/openapi.json
```

A running development server also serves interactive documentation at
`/api/v1/docs`. This guide explains the conventions that the schema alone does
not.

## Conventions

| Topic | Rule |
| --- | --- |
| Base path | `/api/v1` |
| Versioning | The version is in the path. Breaking changes get a new prefix |
| Success body | `{"data": <payload>, "meta": {...}}`; `meta` is present only when there is something to say |
| Error body | `{"error": {"code", "message", "details", "request_id"}}` |
| Identifiers | UUIDs as strings |
| Time | ISO 8601 in UTC with a `Z` suffix |
| Pagination | `page` (from 1) and `page_size`; the response `meta` carries `page`, `page_size`, `total` |
| Request size | 1 MB by default; 5 MB for roster uploads. Larger bodies get `413 PAYLOAD_TOO_LARGE` |
| Rate limits | `429 RATE_LIMITED` with a `Retry-After` header |
| Request tracing | Every response has `X-Request-ID`; errors repeat it as `request_id` |

`code` is a stable, upper-case identifier meant for programs. `message` is meant
for people and may be shown to the user as it is.

## Authentication

Send `Authorization: Bearer <access token>` on every request except the sign-in
endpoints and `/health`.

| Endpoint | Purpose |
| --- | --- |
| `POST /auth/login` | Email and password, for staff accounts |
| `POST /auth/student/credential-login` | Roll number or email, plus an examination credential issued by the instructor |
| `GET /auth/oidc/start`, `POST /auth/oidc/exchange` | Institutional sign-in (see below) |
| `POST /auth/refresh` | Exchange the refresh token for a new pair. Send `retry_key` (16 to 128 characters, chosen at random for each renewal) with it, and send the same request again if no answer arrives: the server may have replaced the token although its answer was lost, and the key is how it recognises the repeat (for ten minutes, `SECUREC_REFRESH_RETRY_WINDOW_SECONDS`, and only while the replacement is unused). A replaced token presented without that key, or with another, is treated as copied: `401 REFRESH_REUSED`, and every token of the session is revoked |
| `POST /auth/logout` | Revoke the refresh token and every token descended from it |
| `GET /auth/me` | The signed-in user |
| `POST /auth/change-password` | Change own password; revokes other sessions |
| `GET /auth/config` | Which sign-in methods this server offers, the institution's name, and what the administrator wants students to see: `support_contact`, `contest_procedure`, `privacy_notice_url` (empty strings when not set). No authentication |

Access tokens last 15 minutes. Refresh tokens are single-use: each refresh
returns a new one. Presenting a refresh token a second time revokes the whole
family (`REFRESH_REUSED`), because it means the token was copied.

Roles carried in a token are informational. The server reads the user's roles
from the database on every request.

### Institutional sign-in (OIDC)

1. The client generates a PKCE verifier and its S256 challenge.
2. It opens the system browser at
   `GET /auth/oidc/start?client=desktop|web&redirect_uri=...&code_challenge=...&state=...`.
   The redirect must be `http://127.0.0.1:<port>/callback` for the desktop client,
   or `<admin web URL>/auth/callback` for the portal.
3. After the identity provider authenticates the user, the browser lands on the
   client's redirect with `code` and `state`.
4. The client posts `{code, code_verifier}` to `POST /auth/oidc/exchange` and
   receives tokens.

The code is single-use, expires in two minutes, and is useless without the
verifier. Accounts are never created by sign-in: the email must belong to a
rostered student or an existing staff account.

## Authorisation

| Role | Scope |
| --- | --- |
| `system_admin` | Everything, including users, courses, settings and the audit log |
| `instructor` | Examinations they created or whose course they teach; co-instructor assignments |
| `invigilator` | Examinations they are assigned to: monitoring, incidents, messages, suspension; recovery and finalisation only if granted |
| `teaching_assistant` | Examinations they are assigned to: submissions, results, evaluation, submission export. No monitoring, incidents or live code |
| `student` | Their own session only |

An invigilator or teaching assistant can be limited to one student group. An
examination a staff member has no rights on answers `404`, the same as one that
does not exist. A session that belongs to another student answers `404` too.

`GET /exams/{id}` returns a `capabilities` array (for example `MANAGE_EXAM`,
`MONITOR`, `VIEW_SUBMISSIONS`) so a user interface can show only what the caller
may do.

## Endpoint groups

The specification's suggested groups map to these paths.

| Group | Paths |
| --- | --- |
| auth | `/auth/*` |
| users | `/users`, `/users/{id}`, `/users/{id}/reset-password` |
| courses | `/courses`, `/courses/{id}/instructors` |
| students (roster) | `/exams/{id}/roster`, `/roster/preview`, `/roster/import`, `/roster/credentials`, `/exams/{id}/groups` |
| exams | `/exams`, `/exams/{id}`, `/policy`, `/access-code`, `/publish`, `/start`, `/pause`, `/resume`, `/end`, `/cancel`, `/staff`, `/extensions`, `/preflight-exceptions`, `/overview`, `/monitor`, `/audit` |
| questions | `/exams/{id}/questions`, `/questions/{id}`, `/questions/{id}/test-cases`, `/test-cases/{id}`, `/exams/{id}/assignment-preview`, `/exams/{id}/assignments/{user_id}` |
| sessions | `/sessions/join`, `/sessions/{id}`, `/paper`, `/heartbeat`, `/acknowledge-policy`, `/enter-waiting-room`, `/submit`, `/receipt`, `/emergency-exit`, `/assistance`, `/announcements` |
| preflight | `/sessions/{id}/preflight` |
| revisions | `/sessions/{id}/revisions`, `/sessions/{id}/revisions/latest`; staff: `/sessions/{id}/code`, `/revisions/{id}` |
| compile, run | `/compile`, `/run`, `/jobs/{id}`, `/jobs/{id}/cancel` |
| events | `/sessions/{id}/events`; staff: `/exams/{id}/events` |
| incidents | `/exams/{id}/incidents`, `/incidents/{id}`, `/incidents/{id}/reviews`; student: `/sessions/{id}/incidents`, `.../contest` |
| staff session actions | `/sessions/{id}/detail`, `/message`, `/suspend`, `/resume`, `/approve-recovery`, `/admit`, `/finalize`, `/reinstate`, `/recovery-submission` |
| submissions | `/exams/{id}/submissions`, `/submission-files/{id}`, `/download`, `/evaluation` |
| exports | `/exports/exams/{id}/zip`, `/summary.csv`, `/summary.xlsx`, `/incidents.csv` |
| announcements | `/exams/{id}/announcements`, `/exams/{id}/assistance` |
| similarity | `/exams/{id}/similarity`, `/similarity/{id}` |
| administration | `/settings`, `/audit-logs`, `/admin/system`, `/admin/retention/run`, `/admin/data-deletion` |
| health | `/health`, `/health/time`, `/health/ready` |

## Idempotency

| Operation | Key | Effect of repeating |
| --- | --- | --- |
| Save a revision | `(session, question, revision_no)` | `DUPLICATE` if the content matches; `REJECTED` with `REVISION_CONFLICT` if it differs |
| Report an event | `client_event_id` | The first result is returned with `duplicate: true`; nothing is applied twice |
| Compile or run | `client_request_id` (optional) | The existing job is returned |
| Final submission | `idempotency_key` | The same receipt is returned |

A final submission sent after the session was already finalised (for example
because the deadline passed first) returns the existing receipt with
`meta.newly_finalized = false`. It is not an error.

## The student journey

```text
POST /auth/student/credential-login        sign in
POST /sessions/join                        access code, client identifiers -> PREFLIGHT_PENDING
POST /sessions/{id}/preflight              report checks -> passed or PREFLIGHT_FAILED
POST /sessions/{id}/acknowledge-policy
POST /sessions/{id}/enter-waiting-room     -> WAITING_ROOM (or EXAM_ACTIVE if already started)
GET  /sessions/{id}/paper                  available from EXAM_ACTIVE
POST /sessions/{id}/heartbeat              every 5 s; returns the authoritative clock
POST /sessions/{id}/revisions              autosave
POST /compile | /run                       202 with a job; poll GET /jobs/{id} or wait for the socket
POST /sessions/{id}/events                 security events; the response says what was applied
POST /sessions/{id}/submit                 final submission -> receipt
```

`client_instance_id` identifies an installation and stays the same across
restarts. `client_launch_id` changes on every launch. The server uses the pair
to tell a restart from a second device.

### Revision acknowledgements

| Status | Meaning |
| --- | --- |
| `STORED` | Saved. `verified` is false for revisions created offline |
| `DUPLICATE` | This exact revision was already saved |
| `UNCHANGED` | Same content as the latest revision; nothing new stored |
| `QUARANTINED` | Kept for staff review but not used for finalisation (session suspended, awaiting recovery, or ended) |
| `REJECTED` | Not saved; `reason` is one of `CHECKSUM_MISMATCH`, `QUESTION_NOT_ASSIGNED`, `SOURCE_TOO_LARGE`, `REVISION_CONFLICT`, `QUARANTINE_FULL`, `SESSION_NOT_STARTED` |

### Compile and run

`POST /compile` and `POST /run` save the source first, then queue a job.

| Response | Meaning |
| --- | --- |
| `202` | Queued. The body is the job with `status: QUEUED` and its `queue_position` |
| `409 JOB_IN_PROGRESS` | The student already has a job in flight; `details.job_id` names it |
| `409 NOT_EDITABLE`, `409 EXAM_PAUSED` | The session or examination is not running |
| `429 RATE_LIMITED` | Over the per-student compile rate |
| `503 EXECUTION_UNAVAILABLE` | No worker is connected. The code was still saved |
| `503 EXECUTION_BUSY` | The queue is full. The code was still saved |

Compile outcomes: `SUCCESS`, `SUCCESS_WITH_WARNINGS`, `ERROR`, `TIMEOUT`,
`UNAVAILABLE`. Run outcomes: `SUCCESS`, `RUNTIME_ERROR`, `SEGMENTATION_FAULT`,
`TIME_LIMIT_EXCEEDED`, `MEMORY_LIMIT_EXCEEDED`, `OUTPUT_LIMIT_EXCEEDED`,
`SERVICE_UNAVAILABLE`, `CANCELLED`.

Students see results for sample cases only. Hidden cases are evaluated in a
separate job after submission that students cannot query.

## WebSockets

Both channels use the same handshake:

1. Connect to `wss://<server>/api/v1/ws/session/{session_id}` (student) or
   `wss://<server>/api/v1/ws/monitor/{exam_id}` (staff).
2. Within five seconds send `{"type": "auth", "token": "<access token>"}`.
3. The server replies with `ready` (student) or `snapshot` (staff), or closes.
4. After each token refresh, send `auth` again with the new token. A socket whose
   token expired more than a minute ago is closed.
5. Optionally send `{"type": "ping"}`; the server answers `pong` with its time.

Close codes: `4401` not authenticated, `4403` not permitted or wrong origin.

### Student channel messages

| `type` | Fields | Sent when |
| --- | --- | --- |
| `ready` | clock view | After authentication |
| `session_state` | `state`, `reason` | The session changes state. `state: "REFRESH"` means re-fetch the session |
| `exam_state` | `status` | The examination is published, started, paused, resumed or ended |
| `deadline` | `deadline_at`, `server_time` | An extension or a resume moved the deadline |
| `announcement` | `id`, `kind`, `body`, `created_at` | An announcement, warning or personal message |
| `enforcement` | `action`, `message`, `category`, `state` | A policy action was applied |
| `job` | `job_id`, `status` | A compile or run finished |
| `assistance` | `id`, `status`, `response` | Staff answered a request for help |

The socket is a convenience. Every fact it carries can also be fetched over
REST, and the heartbeat response always contains the current state and clock, so
a client that loses the socket still converges.

### Monitoring channel messages

| `type` | Fields | Sent when |
| --- | --- | --- |
| `snapshot` | `exam_status`, `items`, `counts`, `server_time` | After authentication |
| `sessions` | `items` (changed rows only) | Once per second at most, when rows changed |
| `overview` | `group_id`, `counts`, `server_time` | With each `sessions` batch |
| `exam` | `status` | Examination lifecycle change |
| `alert` | `session_id`, `group_id`, `incident_id`, `category`, `severity`, `confidence`, `action` | A security event that warrants attention |
| `incident` | `incident_id`, `status` | A review or a student contest |
| `assistance` | `id`, `status`, `session_id`, `group_id`, `message` | A request for help or its resolution |

Things a client of this channel must know:

- **`snapshot.items` contains only students who have joined.** Students on the
  roster who have not joined yet have no session and therefore no row here.
  `GET /exams/{id}/monitor` returns the complete table including them; a
  dashboard loads that once and then applies `sessions` updates.
- **Group restriction.** Staff assigned to one group receive only messages whose
  `group_id` equals their group. A student in no group has `group_id: null`,
  which is *not* their group. `sessions` batches are filtered row by row.
- **Counters are per audience.** The server publishes one `overview` for the
  whole examination (`group_id: null`) and one per group. Unrestricted staff
  receive only the first; group-limited staff receive only their group's. The
  same applies to `snapshot.counts` and `GET /exams/{id}/overview`.
- Messages about the examination as a whole (`exam`) reach everyone.

## Notes on particular endpoints

- **`GET /health/ready`** answers `200` when the database (and Redis, when
  configured) can be reached and `503` otherwise. The `503` deliberately uses the
  *success* envelope, `{"data": {"ready": false, "checks": {...}}}`, not the
  error envelope, so a load balancer and a person get the same per-check detail.
- **`POST /exams/{id}/end`** is accepted only while the examination is `ACTIVE`
  or `PAUSED` (`409 INVALID_EXAM_STATE` otherwise). An examination that will not
  take place is cancelled with `POST /exams/{id}/cancel`, which requires a reason.
- **`PUT /submission-files/{id}/evaluation`** updates only the fields that are
  present. Omit `notes` to keep the existing notes; send `""` to clear them. Omit
  `marks_awarded` to keep the marks; send `null` to clear them. The submissions
  table (`GET /exams/{id}/submissions`) carries `evaluator_notes`.
- **Announcements** carry `target_session_id` (a personal message) or
  `target_group_id` (set automatically when the sender is limited to one group),
  or neither (everyone). A student receives personal messages, announcements for
  their group and announcements for everyone.
- **Lists narrowed to the caller's group**: monitor table, overview, incidents,
  assistance requests, extensions, preflight exceptions, announcements. A
  group-limited invigilator cannot respond to an assistance request from another
  group (`403 OUTSIDE_ASSIGNED_GROUP`).
- **Audit entries** include `actor_name` and `actor_email`; entries written by
  the server itself have `actor_id: null` and `actor_name: "System"`.
- **Sign-in limits.** Attempts are limited per account or roll number
  (`SECUREC_LOGIN_RATE_PER_MINUTE`, 10 by default) and separately per client
  address (`SECUREC_LOGIN_RATE_PER_ADDRESS_PER_MINUTE`, 600 by default, so that a
  class behind one address is not locked out). Both answer `429 RATE_LIMITED`.
- **Student objections.** `GET /sessions/{id}/incidents` lists the incidents
  recorded against the caller's own session; `POST
  /sessions/{id}/incidents/{incident_id}/contest` with `{"statement": "..."}`
  (5 to 2000 characters, at most 10 an hour per session) appends the objection
  to the incident as a review with decision `CONTESTED_BY_STUDENT`. Both remain
  available after the session has ended.
- **`POST /exams/{id}/roster/credentials`** returns the plain credentials once.
  An invigilator may re-issue for one student at a time, and only within their
  assigned group. Hashing happens outside the request's database transaction, so
  for a large class this request takes a few seconds per hundred students.
- **Retention.** `POST /admin/retention/run` (administrator) applies the
  retention periods now and returns what was removed, with the defaults in
  force. The period for an examination is its own policy value, else the
  institution setting, else the server default.
- **Browser sessions**: the refresh token is single-use. Duplicating a browser
  tab copies the token to both tabs; the first to refresh wins and the other is
  signed out (`REFRESH_REUSED`). This is the intended response to token reuse.

## Error codes worth handling explicitly

| Code | Status | Client action |
| --- | --- | --- |
| `TOKEN_EXPIRED` | 401 | Refresh and retry once |
| `REFRESH_INVALID`, `REFRESH_REUSED` | 401 | Sign in again |
| `ACCESS_CODE_INVALID`, `ACCESS_CODE_EXPIRED` | 403 | Ask the student to check the code |
| `CLIENT_VERSION_REJECTED` | 426 | Show the required version from `details.required` |
| `SESSION_ACTIVE_ELSEWHERE` | 409 | The examination is open on another instance |
| `CREDENTIAL_ALREADY_USED` | 403 | An invigilator must issue a new credential |
| `PREFLIGHT_REQUIRED`, `POLICY_NOT_ACKNOWLEDGED` | 409 | Complete the missing step |
| `PAPER_NOT_AVAILABLE` | 403 | The examination has not started for this student |
| `NOT_SUBMITTABLE` | 409 | The session is suspended or awaiting recovery |
| `INVALID_TRANSITION` | 409 | The requested state change is not allowed from the current state |
| `VALIDATION_ERROR` | 422 | `details` lists `{field, problem}` |

## Internal worker API

Execution workers use `/internal/v1/worker/*` with the worker token. It is not
part of the public contract, is absent from `openapi.json`, and in production is
served by a separate private listener (`app.internal_main`). See
`docs/DEPLOYMENT.md`.

A worker reports its sandbox and self-test result with each heartbeat. `claim`
answers `403 WORKER_NOT_ACCEPTED` to a worker that reported a failed self-test,
and, in production, to any worker that has not reported the `isolate` sandbox
with a passed self-test.
