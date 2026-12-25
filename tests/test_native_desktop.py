"""Independent desktop profiles, injected observers and the real processing pipeline."""

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from leisurelog.adapters.win32_foreground import WindowsProbe
from leisurelog.desktop.application import desktop_app
from leisurelog.desktop.collector import WindowsCollector
from leisurelog.desktop.database import prepare_database
from leisurelog.desktop.paths import DesktopPaths
from leisurelog.desktop.profile import DesktopPreferences
from leisurelog.domain.window_sampling import WindowSample

ORIGIN = "http://127.0.0.1:19001"
NATIVE = {"source": "windows", "consent": True, "idle_minutes": 1}


@pytest.fixture
def paths(tmp_path):
    paths = DesktopPaths(tmp_path / "isolated")
    paths.prepare()
    prepare_database(paths)
    return paths


def desktop(paths, probe_factory, watcher=None):
    def unexpected(*args):
        raise AssertionError("Unexpected external request")

    app = desktop_app(
        paths,
        DesktopPreferences.load(paths),
        "test",
        ORIGIN,
        lambda: None,
        source=watcher or SimpleNamespace(fetch=unexpected),
        probe_factory=probe_factory,
    )
    return TestClient(app, base_url=ORIGIN, headers={"Authorization": "Bearer test"})


def test_native_explicit_consent_pause_and_restart(paths, monkeypatch):
    monkeypatch.setattr(WindowsCollector, "interval", 0.025)
    reads = []
    ready = Event()

    def probe():
        reads.append(time.monotonic())
        if len(reads) >= 4:
            ready.set()
        return WindowSample(datetime.now(timezone.utc), time.monotonic(), "editor.exe", 0)

    factories = []

    def factory():
        factories.append(1)
        return probe

    with desktop(paths, factory) as client:
        assert client.get("/setup").status_code == 200
        assert client.post("/demo/report", json={}).status_code == 200
        assert client.post("/_desktop/sync", json={"enabled": True}).status_code == 409
        for invalid in (
            {"consent": False},
            {"consent": "true"},
            {"idle_policy": "other"},
            {"idle_minutes": 0},
            {"idle_minutes": 61},
            {"source": "bad"},
            {"titles": True},
        ):
            assert client.post("/_desktop/setup", json={**NATIVE, **invalid}).status_code == 422
        assert not factories and not reads
        assert client.post("/_desktop/setup", json=NATIVE).status_code == 200
        assert ready.wait(4)
        assert client.get("/api/sync/status").json()["source"] == "windows"
        assert client.get("/api/browser/status").status_code == 409
        assert client.post("/_desktop/sync", json={"enabled": False}).status_code == 200
        first = len(reads)
        events = client.get("/api/events").json()
        assert events and all(e["app"] == "editor.exe" for e in events)
        assert all(not e["title"] and e["url"] is None for e in events)
        assert first == len(reads)
    saved = DesktopPreferences.load(paths)
    assert not saved.sync_enabled and saved.source == "windows"
    assert saved.idle_minutes == 1
    assert len(saved.source_changes) == 2
    ready.clear()
    with desktop(paths, factory) as client:
        assert client.get("/_desktop/status").json()["sync"]["sampling"] == "paused"
        assert first == len(reads) and len(factories) == 1
        assert (
            client.post(
                "/_desktop/sync", json={"enabled": True, "expected_source": "activitywatch"}
            ).status_code
            == 409
        )
        assert not ready.is_set()
        assert client.post("/_desktop/sync", json={"enabled": True}).status_code == 200
        assert ready.wait(3)
    assert DesktopPreferences.load(paths).device_id == saved.device_id
    ready.clear()
    with desktop(paths, factory) as client:
        assert ready.wait(3)
        assert client.get("/_desktop/status").json()["sync"]["enabled"]
        assert len(factories) == 3
    assert not client.app.state.source.thread.is_alive()


def test_switch_back_does_not_import_before_first_native_consent(paths, monkeypatch):
    # The switch and first fetch can share a Windows clock tick. Give the
    # first sync a non-empty interval without waiting for the next minute.
    first = datetime(2026, 12, 25, 8, tzinfo=timezone.utc)
    switch = first + timedelta(minutes=5)
    sync = switch + timedelta(seconds=1)
    clock = SimpleNamespace(now=lambda tz: first)
    monkeypatch.setattr("leisurelog.desktop.application.datetime", clock)
    monkeypatch.setattr("leisurelog.runtime.datetime", SimpleNamespace(now=lambda tz: sync))
    calls = []
    seen = Event()

    def fetch(start, end, buckets):
        calls.append((start, end))
        seen.set()
        return []

    with desktop(paths, lambda: lambda: None, SimpleNamespace(fetch=fetch)) as client:
        client.post("/_desktop/setup", json=NATIVE).raise_for_status()
        old = client.app.state.source
        clock.now = lambda tz: switch
        client.post(
            "/_desktop/setup", json={"source": "activitywatch", "consent": True}
        ).raise_for_status()
        assert seen.wait(4) and not old.thread.is_alive()
        saved = DesktopPreferences.load(paths)
        assert saved.source == "activitywatch" and saved.started_with_native
        assert saved.source_changes[-1][0] == switch
        assert calls == [(switch, sync)]
        assert client.get("/api/sync/status").json()["source"] == "activitywatch"
        client.post("/_desktop/sync", json={"enabled": False}).raise_for_status()
        assert DesktopPreferences.load(paths).source_changes == saved.source_changes


