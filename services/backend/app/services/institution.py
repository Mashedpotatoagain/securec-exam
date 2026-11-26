"""Institution settings an administrator changes at run time.

Stored values override the server's configured defaults. Everything that
depends on one of these settings reads it through this module, so a change in
the portal takes effect without a restart.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import InstitutionSetting

# key -> (built-in default, description). ``None`` means "use the server's configured value".
SETTING_DEFAULTS: dict[str, tuple[Any, str]] = {
    "institution_name": (None, "Name shown in the student application and on receipts"),
    "support_contact": ("", "How students report technical issues during an examination. Shown in the student application"),
    "contest_procedure": ("", "How students contest an incident classification. Shown in the student application"),
    "submission_retention_days": (None, "Days to keep submissions after an examination ends, unless the examination sets its own"),
    "incident_retention_days": (None, "Days to keep monitoring and incident data after an examination ends, unless the examination sets its own"),
    "privacy_notice_url": ("", "Link to the institution's approved examination privacy notice. Shown in the student application"),
}


def stored(db: Session) -> dict[str, Any]:
    return {row.key: row.value for row in db.scalars(select(InstitutionSetting)).all()}


def effective(db: Session) -> dict[str, Any]:
    """Every setting with its effective value: the stored one, else the default."""
    env = get_settings()
    fallbacks = {
        "institution_name": env.institution_name,
        "submission_retention_days": env.default_submission_retention_days,
        "incident_retention_days": env.default_incident_retention_days,
    }
    saved = stored(db)
    return {
        key: saved[key] if key in saved else fallbacks.get(key, default)
        for key, (default, _description) in SETTING_DEFAULTS.items()
    }


def _positive_days(value: Any, fallback: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else fallback


def retention_days(db: Session) -> tuple[int, int]:
    """``(submission_days, incident_days)`` for examinations that do not set their own."""
    env = get_settings()
    values = effective(db)
    return (
        _positive_days(values["submission_retention_days"], env.default_submission_retention_days),
        _positive_days(values["incident_retention_days"], env.default_incident_retention_days),
    )


def public_info(db: Session) -> dict[str, str]:
    """What the student application shows before and during an examination."""
    values = effective(db)

    def text(key: str) -> str:
        value = values.get(key)
        return value.strip() if isinstance(value, str) else ""

    return {
        "institution": text("institution_name") or get_settings().institution_name,
        "support_contact": text("support_contact"),
        "contest_procedure": text("contest_procedure"),
        "privacy_notice_url": text("privacy_notice_url"),
    }
