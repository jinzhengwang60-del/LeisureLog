"""Calendar-month retrospectives from already split, policy-adjusted activity facts."""

import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta

from leisurelog.analytics.portrait import month_signals

_SUFFIX = re.compile(
    r"\s+[-–—]\s+(?:Microsoft Edge|Google Chrome|Mozilla Firefox|Visual Studio Code)$", re.I
)


def short_title(title):
    """Keep a readable caption without copying URLs or entire window titles into the report."""
    text = " ".join((title or "").split())
    text = _SUFFIX.sub("", text)
    text = re.sub(r"(?i)\b(?:https?|file)://\S+", "", text).strip(" -—")
    return text[:79] + "…" if len(text) > 80 else text


def _highlight(rows):
    """Rank by aggregate time and link to a real representative session."""
    if not rows:
        return None
    groups = {}
    for item in rows:
        key = (item["app"], item["kind"], item["label"])
        if key not in groups:
            groups[key] = {"seconds": 0, "dates": set(), "sample": item}
        group = groups[key]
        group["seconds"] += item["seconds"]
        group["dates"].add(item["day"])
        if item["seconds"] > group["sample"]["seconds"]:
            group["sample"] = item
    top = max(groups.values(), key=lambda g: g["seconds"])
    return {**top["sample"], "seconds": top["seconds"], "days": len(top["dates"])}


def month_review(store, anchor: date, today: date):
    start = anchor.replace(day=1)
    if start > today.replace(day=1):
        raise ValueError("Month has not started")
    last = start.replace(day=monthrange(start.year, start.month)[1])
    end = min(last, today)
    by_day = defaultdict(list)
    projects = {item["id"]: item["name"] for item in store.projects()}
    for row in store.recap_rows(start, end):
        kind, label = "app", row["app"]
        title = short_title(row["title"])
        if row["project_id"] in projects:
            kind, label = "project", projects[row["project_id"]]
        elif row["content"]:
            kind, label = "content", row["content"]
        elif title:
            kind, label = "title", title
        by_day[row["day"].day].append(
            {
                "day": row["day"].isoformat(),
                "app": row["app"],
                "session": row["session_id"],
                "label": label,
                "kind": kind,
                "seconds": row["active_seconds"],
            }
        )

    days = []
    for n in range(1, last.day + 1):
        rows = by_day.get(n, [])
        days.append(
            {
                "day": start.replace(day=n).isoformat(),
                "future": n > end.day,
                "seconds": sum(item["seconds"] for item in rows),
                "highlight": _highlight(rows),
            }
        )
    periods = []
    for first, stop in ((1, 10), (11, 20), (21, last.day)):
        if first > end.day:
            break
        stop = min(stop, end.day)
        items = [item for n in range(first, stop + 1) for item in by_day.get(n, [])]
        periods.append({"first": first, "last": stop, "highlight": _highlight(items)})

    # Compare only the same calendar dates. Do not extrapolate missing dates or partial months.
    prev_last = start - timedelta(days=1)
    length = min(prev_last.day, end.day)
    prev_start = prev_last.replace(day=1)
    prev_end = prev_last.replace(day=length)
    before = store.week_facts(prev_start, prev_end)["days"]
    return {
        "month": start.isoformat()[:7],
        "portrait": month_signals(store, start, end),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "is_current": today <= last,
        "offset": start.weekday(),
        "days": days,
        "periods": periods,
        "seconds": sum(d["seconds"] for d in days),
        "recorded_days": len(by_day),
        "comparison": {
            "through": length,
            "previous": sum(r["active_seconds"] for r in before),
            "current": sum(d["seconds"] for d in days[:length]),
            "previous_days": len({r["day"] for r in before if r["active_seconds"] > 0}),
            "current_days": sum(d["seconds"] > 0 for d in days[:length]),
        },
    }
