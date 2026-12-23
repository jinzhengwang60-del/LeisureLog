"""Self-contained trial. No dependency on live sessions or the desktop sync controller."""

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from leisurelog.adapters.sample_week import MONDAY, SUNDAY, WEEK, SampleClassifier, sample_records
from leisurelog.analytics.activity_review import activity_review
from leisurelog.analytics.query import BEIJING
from leisurelog.domain.activity_context import Purpose
from leisurelog.domain.classification import ClassificationPipeline
from leisurelog.repositories.activity_context import SQLiteContext
from leisurelog.repositories.database import make_engine
from leisurelog.repositories.models import Base, DailyActivityRow
from leisurelog.repositories.sqlite import SQLiteRepository
from leisurelog.services.activity_context import ActivityContextService
from leisurelog.services.processing import ProcessingService

router = APIRouter(prefix="/demo", include_in_schema=False)
PROJECT = "数据库课程设计"


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=0, lt=len(WEEK), strict=True)
    purpose: Purpose
    project: bool


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[Edit] = Field(default_factory=list, max_length=len(WEEK))
    rule: Literal["domain", "title_contains"] | None = None


@router.get("")
def demo_page():
    return FileResponse(Path(__file__).parent / "static/demo.html")


def build_report(db, trial):
    repo = SQLiteRepository(db)
    store = SQLiteContext(db)
    processing = ProcessingService(repo, ClassificationPipeline([SampleClassifier()]), 60)
    processing.ingest(sample_records())
    project = store.save_project(None, {"name": PROJECT})["id"]
    context = ActivityContextService(store, processing)
    ordered = sorted(repo.resolved_events(), key=lambda event: event.start_time)
    course = [ordered[0].id]
    learning = {"purpose": "study", "project_id": project}
    # Replay just the current tab's decisions. Manual edits take priority over the rule.
    if trial.rule:
        keyword = "数据库课程" if trial.rule == "title_contains" else None
        context.attribute(course, learning, trial.rule, keyword)
    for edit in trial.edits:
        context.attribute(
            [ordered[edit.index].id],
            {"purpose": edit.purpose, "project_id": project if edit.project else None},
        )
    previews = {}
    for scope, text in (("domain", None), ("title_contains", "数据库课程")):
        preview = context.preview(course, learning, scope, text)
        previews[scope] = [
            {"title": sample["title"], "protected": sample["manual_protected"]}
            for sample in preview["samples"]
        ]

    week = activity_review(store, MONDAY, SUNDAY)
    labels = {event.id: i for i, event in enumerate(ordered)}
    sessions = {item.id: item for item in repo.sessions()}
    entries = []
    for row in db.scalars(select(DailyActivityRow)):
        item = sessions[row.session_id]
        start, end = item.start_time.astimezone(BEIJING), item.end_time.astimezone(BEIJING)
        entries.append(
            {
                "index": labels[item.event_ids[0]],
                "day": row.day.isoformat(),
                "start": start.strftime("%H:%M") if start.date() == row.day else "00:00",
                "end": end.strftime("%H:%M") if end.date() == row.day else "24:00",
                "crosses": start.date() != end.date(),
                "title": item.title,
                "category": row.category,
                "purpose": row.purpose,
                "project": row.project_id == project,
                "seconds": row.active_seconds,
                "away": row.afk_seconds,
                "recorded": row.recorded_seconds,
            }
        )
    return {
        "days": week["all_days"],
        "seconds": week["activity_seconds"],
        "project": PROJECT,
        "project_seconds": sum(
            p["active_seconds"] for p in week["project_seconds"] if p["project_id"] == project
        ),
        "entries": sorted(entries, key=lambda e: (e["day"], e["start"])),
        "previews": previews,
    }


@router.post("/report")
def demo_report(trial: Trial, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    engine = make_engine("sqlite:///:memory:")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            report = build_report(db, trial)
            report["exit"] = "/setup" if hasattr(request.app.state, "desktop") else "/"
            return report
    finally:
        engine.dispose()
