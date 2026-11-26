"""Code revision storage.

A revision is acknowledged only after it has been written inside a committed
transaction. Re-sending a revision is harmless: the same number with the same
checksum is acknowledged again without a second row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.util import as_utc, compress_text, iso, sha256_hex, utcnow
from app.enums import TERMINAL_STATES, RevisionOrigin, SessionState
from app.models import CodeRevision, Examination, ExaminationSession, QuestionAssignment
from app.services.policy import effective_limits

# Revisions received in these states are stored but quarantined.
_QUARANTINE_STATES = {SessionState.EXAM_SUSPENDED, SessionState.RECOVERY_PENDING} | set(TERMINAL_STATES)
_ACCEPT_STATES = {
    SessionState.EXAM_ACTIVE,
    SessionState.TEMPORARILY_DISCONNECTED,
    SessionState.SUBMISSION_PENDING,
}
MAX_QUARANTINED_PER_QUESTION = 5


def assigned_question_ids(db: Session, session: ExaminationSession) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(QuestionAssignment.question_id).where(
                QuestionAssignment.exam_id == session.exam_id,
                QuestionAssignment.user_id == session.user_id,
            )
        ).all()
    )


def latest_revision(
    db: Session, session_id: uuid.UUID, question_id: uuid.UUID, include_quarantined: bool = False
) -> CodeRevision | None:
    stmt = select(CodeRevision).where(
        CodeRevision.session_id == session_id, CodeRevision.question_id == question_id
    )
    if not include_quarantined:
        stmt = stmt.where(CodeRevision.quarantined.is_(False))
    return db.scalar(stmt.order_by(CodeRevision.revision_no.desc()).limit(1))


def latest_by_question(db: Session, session_id: uuid.UUID) -> dict[uuid.UUID, CodeRevision]:
    """Latest non-quarantined revision of each question: the finalisable set."""
    newest = (
        select(CodeRevision.question_id, func.max(CodeRevision.revision_no).label("no"))
        .where(CodeRevision.session_id == session_id, CodeRevision.quarantined.is_(False))
        .group_by(CodeRevision.question_id)
        .subquery()
    )
    rows = db.scalars(
        select(CodeRevision).join(
            newest,
            (CodeRevision.question_id == newest.c.question_id)
            & (CodeRevision.revision_no == newest.c.no),
        ).where(CodeRevision.session_id == session_id, CodeRevision.quarantined.is_(False))
    ).all()
    return {row.question_id: row for row in rows}


def _ack(item: dict[str, Any], status: str, **extra: Any) -> dict[str, Any]:
    return {
        "question_id": str(item.get("question_id")),
        "revision_no": item.get("revision_no"),
        "status": status,
        **extra,
    }


def store_revisions(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    items: list[dict[str, Any]],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Store a batch of revisions and return one acknowledgement per item.

    Statuses: ``STORED``, ``DUPLICATE`` (already held), ``UNCHANGED`` (same
    content as the latest revision), ``QUARANTINED`` (kept for review, not used
    for finalisation), or ``REJECTED`` with a reason.
    """
    now = now or utcnow()
    state = SessionState(session.state)
    limits = effective_limits(exam.policy)
    allowed = assigned_question_ids(db, session)
    quarantine = state in _QUARANTINE_STATES
    if not quarantine and state not in _ACCEPT_STATES:
        return [_ack(item, "REJECTED", reason="SESSION_NOT_STARTED") for item in items]

    acks: list[dict[str, Any]] = []
    changed = False
    for item in items:
        question_id: uuid.UUID = item["question_id"]
        revision_no: int = item["revision_no"]
        source: str = item["source"]
        if question_id not in allowed:
            acks.append(_ack(item, "REJECTED", reason="QUESTION_NOT_ASSIGNED"))
            continue
        encoded = source.encode("utf-8")
        if len(encoded) > limits["max_source_bytes"]:
            acks.append(_ack(item, "REJECTED", reason="SOURCE_TOO_LARGE", limit=limits["max_source_bytes"]))
            continue
        checksum = sha256_hex(encoded)
        if item.get("sha256") and item["sha256"].lower() != checksum:
            acks.append(_ack(item, "REJECTED", reason="CHECKSUM_MISMATCH"))
            continue

        existing = db.scalar(
            select(CodeRevision).where(
                CodeRevision.session_id == session.id,
                CodeRevision.question_id == question_id,
                CodeRevision.revision_no == revision_no,
            )
        )
        if existing is not None:
            if existing.sha256 != checksum:
                newest = latest_revision(db, session.id, question_id, include_quarantined=True)
                acks.append(
                    _ack(
                        item,
                        "REJECTED",
                        reason="REVISION_CONFLICT",
                        latest_revision_no=newest.revision_no if newest else 0,
                    )
                )
            elif existing.quarantined and not quarantine:
                # A copy that arrived while the session could not accept changes (after a
                # restart, before an invigilator authorised it) and is now sent again,
                # unchanged, by a session that can. The student could equally type this
                # text now, so it counts from here on. Answering "already held" instead
                # left it out of the submission: the client believed it was saved, and the
                # server built the submission from the revision before it. Its origin is
                # kept, so the record still shows how it first arrived.
                existing.quarantined = False
                db.flush()  # the submission is built by a query in this same transaction
                changed = True
                acks.append(
                    _ack(
                        item,
                        "STORED",
                        sha256=checksum,
                        revision_id=str(existing.id),
                        verified=existing.verified,
                        server_received_at=iso(now),
                    )
                )
            else:
                acks.append(_ack(item, "DUPLICATE", sha256=checksum, revision_id=str(existing.id)))
            continue

        requested_origin = str(item.get("origin") or RevisionOrigin.ONLINE.value)
        if quarantine:
            held = db.scalar(
                select(func.count())
                .select_from(CodeRevision)
                .where(
                    CodeRevision.session_id == session.id,
                    CodeRevision.question_id == question_id,
                    CodeRevision.quarantined.is_(True),
                )
            )
            if (held or 0) >= MAX_QUARANTINED_PER_QUESTION:
                acks.append(_ack(item, "REJECTED", reason="QUARANTINE_FULL"))
                continue
            origin = (
                RevisionOrigin.LATE_OFFLINE if state in TERMINAL_STATES else RevisionOrigin.QUARANTINED
            )
            verified = False
        else:
            newest = latest_revision(db, session.id, question_id)
            if newest is not None and newest.sha256 == checksum and newest.revision_no < revision_no:
                acks.append(_ack(item, "UNCHANGED", sha256=checksum, revision_id=str(newest.id)))
                continue
            if requested_origin == RevisionOrigin.SUBMISSION.value:
                origin, verified = RevisionOrigin.SUBMISSION, True
            elif requested_origin == RevisionOrigin.OFFLINE_BUFFERED.value:
                origin, verified = RevisionOrigin.OFFLINE_BUFFERED, False
            else:
                origin, verified = RevisionOrigin.ONLINE, True

        revision = CodeRevision(
            session_id=session.id,
            question_id=question_id,
            revision_no=revision_no,
            source_z=compress_text(source),
            sha256=checksum,
            size_bytes=len(encoded),
            client_created_at=as_utc(item.get("client_created_at")),
            server_received_at=now,
            origin=origin.value,
            verified=verified,
            quarantined=quarantine,
        )
        db.add(revision)
        db.flush()
        changed = changed or not quarantine
        acks.append(
            _ack(
                item,
                "QUARANTINED" if quarantine else "STORED",
                sha256=checksum,
                revision_id=str(revision.id),
                verified=verified,
                server_received_at=iso(now),
            )
        )

    if changed:
        session.last_code_change_at = now
    if not quarantine and any(a["status"] in ("STORED", "DUPLICATE", "UNCHANGED") for a in acks):
        session.last_autosave_at = now
        session.unsynced_revisions = 0
    return acks


def serialize_revision(revision: CodeRevision, include_source: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(revision.id),
        "question_id": str(revision.question_id),
        "revision_no": revision.revision_no,
        "sha256": revision.sha256,
        "size_bytes": revision.size_bytes,
        "origin": revision.origin,
        "verified": revision.verified,
        "quarantined": revision.quarantined,
        "client_created_at": iso(revision.client_created_at),
        "server_received_at": iso(revision.server_received_at),
    }
    if include_source:
        data["source"] = revision.source
    return data
