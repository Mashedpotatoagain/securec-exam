"""Small shared helpers: time, identifiers, envelopes, hashing."""

from __future__ import annotations

import hashlib
import re
import secrets
import zlib
from datetime import UTC, datetime
from typing import Any

# Unambiguous alphabet: no 0/O, 1/I/L.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso(value: datetime | None) -> str | None:
    value = as_utc(value)
    return value.isoformat().replace("+00:00", "Z") if value else None


def random_code(length: int = 8, group: int = 0) -> str:
    """Human-typable random code. ``group`` inserts a dash every N characters."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))
    if group:
        return "-".join(raw[i : i + group] for i in range(0, len(raw), group))
    return raw


def normalise_code(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def compress_text(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"), level=6)


def decompress_text(blob: bytes | None) -> str:
    if not blob:
        return ""
    return zlib.decompress(blob).decode("utf-8")


def ok(data: Any = None, **meta: Any) -> dict[str, Any]:
    """Standard success envelope."""
    body: dict[str, Any] = {"data": data}
    if meta:
        body["meta"] = meta
    return body


def page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {"page": page, "page_size": page_size, "total": total}


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(value: str, fallback: str = "item", max_length: int = 80) -> str:
    """Reduce arbitrary text to a single safe path component.

    Removes separators, control characters and leading dots so the result can
    never traverse out of an export directory.
    """
    cleaned = _SAFE_NAME.sub("_", value.strip()).strip("._")
    cleaned = cleaned[:max_length]
    return cleaned or fallback


def version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in re.split(r"[.+-]", value.strip()):
        if piece.isdigit():
            parts.append(int(piece))
        else:
            break
    return tuple(parts) or (0,)
