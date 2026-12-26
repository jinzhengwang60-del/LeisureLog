"""Affected intervals, independent of storage or source implementations."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta


def context_neighborhood(sessions, changed_ids, gap_seconds):
    """Plan whole Sessions in start order for one source/device/stream.

    No edit can bridge a gap beyond the furthest end plus the merge tolerance.
    Inside such a component, overlapping Sessions may propagate a merge. Otherwise
    each immediate neighbour is sufficient: splitting an old Session can only
    shorten its trailing part, and its neighbour still ends at the same time.
    """
    gap = timedelta(seconds=gap_seconds)
    batches = []
    ordered, seeds = [], []
    furthest, overlaps = None, False

    def flush():
        if not seeds:
            return
        if overlaps:
            batches.append(set(ordered))
            return
        stop = -1
        for index in seeds:
            start = max(0, index - 1)
            if start > stop:
                batches.append(set())
            stop = index + 2
            batches[-1].update(ordered[start:stop])

    for session_id, start, end in sessions:
        if furthest is not None and start - furthest > gap:
            flush()
            ordered, seeds = [], []
            furthest, overlaps = None, False
        if session_id in changed_ids:
            seeds.append(len(ordered))
        ordered.append(session_id)
        overlaps |= furthest is not None and start < furthest
        furthest = max(furthest, end) if furthest is not None else end
    flush()
    return batches


@dataclass(frozen=True)
class ProcessingRange:
    source: str
    device: str
    stream: str | None
    start: datetime
    end: datetime


def coalesce(ranges: list[ProcessingRange], gap_seconds: float = 0) -> list[ProcessingRange]:
    result: list[ProcessingRange] = []
    gap = timedelta(seconds=gap_seconds)
    for value in sorted(ranges, key=lambda r: (r.source, r.device, r.stream or "", r.start)):
        if result:
            last = result[-1]
            if (last.source, last.device, last.stream) == (
                value.source,
                value.device,
                value.stream,
            ) and value.start <= last.end + gap:
                result[-1] = replace(last, end=max(last.end, value.end))
                continue
        result.append(value)
    return result
