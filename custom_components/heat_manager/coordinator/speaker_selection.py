"""Speaker choice for House Voice briefings.

Same decision order as the Indeklima integration (house_voice.py there), so the
two integrations behave the same way for the user:

1. House Voice in away or quiet_hours: no briefing is spoken.
2. Room with someone present (or no presence sensor, or an unreadable one):
   a. the room's own speaker override, if it is online;
   b. otherwise the one online speaker whose area is the room's name;
   c. two or more such speakers without an override: nothing is spoken and the
      hub fallback is NOT used, because the choice must not be guessed.
3. Otherwise the hub fallback speaker, if it is online.

Pure Python with no Home Assistant imports, so it can be unit-tested directly
(same pattern as coordinator/status_engine.py). Callers pass in the state.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

PRESENCE_WINDOW_SEC = 600.0
BLOCKED_STATES = ("away", "quiet_hours")
_UNREADABLE = ("unknown", "unavailable")


def room_is_active(
    sensor_state: str | None, seconds_since_change: float | None
) -> bool:
    """True when the room counts as occupied.

    No sensor, a missing sensor, or an unknown/unavailable sensor all count as
    active, so a broken sensor never silences a room. A sensor that went off
    within PRESENCE_WINDOW_SEC also counts as active.
    """
    if sensor_state is None or sensor_state in _UNREADABLE:
        return True
    if sensor_state == "on":
        return True
    if seconds_since_change is None:
        return False
    return seconds_since_change <= PRESENCE_WINDOW_SEC


def online_speakers(speakers: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Speakers that are online and have an entity_id. Offline ones are never chosen."""
    return [
        speaker
        for speaker in speakers
        if isinstance(speaker, Mapping)
        and speaker.get("online") is True
        and speaker.get("entity_id")
    ]


def _norm(value: Any) -> str:
    return str(value or "").strip().casefold()


def pick_briefing_speaker(
    *,
    hv_state: str | None,
    room_name: str | None,
    room_override: str | None,
    room_active: bool,
    speakers: Iterable[Mapping[str, Any]],
    fallback: str | None,
) -> list[str]:
    """Return the speaker list for one briefing. An empty list means nothing is spoken."""
    if hv_state in BLOCKED_STATES:
        return []
    online = online_speakers(speakers)
    online_ids = {str(s["entity_id"]) for s in online}

    if room_name and room_active:
        if room_override and str(room_override) in online_ids:
            return [str(room_override)]
        wanted = _norm(room_name)
        matches = [s for s in online if _norm(s.get("area")) == wanted]
        if len(matches) == 1:
            return [str(matches[0]["entity_id"])]
        if len(matches) > 1:
            return []  # ambiguous: no guess and no fallback, the user must pick a speaker

    if fallback and str(fallback) in online_ids:
        return [str(fallback)]
    return []


def pick_test_speaker(
    speakers: Iterable[Mapping[str, Any]], fallback: str | None
) -> str | None:
    """Speaker for a dry-run test briefing: the hub fallback when it is online,
    otherwise the first online speaker. None when no speaker is online."""
    entries = [s for s in speakers if isinstance(s, Mapping)]
    online = [s for s in entries if s.get("online") is True and s.get("entity_id")]
    if fallback and any(s.get("entity_id") == fallback for s in online):
        return fallback
    return str(online[0]["entity_id"]) if online else None
