from pathlib import Path

from fastapi.testclient import TestClient

from leisurelog.desktop.application import desktop_app
from leisurelog.desktop.database import prepare_database
from leisurelog.desktop.paths import DesktopPaths
from leisurelog.desktop.profile import DesktopPreferences
from leisurelog.main import create_app


def test_trial_week_without_app_startup_or_watcher():
    # The trial endpoint has no dependency on the live app's lifespan, source or sessions.
    client = TestClient(create_app())
    reply = client.post("/demo/report", json={})
    assert reply.headers["cache-control"] == "no-store"
    data = reply.json()
    assert data["exit"] == "/"
    assert [d["active_seconds"] / 60 for d in data["days"]] == [90, 100, 80, 80, 80, 80, 80]
    assert data["seconds"] == 590 * 60
    assert sum(e["recorded"] for e in data["entries"]) == 660 * 60
    assert sum(e["away"] for e in data["entries"]) == 70 * 60
    split = [e for e in data["entries"] if e["crosses"]]
    assert [e["seconds"] for e in split] == [600, 1200]
    assert split[0]["index"] == split[1]["index"]
    assert len({e["index"] for e in data["entries"]}) == 15
    assert data["entries"][0]["purpose"] == "unknown"
    assert data["project_seconds"] == 0


def test_example_rules_manual_edits_and_reset():
    client = TestClient(create_app())

    def report(**trial):
        result = client.post("/demo/report", json=trial).json()
        assert result["seconds"] == 590 * 60
        return result

    original = report()
    assert len(original["previews"]["domain"]) == 2
    assert len(original["previews"]["title_contains"]) == 1
    assert report(rule="domain")["project_seconds"] == 50 * 60
    game = {"index": 1, "purpose": "leisure", "project": False}
    corrected = report(rule="domain", edits=[game])
    assert corrected["entries"][1]["purpose"] == "leisure"
    assert any(row["protected"] for row in corrected["previews"]["domain"])
    assert corrected["project_seconds"] == 30 * 60
    course = report(rule="title_contains")
    assert course["entries"][0]["category"] == "video"
    assert course["entries"][0]["purpose"] == "study"
    assert course["entries"][1]["purpose"] == "unknown"
    assert course["project_seconds"] == 30 * 60
    doc = {"index": 2, "purpose": "study", "project": True}
    assert report(rule="title_contains", edits=[doc])["project_seconds"] == 45 * 60
    assert report(rule="title_contains") == course
    assert report() == original
    assert client.post("/demo/report", json={"edits": [doc] * 16}).status_code == 422
    assert client.post("/demo/report", json={"database_url": "private"}).status_code == 422


def test_first_run_trial_cannot_modify_personal_profile(tmp_path: Path):
    paths = DesktopPaths(tmp_path / "user")
    paths.prepare()
    prepare_database(paths)
    origin = "http://127.0.0.1:18641"

    class NoWatcher:
        def fetch(self, *args):
            raise AssertionError("Unexpected watcher access")

    app = desktop_app(paths, DesktopPreferences(), "demo-test", origin, None, source=NoWatcher())
    with TestClient(app, base_url=origin) as client:
        assert client.post("/demo/report", json={}).status_code == 401
        setup = client.get("/_desktop/open?token=demo-test")
        assert 'href="/demo"' in setup.text
        assert 'href="/demo"' in client.get("/").text
        assert "示例数据" in client.get("/demo").text
        for ext in ("js", "css"):
            assert client.get("/static/demo." + ext).status_code == 200
        assert client.post("/api/reprocess").status_code == 409
        paths_to_check = [
            "/api/events",
            "/api/activity-context/options",
            "/api/activity-context/rules",
            "/api/activity-context/changes",
            "/_desktop/status",
        ]
        before = [client.get(url).json() for url in paths_to_check]
        result = client.post("/demo/report", json={"rule": "domain"}).json()
        assert result["exit"] == "/setup" and result["project_seconds"] == 3000
        assert [client.get(url).json() for url in paths_to_check] == before
        assert not DesktopPreferences.load(paths).setup_completed
        assert client.post("/api/reprocess").status_code == 409
