"""Argon2id hashing for passwords and examination credentials."""

from __future__ import annotations

import threading
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

# A hash of a random value, verified when the account does not exist so that
# response time does not reveal whether an identifier is known.
_DUMMY: str | None = None


@lru_cache
def _hasher(time_cost: int, memory_kib: int) -> PasswordHasher:
    return PasswordHasher(time_cost=time_cost, memory_cost=memory_kib, parallelism=2)


def _current() -> PasswordHasher:
    settings = get_settings()
    return _hasher(settings.argon2_time_cost, settings.argon2_memory_kib)


# Each Argon2id computation holds `argon2_memory_kib` of memory (64 MiB by
# default). When a whole class signs in at once, unbounded concurrency would
# multiply that by the size of the thread pool. The gate bounds it; waiting
# sign-ins queue for a fraction of a second each.
_gate: threading.BoundedSemaphore | None = None
_gate_size = 0


def _hash_gate() -> threading.BoundedSemaphore:
    global _gate, _gate_size
    size = max(1, get_settings().argon2_max_concurrency)
    if _gate is None or size != _gate_size:
        _gate, _gate_size = threading.BoundedSemaphore(size), size
    return _gate


def hash_secret(secret: str) -> str:
    with _hash_gate():
        return _current().hash(secret)


def verify_secret(stored_hash: str | None, secret: str) -> bool:
    if not stored_hash:
        burn_time()
        return False
    try:
        with _hash_gate():
            return _current().verify(stored_hash, secret)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _current().check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


def burn_time() -> None:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_secret("securec-dummy-value")
    try:
        with _hash_gate():
            _current().verify(_DUMMY, "not-the-value")
    except VerificationError:
        pass


def validate_password_strength(password: str) -> str | None:
    """Return a problem description, or ``None`` when the password is acceptable."""
    if len(password) < 12:
        return "Password must be at least 12 characters long"
    if len(password) > 256:
        return "Password must be at most 256 characters long"
    classes = sum(
        [
            any(c.islower() for c in password),
            any(c.isupper() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        ]
    )
    if classes < 3:
        return "Password must mix at least three of: lower case, upper case, digits, symbols"
    return None
