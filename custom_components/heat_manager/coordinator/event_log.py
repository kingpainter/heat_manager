"""Repeat-merging for the event log (history panel).

When the same event fires again and again (a door flapping, a window
re-opened) the log gets one line that is moved to the top with an updated
time and a count, instead of a new line every time.

Pure functions, no Home Assistant imports, so they can be tested alone.
"""

from __future__ import annotations

import json
from collections import deque
from datetime import datetime, timedelta
from typing import Any

# Only the newest entries are scanned for a repeat.
EVENT_MERGE_SCAN = 10
# A repeat only merges with an entry this recent.
EVENT_MERGE_WINDOW = timedelta(minutes=30)


def event_signature(event: dict[str, Any]) -> tuple[Any, ...]:
    """What makes two events the same: key, reason, type and params.

    The text is derived from these, so it is not part of the signature.
    """
    return (
        event.get("key"),
        event.get("reason_key") or "",
        event.get("type") or "normal",
        json.dumps(event.get("params") or {}, sort_keys=True, default=str),
    )


def merge_repeat(
    log: deque[dict[str, Any]], event: dict[str, Any], now: datetime
) -> bool:
    """Merge `event` into a recent identical entry in `log`.

    Returns True when a repeat was merged (the caller must not append).
    The merged entry is moved to the front with the new time and count + 1.
    Returns False when there is no recent match, and the caller appends as usual.
    """
    sig = event_signature(event)
    for idx, existing in enumerate(log):
        if idx >= EVENT_MERGE_SCAN:
            break
        if event_signature(existing) != sig:
            continue
        try:
            then = datetime.fromisoformat(existing["timestamp"])
        except (KeyError, TypeError, ValueError):
            return False
        if now - then > EVENT_MERGE_WINDOW:
            return False
        del log[idx]
        log.appendleft(
            {
                **existing,
                "time": now.strftime("%H:%M"),
                "timestamp": now.isoformat(),
                "count": int(existing.get("count", 1)) + 1,
            }
        )
        return True
    return False
