from dataclasses import replace
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from leisurelog.adapters.windows_replay import WindowsReplay
from leisurelog.config import Settings
from leisurelog.domain.activity_sources import (
    ACTIVITYWATCH,
    WINDOWS,
    SourceTimeline,
    SourceUnavailable,
)
from leisurelog.domain.browser import BrowserEvent, BrowserSourceRecord
from leisurelog.domain.models import ActivityEvent, IdleEvent, IdleSourceRecord, SourceRecord
from leisurelog.domain.window_sampling import WindowSample
from leisurelog.main import create_app
from leisurelog.repositories.database import make_engine
from leisurelog.repositories.models import Base, RawEventRow, SyncCheckpointRow
from leisurelog.runtime import AutomaticSync
from leisurelog.services.activity_import import ActivityFeed

SWITCH = datetime(2026, 12, 24, 10, tzinfo=timezone(timedelta(hours=8)))
START = SWITCH - timedelta(minutes=10)
END = SWITCH + timedelta(minutes=15)
WINDOW = {"start": START.isoformat(), "end": END.isoformat()}
TIMELINE = SourceTimeline(ACTIVITYWATCH, ((SWITCH, WINDOWS),))


class Watcher:
    """Return the whole upstream event even for a partial request."""

    source_id = ACTIVITYWATCH

    def __init__(self, end=SWITCH + timedelta(minutes=5)):
        self.calls = []
        self.event = ActivityEvent("old", ACTIVITYWATCH, "window", "pc", START, end, "a.exe")

    def fetch(self, start, end, buckets):
        self.calls.append((start, end, buckets))
        return [SourceRecord(self.event, "1", {"app": self.event.app}, {})]


