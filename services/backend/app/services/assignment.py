"""Deterministic question assignment.

The questions a student receives are a pure function of the examination's
recorded seed, the student's identifier and the question bank. The result is
stored in ``question_assignments`` the first time it is computed and read from
there ever after, so later edits to the bank cannot change what a student saw.
"""

from __future__ import annotations

import hashlib
import random
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import QuestionMode
from app.models import (
    Examination,
    ExaminationCandidate,
    ExaminationQuestion,
    QuestionAssignment,
    StudentProfile,
)


def _rng(exam: Examination, user_id: uuid.UUID, purpose: str) -> tuple[random.Random, str]:
    material = f"{exam.randomization_seed}:{exam.id}:{user_id}:{purpose}".encode()
    digest = hashlib.sha256(material).hexdigest()
    return random.Random(int(digest[:16], 16)), digest


def exam_questions(db: Session, exam_id: uuid.UUID) -> list[ExaminationQuestion]:
    return list(
        db.scalars(
            select(ExaminationQuestion)
            .where(ExaminationQuestion.exam_id == exam_id)
            .order_by(ExaminationQuestion.position, ExaminationQuestion.created_at)
        ).all()
    )


def set_labels(questions: list[ExaminationQuestion]) -> list[str]:
    return sorted({q.set_label for q in questions if q.set_label})


def assign_sets(db: Session, exam: Examination) -> None:
    """Distribute candidates evenly across question sets.

    Candidates are ordered by roll number, shuffled with the examination seed
    and dealt round-robin, which keeps set sizes within one of each other.
    """
    if exam.question_mode != QuestionMode.MULTIPLE_SETS.value:
        return
    labels = set_labels(exam_questions(db, exam.id))
    if not labels:
        return
    rows = db.execute(
        select(ExaminationCandidate, StudentProfile.roll_number)
        .outerjoin(StudentProfile, StudentProfile.user_id == ExaminationCandidate.user_id)
        .where(ExaminationCandidate.exam_id == exam.id)
    ).all()
    ordered = sorted(rows, key=lambda r: (r[1] or "", str(r[0].user_id)))
    material = f"{exam.randomization_seed}:{exam.id}:sets".encode()
    rng = random.Random(int(hashlib.sha256(material).hexdigest()[:16], 16))
    unassigned = [candidate for candidate, _ in ordered if not candidate.assigned_set]
    rng.shuffle(unassigned)
    counts = {label: 0 for label in labels}
    for candidate, _ in ordered:
        if candidate.assigned_set in counts:
            counts[candidate.assigned_set] += 1
    for candidate in unassigned:
        label = min(labels, key=lambda name: (counts[name], name))
        candidate.assigned_set = label
        counts[label] += 1


def select_questions(
    exam: Examination, candidate: ExaminationCandidate, questions: list[ExaminationQuestion]
) -> tuple[list[ExaminationQuestion], str, str]:
    """Return ``(ordered questions, method, seed digest)`` for a candidate."""
    mode = exam.question_mode
    rng, digest = _rng(exam, candidate.user_id, "questions")

    if mode == QuestionMode.MULTIPLE_SETS.value:
        labels = set_labels(questions)
        label = candidate.assigned_set
        if label not in labels and labels:
            label = labels[int(digest[16:24], 16) % len(labels)]
        chosen = [q for q in questions if q.set_label == label or q.set_label is None]
    elif mode == QuestionMode.GROUP_SETS.value:
        chosen = [q for q in questions if q.group_id is None or q.group_id == candidate.group_id]
    elif mode == QuestionMode.RANDOM_POOL.value:
        fixed = [q for q in questions if not q.in_pool]
        pool = [q for q in questions if q.in_pool]
        draw = min(exam.pool_draw_count or len(pool), len(pool))
        drawn = rng.sample(pool, draw)
        chosen = sorted(fixed + drawn, key=lambda q: q.position)
    else:
        chosen = [q for q in questions if q.set_label is None and q.group_id is None] or list(questions)

    if exam.shuffle_questions:
        rng.shuffle(chosen)
    return chosen, mode, digest


def ensure_assignment(
    db: Session, exam: Examination, candidate: ExaminationCandidate
) -> list[QuestionAssignment]:
    """Return the stored assignment, computing and storing it on first use."""
    existing = list(
        db.scalars(
            select(QuestionAssignment)
            .where(
                QuestionAssignment.exam_id == exam.id,
                QuestionAssignment.user_id == candidate.user_id,
            )
            .order_by(QuestionAssignment.position)
        ).all()
    )
    if existing or exam.question_mode == QuestionMode.INDIVIDUAL.value:
        return existing

    chosen, method, digest = select_questions(exam, candidate, exam_questions(db, exam.id))
    rows = [
        QuestionAssignment(
            exam_id=exam.id,
            user_id=candidate.user_id,
            question_id=question.id,
            position=index,
            method=method,
            seed_digest=digest,
        )
        for index, question in enumerate(chosen, start=1)
    ]
    db.add_all(rows)
    db.flush()
    return rows


def assigned_questions(
    db: Session, exam_id: uuid.UUID, user_id: uuid.UUID
) -> list[tuple[QuestionAssignment, ExaminationQuestion]]:
    rows = db.execute(
        select(QuestionAssignment, ExaminationQuestion)
        .join(ExaminationQuestion, ExaminationQuestion.id == QuestionAssignment.question_id)
        .where(QuestionAssignment.exam_id == exam_id, QuestionAssignment.user_id == user_id)
        .order_by(QuestionAssignment.position)
    ).all()
    return [(row[0], row[1]) for row in rows]


def preview(exam: Examination, candidate: ExaminationCandidate, db: Session) -> list[ExaminationQuestion]:
    """What a candidate would receive, without storing anything."""
    stored = assigned_questions(db, exam.id, candidate.user_id)
    if stored:
        return [question for _, question in stored]
    chosen, _, _ = select_questions(exam, candidate, exam_questions(db, exam.id))
    return chosen
