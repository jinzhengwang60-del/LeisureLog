"""Convert observations into confirmed time spans. No OS calls or wall clock reads."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

IdlePolicy = Literal["grace", "retroactive"]


@dataclass(frozen=True)
class WindowSample:
    at: datetime
    monotonic_seconds: float
    app: str
    idle_seconds: float

    def __post_init__(self):
        if self.at.utcoffset() is None or not math.isfinite(self.monotonic_seconds):
            raise ValueError("Expected a timezone-aware timestamp and a monotonic reading")
        if not math.isfinite(self.idle_seconds) or self.idle_seconds < 0:
            raise ValueError("Invalid idle time")
        if not self.app.strip() or any(c in self.app for c in "/\\:\x00"):
            raise ValueError("Expected an application name without a path")


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime
    value: str


def _append(spans: list[Span], start: datetime, end: datetime, value: str):
    if end <= start:
        return
    if spans and spans[-1].end == start and spans[-1].value == value:
        start = spans.pop().start
    spans.append(Span(start, end, value))


def sample_intervals(
    samples: Iterable[WindowSample | None],
    *,
    idle_after: float = 300,
    max_gap: float = 6,
    idle_policy: IdlePolicy = "grace",
) -> tuple[list[Span], list[Span]]:
    windows, idle, _ = sample_batch(
        samples, idle_after=idle_after, max_gap=max_gap, idle_policy=idle_policy
    )
    return windows, idle


def sample_batch(
    samples: Iterable[WindowSample | None],
    *,
    idle_after: float,
    max_gap: float,
    idle_policy: IdlePolicy,
    pending: Span | None = None,
    final: bool = True,
) -> tuple[list[Span], list[Span], Span | None]:
    """A None observation breaks continuity (pause, lock, or failed read).

    An app owns time up to the next reliable observation, never beyond the last
    one. A delayed poll or clock jump cannot extend an earlier window.
    """
    if not all(math.isfinite(v) and v > 0 for v in (idle_after, max_gap)):
        raise ValueError("Sampling intervals must be positive and finite")
    if idle_policy not in {"grace", "retroactive"}:
        raise ValueError("Invalid idle policy")
    windows: list[Span] = []
    idle: list[Span] = []

    def settle():
        nonlocal pending
        if pending is not None:
            _append(idle, pending.start, pending.end, "not-afk")
            pending = None

    previous = None
    latest = None
    for sample in samples:
        if sample is None:
            settle()
            previous = None
            continue
        end = sample.at.astimezone(timezone.utc)
        if latest is not None and end < latest:
            # Never replay time already observed after a backward wall clock jump.
            settle()
            previous = None
            continue
        latest = end
        prior, previous = previous, sample
        if prior is None:
            continue
        start = prior.at.astimezone(timezone.utc)
        wall = (end - start).total_seconds()
        elapsed = sample.monotonic_seconds - prior.monotonic_seconds
        if not (0 < wall <= max_gap and 0 < elapsed <= max_gap and abs(wall - elapsed) <= 1):
            settle()
            continue
        _append(windows, start, end, prior.app)

        # A reset tells us when the latest input occurred, without knowing its content.
        # Split at the threshold itself, not at the nearest polling tick.
        reset = end - timedelta(seconds=sample.idle_seconds) if sample.idle_seconds < wall else end
        if idle_policy == "retroactive":
            # Only defer the undecided input status. Foreground observations are
            # saved immediately, and no earlier activity record is overwritten.
            if pending and pending.end != start:
                settle()
            left = pending.start if pending else start
            reached = prior.idle_seconds + (reset - start).total_seconds() >= idle_after
            if reached or (reset == end and sample.idle_seconds >= idle_after):
                _append(idle, left, reset, "afk")
                pending = None
            else:
                pending = Span(left, reset, "not-afk")
            if sample.idle_seconds < wall:
                settle()
                if sample.idle_seconds >= idle_after:
                    _append(idle, reset, end, "afk")
                elif reset < end:
                    pending = Span(reset, end, "not-afk")
            continue
        until_idle = min(wall, max(0, idle_after - prior.idle_seconds))
        threshold = min(reset, start + timedelta(seconds=until_idle))
        _append(idle, start, threshold, "not-afk")
        _append(idle, threshold, reset, "afk")
        if reset < end:
            threshold = reset + timedelta(seconds=min(idle_after, sample.idle_seconds))
            _append(idle, reset, threshold, "not-afk")
            _append(idle, threshold, end, "afk")
    if final:
        settle()
    return windows, idle, pending
