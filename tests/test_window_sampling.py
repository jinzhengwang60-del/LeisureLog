from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from leisurelog.adapters.windows_replay import WindowsReplay
from leisurelog.domain.classification import ClassificationPipeline
from leisurelog.domain.window_sampling import WindowSample, sample_intervals
from leisurelog.repositories.database import make_engine, session_factory
from leisurelog.repositories.models import Base, DailyActivityRow
from leisurelog.repositories.sqlite import SQLiteRepository
from leisurelog.services.processing import ProcessingService

START = datetime(2026, 12, 23, 15, 59, 56, tzinfo=timezone.utc)


def at(seconds):
    return START + timedelta(seconds=seconds)


def sample(seconds, app="editor.exe", idle=0, monotonic=None):
    return WindowSample(at(seconds), seconds if monotonic is None else monotonic, app, idle)


def spans(items):
    return [
        ((s.start - START).total_seconds(), (s.end - START).total_seconds(), s.value) for s in items
    ]


def test_app_change_and_idle_threshold_between_observations():
    windows, idle = sample_intervals(
        [
            sample(0, idle=297),
            sample(2, idle=299),
            sample(4, "reader.exe", 301),
            sample(6, "reader.exe", 0.5),
            sample(8, "reader.exe", 2.5),
        ]
    )
    assert spans(windows) == [(0, 4, "editor.exe"), (4, 8, "reader.exe")]
    assert spans(idle) == [(0, 3, "not-afk"), (3, 5.5, "afk"), (5.5, 8, "not-afk")]


def test_breaks_delayed_polls_and_clock_changes_do_not_credit_the_gap():
    windows, idle = sample_intervals(
        [
            sample(0),
            sample(2),
            None,
            sample(4),
            sample(6),
            sample(3606),
            sample(3608),
            sample(3610, monotonic=4000),
            sample(3612, monotonic=4002),
            sample(3000),
            sample(3002),
            sample(3614),
            sample(3616),
        ]
    )
    expected = [(0, 2), (4, 6), (3606, 3608), (3610, 3612), (3614, 3616)]
    assert spans(windows) == [(a, b, "editor.exe") for a, b in expected]
    assert spans(idle) == [(a, b, "not-afk") for a, b in expected]
    assert sample_intervals([None, sample(1), None, sample(3)]) == ([], [])


@pytest.mark.parametrize("app", ["", " ", "C:\\private\\editor.exe", "/private/editor"])
def test_reject_full_paths_or_missing_names(app):
    with pytest.raises(ValueError):
        sample(0, app=app)


def test_invalid_measurements():
    with pytest.raises(ValueError):
        WindowSample(START.replace(tzinfo=None), 1, "editor.exe", 0)
    for number in [-1, float("inf"), float("nan")]:
        with pytest.raises(ValueError):
            sample(0, idle=number)
        with pytest.raises(ValueError):
            sample_intervals([], idle_after=number)


def test_replay_splits_midnight_without_double_counting_on_partial_retries():
    samples = [sample(i, idle=i) for i in range(0, 9, 2)]
    source = WindowsReplay("device-1", samples, idle_after=5)
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with session_factory(engine)() as db:
            service = ProcessingService(SQLiteRepository(db), ClassificationPipeline([]), 60)
            first = service.sync(source, at(0), at(4), None)
            assert first["changed"] == 2
            second = service.sync(source, at(3), at(8), None)
            assert second["changed"] == 3
            restarted = WindowsReplay("device-1", samples, idle_after=5)
            assert service.sync(restarted, at(0), at(8), None)["changed"] == 0
            assert service.sync(restarted, at(1), at(3), None)["changed"] == 0
            rows = db.scalars(select(DailyActivityRow).order_by(DailyActivityRow.day))
            assert [
                (
                    r.day.day,
                    r.recorded_seconds,
                    r.active_seconds,
                    r.afk_seconds,
                    r.unverified_seconds,
                )
                for r in rows
            ] == [(23, 4, 4, 0, 0), (24, 4, 1, 3, 0)]
            (event,) = service.repo.events()
            assert not event.title and not event.url
            assert all(set(r.payload) == {"start", "end", "value"} for r in source.records)
    finally:
        engine.dispose()


def test_retroactive_idle_resets_at_input_even_across_switches_and_midnight():
    readings = [
        sample(0),
        sample(2, idle=0.5),
        sample(4, "reader.exe", 2.5),
        sample(6, idle=4.5),
        sample(8, idle=6.5),
        sample(10, idle=0.5),
    ]
    windows, idle = sample_intervals(readings, idle_policy="retroactive", idle_after=5)
    assert spans(windows) == [(0, 4, "editor.exe"), (4, 6, "reader.exe"), (6, 10, "editor.exe")]
    assert spans(idle) == [(0, 1.5, "not-afk"), (1.5, 9.5, "afk"), (9.5, 10, "not-afk")]


def test_retroactive_breaks_and_short_suspend_never_reach_back_across_a_gap():
    readings = [
        sample(0),
        sample(2, idle=2),
        None,
        sample(4, idle=4),
        sample(6, idle=6),
        sample(8),
        sample(10, idle=2),
        sample(14, idle=6, monotonic=12),
        sample(16, idle=8, monotonic=14),
    ]
    _, idle = sample_intervals(readings, idle_after=5, idle_policy="retroactive")
    assert spans(idle) == [(0, 2, "not-afk"), (4, 8, "afk"), (8, 10, "not-afk"), (14, 16, "afk")]


def test_retroactive_input_at_poll_time_takes_precedence_over_previous_short_idle():
    readings = [sample(i, idle=j) for i, j in [(0, 0), (2, 2), (4, 0), (6, 2), (8, 4), (10, 6)]]
    _, idle = sample_intervals(readings, idle_after=5, idle_policy="retroactive")
    assert spans(idle) == [(0, 4, "not-afk"), (4, 10, "afk")]
