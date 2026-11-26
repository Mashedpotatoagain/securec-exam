"""Generate docs/DATABASE_SCHEMA.md from the SQLAlchemy models.

The document is derived from the code, so it cannot drift from it:

    .venv/Scripts/python.exe scripts/docs/generate_schema_doc.py           (Windows)
    .venv/bin/python scripts/docs/generate_schema_doc.py                   (elsewhere)

Pass --check to fail (exit 1) when the committed file is out of date.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "services" / "backend"))

from sqlalchemy import UniqueConstraint  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402

from app.models import Base  # noqa: E402

TARGET = REPO / "docs" / "DATABASE_SCHEMA.md"

AREAS: list[tuple[str, str, list[str]]] = [
    (
        "Identity and access",
        "People, roles, sign-in state and the courses they belong to.",
        ["users", "roles", "user_roles", "student_profiles", "refresh_tokens", "oidc_login_requests",
         "courses", "course_enrollments", "institution_settings"],
    ),
    (
        "Examination definition",
        "What an examination is: its policy, groups, roster, questions and staff.",
        ["examinations", "examination_policies", "examination_groups", "examination_candidates",
         "examination_questions", "test_cases", "question_assignments", "invigilator_assignments",
         "examination_extensions", "preflight_exceptions", "announcements", "assistance_requests"],
    ),
    (
        "Sessions",
        "One student's sitting of one examination, and everything recorded about its course.",
        ["examination_sessions", "session_state_transitions", "session_heartbeats", "platform_capabilities"],
    ),
    (
        "Code, compilation and execution",
        "Saved code, the job queue the execution workers pull from, and their results.",
        ["code_revisions", "compilation_jobs", "execution_results", "worker_heartbeats"],
    ),
    (
        "Security events, incidents and audit",
        "Evidence. Audit entries are never updated or deleted; events are never updated and are removed only by the retention job.",
        ["security_events", "security_incidents", "incident_reviews", "audit_logs"],
    ),
    (
        "Submissions and similarity",
        "Finalised answers, their evaluation, and advisory similarity analysis.",
        ["submissions", "submission_files", "similarity_reports", "similarity_pairs"],
    ),
]

PURPOSE = {
    "users": "Every person who can sign in. `password_hash` is Argon2id and is NULL for accounts that use only institutional sign-in.",
    "roles": "The five fixed roles (administrator, instructor, invigilator, teaching assistant, student).",
    "user_roles": "Which roles a user holds. Read on every request, so a change takes effect immediately.",
    "student_profiles": "Roll number, section and programme of a student.",
    "refresh_tokens": "Hashes of rotating refresh tokens. `family_id` links a rotation chain so reuse of an old token revokes the whole chain.",
    "oidc_login_requests": "A pending institutional sign-in, keyed by the `state` sent to the identity provider, bound to the client's PKCE challenge.",
    "courses": "A course. Instructors and teaching assistants are attached through `course_enrollments`.",
    "course_enrollments": "Staff membership of a course, which is what grants access to its examinations.",
    "institution_settings": "Key/value settings an administrator can change at run time (institution name, retention periods, and so on).",
    "examinations": "An examination: schedule, duration, status, access code hash, compiler standard.",
    "examination_policies": "The security policy of one examination: the preset, per-category actions, mandatory preflight checks and resource limits.",
    "examination_groups": "Named groups (rooms or batches) within an examination.",
    "examination_candidates": "A student's eligibility for one examination, imported from the roster, with their group and optional examination credential hash.",
    "examination_questions": "Questions of an examination, with marks, starter code and optional question-pool membership.",
    "test_cases": "Sample and hidden test cases. Hidden cases are never sent to a student client.",
    "question_assignments": "The exact questions, in order, given to one student. Written once when the student's examination starts and never recomputed.",
    "invigilator_assignments": "Which staff supervise an examination, in which duty, optionally limited to one group.",
    "examination_extensions": "Extra time granted to one student, with the reason and who granted it.",
    "preflight_exceptions": "A documented, per-student waiver of one mandatory preflight check.",
    "announcements": "Messages from staff: to everyone, to one group (`target_group_id`), or to one student (`target_session_id`).",
    "assistance_requests": "A student's request for help from an invigilator, and the response.",
    "examination_sessions": "One row per student per examination: state, deadline, connection status, counters shown on the monitoring dashboard.",
    "session_state_transitions": "Every change of session state, with actor and reason. The history of a session.",
    "session_heartbeats": "Sampled heartbeats and every change of connection status.",
    "platform_capabilities": "What the student's client reported it can enforce or detect on that machine (the preflight report).",
    "code_revisions": "Every accepted autosave of a student's code, compressed, with its SHA-256. Revisions arriving after finalisation are stored but quarantined.",
    "compilation_jobs": "The compile/run queue. Workers claim rows with `FOR UPDATE SKIP LOCKED`; a lease returns abandoned jobs to the queue.",
    "execution_results": "The outcome of running one test case (or custom input) for one job.",
    "worker_heartbeats": "Liveness and self-test status of execution workers, used by health checks and preflight.",
    "security_events": "Raw security-relevant events reported by clients or produced by the server. Never updated.",
    "security_incidents": "Events grouped into something a person reviews, with the policy decision that was applied.",
    "incident_reviews": "Human decisions and notes on an incident. Never updated.",
    "audit_logs": "Every administrative and staff action. Never updated or deleted.",
    "submissions": "A finalised set of answers with a receipt code. Never edited; a later authorised submission supersedes it and both are kept.",
    "submission_files": "One file per question of a submission, with its checksum, compile status, test results and evaluator marks.",
    "similarity_reports": "One run of the similarity analysis over an examination's current submissions.",
    "similarity_pairs": "A pair of submissions with a similarity score and the matching line ranges. Advisory only.",
}


def type_name(column) -> str:  # type: ignore[no-untyped-def]
    try:
        return str(column.type.compile(dialect=postgresql.dialect()))
    except Exception:
        return type(column.type).__name__.upper()


def default_text(column) -> str:  # type: ignore[no-untyped-def]
    if column.server_default is not None:
        return f"server: `{getattr(column.server_default.arg, 'text', column.server_default.arg)}`"
    default = column.default
    if default is None:
        return ""
    if default.is_scalar:
        return f"`{default.arg!r}`"
    if default.is_callable:
        return f"`{getattr(default.arg, '__name__', 'callable')}()`"
    return "computed"


def render() -> str:
    tables = Base.metadata.tables
    listed = [name for _, _, names in AREAS for name in names]
    missing = sorted(set(tables) - set(listed))
    stale = sorted(set(listed) - set(tables))
    if missing or stale:
        raise SystemExit(f"update AREAS in {Path(__file__).name}: not listed {missing}, no longer exist {stale}")

    out: list[str] = [
        "# Database schema",
        "",
        "> Generated from the SQLAlchemy models by `scripts/docs/generate_schema_doc.py`. Do not edit by hand;",
        "> change the models and regenerate. Types are shown as PostgreSQL renders them.",
        "",
        f"The schema has **{len(tables)} tables** in six areas. The migrations that create it are in",
        "`services/backend/migrations/versions/` (`0001_initial_schema.py` and the changes after it).",
        "",
        "## Conventions",
        "",
        "- Primary keys are UUIDs generated by the application. The exceptions are `roles` (a small fixed",
        "  list) and the high-volume logs `audit_logs`, `session_state_transitions`, `session_heartbeats`,",
        "  `platform_capabilities` and `execution_results`, which use ascending integers so their order is",
        "  unambiguous.",
        "- All timestamps are stored in UTC (`TIMESTAMP WITH TIME ZONE`).",
        "- Structured values are `JSONB` on PostgreSQL and `JSON` on SQLite.",
        "- Source code is stored compressed (zlib) in `BYTEA` columns named `*_z`, next to its SHA-256.",
        "- Constraint and index names follow one naming convention (`pk_`, `fk_`, `uq_`, `ix_`, `ck_`), so",
        "  migrations are reproducible.",
        "",
        "## Integrity rules enforced by the database",
        "",
        "These hold even if application code has a defect:",
        "",
        "- **One session per student per examination**: unique `(exam_id, user_id)` on `examination_sessions`.",
        "- **One current submission per session**: partial unique index `uq_submissions_current_per_session`",
        "  on `submissions (session_id) WHERE is_current`.",
        "- **No duplicate revisions**: unique `(session_id, question_id, revision_no)` on `code_revisions`.",
        "- **A final submission is processed once**: unique `idempotency_key` on `submissions`.",
        "- **Client events are stored once**: unique `(session_id, client_event_id)` on `security_events`.",
        "- **Append-only evidence.** Two layers:",
        "",
        "  | Table | Application (ORM, every database) | PostgreSQL trigger (created by the migration) |",
        "  |---|---|---|",
        "  | `audit_logs` | refuses update and delete | `audit_logs_append_only`: refuses update and delete |",
        "  | `incident_reviews` | refuses update and delete | `incident_reviews_no_update`: refuses update |",
        "  | `security_events` | refuses update | `security_events_no_update`: refuses every update except the clearing of `incident_id` when its incident is removed |",
        "",
        "  Events and reviews can still be *deleted* at the database level, because the retention job",
        "  (`app/services/retention.py`) removes an examination's monitoring data once its retention period has",
        "  passed; every such run is written to the audit log.",
        "  Audit rows can be neither changed nor deleted by the application's database role.",
        "",
        "  On SQLite (development only) the ORM layer is the only one. The triggers are PostgreSQL-specific and",
        "  **have not been executed during development**, because no PostgreSQL server was available; the test",
        "  that applies the migration to PostgreSQL and checks them is skipped unless",
        "  `SECUREC_TEST_DATABASE_URL` points at a PostgreSQL database (see `docs/TESTING_REPORT.md`).",
        "",
        "## Relationships",
        "",
        "Only the main relationships are drawn; every foreign key is listed in the tables below.",
        "",
        "```mermaid",
        "erDiagram",
        "    users ||--o{ user_roles : holds",
        "    roles ||--o{ user_roles : granted",
        "    users ||--o| student_profiles : has",
        "    users ||--o{ refresh_tokens : owns",
        "    courses ||--o{ course_enrollments : staffed_by",
        "    users ||--o{ course_enrollments : member",
        "    courses ||--o{ examinations : offers",
        "    examinations ||--|| examination_policies : governed_by",
        "    examinations ||--o{ examination_groups : divided_into",
        "    examinations ||--o{ examination_candidates : admits",
        "    examination_groups ||--o{ examination_candidates : contains",
        "    examinations ||--o{ examination_questions : asks",
        "    examination_questions ||--o{ test_cases : checked_by",
        "    examinations ||--o{ invigilator_assignments : supervised_by",
        "    examinations ||--o{ examination_sessions : sat_as",
        "    users ||--o{ examination_sessions : sits",
        "    examinations ||--o{ question_assignments : assigns",
        "    users ||--o{ question_assignments : receives",
        "    examination_sessions ||--o{ session_state_transitions : history",
        "    examination_sessions ||--o{ code_revisions : saves",
        "    examination_sessions ||--o{ compilation_jobs : requests",
        "    compilation_jobs ||--o{ execution_results : produces",
        "    examination_sessions ||--o{ security_events : reports",
        "    security_incidents ||--o{ security_events : groups",
        "    security_incidents ||--o{ incident_reviews : reviewed_in",
        "    examination_sessions ||--o{ submissions : finalised_as",
        "    submissions ||--o{ submission_files : contains",
        "    examinations ||--o{ similarity_reports : analysed_by",
        "    similarity_reports ||--o{ similarity_pairs : finds",
        "```",
        "",
        "## Tables",
        "",
    ]
    for title, blurb, names in AREAS:
        out += [f"- **{title}**: " + ", ".join(f"[`{n}`](#{n})" for n in names)]
    out.append("")

    for title, blurb, names in AREAS:
        out += [f"## {title}", "", blurb, ""]
        for name in names:
            table = tables[name]
            out += [f"### {name}", "", PURPOSE[name], "", "| Column | Type | Null | Default | Key / reference |", "|---|---|---|---|---|"]
            for column in table.columns:
                notes = []
                if column.primary_key:
                    notes.append("PK")
                for fk in column.foreign_keys:
                    rule = f", on delete {fk.ondelete.lower()}" if fk.ondelete else ""
                    notes.append(f"→ `{fk.column.table.name}.{fk.column.name}`{rule}")
                if column.unique:
                    notes.append("unique")
                out.append(
                    f"| `{column.name}` | {type_name(column)} | {'yes' if column.nullable else 'no'} | {default_text(column)} | {'; '.join(notes)} |"
                )
            uniques = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
            extra: list[str] = []
            for constraint in sorted(uniques, key=lambda c: str(c.name)):
                extra.append(f"- Unique `{constraint.name}`: ({', '.join(col.name for col in constraint.columns)})")
            for index in sorted(table.indexes, key=lambda i: str(i.name)):
                where = index.dialect_options["postgresql"].get("where")
                suffix = f" WHERE {where}" if where is not None else ""
                kind = "Unique index" if index.unique else "Index"
                extra.append(f"- {kind} `{index.name}`: ({', '.join(str(e.name) if hasattr(e, 'name') else str(e) for e in index.expressions)}){suffix}")
            if extra:
                out += ["", *extra]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print(f"{TARGET.relative_to(REPO)} is out of date; run scripts/docs/generate_schema_doc.py")
            return 1
        print("schema document is up to date")
        return 0
    TARGET.write_text(text, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(REPO)} ({len(Base.metadata.tables)} tables)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
