"""Status engine: keeps the active-issue list from flickering.

websocket_payload.build_active_issues() recomputes the list on every payload
from live state. This module sits on top of that list and adds:

- appear delay: a warning or info must be reported continuously for
  APPEAR_SEC[severity] seconds before it is shown (critical shows at once);
- clear delay: once shown, an item stays visible for CLEAR_SEC seconds after
  it stops being reported (hysteresis against flicker);
- TTL: a shown item that has not been reported for TTL_SEC is dropped;
- restart grace: for GRACE_SEC after start-up only critical items are shown.

Pure Python with no Home Assistant imports, so it can be unit-tested directly
(same pattern as coordinator/event_log.py). Time is passed in explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

APPEAR_SEC: dict[str, float] = {"critical": 0.0, "warning": 30.0, "info": 30.0}
CLEAR_SEC = 60.0
TTL_SEC = 300.0
GRACE_SEC = 180.0
_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


def _rank(severity: Any) -> int:
    """Sort key: critical first, unknown severities last."""
    if isinstance(severity, str):
        return _SEVERITY_RANK.get(severity, 9)
    return 9


@dataclass
class _Track:
    first_seen: float
    last_seen: float
    item: dict[str, Any]
    visible: bool = False
    gone_since: float | None = None


class StatusEngine:
    """Filters the raw active-issue list into the list that is shown."""

    def __init__(self, started_at: float) -> None:
        self._started_at = started_at
        self._tracks: dict[str, _Track] = {}

    def update(self, items: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        """Feed the raw list for this tick; return the items to show."""
        reported: dict[str, dict[str, Any]] = {}
        for item in items:
            reported.setdefault(item["id"], item)

        # 1. Items reported this tick.
        for iid, item in reported.items():
            tr = self._tracks.get(iid)
            if tr is None:
                tr = _Track(first_seen=now, last_seen=now, item=item)
                self._tracks[iid] = tr
            tr.last_seen = now
            tr.item = item
            tr.gone_since = None
            if not tr.visible and self._may_show(item, tr, now):
                tr.visible = True

        # 2. Items not reported this tick.
        for iid in list(self._tracks):
            if iid in reported:
                continue
            tr = self._tracks[iid]
            if not tr.visible:
                # Never shown: a later return starts the appear clock again.
                del self._tracks[iid]
                continue
            if tr.gone_since is None:
                tr.gone_since = now
            if now - tr.gone_since >= CLEAR_SEC or now - tr.last_seen >= TTL_SEC:
                del self._tracks[iid]

        # 3. Shown items, most severe first (stable within a severity).
        shown = [tr for tr in self._tracks.values() if tr.visible]
        shown.sort(key=lambda t: _rank(t.item.get("severity")))
        return [t.item for t in shown]

    def _may_show(self, item: dict[str, Any], tr: _Track, now: float) -> bool:
        severity = item.get("severity", "warning")
        if severity == "critical":
            return True
        if now - self._started_at < GRACE_SEC:
            return False
        return now - tr.first_seen >= APPEAR_SEC.get(severity, APPEAR_SEC["warning"])
