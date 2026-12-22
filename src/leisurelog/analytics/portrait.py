"""Explainable monthly activity patterns. No storage, sampling, or remote inference."""

from collections import Counter, defaultdict
from datetime import date, timedelta

from leisurelog.analytics.query import BEIJING

MIN_DAYS = 3
MIN_SECONDS = 3 * 3600


class Signals:
    """Accumulate already policy-adjusted calendar facts without copying user titles."""

    def __init__(self):
        self.days = Counter()
        self.apps = Counter()
        self.app_days = defaultdict(set)
        self.games = defaultdict(Counter)
        self.uses = defaultdict(Counter)
        self.first = {}
        self.last = {}
        self.nights = set()
        self.mornings = set()
        self.long = set()

    def add(self, row):
        day, seconds = row["day"], row["active_seconds"]
        if seconds <= 0:
            return
        self.days[day] += seconds
        app = row["app"].casefold().strip()
        if app:
            self.apps[app] += seconds
            self.app_days[app].add(day)
        if row["purpose"] in ("study", "create"):
            self.uses[row["purpose"]][day] += seconds
        game = row["category"] == "game"
        game_id = (row["content"] or app).strip().casefold() if game else ""
        if game_id:
            self.games[game_id][day] += seconds
        if seconds >= 300:
            for kind, key in (("game", game_id), ("project", row["project_id"])):
                if key:
                    identity = (kind, key)
                    self.first[identity] = min(day, self.first.get(identity, day))
                    self.last[identity] = max(day, self.last.get(identity, day))
        if seconds >= 2700:
            self.long.add(day)
        # A session spanning midnight starts only once. Never infer sleep or AFK times.
        local = row["start_time"].astimezone(BEIJING)
        if local.date() == day and seconds >= 300:
            if local.hour >= 23 or local.hour < 5:
                self.nights.add(day)
            elif 5 <= local.hour < 9:
                self.mornings.add(day)

    @property
    def ready(self):
        return len(self.days) >= MIN_DAYS and self.days.total() >= MIN_SECONDS


def portrait(now: Signals, before: Signals):
    """Pick one explicit pattern; return only counts, durations and supporting dates."""
    days, total = len(now.days), now.days.total()
    result = {
        "kind": None,
        "missing_days": max(0, MIN_DAYS - days),
        "missing_minutes": max(0, (MIN_SECONDS - int(total) + 59) // 60),
        "facts": [],
    }
    if not now.ready:
        return result

    def add(kind, dates, **metrics):
        result["facts"].append(
            {
                "kind": kind,
                "dates": [d.isoformat() for d in sorted(dates)],
                **metrics,
            }
        )

    gaps = [
        (day - before.last[key], day, key[0])
        for key, day in now.first.items()
        if key in before.last
    ]
    if gaps:
        gap, day, subject = max(gaps)
        if gap.days >= 21:
            add("return", [day - gap, day], gap=gap.days, subject=subject)

    if now.games:
        game = max(now.games.values(), key=lambda g: (g.total(), len(g)))
        if len(game) >= 3 and game.total() >= max(3 * 3600, 0.25 * total):
            add("player", game, seconds=game.total())

    for use in ("create", "study"):
        entries = now.uses[use]
        if len(entries) >= 3 and entries.total() >= total * 0.4:
            add(use, entries, seconds=entries.total())

    for kind, active in (("night", now.nights), ("morning", now.mornings)):
        if len(active) >= max(3, days * 0.4):
            add(kind, active)

    if before.ready:
        new = [
            app for app, seconds in now.apps.items() if seconds >= 1800 and app not in before.apps
        ]
        if len(new) >= 3:
            dates = set().union(*(now.app_days[app] for app in new))
            add("explore", dates, count=len(new))

    if len(now.long) >= max(3, days * 0.4):
        add("long", now.long)
    if not result["facts"]:
        add("log", now.days, seconds=total)
    result["kind"] = result["facts"][0]["kind"]
    return result


def month_signals(store, start: date, end: date):
    """Use only this month and two complete reference months for consistent prior labels."""
    previous = (start - timedelta(days=1)).replace(day=1)
    older = (previous - timedelta(days=1)).replace(day=1)
    now, before, prior = Signals(), Signals(), Signals()
    for row in store.portrait_rows(older, end):
        target = now if row["day"] >= start else before if row["day"] >= previous else prior
        target.add(row)
    report = portrait(now, before)
    report["previous_kind"] = portrait(before, prior)["kind"]
    return report
