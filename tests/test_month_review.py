from datetime import datetime, timedelta, timezone
from importlib import import_module

from leisurelog.analytics.month_review import short_title

pytest_plugins = ["tests.test_pipeline"]
BEIJING = timezone(timedelta(hours=8))


def fill(ctx, start, minutes, title="Circuits.pdf - Microsoft Edge"):
    client, app, events, _, _ = ctx
    events.clear()
    idle = app.state.test_idle_payloads
    for i, length in enumerate(minutes):
        day = start + timedelta(days=i)
        events.append(
            dict(
                id=day.day + 100,
                timestamp=day.isoformat(),
                duration=length * 60,
                data=dict(app="msedge.exe", title=title),
            )
        )
        idle.append(
            dict(
                id=day.day + 100,
                timestamp=day.isoformat(),
                duration=86400,
                data=dict(status="not-afk"),
            )
        )
    span = {"start": start.isoformat(), "end": (start + timedelta(days=len(minutes))).isoformat()}
    client.post("/api/sync/activitywatch", json=span).raise_for_status()
    return client


def test_midnight_leap_day_and_evidence(app_context):
    c = fill(app_context, datetime(2024, 2, 29, 23, 50, tzinfo=BEIJING), [30])
    feb = c.get("/api/review/month?day=2024-02-01").json()
    mar = c.get("/api/review/month?day=2024-03-01").json()
    assert feb["offset"] == 3 and len(feb["days"]) == 29
    assert feb["seconds"] == 600 and mar["seconds"] == 1200
    assert mar["comparison"]["through"] == 29
    assert mar["comparison"]["previous"] == 600
    assert feb["recorded_days"] == 1
    assert feb["periods"][0]["highlight"] is None
    sample = feb["periods"][2]["highlight"]
    assert sample["label"] == "Circuits.pdf" and sample["kind"] == "title"
    assert sample["day"] == "2024-02-29"
    url = "/api/sessions/" + sample["session"] + "/details?day=" + sample["day"]
    assert c.get(url).status_code == 200


def test_monday_comparison_and_month_to_date(app_context, monkeypatch):
    class Monday(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 21, 21, tzinfo=tz)

    monkeypatch.setattr(import_module("leisurelog.api.review"), "datetime", Monday)
    c = fill(app_context, datetime(2026, 12, 14, 14, tzinfo=BEIJING), [120] * 7)
    fill(app_context, datetime(2026, 12, 21, 14, tzinfo=BEIJING), [120])
    week = c.get("/api/review").json()
    assert week["activity_seconds"] == week["previous_activity_seconds"] == 7200
    assert week["all_top_activities"][0]["example"] == "Circuits.pdf"
    data = c.get("/api/review/month").json()
    assert data["end"] == "2026-12-21"
    assert data["days"][21]["future"] and not data["days"][20]["future"]
    assert data["periods"][1]["highlight"]["days"] == 7
    assert data["seconds"] == 16 * 3600
    assert c.get("/api/review/month?day=2027-01-01").status_code == 422


def test_empty_and_year_boundary(app_context):
    c = app_context[0]
    data = c.get("/api/review/month?day=2024-01-02").json()
    assert data["recorded_days"] == data["seconds"] == 0
    assert data["comparison"]["previous_days"] == 0
    assert len(data["days"]) == 31
    assert all(d["highlight"] is None for d in data["days"])
    assert c.get("/api/review/month?day=2024-02-31").status_code == 422


def test_caption_redaction():
    assert short_title("  https://example.test/private?a=x - Microsoft Edge") == ""
    assert short_title("file:///C:/notes.txt") == ""
    assert len(short_title("x" * 100)) == 80