def test_legacy_profile_and_failed_native_initialization(paths):
    paths.preferences.write_text('{"setup_completed":true,"sync_enabled":false}', encoding="utf-8")
    original = paths.preferences.read_bytes()

    def unavailable():
        raise OSError("No desktop")

    with desktop(paths, unavailable) as client:
        status = client.get("/_desktop/status").json()
        assert status["source"] == "activitywatch" and not status["sync"]["enabled"]
        assert client.post("/_desktop/setup", json=NATIVE).status_code == 503
        assert client.get("/_desktop/status").json() == status
        assert paths.preferences.read_bytes() == original


def test_locked_and_failed_reads_are_breaks_and_writes_are_retried(paths, monkeypatch):
    monkeypatch.setattr(WindowsCollector, "_loop", lambda self: None)
    monkeypatch.setattr("leisurelog.desktop.collector.NativeSync._loop", lambda self: None)
    with desktop(paths, lambda: lambda: None) as client:
        client.post("/_desktop/setup", json=NATIVE).raise_for_status()
        collector = client.app.state.source
        t = datetime.now(timezone.utc)

        def sample(i):
            return WindowSample(t + timedelta(seconds=i), i, "player.exe", i + 59)

        for s in [sample(0), sample(2), None, sample(4), sample(6)]:
            collector.probe = lambda: s
            collector.observe()
        collector.probe = lambda: 1 / 0
        collector.observe()
        assert collector.snapshot()["sampling"] == "unavailable"
        assert "player" not in json.dumps(client.get("/_desktop/status").json())
        with monkeypatch.context() as m:

            def fail(*args):
                raise OSError()

            m.setattr("leisurelog.desktop.collector.commit_activity_batch", fail)
            with pytest.raises(OSError):
                collector.flush()
            assert len(collector.samples) == 6
        assert collector.flush()["fetched"] == 5
        assert collector.flush()["fetched"] == 0
        sessions = client.get("/api/sessions").json()
        assert sum(s["recorded_seconds"] for s in sessions) == 4
        assert sum(s["afk_seconds"] for s in sessions) == 3
        assert sum(s["active_seconds"] for s in sessions) == 1


def test_desktop_gate_prevents_reading_locked_or_inaccessible_foreground():
    probe = WindowsProbe.__new__(WindowsProbe)
    probe.interactive = lambda: False
    assert probe() is None
    probe.interactive = lambda: True
    probe.foreground = lambda: 0
    assert probe() is None
    probe.foreground = lambda: 42

    def pid(window, pointer):
        pointer._obj.value = 42
        return 1

    probe.process_id = pid
    probe.executable = lambda p: None
    assert probe() is None
    probe.executable = lambda p: "LockApp.exe"
    assert probe() is None
    probe.executable = lambda p: "editor.exe"

    def info(pointer):
        pointer._obj.dwTime = 0xFFFFFFFF - 99
        return 1

    probe.last_input = info
    probe.ticks = lambda: 900
    probe.awake_time = lambda pointer: True
    assert probe().idle_seconds == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_win32_can_resolve_own_process_without_paths():
    probe = WindowsProbe()
    assert probe.executable(os.getpid()).casefold() == os.path.basename(sys.executable).casefold()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_win32_reads_only_the_executable_from_a_controlled_hidden_window(paths):
    import ctypes as ct
    from ctypes import wintypes as wt

    user = ct.WinDLL("user32", use_last_error=True)
    create = user.CreateWindowExW
    create.argtypes = [
        wt.DWORD,
        wt.LPCWSTR,
        wt.LPCWSTR,
        wt.DWORD,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        wt.HWND,
        wt.HMENU,
        wt.HINSTANCE,
        wt.LPVOID,
    ]
    create.restype = wt.HWND
    user.DestroyWindow.argtypes = [wt.HWND]
    # Never activate a window or steal focus from the current desktop.
    window = create(0, "STATIC", "do-not-record", 0, 0, 0, 1, 1, None, None, None, None)
    if not window:
        pytest.skip("This runner cannot create an isolated window")
    try:
        probe = WindowsProbe()
        probe.foreground = lambda: window
        if not probe.interactive():
            pytest.skip("No interactive desktop")
        result = probe()
        assert result.app.casefold() == os.path.basename(sys.executable).casefold()
        assert result.idle_seconds >= 0 and "do-not-record" not in repr(result)
        with desktop(paths, lambda: probe) as client:
            client.post("/_desktop/setup", json=NATIVE).raise_for_status()
            collector = client.app.state.source
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                with collector.lock:
                    if len(collector.samples) >= 3:
                        break
                time.sleep(0.05)
            client.post("/_desktop/sync", json={"enabled": False}).raise_for_status()
            events = client.get("/api/events").raise_for_status().json()
            assert events and all(e["app"] == result.app for e in events)
            assert all(e["source"] == "windows" and not e["title"] and not e["url"] for e in events)
            assert "do-not-record" not in json.dumps(events)
        with desktop(paths, lambda: probe) as client:
            assert client.get("/api/events").raise_for_status().json() == events
    finally:
        user.DestroyWindow(window)


