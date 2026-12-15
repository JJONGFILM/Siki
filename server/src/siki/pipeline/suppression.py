"""Time-window suppression tracker for Mac voice dictation (e.g. Genspark Speakly).

When the user dictates on Mac via Speakly, the nearby Android phone's ambient recorder
captures the same speech. `Siki.app` monitors macOS CoreAudio per-process mic input
(`kAudioProcessPropertyIsRunningInput`) and reports active windows here so the server
cleanly skips overlapping phone audio chunks before STT/MemoryPalace/FastLane run.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from siki.domain.models import utc_now


@dataclass
class SuppressionWindow:
    source: str
    app_bundle_id: str
    started_at: datetime
    ended_at: datetime | None = None
    last_heartbeat_at: datetime | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "app_bundle_id": self.app_bundle_id,
            "started_at": self.started_at.isoformat(),
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "active": self.ended_at is None,
        }


class DictationSuppressionTracker:
    """Thread-safe ring buffer of Mac dictation active windows with overlap checks."""

    def __init__(
        self,
        *,
        lead_seconds: float = 1.5,
        tail_seconds: float = 2.0,
        stale_timeout_seconds: float = 45.0,
        retention_minutes: int = 60,
        max_windows: int = 500,
    ) -> None:
        self.lead_seconds = max(0.0, lead_seconds)
        self.tail_seconds = max(0.0, tail_seconds)
        self.stale_timeout_seconds = max(5.0, stale_timeout_seconds)
        self.retention_minutes = max(5, retention_minutes)
        self.max_windows = max(20, max_windows)

        self._lock = threading.Lock()
        self._windows: list[SuppressionWindow] = []
        self._skipped_count: int = 0

    def _close_stale_unlocked(self, now: datetime) -> None:
        cutoff = timedelta(seconds=self.stale_timeout_seconds)
        for win in self._windows:
            if win.ended_at is None:
                ref = win.last_heartbeat_at or win.started_at
                if (now - ref) >= cutoff:
                    win.ended_at = ref + cutoff

    def _prune_unlocked(self, now: datetime) -> None:
        oldest = now - timedelta(minutes=self.retention_minutes)
        self._windows = [
            w for w in self._windows if w.ended_at is None or w.ended_at >= oldest
        ]
        if len(self._windows) > self.max_windows:
            self._windows = self._windows[-self.max_windows :]

    def report_state(
        self,
        *,
        active: bool,
        app_bundle_id: str = "",
        source: str = "mac_dictation",
        observed_at: datetime | None = None,
    ) -> dict[str, object]:
        now = observed_at or utc_now()
        clean_app = app_bundle_id.strip() or "unknown"
        clean_src = source.strip() or "mac_dictation"

        with self._lock:
            self._close_stale_unlocked(now)
            open_same = [
                w
                for w in self._windows
                if w.ended_at is None and w.source == clean_src
            ]
            if active:
                if open_same:
                    win = open_same[-1]
                    win.last_heartbeat_at = now
                    if clean_app != "unknown":
                        win.app_bundle_id = clean_app
                else:
                    self._windows.append(
                        SuppressionWindow(
                            source=clean_src,
                            app_bundle_id=clean_app,
                            started_at=now,
                            ended_at=None,
                            last_heartbeat_at=now,
                        )
                    )
            else:
                for win in open_same:
                    win.ended_at = max(win.started_at, now)
                    win.last_heartbeat_at = now

            self._prune_unlocked(now)
            return self._status_unlocked(now)

    def find_overlap(
        self,
        chunk_start: datetime,
        chunk_end: datetime,
        *,
        now: datetime | None = None,
    ) -> SuppressionWindow | None:
        """Return the matching SuppressionWindow if a phone chunk overlaps Mac dictation."""
        ref_now = now or utc_now()
        c_start = min(chunk_start, chunk_end)
        c_end = max(chunk_start, chunk_end)
        chunk_dur = max(0.1, (c_end - c_start).total_seconds())
        lead = timedelta(seconds=self.lead_seconds)
        tail = timedelta(seconds=self.tail_seconds)

        with self._lock:
            self._close_stale_unlocked(ref_now)
            for win in reversed(self._windows):
                w_start = win.started_at - lead
                if win.ended_at is None:
                    w_end = max(ref_now, win.last_heartbeat_at or win.started_at) + tail
                else:
                    w_end = win.ended_at + tail

                ov_start = max(c_start, w_start)
                ov_end = min(c_end, w_end)
                overlap_sec = (ov_end - ov_start).total_seconds()
                if overlap_sec <= 0:
                    continue
                if overlap_sec >= 0.4 or (overlap_sec / chunk_dur) >= 0.35:
                    return win
        return None

    def record_skip(self) -> int:
        with self._lock:
            self._skipped_count += 1
            return self._skipped_count

    def is_active(self, now: datetime | None = None) -> bool:
        ref_now = now or utc_now()
        with self._lock:
            self._close_stale_unlocked(ref_now)
            return any(w.ended_at is None for w in self._windows)

    def status(self, now: datetime | None = None) -> dict[str, object]:
        ref_now = now or utc_now()
        with self._lock:
            self._close_stale_unlocked(ref_now)
            self._prune_unlocked(ref_now)
            return self._status_unlocked(ref_now)

    def _status_unlocked(self, now: datetime) -> dict[str, object]:
        active_wins = [w for w in self._windows if w.ended_at is None]
        return {
            "active": bool(active_wins),
            "active_apps": sorted({w.app_bundle_id for w in active_wins}),
            "skipped_chunks": self._skipped_count,
            "recent_windows": [w.to_dict() for w in self._windows[-15:]],
            "checked_at": now.isoformat(),
        }
