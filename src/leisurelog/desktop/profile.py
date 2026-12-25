"""Explicit desktop configuration does not read the developer's .env or working directory."""

import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.engine import URL

from leisurelog.config import Settings
from leisurelog.desktop.paths import DesktopPaths
from leisurelog.domain.activity_sources import ACTIVITYWATCH, WINDOWS, SourceTimeline
from leisurelog.domain.window_sampling import IdlePolicy

SourceName = Literal["windows", "activitywatch"]


def write_json(path: Path, value):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    if os.name != "nt":
        temporary.chmod(0o600)
    temporary.replace(path)


def local_activitywatch_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or not parsed.port
    ):
        raise ValueError("ActivityWatch 地址必须是本机 HTTP 地址，并包含端口")
    return value.rstrip("/")


class DesktopPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setup_completed: bool = False
    sync_enabled: bool = False
    source: SourceName = ACTIVITYWATCH
    device_id: UUID = Field(default_factory=uuid4)
    idle_minutes: int = Field(default=5, ge=1, le=60, strict=True)
    idle_policy: IdlePolicy = "grace"
    started_with_native: bool = False
    source_changes: tuple[tuple[AwareDatetime, SourceName | None], ...] = ()
    activitywatch_url: str = "http://127.0.0.1:5600"
    initial_hours: int = 1
    web_port: int = Field(default=8001, ge=1, le=65535)

    def timeline(self):
        if self.source_changes:
            return SourceTimeline(
                None if self.started_with_native else ACTIVITYWATCH, self.source_changes
            )
        return None

    @model_validator(mode="after")
    def valid_selection(self):
        timeline = self.timeline()
        active = timeline.changes[-1][1] if timeline else ACTIVITYWATCH
        if self.source == WINDOWS:
            if not self.setup_completed or not timeline:
                raise ValueError("Native collection requires an explicit setup decision")
            if active != (WINDOWS if self.sync_enabled else None):
                raise ValueError("Native state differs from the saved source history")
        elif active != ACTIVITYWATCH:
            raise ValueError("Inconsistent ActivityWatch selection")
        return self

    @field_validator("activitywatch_url")
    @classmethod
    def validate_url(cls, value):
        return local_activitywatch_url(value)

    @field_validator("initial_hours")
    @classmethod
    def validate_hours(cls, value):
        if value not in {1, 24}:
            raise ValueError("首次导入范围只能是最近 1 小时或 24 小时")
        return value

    @classmethod
    def load(cls, paths: DesktopPaths):
        if paths.preferences.exists():
            return cls.model_validate_json(paths.preferences.read_text(encoding="utf-8"))
        return cls()

    def save(self, paths: DesktopPaths):
        write_json(paths.preferences, self.model_dump(mode="json"))

    def settings(self, paths: DesktopPaths):
        return DesktopSettings(
            _env_file=None,
            database_url=URL.create("sqlite", database=str(paths.database)).render_as_string(),
            backup_dir=paths.root / "backups",
            activitywatch_url=self.activitywatch_url,
            browser_device_bindings={},
            rules_path=paths.config / "rules.yaml",
            playnite_export_path=paths.root / "data/playnite-library.json",
            playnite_bindings_path=paths.config / "playnite-processes.yaml",
            session_gap_seconds=60,
            auto_sync_enabled=self.setup_completed and self.sync_enabled,
            auto_sync_interval_seconds=60,
            auto_sync_overlap_seconds=600,
            auto_sync_initial_hours=self.initial_hours,
            auto_backup_days=7,
            auto_backup_keep=4,
            auto_backup_check_seconds=3600,
        )


class DesktopSettings(Settings):
    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        # Even a malformed inherited environment variable must not select another user's data.
        return (init_settings,)
