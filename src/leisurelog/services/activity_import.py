"""Apply identical source boundaries to scheduled and on-demand imports."""

from datetime import datetime, timedelta

from leisurelog.domain.activity_sources import SourcePeriod, SourceTimeline, source_key
from leisurelog.domain.ports import ActivitySource


class ActivityFeed:
    def __init__(self, source: ActivitySource, timeline: SourceTimeline | None = None):
        self.source = source
        self.source_id = source_key(source)
        # Legacy fetch-only providers may use an independent event namespace.
        # This compatibility path never applies to a configured switch history.
        self.legacy = timeline is None and not hasattr(source, "source_id")
        self.timeline = timeline or SourceTimeline(self.source_id)

    def windows(self, start: datetime, end: datetime, *, batch: timedelta | None = None):
        """Skip inactive intervals entirely, including upstream network requests."""
        if batch is not None and batch <= timedelta(0):
            raise ValueError("Batch length must be positive")
        for period in self.timeline.periods(self.source_id, start, end):
            left = max(start, period.start) if period.start else start
            limit = min(end, period.end) if period.end else end
            while left < limit:
                right = min(left + batch, limit) if batch else limit
                yield period, left, right
                left = right

    def read(self, period: SourcePeriod, start: datetime, end: datetime, buckets=None):
        records = self.source.fetch(start, end, buckets)
        if self.legacy:
            return records
        return [
            item for record in records if (item := period.restrict(record, start, end)) is not None
        ]

    def fetch(self, start, end, buckets):
        return [
            record
            for period, left, right in self.windows(start, end)
            for record in self.read(period, left, right, buckets)
        ]
