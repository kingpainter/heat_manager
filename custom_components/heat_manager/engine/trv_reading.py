"""Heat Manager — reading a TRV's own setpoint attribute safely (v0.73.6).

Netatmo's climate entity reports `temperature: 0` for a moment right after a
schedule switch (netatmo_setpoint_mode goes to "home"), then returns to the
real setpoint within seconds. A 0 is never a real setpoint for Heat Manager:
the lowest value we ever write is min_room_temp (5 °C or higher). So 0 counts
as "unreadable", the same as a missing or non-numeric attribute.

Used by the PID tick (dedupe), SyncEngine (external-change detection) and the
panel/card payload, so the rule exists in one place.
"""

from __future__ import annotations

from typing import Any


def readable_trv_setpoint(raw: Any) -> float | None:
    """Return the TRV's setpoint as a float, or None when it cannot be used.

    None, non-numeric and zero-or-negative values all return None.
    """
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0.0:
        return None
    return value
