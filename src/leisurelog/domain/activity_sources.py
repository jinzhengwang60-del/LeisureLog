"""Ownership of half-open activity intervals for one desktop profile."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

ACTIVITYWATCH = "activitywatch"
WINDOWS = "windows"


class SourceUnavailable(Exception):
    """The source cannot return a complete, consistent batch."""


def _validate_key(key: str) -> str:
    if not isinstance(key, str) or not key or key.strip() != key:
        raise ValueError("Expected a stable source identifier")
    return key


def source_key(source) -> str:
    # Fetch-only legacy integrations historically used the ActivityWatch checkpoint.
    return _validate_key(getattr(source, "source_id", ACTIVITYWATCH))


@dataclass(frozen=True)
class SourcePeriod:
    source: str
    start: datetime | None
    end: datetime | None

    def restrict(self, record, start: datetime, end: datetime):
        """Keep the source's original ID on the first period, including old overrides."""
        event = record.event
        if event.source != self.source:
            raise SourceUnavailable("Activity source mismatch")
        if self.start is None and self.end is None:
            return record

        # Restrict even if the upstream API returns the original, unsliced event.
        left = max(event.start_time, start, self.start or start)
        right = min(event.end_time, end, self.end or end)
        if left >= right:
            return None
        identity = event.id
        if self.start:
            # Re-entering an adapter can return the very same upstream ID. Do not let
            # the repository merge those cropped slices across an inactive interval.
            key = self.start.astimezone(timezone.utc).isoformat()
            identity = str(uuid5(NAMESPACE_URL, f"leisurelog:{self.source}:{key}:{event.id}"))
        return replace(
            record,
            event=replace(event, id=identity, start_time=left, end_time=right),
            cropped=(
                (record.cropped[0] or left > event.start_time) and left != self.start,
                (record.cropped[1] or right < event.end_time) and right != self.end,
            ),
        )


@dataclass(frozen=True)
class SourceTimeline:
    """Ordered switches. A None source is a deliberate gap, never a fallback."""

    initial: str | None
    changes: tuple[tuple[datetime, str | None], ...] = ()

    def __post_init__(self):
        previous, active = None, self.initial
        if active is not None:
            _validate_key(active)
        for at, target in self.changes:
            if target is not None:
                _validate_key(target)
            if at.utcoffset() is None or (previous is not None and at <= previous):
                raise ValueError("Source switches require increasing, timezone-aware times")
            if target == active:
                raise ValueError("A switch must change the active source")
            previous, active = at, target

    def periods(self, source: str, start: datetime, end: datetime):
        left, active = None, self.initial
        for at, target in self.changes:
            if active == source and at > start and (left is None or left < end):
                yield SourcePeriod(source, left, at)
            if at >= end:
                return
            left, active = at, target
        if active == source:
            yield SourcePeriod(source, left, None)
