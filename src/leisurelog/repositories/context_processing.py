"""Bounded persistence for context-only edits; no source ingestion or classification."""

from dataclasses import asdict

from sqlalchemy import DateTime, delete, select, type_coerce, update

from leisurelog.domain.processing import context_neighborhood
from leisurelog.repositories.models import (
    DailyActivityRow,
    ResolvedEventRow,
    SessionEventRow,
    SessionRow,
)


def chunks(values):
    values = sorted(values)
    for start in range(0, len(values), 500):
        yield values[start : start + 500]


class SQLiteContextProcessing:
    def __init__(self, db):
        self.db = db

    def events(self, window_ids):
        for batch in chunks(window_ids):
            yield from self.db.scalars(
                select(ResolvedEventRow).where(ResolvedEventRow.window_event_id.in_(batch))
            )

    def save_contexts(self, events):
        values = [{"id": event.id, "context": asdict(event.context)} for event in events]
        if values:
            self.db.execute(update(ResolvedEventRow), values)
            self.db.flush()

    def session_groups(self, changed_ids, gap_seconds):
        row = SessionRow
        seeds = {}
        for batch in chunks(changed_ids):
            query = (
                select(row.source, row.device, row.stream, row.id)
                .join(SessionEventRow, row.id == SessionEventRow.session_id)
                .where(SessionEventRow.event_id.in_(batch))
            )
            for source, device, stream, key in self.db.execute(query):
                seeds.setdefault((source, device, stream), set()).add(key)

        result = []
        for (source, device, stream), ids in seeds.items():
            # Compare stored UTC times directly. Only the edited Sessions need
            # the event membership join; other payloads stay unloaded.
            sessions = self.db.execute(
                select(
                    row.id,
                    type_coerce(row.start_time, DateTime),
                    type_coerce(row.end_time, DateTime),
                )
                .where(row.source == source, row.device == device, row.stream == stream)
                .order_by(row.start_time)
            )
            result.extend(context_neighborhood(sessions, ids, gap_seconds))
        return result

    def session_events(self, session_ids):
        for batch in chunks(session_ids):
            yield from self.db.execute(
                select(SessionEventRow.session_id, ResolvedEventRow)
                .join(SessionEventRow, ResolvedEventRow.id == SessionEventRow.event_id)
                .where(SessionEventRow.session_id.in_(batch))
            )

    def replace_sessions(self, sessions, old_ids, daily):
        # Exact IDs avoid touching other interleaved/overlapping Sessions.
        for batch in chunks(old_ids):
            for table in (DailyActivityRow, SessionEventRow):
                self.db.execute(delete(table).where(table.session_id.in_(batch)))
            self.db.execute(delete(SessionRow).where(SessionRow.id.in_(batch)))
        values = [asdict(session) for session in sessions]
        links = [
            SessionEventRow(session_id=value["id"], event_id=event_id)
            for value in values
            for event_id in value.pop("event_ids")
        ]
        self.db.add_all(SessionRow(**value) for value in values)
        self.db.flush()
        self.db.add_all(links)
        self.db.add_all(DailyActivityRow(**asdict(record)) for record in daily)
        self.db.flush()
