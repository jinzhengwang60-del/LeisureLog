from collections import defaultdict
from dataclasses import replace
from datetime import datetime

from leisurelog.domain.activity_context import (
    CategoryPurposeClassifier,
    LearnedContextClassifier,
    resolve_context,
)
from leisurelog.domain.browser import resolve_browser
from leisurelog.domain.classification import ClassificationPipeline
from leisurelog.domain.daily import daily_activity
from leisurelog.domain.idle import apply_idle
from leisurelog.domain.learned_rules import LearnedRuleClassifier, is_browser, remember
from leisurelog.domain.library import identities
from leisurelog.domain.models import Classification
from leisurelog.domain.ports import ActivitySource, Repository
from leisurelog.domain.processing import ProcessingRange
from leisurelog.domain.sessionization import merge_sessions
from leisurelog.domain.timing import resolve_timing


class ProcessingService:
    def __init__(self, repo: Repository, pipeline: ClassificationPipeline, gap_seconds: float):
        self.repo, self.pipeline, self.gap_seconds = repo, pipeline, gap_seconds
        self.last_work = {}

    def refresh_context(self, selected):
        """Update attribution using existing resolved facts, without reclassifying history."""
        window_ids = {event.window_event_id for event in selected}
        return self.refresh_windows(window_ids)

    def refresh_windows(self, window_ids):
        overrides = self.repo.context_overrides(window_ids=window_ids)
        classifiers = [
            LearnedContextClassifier(self.repo.context_rules()),
            *self.pipeline.context_classifiers,
            CategoryPurposeClassifier(),
        ]
        changed = []
        for event in self.repo.context_events(window_ids):
            context = resolve_context(event, classifiers, overrides)
            if context != event.context:
                changed.append(replace(event, context=context))
        self.repo.save_contexts(changed)
        return self._refresh_sessions(changed)

    def change_category(self, event_ids, category, previous_category):
        """Change only the type of selected resolved events, retaining their own metadata."""
        selected = self.repo.resolved_events(ids=event_ids)
        if {e.id for e in selected} != set(event_ids):
            raise KeyError("Missing activity")
        if any(e.classification.category != previous_category for e in selected):
            raise ValueError("Activity category has changed")
        overrides = self.repo.context_overrides(window_ids={e.window_event_id for e in selected})
        timing = self.repo.timing_overrides()
        classifiers = [
            LearnedContextClassifier(self.repo.context_rules()),
            *self.pipeline.context_classifiers,
            CategoryPurposeClassifier(),
        ]
        changed = []
        for event in selected:
            value = replace(event.classification, category=category.strip(), origin="manual")
            self.repo.set_override(event.id, value)
            updated = replace(event, classification=value)
            if event.id == event.window_event_id:
                self.repo.save_classification(updated)
            policy, origin = resolve_timing(updated, timing, self.pipeline.timing_rules)
            changed.append(
                replace(
                    updated,
                    context=resolve_context(updated, classifiers, overrides),
                    timing_policy=policy,
                    timing_origin=origin,
                )
            )
        self.repo.save_resolved(changed)
        result = self._refresh_sessions(changed, category_edit=True)
        self.repo.clear_changes()
        return {"updated": len(changed), **result}

    def _refresh_sessions(self, changed, *, category_edit=False):
        batches = self.repo.context_batches({event.id for event in changed}, self.gap_seconds)
        old_ids = {key for ids, _ in batches for key in ids}
        events = [event for _, values in batches for event in values]
        sessions = [
            session for _, values in batches for session in merge_sessions(values, self.gap_seconds)
        ]
        intervals = defaultdict(list)
        for event in events:
            intervals[event.source, event.device, None].append(event)
        scope = [
            ProcessingRange(
                *key, min(e.start_time for e in values), max(e.end_time for e in values)
            )
            for key, values in intervals.items()
        ]
        idle = [
            event
            for start in range(0, len(scope), 128)
            for event in self.repo.idle_events(scope=scope[start : start + 128])
        ]
        apply_idle(sessions, events, idle)
        if category_edit:
            self.repo.register_content(identities(sessions))
        self.repo.replace_context_sessions(
            sessions, old_ids, daily_activity(sessions, events, idle)
        )
        self.last_work = {
            "mode": "category" if category_edit else "context",
            "processed_windows": 0,
            "processed_events": len(events),
            "changed_contexts": len(changed),
            "replaced_sessions": len(old_ids),
        }
        return self.repo.counts()

    def rebuild_changed(self) -> dict:
        scope = self.repo.processing_scope(self.gap_seconds)
        if not scope:
            self.repo.clear_changes()
            self.last_work = {"mode": "unchanged", "processed_windows": 0, "components": 0}
            return self.repo.counts()
        # Bound SQL expression size for exceptionally fragmented bulk imports.
        return self.rebuild(scope if len(scope) <= 128 else None)

    def rebuild(self, scope=None) -> dict:
        overrides = self.repo.overrides(scope)
        pipeline = ClassificationPipeline(
            [
                LearnedRuleClassifier(self.repo.learned_rules()),
                *self.pipeline.for_processing().classifiers,
            ]
        )
        windows = self.repo.events(scope=scope)
        for event in windows:
            self.repo.save_classification(
                replace(event, classification=pipeline.classify(event, overrides.get(event.id)))
            )
        events = [
            replace(
                e,
                classification=pipeline.classify(
                    e, overrides[e.id] if e.id in overrides else overrides.get(e.window_event_id)
                ),
            )
            for e in resolve_browser(windows, self.repo.browser_events(scope=scope))
        ]
        timing = self.repo.timing_overrides(scope)
        context_overrides = self.repo.context_overrides(scope)
        context_classifiers = [
            LearnedContextClassifier(self.repo.context_rules()),
            *self.pipeline.context_classifiers,
            CategoryPurposeClassifier(),
        ]
        events = [
            replace(
                e,
                timing_policy=choice[0],
                timing_origin=choice[1],
                context=resolve_context(e, context_classifiers, context_overrides),
            )
            for e in events
            for choice in [resolve_timing(e, timing, self.pipeline.timing_rules)]
        ]
        self.repo.save_resolved(events)
        sessions = merge_sessions(events, self.gap_seconds)
        idle = self.repo.idle_events(scope=scope)
        apply_idle(sessions, events, idle)
        self.repo.register_content(identities(sessions))
        self.repo.replace_sessions(sessions, scope)
        self.repo.prune_resolved(scope)
        self.repo.replace_daily(daily_activity(sessions, events, idle), scope)
        self.repo.clear_changes()
        self.last_work = {
            "mode": "full" if scope is None else "incremental",
            "processed_windows": len(windows),
            "components": 0 if scope is None else len(scope),
        }
        return self.repo.counts()

    def sync(
        self, source: ActivitySource, start: datetime, end: datetime, buckets: list[str] | None
    ):
        return self.ingest(source.fetch(start, end, buckets))

    def ingest(self, records):
        """Persist a fully fetched batch within the host's transaction."""
        changed = sum(self.repo.ingest(record) for record in records)
        return {"fetched": len(records), "changed": changed, **self.rebuild_changed()}

    def override(self, event_id: str, value: Classification | None):
        self.repo.set_override(event_id, value)
        return self.rebuild_changed()

    def override_many(
        self, event_ids: list[str], value: Classification | None, remember_scope: str | None = None
    ):
        selected = self.repo.resolved_events(ids=event_ids)
        existing = {event.id for event in selected}
        if any(key not in existing for key in event_ids):
            raise KeyError("One or more selected events no longer exist")
        if remember_scope is not None:
            if value is None:
                raise ValueError("A classification is required")
            self.repo.save_rule(remember(selected, remember_scope, value))
        for key in event_ids:
            self.repo.set_override(key, value)
        return {
            "updated": len(event_ids),
            **(self.rebuild() if remember_scope is not None else self.rebuild_changed()),
        }

    def remember_app(self, source: str, app: str, value: Classification):
        """Save an app-wide rule without marking any record as a manual correction."""
        if is_browser(app):
            raise ValueError("Browsers mix many sites; classify them by website instead")
        event = self.repo.app_event(source, app)
        if event is None:
            raise KeyError("No activity recorded for this app")
        self.repo.save_rule(remember([event], "app", value))
        return self.rebuild()

    def remember_apps(self, items: list[tuple[str, str, Classification]]):
        """Save several app-wide rules, then rebuild once. All are checked before any is saved."""
        rules = []
        for source, app, value in items:
            if is_browser(app):
                raise ValueError("Browsers mix many sites; classify them by website instead")
            event = self.repo.app_event(source, app)
            if event is None:
                raise KeyError(f"No activity recorded for {app}")
            rules.append(remember([event], "app", value))
        for rule in rules:
            self.repo.save_rule(rule)
        return {"saved": len(rules), **self.rebuild()}

    def timing_many(self, event_ids, policy):
        existing = {e.id for e in self.repo.resolved_events(ids=event_ids)}
        if any(key not in existing for key in event_ids):
            raise KeyError("Selected activity no longer exists")
        for key in event_ids:
            self.repo.set_timing_override(key, policy)
        return {"updated": len(event_ids), **self.rebuild_changed()}
