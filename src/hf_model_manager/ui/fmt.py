"""Formatting helpers shared by the UI."""
from __future__ import annotations

from datetime import datetime, timezone

from ..core.local_models import format_bytes, format_duration, format_speed


def format_count(value: float | int | None) -> str:
    if value is None:
        return "0"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return str(value)
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}".rstrip("0").rstrip(".") + "B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(int(n))


def format_date(iso: str | None) -> str:
    if not iso:
        return "—"
    text = str(iso).strip()
    try:
        cleaned = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return text[:10]


def format_timestamp(value: float | str | None) -> str:
    if not value:
        return "—"
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            return "—"
    return format_date(value)


__all__ = [
    "format_bytes", "format_count", "format_date", "format_duration",
    "format_speed", "format_timestamp",
]
