"""Desktop settings and onboarding around the existing application composition."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from leisurelog import __version__
from leisurelog.adapters.scheduler import PeriodicSync
from leisurelog.adapters.win32_foreground import WindowsProbe
from leisurelog.desktop.collector import NativeSync, WindowsCollector
from leisurelog.desktop.paths import resources
from leisurelog.desktop.profile import DesktopPreferences, SourceName
from leisurelog.desktop.security import secure_local_app
from leisurelog.domain.activity_sources import ACTIVITYWATCH, WINDOWS
from leisurelog.domain.window_sampling import IdlePolicy
from leisurelog.main import create_app
from leisurelog.runtime import AutomaticSync


class SetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: StrictBool
    source: SourceName = ACTIVITYWATCH
    idle_minutes: int = Field(default=5, ge=1, le=60, strict=True)
    idle_policy: IdlePolicy | None = None
    initial_hours: int = 1


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    expected_source: SourceName | None = None


class DesktopRuntime:
    def __init__(self, paths, preferences, shutdown, probe_factory):
        self.paths, self.preferences, self.shutdown = paths, preferences, shutdown
        self.control = Lock()
        self.app = None
        self.probe_factory = probe_factory
        self.supports_native = probe_factory is not WindowsProbe or sys.platform == "win32"
        self.watch = None
        self.unsaved = None

    def initialize(self, state, watch):
        self.watch = watch
        state.activity_control = self.control
        return self.install(state, self.preferences)

    def install(self, state, preferences, probe=None):
        enabled = preferences.setup_completed and preferences.sync_enabled
        timeline = preferences.timeline()
        if preferences.source == WINDOWS:
            if enabled and probe is None:
                probe = self.probe_factory()
            source = WindowsCollector(state, preferences, probe)
            worker = NativeSync(source, enabled)
        else:
            source = self.watch
            job = AutomaticSync(
                state.sessions,
                source,
                state.pipeline,
                state.settings,
                state.game_catalog.refresh,
                timeline=timeline,
            )
            worker = PeriodicSync(job, state.settings.auto_sync_interval_seconds, enabled)
        self.preferences = preferences
        state.settings.auto_sync_enabled = enabled
        state.settings.auto_sync_initial_hours = preferences.initial_hours
        state.source_timeline = timeline
        state.source, state.scheduler = source, worker
        return worker

    def update_sync(self, enabled, *, setup=None, expected_source=None):
        with self.control:
            state = self.app.state
            previous = self.preferences
            if expected_source is not None and previous.source != expected_source:
                raise HTTPException(409, "活动来源已更改，请刷新设置页")
            if setup is None and enabled == previous.sync_enabled:
                return state.scheduler.snapshot()
            values = previous.model_dump()
            values.update(sync_enabled=enabled)
            if setup:
                values.update(setup_completed=True, source=setup.source)
                if setup.source == WINDOWS:
                    values.update(
                        idle_minutes=setup.idle_minutes,
                        idle_policy=setup.idle_policy or previous.idle_policy,
                    )
                    if not previous.setup_completed:
                        values["started_with_native"] = True
                else:
                    values.update(initial_hours=setup.initial_hours)
            changes = previous.source_changes
            active = changes[-1][1] if changes else ACTIVITYWATCH
            target = values["source"]
            probe = None
            if target == WINDOWS and enabled:
                if not self.supports_native:
                    raise HTTPException(422, "本机采集仅支持 Windows")
                try:
                    probe = self.probe_factory()
                except (AttributeError, OSError) as exc:
                    raise HTTPException(503, "无法初始化 Windows 采集器，原设置未改变") from exc
            # Pausing external imports allows catch-up. A native pause is a real gap.
            if target == WINDOWS and not enabled:
                target = None
            if changes and enabled and datetime.now(timezone.utc) <= changes[-1][0]:
                raise HTTPException(409, "系统时间早于上次切换时间，请先校准时钟")
            if self.unsaved is not None and enabled:
                try:
                    self.unsaved.flush()
                except Exception as exc:
                    raise HTTPException(503, "请检查数据库后重试，上一批记录尚未保存") from exc
                self.unsaved = None
            try:
                state.scheduler.stop()
            except Exception:
                if not isinstance(state.scheduler, NativeSync):
                    raise
                # The collector is joined. Keep its remaining batch for retry,
                # but persist the pause even if SQLite is temporarily unavailable.
                self.unsaved = state.scheduler.collector
                enabled = False
                values = previous.model_dump()
                values["sync_enabled"] = False
                target = None
            if target != active:
                now = datetime.now(timezone.utc)
                if changes:
                    now = max(now, changes[-1][0] + timedelta(microseconds=1))
                values["source_changes"] = (*changes, (now, target))
            updated = DesktopPreferences.model_validate(values)
            try:
                updated.save(self.paths)
            except OSError as exc:
                # Failed enable cannot grant consent. A requested pause stays effective
                # in this process even if the preferences file cannot be written.
                self.install(state, previous if enabled else updated).start()
                raise HTTPException(503, "设置写入失败，重启前请检查数据目录权限") from exc
            worker = self.install(state, updated, probe)
            worker.start()
            if self.unsaved is not None:
                raise HTTPException(503, "已暂停采集，最后一批记录暂未写入。请检查存储后继续采集")
            return worker.snapshot()

    def snapshot(self):
        return {
            "version": __version__,
            "setup_completed": self.preferences.setup_completed,
            "source": self.preferences.source,
            "native_available": self.supports_native,
            "idle_minutes": self.preferences.idle_minutes,
            "idle_policy": self.preferences.idle_policy,
            "initial_hours": self.preferences.initial_hours,
            "data_dir": str(self.paths.root),
            "activitywatch_url": self.preferences.activitywatch_url,
            "sync": self.app.state.scheduler.snapshot(),
        }

    def playnite_package(self):
        output = self.paths.root / "data/LeisureLog-Playnite.pext"
        root = resources() / "integrations/playnite"
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            archive.write(root / "extension.yaml", "extension.yaml")
            archive.writestr(
                "LeisureLog.psm1",
                (root / "LeisureLog.psm1").read_text(encoding="utf-8-sig").encode("utf-8-sig"),
            )
            archive.writestr(
                "settings.json",
                json.dumps(
                    {"export_path": str(self.paths.root / "data/playnite-library.json")},
                    ensure_ascii=False,
                ),
            )
        return output


def activitywatch_status(url):
    try:
        with httpx.Client(base_url=url, timeout=3, trust_env=False) as client:
            response = client.get("/api/0/buckets/")
            response.raise_for_status()
            buckets = response.json()
        if not isinstance(buckets, dict):
            raise ValueError("Invalid buckets")
        counts = {
            kind: sum(
                isinstance(value, dict) and value.get("type") == kind for value in buckets.values()
            )
            for kind in ("currentwindow", "afkstatus", "web.tab.current")
        }
        return {"connected": True, **counts}
    except (httpx.HTTPError, ValueError):
        return {"connected": False, "currentwindow": 0, "afkstatus": 0, "web.tab.current": 0}


def desktop_app(
    paths, preferences, token, origin, shutdown, *, source=None, probe_factory=WindowsProbe
):
    runtime = DesktopRuntime(paths, preferences, shutdown, probe_factory)
    app = create_app(preferences.settings(paths), source, sync_factory=runtime.initialize)
    runtime.app = app
    app.state.desktop = runtime
    secure_local_app(app, token, origin, str(paths.root))

    @app.get("/setup", include_in_schema=False)
    def setup_page():
        return FileResponse(Path(__file__).resolve().parents[1] / "api/static/setup.html")

    @app.get("/_desktop/status", include_in_schema=False)
    def status():
        return runtime.snapshot()

    @app.get("/_desktop/activitywatch", include_in_schema=False)
    def probe():
        return activitywatch_status(runtime.preferences.activitywatch_url)

    @app.post("/_desktop/setup", include_in_schema=False)
    def finish_setup(body: SetupRequest):
        if not body.consent:
            raise HTTPException(422, "请先确认本机数据读取说明")
        if body.initial_hours not in {1, 24}:
            raise HTTPException(422, "首次导入范围只能是最近 1 小时或 24 小时")
        return runtime.update_sync(True, setup=body)

    @app.post("/_desktop/sync", include_in_schema=False)
    def set_sync(body: SyncRequest):
        if body.enabled and not runtime.preferences.setup_completed:
            raise HTTPException(409, "请先完成首次使用引导")
        return runtime.update_sync(body.enabled, expected_source=body.expected_source)

    @app.post("/_desktop/shutdown", include_in_schema=False)
    def stop():
        runtime.shutdown()
        return {"stopping": True}

    @app.get("/_desktop/playnite.pext", include_in_schema=False)
    def playnite():
        return FileResponse(runtime.playnite_package(), filename="LeisureLog-Playnite.pext")

    return app
