import json
from datetime import date, datetime, time, timedelta, timezone

import pytest

from leisurelog.analytics.portrait import Signals, month_signals, portrait
from leisurelog.analytics.query import BEIJING

pytest_plugins = ["tests.test_pipeline"]


def fact(day, hour=15, seconds=3600, **changes):
    return dict(
        dict(
            day=day,
            start_time=datetime.combine(day, time(hour), BEIJING).astimezone(timezone.utc),
            active_seconds=seconds,
            app="secret.exe",
            category="unknown",
            project_id=None,
            content=None,
            purpose="unknown",
        ),
        **changes,
    )


def sample(n=3, start=date(2026, 12, 1), **changes):
    group = Signals()
    for i in range(n):
        group.add(fact(start + timedelta(days=i), **changes))
    return group


@pytest.mark.parametrize(
    ("expected", "settings"),
    [
        ("night", dict(hour=23)),
        ("morning", dict(hour=5)),
        ("long", dict(hour=9)),
        ("night", dict(hour=4)),
        ("player", dict(category="game", content="secret game")),
        ("create", dict(purpose="create")),
        ("study", dict(purpose="study")),
    ],
)
def test_portrait_rules(expected, settings):
    result = portrait(sample(**settings), Signals())
    assert result["kind"] == expected and "secret" not in json.dumps(result)


def test_sparse_and_midnight():
    assert portrait(sample(2, seconds=8000), Signals())["missing_days"] == 1
    assert portrait(sample(3, seconds=60), Signals())["missing_minutes"] == 177
    assert portrait(sample(3, seconds=0), Signals())["kind"] is None
    group = sample(hour=15)
    for day in list(group.days):
        group.add(
            fact(day, start_time=datetime.combine(day - timedelta(days=1), time(23), BEIJING))
        )
    assert not group.nights
    assert portrait(sample(7, seconds=1600), Signals())["kind"] == "log"


def test_return_and_explore_do_not_send_names():
    before = sample(start=date(2026, 11, 1), project_id="secret-id")
    back = portrait(sample(project_id="secret-id"), before)
    assert back["kind"] == "return" and back["facts"][0]["gap"] == 28
    assert "secret" not in json.dumps(back)
    group = Signals()
    for i in range(3):
        group.add(fact(date(2026, 12, 1 + i), app=f"secret-{i}.exe"))
    assert portrait(group, before)["kind"] == "explore"
    assert len(portrait(group, before)["facts"][0]["dates"]) == 3
    assert portrait(group, Signals())["kind"] == "long"


def test_previous_month_reproduces_its_own_label():
    class Store:
        def portrait_rows(self, start, end):
            for month, hour in [(11, 23), (12, 9), (1, 7)]:
                for day in range(1, 5):
                    d = date(2026 if month == 1 else 2025, month, day)
                    if start <= d <= end:
                        yield fact(d, hour=hour)

    d = date(2026, 1, 4)
    previous = month_signals(Store(), date(2025, 12, 1), date(2025, 12, 31))
    result = month_signals(Store(), date(2026, 1, 1), d)
    assert result["previous_kind"] == previous["kind"] == "long"
    assert result["kind"] == "morning"


def test_api_uses_local_dates_and_no_titles(app_context):
    client, _, events, _, _ = app_context
    events.clear()
    start = datetime(2025, 12, 1, 23, tzinfo=BEIJING)
    for i in range(4):
        events.append(
            dict(
                id=10 + i,
                timestamp=(start + timedelta(days=i)).isoformat(),
                duration=3000,
                data=dict(app="secret.exe", title="personal notes"),
            )
        )
    span = dict(start=start.isoformat(), end=(start + timedelta(days=4)).isoformat())
    client.post("/api/sync/activitywatch", json=span).raise_for_status()
    data = client.get("/api/review/month?day=2025-12-01").json()["portrait"]
    assert data["kind"] == "night" and len(data["facts"][0]["dates"]) == 4
    assert "secret" not in json.dumps(data) and "personal" not in json.dumps(data)
    assert client.get("/api/review/month?day=2025-11-01").json()["portrait"]["kind"] is None
