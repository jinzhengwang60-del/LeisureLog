"""Desktop-owned sampling and transactional delivery of confirmed Windows intervals."""

from threading import Event, Lock, Thread

from leisurelog.adapters.scheduler import PeriodicSync
from leisurelog.adapters.windows_replay import WindowsReplay
from leisurelog.domain.activity_sources import WINDOWS
from leisurelog.repositories.models import SyncCheckpointRow
from leisurelog.runtime import commit_activity_batch
from leisurelog.services.activity_import import ActivityFeed


class WindowsCollector:
    source_id = WINDOWS
    interval = 2
    max_pending = 1800

    def __init__(self, state, preferences, probe):
        self.state = state
        self.preferences = preferences
        self.probe = probe
        self.lock = Lock()
        self.stop_event = Event()
        self.samples = []
        self.condition = "waiting"
        self.thread = None
        self.latest = None
        self.last_saved = None
        self.pending = None

    def start(self):
        with self.state.sessions() as db:
            cursor = db.get(SyncCheckpointRow, WINDOWS)
            if cursor:
                self.latest = self.last_saved = cursor.last_success_end
        self.thread = Thread(target=self._loop, name="leisurelog-foreground", daemon=True)
        self.thread.start()

    def _loop(self):
        while not self.stop_event.is_set():
            self.observe()
            self.stop_event.wait(self.interval)

    def observe(self):
        with self.lock:
            if len(self.samples) >= self.max_pending:
                self.condition = "backlog"
                return
        try:
            sample = self.probe()
        except Exception:
            # Never include a process path, window details or an exception payload in logs.
            sample = None
        with self.lock:
            if self.stop_event.is_set():
                return
            if sample is not None and self.latest and sample.at < self.latest:
                self.condition = "clock"
                sample = None
            elif sample is None:
                self.condition = "unavailable"
            else:
                self.latest = sample.at
                self.condition = "sampling"
            if sample is not None or (self.samples and self.samples[-1] is not None):
                self.samples.append(sample)

    def snapshot(self):
        with self.lock:
            return {"sampling": self.condition, "last_saved_at": self.last_saved}

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join()

    def flush(self):
        with self.lock:
            batch = self.samples.copy()
        observed = [sample for sample in batch if sample is not None]
        count = 0
        if len(observed) > 1 or self.pending is not None:
            start = self.pending.start if self.pending else observed[0].at
            end = observed[-1].at if observed else self.pending.end
            source = WindowsReplay(
                str(self.preferences.device_id),
                batch,
                idle_after=self.preferences.idle_minutes * 60,
                idle_policy=self.preferences.idle_policy,
                pending=self.pending,
                final=self.stop_event.is_set(),
            )
            records = ActivityFeed(source, self.preferences.timeline()).fetch(start, end, None)
            if records:
                commit_activity_batch(
                    self.state.sessions,
                    self.state.pipeline,
                    self.state.settings,
                    WINDOWS,
                    end,
                    records,
                )
                count = len(records)
            # Advance pending state only after a successful transaction.
            self.pending = source.pending
        # The final observation is the only bridge into the next batch. A None
        # marks a break and must never be replaced by the last known app.
        with self.lock:
            if count:
                self.last_saved = end
            if batch:
                del self.samples[: len(batch) - 1]
        return {"fetched": count}


class NativeSync(PeriodicSync):
    """Separate 2-second observations from slower SQLite and optional catalog writes."""

    def __init__(self, collector, enabled):
        self.collector = collector
        super().__init__(self.deliver, 30, enabled, task="windows")

    def deliver(self, stop_event):
        result = self.collector.flush()
        if not stop_event.is_set():
            try:
                self.collector.state.game_catalog.refresh()
            except Exception:
                result["catalog"] = {"status": "unavailable"}
        return result

    def snapshot(self):
        details = self.collector.snapshot() if self.enabled else {"sampling": "paused"}
        return {**super().snapshot(), **details}

    def start(self):
        if self.enabled:
            self.collector.start()
            super().start()

    def stop(self):
        self.collector.stop()
        super().stop()
        if self.enabled:
            self.collector.flush()
