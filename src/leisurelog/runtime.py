"""Composition of the scheduled use case with persistence and configuration."""

from datetime import datetime, timedelta, timezone
from time import perf_counter

from sqlalchemy import text

from leisurelog.repositories.models import SyncCheckpointRow
from leisurelog.repositories.sqlite import SQLiteRepository
from leisurelog.services.activity_import import ActivityFeed
from leisurelog.services.processing import ProcessingService


def commit_activity_batch(sessions, pipeline, settings, source_id, end, records):
    """Commit normalized records, derived rows and the source cursor atomically."""
    with sessions() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        svc = ProcessingService(SQLiteRepository(db), pipeline, settings.session_gap_seconds)
        result = svc.ingest(records)
        cursor = db.get(SyncCheckpointRow, source_id)
        if cursor is None:
            db.add(SyncCheckpointRow(source=source_id, last_success_end=end))
        else:
            cursor.last_success_end = max(cursor.last_success_end, end)
        db.commit()
        return result, svc.last_work


class AutomaticSync:
    def __init__(self, sessions, source, pipeline, settings, before_sync=None, *, timeline=None):
        self.sessions = sessions
        self.feed = ActivityFeed(source, timeline)
        self.pipeline, self.settings = pipeline, settings
        self.before_sync = before_sync

    def __call__(self, stop_event):
        began = perf_counter()
        totals = {"fetched": 0, "changed": 0, "windows": 0}
        work = {"processed_windows": 0, "incremental_runs": 0, "full_runs": 0, "unchanged_runs": 0}

        # Optional metadata must never prevent the next core activity window.
        catalog_result = None
        if self.before_sync is not None and not stop_event.is_set():
            try:
                metadata = self.before_sync()
                catalog_result = {"status": "ok", "changed": bool(metadata.get("changed"))}
                if metadata.get("processing"):
                    work["processed_windows"] += metadata["processing"]["processed_windows"]
                    work[metadata["processing"]["mode"] + "_runs"] += 1
            except Exception:
                # Failure details belong to the plugin status, never private exception text.
                catalog_result = {"status": "unavailable"}
        end = datetime.now(timezone.utc)
        with self.sessions() as db:
            cursor = db.get(SyncCheckpointRow, self.feed.source_id)
            start = (
                cursor.last_success_end - timedelta(seconds=self.settings.auto_sync_overlap_seconds)
                if cursor
                else end - timedelta(hours=self.settings.auto_sync_initial_hours)
            )
        for period, left, window_end in self.feed.windows(start, end, batch=timedelta(days=1)):
            if stop_event.is_set():
                break
            # Fetch before taking the SQLite writer lock. Other API writes remain responsive.
            records = self.feed.read(period, left, window_end)
            if stop_event.is_set():
                break
            result, processed = commit_activity_batch(
                self.sessions,
                self.pipeline,
                self.settings,
                self.feed.source_id,
                window_end,
                records,
            )
            work["processed_windows"] += processed["processed_windows"]
            work[processed["mode"] + "_runs"] += 1
            totals.update(events=result["events"], sessions=result["sessions"])
            totals["fetched"] += len(records)
            totals["changed"] += result["changed"]
            totals["windows"] += 1
        return {
            **totals,
            "processing": work,
            "duration_seconds": round(perf_counter() - began, 4),
            **({"catalog": catalog_result} if catalog_result is not None else {}),
        }
