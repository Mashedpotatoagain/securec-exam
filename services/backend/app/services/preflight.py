"""Preflight evaluation.

The client reports what it could determine. The server adds the checks only it
can perform, then decides whether the student may enter. A status that could
not be verified is never reported as a pass.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.util import utcnow, version_tuple
from app.enums import CapabilityStatus, ExamStatus
from app.models import (
    Examination,
    ExaminationSession,
    PlatformCapability,
    PreflightException,
    WorkerHeartbeat,
)
from app.services.policy import CLIENT_CHECKS, MAX_CLOCK_SKEW_MS, SERVER_CHECKS

CS = CapabilityStatus

# key -> (title, what it means, how to fix it)
CHECK_INFO: dict[str, tuple[str, str, str]] = {
    "app_version": (
        "Application version",
        "The examination requires a minimum version of SecureC Exam.",
        "Install the current version provided by your institution, then run the checks again.",
    ),
    "authentication": (
        "Signed in",
        "You are signed in with your examination identity.",
        "Sign out and sign in again.",
    ),
    "eligibility": (
        "Eligibility",
        "Your account is on the roster for this examination.",
        "Ask an invigilator to confirm that you are on the roster.",
    ),
    "exam_availability": (
        "Examination availability",
        "The examination is open for entry.",
        "Wait for the examination to open, or ask an invigilator.",
    ),
    "existing_session": (
        "No other active session",
        "Your examination is not open on another device or application window.",
        "Close the application on the other device. If you cannot, ask an invigilator.",
    ),
    "autosave_service": (
        "Autosave service",
        "The server can store your work.",
        "Check your network connection and run the checks again.",
    ),
    "compiler_service": (
        "Compiler service",
        "A compile and run worker is available.",
        "You can still write and save code. Tell an invigilator that compiling is unavailable.",
    ),
    "operating_system": (
        "Operating system",
        "Your operating system version is supported.",
        "Use a supported operating system or the supervised laboratory option.",
    ),
    "server_connectivity": (
        "Server connection",
        "The application can reach the examination server.",
        "Connect to the examination network and run the checks again.",
    ),
    "clock_sync": (
        "Clock",
        "Your computer's clock is close to the server's. The server's clock is the one that counts.",
        "Set your date and time to automatic, then run the checks again.",
    ),
    "kiosk_mode": (
        "Examination window",
        "The application can open a full-screen examination window.",
        "Close other full-screen applications and run the checks again.",
    ),
    "focus_monitoring": (
        "Focus monitoring",
        "The application can tell when the examination window loses focus.",
        "Restart the application. If this persists, ask an invigilator.",
    ),
    "foreground_detection": (
        "Foreground application check",
        "The application can tell which application took focus, so that system dialogs are not "
        "mistaken for switching applications.",
        "No action needed. If this cannot be verified, focus changes are reviewed by an invigilator.",
    ),
    "paste_guard": (
        "Paste protection",
        "Pasting from outside the examination is blocked in the editor.",
        "Restart the application. If this persists, ask an invigilator.",
    ),
    "content_protection": (
        "Screen-capture protection",
        "The examination window is hidden from screen capture where the system supports it.",
        "No action needed.",
    ),
    "virtual_machine": (
        "Virtual machine",
        "The application does not appear to be running inside a virtual machine.",
        "Run the application directly on your laptop, not inside a virtual machine.",
    ),
    "remote_access": (
        "Remote access",
        "No remote-control session or remote-access tool is active.",
        "Close the listed remote-access applications and run the checks again.",
    ),
    "prohibited_apps": (
        "Prohibited applications",
        "No screen-sharing or screen-capture application on the prohibited list is running.",
        "Close the listed applications and run the checks again.",
    ),
    "display_configuration": (
        "Displays",
        "Only the permitted number of displays is connected.",
        "Disconnect additional displays. If you need one as an accommodation, ask an invigilator.",
    ),
    "recovery_storage": (
        "Local recovery storage",
        "The application can keep an encrypted local copy of your work.",
        "Free some disk space and check that your user profile is writable.",
    ),
    "disk_space": (
        "Free disk space",
        "There is enough free space for examination data.",
        "Free at least 200 MB of disk space.",
    ),
    "accessibility": (
        "Accessibility settings",
        "Accessibility settings required for this examination are available.",
        "Ask an invigilator about your approved accommodations.",
    ),
}

_UNVERIFIED = {CS.UNSUPPORTED, CS.UNABLE_TO_VERIFY, CS.PERMISSION_UNAVAILABLE}
_VIOLATION = {CS.POTENTIAL_VIOLATION, CS.CONFIRMED_CONDITION}


def live_worker_count(db: Session) -> int:
    """Workers that are alive and would be given jobs (see ``jobs.worker_refusal``)."""
    settings = get_settings()
    cutoff = utcnow() - timedelta(seconds=settings.worker_stale_seconds)
    stmt = (
        select(func.count())
        .select_from(WorkerHeartbeat)
        .where(WorkerHeartbeat.last_seen_at >= cutoff, WorkerHeartbeat.selftest_passed.is_(True))
    )
    if settings.is_production:
        # A worker without the isolating sandbox is never used in production.
        stmt = stmt.where(WorkerHeartbeat.sandbox == "isolate")
    return int(db.scalar(stmt) or 0)


def minimum_version(exam: Examination) -> str:
    return exam.min_client_version or get_settings().min_client_version


def _server_checks(db: Session, exam: Examination, session: ExaminationSession) -> dict[str, tuple[CS, str]]:
    results: dict[str, tuple[CS, str]] = {}
    required = minimum_version(exam)
    if version_tuple(session.app_version) >= version_tuple(required):
        results["app_version"] = (CS.SUPPORTED_ACTIVE, f"Version {session.app_version}")
    else:
        results["app_version"] = (
            CS.CONFIRMED_CONDITION,
            f"Version {session.app_version} is older than the required {required}",
        )
    results["authentication"] = (CS.SUPPORTED_ACTIVE, "")
    results["eligibility"] = (CS.SUPPORTED_ACTIVE, "")
    if exam.status in (ExamStatus.PUBLISHED.value, ExamStatus.ACTIVE.value, ExamStatus.PAUSED.value):
        results["exam_availability"] = (CS.SUPPORTED_ACTIVE, "")
    else:
        results["exam_availability"] = (CS.CONFIRMED_CONDITION, "The examination is not open")
    results["existing_session"] = (CS.SUPPORTED_ACTIVE, "")
    results["autosave_service"] = (CS.SUPPORTED_ACTIVE, "")
    workers = live_worker_count(db)
    if workers > 0:
        results["compiler_service"] = (CS.SUPPORTED_ACTIVE, f"{workers} worker(s) available")
    else:
        results["compiler_service"] = (CS.UNABLE_TO_VERIFY, "No compile worker is currently connected")
    return results


def _reinterpret(key: str, status: CS, detail: str, data: dict[str, Any], exam: Examination) -> tuple[CS, str]:
    """Re-derive a status from reported measurements where the server can."""
    policy = exam.policy
    if key == "display_configuration" and isinstance(data.get("display_count"), int):
        count = data["display_count"]
        allowed = policy.max_displays if policy else 1
        if count > allowed:
            return CS.POTENTIAL_VIOLATION, f"{count} displays connected; {allowed} permitted"
        return CS.SUPPORTED_ACTIVE, f"{count} display(s) connected"
    if key == "clock_sync" and isinstance(data.get("offset_ms"), (int, float)):
        offset = abs(float(data["offset_ms"]))
        if offset > MAX_CLOCK_SKEW_MS:
            return CS.POTENTIAL_VIOLATION, f"Clock differs from the server by {offset / 1000:.0f} s"
        return CS.SUPPORTED_ACTIVE, f"Clock differs from the server by {offset / 1000:.1f} s"
    return status, detail


def evaluate(
    db: Session,
    exam: Examination,
    session: ExaminationSession,
    reported: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate a preflight report and persist the outcome of each check."""
    policy = exam.policy
    mandatory = set(policy.mandatory_checks if policy else [])
    must_verify = set(policy.verified_checks if policy else [])
    waived = set(
        db.scalars(
            select(PreflightException.check_key).where(
                PreflightException.exam_id == exam.id, PreflightException.user_id == session.user_id
            )
        ).all()
    )

    statuses: dict[str, tuple[CS, str]] = {}
    by_key = {item["key"]: item for item in reported if item.get("key") in CLIENT_CHECKS}
    for key in CLIENT_CHECKS:
        item = by_key.get(key)
        if item is None:
            # A check the client did not report is unknown, not passed.
            statuses[key] = (CS.UNABLE_TO_VERIFY, "The application did not report this check")
            continue
        try:
            status = CS(item.get("status"))
        except ValueError:
            status = CS.UNABLE_TO_VERIFY
        statuses[key] = _reinterpret(
            key, status, str(item.get("detail") or "")[:500], item.get("data") or {}, exam
        )
    statuses.update(_server_checks(db, exam, session))

    now = utcnow()
    results: list[dict[str, Any]] = []
    blocked = False
    for key in (*SERVER_CHECKS, *CLIENT_CHECKS):
        status, detail = statuses[key]
        is_mandatory = key in mandatory
        if status == CS.SUPPORTED_ACTIVE:
            outcome = "PASS"
        elif status in _VIOLATION:
            outcome = "FAIL" if is_mandatory else "WARN"
        elif is_mandatory and key in must_verify:
            outcome = "FAIL"
        else:
            outcome = "UNVERIFIED"
        is_waived = outcome == "FAIL" and key in waived
        if is_waived:
            outcome = "WAIVED"
        if outcome == "FAIL":
            blocked = True
        title, explanation, remediation = CHECK_INFO[key]
        results.append(
            {
                "key": key,
                "title": title,
                "explanation": explanation,
                "remediation": remediation if outcome in ("FAIL", "WARN", "UNVERIFIED") else "",
                "status": status.value,
                "outcome": outcome,
                "mandatory": is_mandatory,
                "detail": detail,
                "source": "server" if key in SERVER_CHECKS else "client",
            }
        )
        db.add(
            PlatformCapability(
                session_id=session.id,
                phase="PREFLIGHT",
                check_key=key,
                status=status.value,
                mandatory=is_mandatory,
                passed=outcome in ("PASS", "WAIVED"),
                waived=is_waived,
                detail=detail,
                reported_at=now,
            )
        )
    return {"passed": not blocked, "checks": results, "evaluated_at": now}
