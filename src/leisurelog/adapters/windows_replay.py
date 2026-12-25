"""Convert a live or replayed Windows batch to the shared activity feed."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from leisurelog.domain.activity_sources import WINDOWS
from leisurelog.domain.models import ActivityEvent, IdleEvent, IdleSourceRecord, SourceRecord
from leisurelog.domain.window_sampling import IdlePolicy, Span, WindowSample, sample_batch


class WindowsReplay:
    source_id = WINDOWS

    def __init__(
        self,
        device: str,
        samples: Iterable[WindowSample | None],
        *,
        idle_after: float = 300,
        max_gap: float = 6,
        idle_policy: IdlePolicy = "grace",
        pending: Span | None = None,
        final: bool = True,
    ):
        if not device or device == "unknown":
            raise ValueError("Expected a device identifier")
        windows, idle, self.pending = sample_batch(
            samples,
            idle_after=idle_after,
            max_gap=max_gap,
            idle_policy=idle_policy,
            pending=pending,
            final=final,
        )
        self.records: list[SourceRecord | IdleSourceRecord] = []
        for stream, spans in (("foreground", windows), ("idle", idle)):
            for span in spans:
                identity = f"leisurelog:{WINDOWS}:{device}:{stream}:{span.start.isoformat()}"
                key = str(uuid5(NAMESPACE_URL, identity))
                fields = (key, WINDOWS, stream, device, span.start, span.end, span.value)
                payload = {
                    "start": span.start.isoformat(),
                    "end": span.end.isoformat(),
                    "value": span.value,
                }
                if stream == "foreground":
                    record = SourceRecord(ActivityEvent(*fields), key, payload, {})
                else:
                    record = IdleSourceRecord(IdleEvent(*fields), key, payload, {})
                self.records.append(record)

    def fetch(self, start: datetime, end: datetime, buckets: list[str] | None):
        if buckets is not None:
            raise ValueError("Windows replay does not use ActivityWatch buckets")
        result = []
        for record in self.records:
            event = record.event
            left, right = max(start, event.start_time), min(end, event.end_time)
            if left < right:
                result.append(
                    replace(
                        record,
                        event=replace(event, start_time=left, end_time=right),
                        cropped=(left > event.start_time, right < event.end_time),
                    )
                )
        return result
