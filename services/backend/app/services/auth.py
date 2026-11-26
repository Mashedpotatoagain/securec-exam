"""Sign-in, token issue, refresh rotation and sign-out."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, forbidden, unauthorized
from app.core.util import as_utc, iso, normalise_code, sha256_hex, utcnow
from app.db import locked
from app.enums import ExamStatus, Role
from app.models import (
    Examination,
    ExaminationCandidate,
    RefreshToken,
    RoleModel,
    StudentProfile,
    User,
)
from app.security import ratelimit
from app.security.passwords import burn_time, hash_secret, needs_rehash, verify_secret
from app.security.tokens import create_access_token, hash_refresh_token, new_refresh_token


def serialize_user(user: User) -> dict[str, Any]:
    profile = user.profile
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "roles": sorted(user.role_names),
        "is_active": user.is_active,
        "auth_provider": user.auth_provider,
        "must_change_password": user.must_change_password,
        "last_login_at": iso(user.last_login_at),
        "profile": (
            {
                "roll_number": profile.roll_number,
                "registration_number": profile.registration_number,
                "department": profile.department,
                "semester": profile.semester,
                "section": profile.section,
            }
            if profile
            else None
        ),
    }


def get_role(db: Session, role: Role) -> RoleModel:
    model = db.scalar(select(RoleModel).where(RoleModel.name == role.value))
    if model is None:
        model = RoleModel(name=role.value, description=role.value.replace("_", " ").title())
        db.add(model)
        db.flush()
    return model


def ensure_roles(db: Session) -> None:
    for role in Role:
        get_role(db, role)


def email_domain_allowed(email: str) -> bool:
    domains = get_settings().email_domain_list
    if not domains:
        return True
    return email.rsplit("@", 1)[-1].lower() in domains


def demo_account_blocked(user: User) -> bool:
    """Demonstration accounts have published passwords. They exist only for
    trying the system and are refused unless demonstration mode is on."""
    return user.auth_provider == "demo" and not get_settings().demo_mode


def issue_tokens(
    db: Session, user: User, client_kind: str = "web", family_id: uuid.UUID | None = None
) -> dict[str, Any]:
    settings = get_settings()
    access, expires = create_access_token(user.id, user.role_names)
    plain, hashed = new_refresh_token()
    record = RefreshToken(
        user_id=user.id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hashed,
        client_kind=client_kind,
        expires_at=utcnow() + timedelta(seconds=settings.refresh_token_ttl_seconds),
    )
    db.add(record)
    db.flush()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl_seconds,
        "access_expires_at": iso(expires),
        "refresh_token": plain,
        "user": serialize_user(user),
        "_refresh_record_id": record.id,
    }


def _public(tokens: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in tokens.items() if not k.startswith("_")}


def login_password(db: Session, email: str, password: str, ip: str, client_kind: str = "web") -> dict[str, Any]:
    settings = get_settings()
    email = email.strip().lower()
    ratelimit.enforce(f"login:ip:{ip}", settings.login_rate_per_address_per_minute)
    ratelimit.enforce(f"login:id:{email}", settings.login_rate_per_minute)

    invalid = unauthorized("INVALID_CREDENTIALS", "Incorrect email or password")
    user = db.scalar(select(User).where(User.email == email))
    usable = user is not None and bool(user.password_hash) and not demo_account_blocked(user)
    user_id = user.id if user is not None else None
    stored = user.password_hash if user is not None else None
    # Password hashing is deliberately slow. End the database transaction first
    # so that it is not held open (on SQLite: holding the write lock) meanwhile.
    db.rollback()
    if not usable or user_id is None or stored is None:
        burn_time()
        raise invalid
    if not verify_secret(stored, password):
        raise invalid
    upgraded = hash_secret(password) if needs_rehash(stored) else None

    user = db.get(User, user_id)
    if user is None or user.password_hash != stored:
        raise invalid  # the password was changed while this request was checking the old one
    if not user.is_active:
        raise unauthorized("ACCOUNT_DISABLED", "This account is not active")
    if upgraded:
        user.password_hash = upgraded
    user.last_login_at = utcnow()
    tokens = issue_tokens(db, user, client_kind)
    db.commit()
    return _public(tokens)


def login_credential(
    db: Session, identifier: str, credential: str, client_instance_id: str, ip: str
) -> dict[str, Any]:
    """Sign a student in with an instructor-issued examination credential.

    The credential is bound to the first client instance that uses it. Another
    device presenting it is refused until staff issue a new credential.
    """
    settings = get_settings()
    identifier = identifier.strip()
    ratelimit.enforce(f"login:ip:{ip}", settings.login_rate_per_address_per_minute)
    ratelimit.enforce(f"login:id:{identifier.lower()}", settings.login_rate_per_minute)

    user = db.scalar(
        select(User)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(
            or_(
                User.email == identifier.lower(),
                StudentProfile.roll_number == identifier.upper(),
                StudentProfile.roll_number == identifier,
            )
        )
    )
    invalid = unauthorized("INVALID_CREDENTIALS", "Incorrect identifier or examination credential")
    if user is None or not user.is_active or demo_account_blocked(user):
        db.rollback()
        burn_time()
        raise invalid

    user_id = user.id
    issued: list[tuple[uuid.UUID, str]] = [
        (candidate_id, credential_hash)
        for candidate_id, credential_hash in db.execute(
            select(ExaminationCandidate.id, ExaminationCandidate.credential_hash)
            .join(Examination, Examination.id == ExaminationCandidate.exam_id)
            .where(
                ExaminationCandidate.user_id == user_id,
                ExaminationCandidate.credential_hash.is_not(None),
                Examination.status.in_(
                    [ExamStatus.PUBLISHED.value, ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value]
                ),
            )
        ).all()
    ]
    # Hashing is deliberately slow. End the database transaction first so that
    # it is not held open (on SQLite: holding the write lock) meanwhile.
    db.rollback()
    presented = normalise_code(credential)
    verified = next(((cid, stored) for cid, stored in issued if verify_secret(stored, presented)), None)
    if verified is None:
        if not issued:
            burn_time()
        raise invalid

    # Re-read under a row lock: binding the credential to a device must be
    # atomic, and the credential may have been reissued while it was checked.
    matched = db.scalar(locked(select(ExaminationCandidate).where(ExaminationCandidate.id == verified[0])))
    user = db.get(User, user_id)
    if matched is None or matched.credential_hash != verified[1] or user is None or not user.is_active:
        db.rollback()
        raise invalid

    if matched.credential_bound_instance and matched.credential_bound_instance != client_instance_id:
        from app.services import incidents  # local import: avoids a cycle

        incidents.record_duplicate_attempt(db, matched, client_instance_id, "credential reuse from another device")
        db.commit()
        raise forbidden(
            "CREDENTIAL_ALREADY_USED",
            "This examination credential has already been used on another device. "
            "Ask an invigilator to issue a new one.",
        )
    if matched.credential_bound_instance is None:
        matched.credential_bound_instance = client_instance_id
        matched.credential_used_at = utcnow()

    user.last_login_at = utcnow()
    tokens = issue_tokens(db, user, "desktop")
    db.commit()
    return _public(tokens)


def _undelivered_replacement(
    db: Session, record: RefreshToken, key_hash: str | None, now: datetime
) -> RefreshToken | None:
    """The replacement of an already renewed token, if this request repeats that same renewal.

    A client whose renewal was not answered (the connection dropped, or the
    server was too slow for the client's time-out) cannot know whether it
    happened, and sends it again: the same token, the same retry key. That is
    not a copied token, and treating it as one signed a student out in the
    middle of an examination because of a network fault.

    It counts as a repeat only if it carries the key of the first attempt,
    arrives within the retry window, and the replacement issued the first time
    has not been used. Anything else is what it was before: a renewed token
    presented again.
    """
    window = get_settings().refresh_retry_window_seconds
    if window <= 0 or not key_hash or not record.rotation_key_hash or record.replaced_by_id is None:
        return None
    if not hmac.compare_digest(key_hash, record.rotation_key_hash):
        return None
    if (now - as_utc(record.revoked_at)).total_seconds() > window:
        return None
    # Under its row lock: a renewal that is using the replacement at this moment must be seen.
    replacement = db.scalar(locked(select(RefreshToken).where(RefreshToken.id == record.replaced_by_id)))
    if replacement is None or replacement.revoked_at is not None:
        return None
    return replacement


def refresh(db: Session, refresh_token: str, retry_key: str | None = None) -> dict[str, Any]:
    """Rotate a refresh token.

    Presenting a token that has already been rotated means it was copied; the
    whole token family is revoked and the caller must sign in again. The one
    exception is the client's own repeat of a renewal it got no answer to
    (see :func:`_undelivered_replacement`).
    """
    record = db.scalar(
        locked(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token)))
    )
    invalid = unauthorized("REFRESH_INVALID", "The session has expired. Please sign in again.")
    if record is None:
        raise invalid
    now = utcnow()
    key_hash = sha256_hex(retry_key) if retry_key else None
    undelivered: RefreshToken | None = None
    if record.revoked_at is not None:
        undelivered = _undelivered_replacement(db, record, key_hash, now)
        if undelivered is None:
            db.query(RefreshToken).filter(
                RefreshToken.family_id == record.family_id, RefreshToken.revoked_at.is_(None)
            ).update({RefreshToken.revoked_at: now})
            db.commit()
            raise unauthorized("REFRESH_REUSED", "This session was ended for safety. Please sign in again.")
    if as_utc(record.expires_at) <= now:
        raise invalid
    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise invalid
    tokens = issue_tokens(db, user, record.client_kind, record.family_id)
    if undelivered is not None:
        # The pair issued the first time never arrived. It is withdrawn, so that if it did
        # arrive somewhere, using it is detected as reuse.
        undelivered.revoked_at = now
    else:
        record.revoked_at = now
        record.rotation_key_hash = key_hash
    record.replaced_by_id = tokens["_refresh_record_id"]
    db.commit()
    return _public(tokens)


def logout(db: Session, refresh_token: str) -> None:
    record = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token))
    )
    if record is not None:
        db.query(RefreshToken).filter(
            RefreshToken.family_id == record.family_id, RefreshToken.revoked_at.is_(None)
        ).update({RefreshToken.revoked_at: utcnow()})
        db.commit()


def revoke_all_for_user(db: Session, user_id: uuid.UUID) -> None:
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    ).update({RefreshToken.revoked_at: utcnow()})


def create_user(
    db: Session,
    email: str,
    full_name: str,
    roles: list[Role],
    password: str | None = None,
    auth_provider: str = "local",
    must_change_password: bool = False,
) -> User:
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise ApiError(409, "EMAIL_IN_USE", "An account with this email already exists")
    user = User(
        email=email,
        full_name=full_name.strip(),
        password_hash=hash_secret(password) if password else None,
        auth_provider=auth_provider,
        must_change_password=must_change_password,
    )
    user.roles = [get_role(db, role) for role in roles]
    db.add(user)
    db.flush()
    return user
