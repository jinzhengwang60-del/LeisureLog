"""A fixed, fictional Monday–Sunday. No watcher, files or clock required."""

from datetime import date, datetime, time, timedelta

from leisurelog.domain.browser import BrowserEvent, BrowserSourceRecord
from leisurelog.domain.daily import BEIJING
from leisurelog.domain.models import (
    ActivityEvent,
    Classification,
    IdleEvent,
    IdleSourceRecord,
    SourceRecord,
)

MONDAY = date(2026, 6, 1)
SUNDAY = MONDAY + timedelta(days=6)
GAME = "星港远航"
# Day, start, recorded minutes, idle minutes at end, app, title, category, optional page
WEEK = (
    (1, "09:00", 30, 0, "msedge.exe", "数据库课程 · 表的连接", "video", "watch.test/sql"),
    (1, "09:40", 20, 0, "msedge.exe", "星港远航 · 游戏解说", "video", "watch.test/game"),
    (1, "10:10", 15, 0, "msedge.exe", "SQL 技术文档", "reading", "docs.test/sql"),
    (1, "15:00", 35, 10, "Draw.exe", "绘制校园地图", "create", None),
    (2, "10:00", 60, 10, "Notes.exe", "计算机网络笔记", "study", None),
    (2, "19:00", 50, 0, "Orbit.exe", GAME, "game", None),
    (3, "14:00", 55, 10, "Draw.exe", "海报设计", "create", None),
    (3, "20:00", 35, 0, "Orbit.exe", GAME, "game", None),
    (4, "09:30", 50, 10, "Notes.exe", "操作系统复习", "study", None),
    (4, "21:30", 40, 0, "Orbit.exe", GAME, "game", None),
    (5, "13:30", 90, 10, "Notes.exe", "软件工程实验", "study", None),
    (6, "15:30", 80, 10, "Orbit.exe", GAME, "game", None),
    (6, "23:50", 30, 0, "Player.exe", "深夜电台", "music", None),
    (7, "09:00", 40, 10, "Draw.exe", "旅行相册封面", "create", None),
    (7, "16:30", 30, 0, "Notes.exe", "整理一周笔记", "study", None),
)


class SampleClassifier:
    """Use known sample content, never the user's rules or plugin catalog."""

    categories = {row[5]: row[6] for row in WEEK}

    def classify(self, event):
        return Classification(self.categories[event.title], event.title, origin="sample")


def sample_records():
    records = []
    for i, (day, clock, minutes, away, app, title, _, page) in enumerate(WEEK):
        start = datetime.combine(MONDAY.replace(day=day), time.fromisoformat(clock), BEIJING)
        end = start + timedelta(minutes=minutes)
        active_end = end - timedelta(minutes=away)
        window = ActivityEvent(f"window-{i}", "sample", "windows", "demo", start, end, app, title)
        records.append(SourceRecord(window, window.id, {}, {}))
        if page:
            tab = BrowserEvent(
                f"page-{i}", "sample", "tabs", "demo", start, end, (app,), title, "https://" + page
            )
            records.append(BrowserSourceRecord(tab, tab.id, {}, {}))
        for status, left, right in (("not-afk", start, active_end), ("afk", active_end, end)):
            if left < right:
                idle = IdleEvent(f"{status}-{i}", "sample", "idle", "demo", left, right, status)
                records.append(IdleSourceRecord(idle, idle.id, {}, {}))
    return records
