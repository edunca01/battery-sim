"""Time: every interval is UTC, half-open and carries its own length."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

_HOUR = timedelta(hours=1)
_ZERO = timedelta(0)


def require_utc(t: datetime, what: str) -> None:
    """Local time is refused outright, so a daylight-saving day needs no special case."""
    if t.utcoffset() != _ZERO:
        raise ValueError(f"{what} must be timezone-aware UTC, got {t!r}")


@dataclass(frozen=True, slots=True)
class Interval:
    """The half-open interval [start, start + length)."""

    start: datetime
    length: timedelta

    def __post_init__(self) -> None:
        require_utc(self.start, "an interval's start")
        if self.length <= _ZERO:
            raise ValueError(f"an interval's length must be positive, got {self.length!r}")

    @property
    def end(self) -> datetime:
        return self.start + self.length

    @property
    def hours(self) -> float:
        return self.length / _HOUR

    @staticmethod
    def sequence(start: datetime, length: timedelta, count: int) -> Iterator[Interval]:
        """`count` consecutive intervals of one length, the first at `start`."""
        for i in range(count):
            yield Interval(start + i * length, length)