def test_pause_survives_last_batch_write_failure(paths, monkeypatch):
    monkeypatch.setattr(WindowsCollector, "_loop", lambda self: None)
    monkeypatch.setattr("leisurelog.desktop.collector.NativeSync._loop", lambda self: None)
    with desktop(paths, lambda: lambda: None) as client:
        client.post("/_desktop/setup", json=NATIVE).raise_for_status()
        collector = client.app.state.source
        with monkeypatch.context() as m:

            def failed():
                raise OSError("locked")

            m.setattr(collector, "flush", failed)
            response = client.post("/_desktop/sync", json={"enabled": False})
            assert response.status_code == 503
            assert not DesktopPreferences.load(paths).sync_enabled
            assert collector.stop_event.is_set()
            assert client.post("/_desktop/sync", json={"enabled": True}).status_code == 503
        client.post("/_desktop/sync", json={"enabled": True}).raise_for_status()
        assert client.app.state.desktop.unsaved is None


def test_retroactive_flush_across_transactions_retry_pause_and_restart(paths, monkeypatch):
    monkeypatch.setattr(WindowsCollector, "_loop", lambda self: None)
    monkeypatch.setattr("leisurelog.desktop.collector.NativeSync._loop", lambda self: None)
    with desktop(paths, lambda: lambda: None) as client:
        setup = {**NATIVE, "idle_policy": "retroactive"}
        client.post("/_desktop/setup", json=setup).raise_for_status()
        c = client.app.state.source
        t = datetime.now(timezone.utc)

        def feed(start, end, idle_start=0):
            for i in range(start, end + 1, 2):
                app = "first.exe" if i < 30 else "second.exe"
                s = WindowSample(t + timedelta(seconds=i), i, app, i - idle_start)
                c.probe = lambda: s
                c.observe()

        def totals():
            sessions = client.get("/api/sessions").raise_for_status().json()
            return tuple(
                sum(s[key] for s in sessions)
                for key in ("recorded_seconds", "active_seconds", "unverified_seconds")
            )

        feed(0, 30)
        c.flush()
        assert totals() == (30, 30, 30)
        pending = c.pending
        feed(32, 60)
        with monkeypatch.context() as m:

            def fail(*args):
                raise OSError()

            m.setattr("leisurelog.desktop.collector.commit_activity_batch", fail)
            with pytest.raises(OSError):
                c.flush()
        assert c.pending == pending
        c.flush()
        assert totals() == (60, 0, 0)
        feed(62, 90, 62)
        c.flush()
        assert totals() == (90, 28, 28)
        client.post("/_desktop/sync", json={"enabled": False}).raise_for_status()
        assert totals() == (90, 28, 0)
    with desktop(paths, lambda: lambda: None) as client:
        status = client.get("/_desktop/status").json()
        assert status["idle_policy"] == "retroactive"
        assert not status["sync"]["enabled"]
        assert totals() == (90, 28, 0)


def test_windows_session_flag_overrides_active_state():
    import ctypes as ct

    from leisurelog.adapters.win32_foreground import SessionPrefix

    p = WindowsProbe.__new__(WindowsProbe)
    prefix = SessionPrefix(1, 0, 0, 0, 0)

    def query(*args):
        args[-2]._obj.value = ct.addressof(prefix)
        args[-1]._obj.value = ct.sizeof(prefix)
        return True

    p.query_session = query
    freed = []
    p.free_session = freed.append
    assert not p.unlocked()
    prefix.flags = 1
    assert p.unlocked()
    prefix.state = 4
    assert not p.unlocked()
    assert len(freed) == 3
