"""Examination policy: presets, limits and the enforcement decision.

The decision function is deliberately small and pure so it can be reasoned
about and tested exhaustively. Its central rule: automatic finalisation needs a
CONFIRMED condition. Anything less certain is downgraded to suspension pending
human review, whatever the policy says.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.enums import Confidence, EnforcementAction, EventCategory, Severity
from app.models import ExaminationPolicy

DEFAULT_LIMITS: dict[str, int] = {
    "compile_timeout_ms": 10_000,
    "compile_memory_kb": 512 * 1024,
    "cpu_time_ms": 2_000,
    "wall_time_ms": 5_000,
    "memory_kb": 128 * 1024,
    "max_source_bytes": 100 * 1024,
    "max_stdin_bytes": 64 * 1024,
    "max_output_bytes": 64 * 1024,
    "max_processes": 16,
    "max_file_kb": 4 * 1024,
}

# Hard ceilings an instructor cannot exceed, protecting the workers.
LIMIT_CEILINGS: dict[str, int] = {
    "compile_timeout_ms": 30_000,
    "compile_memory_kb": 1024 * 1024,
    "cpu_time_ms": 10_000,
    "wall_time_ms": 20_000,
    "memory_kb": 512 * 1024,
    "max_source_bytes": 256 * 1024,
    "max_stdin_bytes": 256 * 1024,
    "max_output_bytes": 256 * 1024,
    "max_processes": 64,
    "max_file_kb": 16 * 1024,
}

ALLOWED_STANDARDS = ("c99", "c11", "c17")

DEFAULT_SEVERITY: dict[str, Severity] = {
    EventCategory.EXAM_FOCUS_LOST: Severity.MEDIUM,
    EventCategory.EXAM_FOCUS_RESTORED: Severity.INFORMATIONAL,
    EventCategory.APPLICATION_SWITCH_CONFIRMED: Severity.HIGH,
    EventCategory.EXTERNAL_PASTE_BLOCKED: Severity.MEDIUM,
    EventCategory.UNUSUAL_CODE_INSERTION: Severity.LOW,
    EventCategory.REMOTE_ACCESS_INDICATOR: Severity.HIGH,
    EventCategory.VIRTUALIZATION_INDICATOR: Severity.HIGH,
    EventCategory.PROHIBITED_APPLICATION_INDICATOR: Severity.MEDIUM,
    EventCategory.DISPLAY_CONFIGURATION_CHANGED: Severity.MEDIUM,
    EventCategory.SCREEN_LOCKED: Severity.LOW,
    EventCategory.SYSTEM_SLEEP: Severity.LOW,
    EventCategory.SYSTEM_RESUME: Severity.INFORMATIONAL,
    EventCategory.HEARTBEAT_MISSING: Severity.LOW,
    EventCategory.NETWORK_DISCONNECTED: Severity.LOW,
    EventCategory.NETWORK_RESTORED: Severity.INFORMATIONAL,
    EventCategory.APPLICATION_CRASHED: Severity.LOW,
    EventCategory.SESSION_RECOVERY_REQUESTED: Severity.LOW,
    EventCategory.DUPLICATE_SESSION_ATTEMPT: Severity.HIGH,
    EventCategory.UNAUTHORIZED_API_REQUEST: Severity.MEDIUM,
    EventCategory.CLIENT_VERSION_REJECTED: Severity.LOW,
    EventCategory.CLOCK_SKEW_DETECTED: Severity.LOW,
    EventCategory.OFFLINE_REVISIONS_SYNCED: Severity.LOW,
    EventCategory.EMERGENCY_EXIT: Severity.MEDIUM,
    EventCategory.SESSION_SUSPENDED: Severity.MEDIUM,
    EventCategory.EXAM_AUTO_FINALIZED: Severity.HIGH,
}

M = EnforcementAction.MONITOR_ONLY
WC = EnforcementAction.WARN_CONTINUE
WS = EnforcementAction.WARN_SUSPEND
SP = EnforcementAction.SUSPEND_PENDING_REVIEW
AF = EnforcementAction.AUTO_FINALIZE

# Categories whose response an instructor may configure.
CONFIGURABLE_CATEGORIES: tuple[EventCategory, ...] = (
    EventCategory.EXAM_FOCUS_LOST,
    EventCategory.APPLICATION_SWITCH_CONFIRMED,
    EventCategory.EXTERNAL_PASTE_BLOCKED,
    EventCategory.UNUSUAL_CODE_INSERTION,
    EventCategory.REMOTE_ACCESS_INDICATOR,
    EventCategory.VIRTUALIZATION_INDICATOR,
    EventCategory.PROHIBITED_APPLICATION_INDICATOR,
    EventCategory.DISPLAY_CONFIGURATION_CHANGED,
    EventCategory.SCREEN_LOCKED,
    EventCategory.SYSTEM_SLEEP,
)

# Advisory indicators can never suspend or finalise on their own.
ADVISORY_ONLY = frozenset(
    {
        EventCategory.UNUSUAL_CODE_INSERTION,
        EventCategory.HEARTBEAT_MISSING,
        EventCategory.NETWORK_DISCONNECTED,
        EventCategory.NETWORK_RESTORED,
        EventCategory.CLOCK_SKEW_DETECTED,
        EventCategory.OFFLINE_REVISIONS_SYNCED,
        EventCategory.EXAM_FOCUS_RESTORED,
        EventCategory.SYSTEM_RESUME,
        EventCategory.APPLICATION_CRASHED,
    }
)

PRESETS: dict[str, dict[EventCategory, EnforcementAction]] = {
    "MONITOR": dict.fromkeys(CONFIGURABLE_CATEGORIES, M),
    "STANDARD": {
        EventCategory.EXAM_FOCUS_LOST: WC,
        EventCategory.APPLICATION_SWITCH_CONFIRMED: WS,
        EventCategory.EXTERNAL_PASTE_BLOCKED: WC,
        EventCategory.UNUSUAL_CODE_INSERTION: M,
        EventCategory.REMOTE_ACCESS_INDICATOR: SP,
        EventCategory.VIRTUALIZATION_INDICATOR: SP,
        EventCategory.PROHIBITED_APPLICATION_INDICATOR: WS,
        EventCategory.DISPLAY_CONFIGURATION_CHANGED: WC,
        EventCategory.SCREEN_LOCKED: M,
        EventCategory.SYSTEM_SLEEP: M,
    },
    "STRICT": {
        EventCategory.EXAM_FOCUS_LOST: SP,
        EventCategory.APPLICATION_SWITCH_CONFIRMED: AF,
        EventCategory.EXTERNAL_PASTE_BLOCKED: WS,
        EventCategory.UNUSUAL_CODE_INSERTION: M,
        EventCategory.REMOTE_ACCESS_INDICATOR: SP,
        EventCategory.VIRTUALIZATION_INDICATOR: SP,
        EventCategory.PROHIBITED_APPLICATION_INDICATOR: SP,
        EventCategory.DISPLAY_CONFIGURATION_CHANGED: SP,
        EventCategory.SCREEN_LOCKED: SP,
        EventCategory.SYSTEM_SLEEP: SP,
    },
}

# Preflight checks. Client-side keys are reported by the desktop application;
# server-side keys are computed here and cannot be influenced by the client.
CLIENT_CHECKS: tuple[str, ...] = (
    "operating_system",
    "server_connectivity",
    "clock_sync",
    "kiosk_mode",
    "focus_monitoring",
    "foreground_detection",
    "paste_guard",
    "content_protection",
    "virtual_machine",
    "remote_access",
    "prohibited_apps",
    "display_configuration",
    "recovery_storage",
    "disk_space",
    "accessibility",
)
SERVER_CHECKS: tuple[str, ...] = (
    "app_version",
    "authentication",
    "eligibility",
    "exam_availability",
    "existing_session",
    "autosave_service",
    "compiler_service",
)

DEFAULT_MANDATORY_CHECKS: list[str] = [
    "app_version",
    "authentication",
    "eligibility",
    "exam_availability",
    "existing_session",
    "autosave_service",
    "operating_system",
    "server_connectivity",
    "clock_sync",
    "kiosk_mode",
    "focus_monitoring",
    "paste_guard",
    "virtual_machine",
    "remote_access",
    "prohibited_apps",
    "display_configuration",
    "recovery_storage",
]

# Of the mandatory checks, these must be positively verified. The others block
# only on a detected violation, because some platforms cannot verify them.
DEFAULT_VERIFIED_CHECKS: list[str] = [
    "app_version",
    "authentication",
    "eligibility",
    "exam_availability",
    "existing_session",
    "autosave_service",
    "operating_system",
    "server_connectivity",
    "clock_sync",
    "kiosk_mode",
    "focus_monitoring",
    "paste_guard",
    "recovery_storage",
]

DEFAULT_PROHIBITED_CATEGORIES: list[str] = ["remote_access", "screen_sharing", "screen_capture"]

MAX_CLOCK_SKEW_MS = 120_000


def build_default_policy(preset: str = "STANDARD") -> ExaminationPolicy:
    preset = preset if preset in PRESETS else "STANDARD"
    return ExaminationPolicy(
        preset=preset,
        enforcement={k.value: v.value for k, v in PRESETS[preset].items()},
        warn_limit=2,
        mandatory_checks=list(DEFAULT_MANDATORY_CHECKS),
        verified_checks=list(DEFAULT_VERIFIED_CHECKS),
        prohibited_categories=list(DEFAULT_PROHIBITED_CATEGORIES),
        limits=dict(DEFAULT_LIMITS),
        accessibility={},
    )


def effective_limits(policy: ExaminationPolicy | None, override: dict[str, int] | None = None) -> dict[str, int]:
    limits = dict(DEFAULT_LIMITS)
    for source in ((policy.limits if policy else None), override):
        if not source:
            continue
        for key, value in source.items():
            if key in DEFAULT_LIMITS and isinstance(value, int) and value > 0:
                limits[key] = min(value, LIMIT_CEILINGS[key])
    return limits


def validate_limits(limits: dict[str, int]) -> list[str]:
    problems = []
    for key, value in limits.items():
        if key not in DEFAULT_LIMITS:
            problems.append(f"Unknown limit '{key}'")
        elif not isinstance(value, int) or value <= 0:
            problems.append(f"Limit '{key}' must be a positive integer")
        elif value > LIMIT_CEILINGS[key]:
            problems.append(f"Limit '{key}' exceeds the maximum of {LIMIT_CEILINGS[key]}")
    return problems


def validate_enforcement(enforcement: dict[str, str]) -> list[str]:
    problems = []
    configurable = {c.value for c in CONFIGURABLE_CATEGORIES}
    actions = {a.value for a in (M, WC, WS, SP, AF)}
    for category, action in enforcement.items():
        if category not in configurable:
            problems.append(f"'{category}' is not a configurable category")
        elif action not in actions:
            problems.append(f"'{action}' is not a valid action for {category}")
        elif category in {c.value for c in ADVISORY_ONLY} and action != M.value:
            problems.append(f"'{category}' is advisory and can only be MONITOR_ONLY")
    return problems


@dataclass(frozen=True)
class Decision:
    policy_action: EnforcementAction
    applied_action: EnforcementAction
    note: str = ""

    @property
    def warns(self) -> bool:
        return self.applied_action in (WC, WS)

    @property
    def suspends(self) -> bool:
        return self.applied_action == SP

    @property
    def finalizes(self) -> bool:
        return self.applied_action == AF


def decide(
    enforcement: dict[str, str],
    category: EventCategory,
    confidence: Confidence,
    prior_warnings: int,
    warn_limit: int,
) -> Decision:
    """Map an event to the action to apply.

    ``prior_warnings`` is the number of warnings already issued to this session
    for this category.
    """
    if category in ADVISORY_ONLY:
        return Decision(M, M, "advisory indicator")

    configured = enforcement.get(category.value)
    if configured is None:
        return Decision(M, M, "no policy for category")
    policy_action = EnforcementAction(configured)

    if policy_action == AF:
        if confidence == Confidence.CONFIRMED:
            return Decision(AF, AF)
        return Decision(AF, SP, "not confirmed: suspended for review instead of finalised")

    if policy_action == SP:
        if confidence == Confidence.LOW:
            return Decision(SP, WC, "low confidence: warning instead of suspension")
        return Decision(SP, SP)

    if policy_action == WS:
        if prior_warnings >= warn_limit and confidence != Confidence.LOW:
            return Decision(WS, SP, "warning limit reached")
        return Decision(WS, WS)

    return Decision(policy_action, policy_action)
