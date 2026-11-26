"""Audit logging for privileged actions and staff access to student data."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog
from app.security.deps import Principal

_REDACT = {"password", "new_password", "credential", "token", "refresh_token", "access_token", "secret"}


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[redacted]" if k.lower() in _REDACT else _clean(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def record(
    db: Session,
    principal: Principal | None,
    action: str,
    object_type: str = "",
    object_id: Any = "",
    exam_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the current transaction (the caller commits)."""
    entry = AuditLog(
        actor_id=principal.id if principal else None,
        actor_roles=",".join(sorted(principal.roles)) if principal else "system",
        action=action,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else "",
        exam_id=exam_id,
        ip_address=principal.ip if principal else "",
        details=_clean(details or {}),
    )
    db.add(entry)
    return entry