def replay():
    return WindowsReplay(
        "local-id",
        (WindowSample(SWITCH + timedelta(seconds=i), i, "b.exe", 0) for i in range(-300, 901, 2)),
    )


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr("leisurelog.runtime.datetime", SimpleNamespace(now=lambda tz: END))
    rules = tmp_path / "rules.yaml"
    rules.write_text("rules: []\n", encoding="utf-8")
    config = Settings(
        _env_file=None,
        database_url="sqlite:///" + (tmp_path / "test.db").as_posix(),
        rules_path=rules,
        auto_sync_enabled=False,
        auto_backup_days=0,
        playnite_export_path=tmp_path / "no-games.json",
        playnite_bindings_path=tmp_path / "no-bindings.yaml",
    )
    engine = make_engine(config.database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    return config


def checkpoint(state, key):
    with state.sessions() as db:
        row = db.get(SyncCheckpointRow, key)
        return row.last_success_end if row else None


def test_manual_and_automatic_share_cutover_and_keep_historical_override(settings):
    watcher = Watcher()
    with TestClient(create_app(settings, watcher, plugins=())) as client:
        assert client.post("/api/sync/activitywatch", json=WINDOW).json()["changed"] == 1
        event = client.get("/api/events").json()[0]
        response = client.put("/api/events/" + event["id"] + "/override", json={"category": "work"})
        assert response.status_code == 200

    app = create_app(settings, watcher, plugins=(), source_timeline=TIMELINE)
    with TestClient(app) as client:
        state = app.state
        assert client.post("/api/sync/activitywatch", json=WINDOW).json()["changed"] == 1
        assert watcher.calls[-1] == (START, SWITCH, None)
        assert checkpoint(state, ACTIVITYWATCH) is None
        assert state.scheduler.run(Event())["changed"] == 0
        assert checkpoint(state, ACTIVITYWATCH) == SWITCH
        assert checkpoint(state, WINDOWS) is None
        event_after = client.get("/api/events").json()[0]
        assert event_after["id"] == event["id"]
        assert event_after["classification"]["origin"] == "manual"
        assert event_after["classification"]["category"] == "work"
        assert client.get("/api/sessions").json()[0]["active_seconds"] == 600
        assert client.get("/api/sync/status").json()["source"] == ACTIVITYWATCH
        seen = len(watcher.calls)
        after = {**WINDOW, "start": SWITCH.isoformat()}
        assert client.post("/api/sync/activitywatch", json=after).json()["fetched"] == 0
        assert len(watcher.calls) == seen

    # The previous source's cursor is at 10:00. Even a later cursor must not
    # suppress the first native batch after a restart.
    native = create_app(settings, replay(), plugins=(), source_timeline=TIMELINE)
    with TestClient(native) as client:
        assert client.get("/api/sync/status").json()["source"] == WINDOWS
        assert client.post("/api/sync/activitywatch", json=WINDOW).status_code == 409
        assert client.get("/api/browser/status").status_code == 409
        assert client.get("/api/events").json() == [event_after]
        assert native.state.scheduler.run(Event())["changed"] == 2
        assert native.state.scheduler.run(Event())["changed"] == 0
        assert checkpoint(native.state, ACTIVITYWATCH) == SWITCH
        assert checkpoint(native.state, WINDOWS) == END
        assert client.post("/api/reprocess").status_code == 200
        sessions = client.get("/api/sessions").json()
        assert [(s["source"], s["active_seconds"]) for s in sessions] == [
            (ACTIVITYWATCH, 600),
            (WINDOWS, 900),
        ]
        with native.state.sessions() as db:
            assert db.scalar(select(func.count()).select_from(RawEventRow)) == 3


def test_return_to_same_source_splits_one_id_and_excludes_pause(settings):
    watcher = Watcher(END)
    resume = SWITCH + timedelta(minutes=10)
    timeline = SourceTimeline(
        ACTIVITYWATCH,
        ((SWITCH, WINDOWS), (SWITCH + timedelta(minutes=5), None), (resume, ACTIVITYWATCH)),
    )
    app = create_app(settings, watcher, plugins=(), source_timeline=timeline)
    with TestClient(app) as client:
        assert app.state.scheduler.run(Event())["changed"] == 2
        assert watcher.calls[-1] == (resume, END, None)
        assert client.post("/api/sync/activitywatch", json=WINDOW).json()["changed"] == 0
        events = client.get("/api/events").json()
        assert len(events) == 2 and events[0]["id"] != events[1]["id"]
        runner = AutomaticSync(
            app.state.sessions, replay(), app.state.pipeline, settings, timeline=timeline
        )
        assert runner(Event())["changed"] == 2
        assert checkpoint(app.state, WINDOWS) == SWITCH + timedelta(minutes=5)
        assert checkpoint(app.state, ACTIVITYWATCH) == END
        assert [s["active_seconds"] for s in client.get("/api/sessions").json()] == [600, 300, 300]


def test_failed_and_cancelled_batches_leave_both_cursors_untouched(settings):
    watcher = Watcher()
    app = create_app(settings, watcher, plugins=(), source_timeline=TIMELINE)
    with TestClient(app):
        state = app.state
        assert state.scheduler.run(Event())["changed"] == 1
        stop = Event()

        def abort(*args):
            stop.set()
            return replay().fetch(*args)

        def run(fetch):
            source = SimpleNamespace(source_id=WINDOWS, fetch=fetch)
            return AutomaticSync(
                state.sessions, source, state.pipeline, settings, timeline=TIMELINE
            )(stop)

        with pytest.raises(SourceUnavailable, match="mismatch"):
            run(watcher.fetch)
        assert run(abort)["windows"] == 0
        assert checkpoint(state, ACTIVITYWATCH) == SWITCH
        assert checkpoint(state, WINDOWS) is None
        with state.sessions() as db:
            assert db.scalar(select(func.count()).select_from(RawEventRow)) == 1


def test_browser_and_idle_share_foreground_limits_even_for_cropped_payloads():
    args = (ACTIVITYWATCH, "bucket", "pc", START, END)
    idle = IdleSourceRecord(IdleEvent("i", *args, "afk"), "1", {}, {})
    page = BrowserSourceRecord(BrowserEvent("b", *args, (), "tab", "https://test"), "2", {}, {})
    records = [replace(r, cropped=(True, True)) for r in (idle, page)]
    source = SimpleNamespace(source_id=ACTIVITYWATCH, fetch=lambda *args: records)
    result = ActivityFeed(source, TIMELINE).fetch(START, END, None)
    assert [r.event.id for r in result] == ["i", "b"]
    assert all(r.event.end_time == SWITCH and r.cropped == (True, False) for r in result)


def test_invalid_switches_and_source_keys_are_rejected():
    with pytest.raises(ValueError):
        SourceTimeline(ACTIVITYWATCH, ((SWITCH, WINDOWS), (SWITCH, ACTIVITYWATCH)))
    with pytest.raises(ValueError):
        SourceTimeline(ACTIVITYWATCH, ((SWITCH.replace(tzinfo=None), WINDOWS),))
    with pytest.raises(ValueError):
        SourceTimeline(ACTIVITYWATCH, ((SWITCH, ACTIVITYWATCH),))
    with pytest.raises(ValueError):
        ActivityFeed(SimpleNamespace(source_id=""))
    with pytest.raises(ValueError):
        SourceTimeline(None, ((SWITCH, " "),))


def test_replay_startup_never_constructs_an_activitywatch_client(settings, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected ActivityWatch connection")

    app = create_app(settings, replay(), plugins=(), source_timeline=TIMELINE)
    client = TestClient(app)
    monkeypatch.setattr("leisurelog.main.httpx.Client", unexpected)
    with client:
        assert client.get("/api/sync/status").json()["enabled"] is False
        assert client.get("/api/events").json() == []
        assert checkpoint(app.state, WINDOWS) is None


def test_partial_reads_never_bridge_inactive_periods_or_overrun_requested_window():
    resume = SWITCH + timedelta(minutes=3)
    timeline = SourceTimeline(ACTIVITYWATCH, ((SWITCH, None), (resume, ACTIVITYWATCH)))
    watcher = Watcher(END)
    feed = ActivityFeed(watcher, timeline)
    left = START + timedelta(seconds=2)
    right = END - timedelta(seconds=3)
    first, last = feed.fetch(left, right, ["window"])
    assert watcher.calls == [(left, SWITCH, ["window"]), (resume, right, ["window"])]
    assert (first.event.start_time, first.event.end_time, first.cropped) == (
        left,
        SWITCH,
        (True, False),
    )
    assert (last.event.start_time, last.event.end_time, last.cropped) == (
        resume,
        right,
        (False, True),
    )
    assert feed.fetch(SWITCH, resume, None) == []
    assert len(watcher.calls) == 2
    full = feed.fetch(START, END, None)
    assert [r.event.id for r in full] == [first.event.id, last.event.id]


def test_database_failure_rolls_back_events_and_progress(settings, monkeypatch):
    from leisurelog.repositories.sqlite import SQLiteRepository

    app = create_app(settings, replay(), plugins=(), source_timeline=TIMELINE)
    with TestClient(app) as client:

        def fail(*args):
            raise RuntimeError("interrupted rebuild")

        with monkeypatch.context() as patch:
            patch.setattr(SQLiteRepository, "replace_sessions", fail)
            with pytest.raises(RuntimeError, match="interrupted rebuild"):
                app.state.scheduler.run(Event())
        assert checkpoint(app.state, WINDOWS) is None
        assert client.get("/api/events").json() == []
        with app.state.sessions() as db:
            assert db.scalar(select(func.count()).select_from(RawEventRow)) == 0
        assert app.state.scheduler.run(Event())["changed"] == 2
        assert checkpoint(app.state, WINDOWS) == END
