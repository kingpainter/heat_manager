"""House Voice briefings: packet building, due check and result handling.

The integration side of the House Voice briefing contract (document v2.7,
wire contract 1):

- section 4: the packet format and its validation (build_packet);
- section 2.3: when a push is due (BriefingMemory.is_due);
- section 5.2: what to do with each result (interpret_response);
- section 8.5: what counts as contact with House Voice.

Pure Python with no Home Assistant imports, so it can be unit-tested directly
(same pattern as coordinator/status_engine.py). Time is passed in explicitly.
The speaker choice lives in coordinator/speaker_selection.py.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

CONTRACT = 1
PACKET_VERSION = 1
MAX_ITEMS = 10
MAX_TEXT = 200
DEFAULT_COOLDOWN_SEC = 900.0

# Decision for the 15 Heat Manager notifications (audit, section 14). Numbers
# follow audit section 9. Voice items are spoken on House Voice; the rest stay
# on the existing mobile push and never reach this module.
VOICE_NOTIFICATIONS: frozenset[int] = frozenset({3, 4, 5, 6, 7, 11})
PUSH_NOTIFICATIONS: frozenset[int] = frozenset({1, 2, 8, 9, 10, 12, 13, 14, 15})

# Sort order for items: alarm first, then warn, then ok (section 4.1).
STATUS_ORDER: dict[str, int] = {"alarm": 0, "warn": 1, "ok": 2}

# Results of push_briefing (section 5).
RESULT_SPOKEN = "spoken"
RESULT_DRY_RUN = "dry_run"
RESULT_DROPPED_QUIET = "dropped_quiet_hours"
RESULT_DROPPED_HOME = "dropped_nobody_home"
RESULT_REJECTED = "rejected"
ALL_RESULTS = frozenset(
    {
        RESULT_SPOKEN,
        RESULT_DRY_RUN,
        RESULT_DROPPED_QUIET,
        RESULT_DROPPED_HOME,
        RESULT_REJECTED,
    }
)

# Errors on rejected (section 5.1). Any other rejected value is a field path.
ERR_NOT_REGISTERED = "not_registered"
ERR_UNKNOWN_SPEAKER = "unknown_speaker"
ERR_NO_SPEAKERS = "no_speakers"
_SPECIAL_ERRORS = frozenset({ERR_NOT_REGISTERED, ERR_UNKNOWN_SPEAKER, ERR_NO_SPEAKERS})

# Next action after a result (section 5.2), as named constants.
ACTION_NONE = "none"
ACTION_HELLO_THEN_RETRY = "hello_then_retry"
ACTION_RECHOOSE_SPEAKERS = "rechoose_speakers"
ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN = "wait_for_change_or_cooldown"
ACTION_FIX_PACKET = "fix_packet"


class PacketError(ValueError):
    """A packet breaks section 4. `path` is the field path House Voice uses in `error`."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


def build_packet(
    items: Sequence[tuple[str, str]], *, source: str, lang: str
) -> dict[str, Any]:
    """Build a version 1 packet (section 4). Items are sorted alarm, warn, ok.

    Raises PacketError with the field path that House Voice would name.
    """
    if not source or source != source.lower() or not source.replace("_", "").isalnum():
        raise PacketError("source", "must be a lowercase identifier")
    if not (len(lang) == 2 and lang.isascii() and lang.isalpha() and lang.islower()):
        raise PacketError("lang", "must be two lowercase ASCII letters")
    if not 1 <= len(items) <= MAX_ITEMS:
        raise PacketError("items", f"needs 1 to {MAX_ITEMS} items")

    checked: list[tuple[str, str]] = []
    for index, (status, text) in enumerate(items):
        if status not in STATUS_ORDER:
            raise PacketError(f"items[{index}].status", "must be alarm, warn or ok")
        cleaned = text.strip()
        if not cleaned:
            raise PacketError(f"items[{index}].text", "must not be empty")
        if len(cleaned) > MAX_TEXT:
            raise PacketError(f"items[{index}].text", f"at most {MAX_TEXT} characters")
        if "\n" in cleaned:
            raise PacketError(f"items[{index}].text", "must be one line")
        checked.append((status, cleaned))

    ordered = sorted(checked, key=lambda item: STATUS_ORDER[item[0]])
    return {
        "version": PACKET_VERSION,
        "source": source,
        "lang": lang,
        "items": [{"status": status, "text": text} for status, text in ordered],
    }


def fingerprint(packet: Mapping[str, Any], speakers: Sequence[str]) -> str:
    """Stable identity of one push: the packet and the speakers it goes to (section 2.3)."""
    return json.dumps(
        {"packet": packet, "speakers": sorted(speakers)},
        sort_keys=True,
        ensure_ascii=False,
    )


@dataclass
class _Sent:
    fingerprint: str
    sent_at: float
    result: str


@dataclass
class BriefingMemory:
    """Last push per key (one key per briefing kind). Decides when a push is due."""

    cooldown_sec: float = DEFAULT_COOLDOWN_SEC
    _last: dict[str, _Sent] = field(default_factory=dict)

    def is_due(self, key: str, fp: str, now: float) -> bool:
        """Due when nothing was sent for this key, when the packet or speakers changed,
        or when the cooldown has passed since the last push (section 2.3)."""
        last = self._last.get(key)
        if last is None or last.fingerprint != fp:
            return True
        return now - last.sent_at >= self.cooldown_sec

    def record(self, key: str, fp: str, now: float, result: str) -> None:
        """Remember what House Voice answered for this push."""
        self._last[key] = _Sent(fingerprint=fp, sent_at=now, result=result)

    def on_hello_accepted(self) -> None:
        """A `not_registered` push is sent once more after a successful hello (section 5.2)."""
        for key, last in list(self._last.items()):
            if last.result == RESULT_REJECTED:
                del self._last[key]

    def last_result(self, key: str) -> str | None:
        last = self._last.get(key)
        return last.result if last else None


@dataclass(frozen=True)
class Outcome:
    """What one answered push means for the integration (section 5.2 and 8.5)."""

    spoken: bool
    contact: bool
    action: str
    fallback_recommended: bool


def interpret_response(response: Mapping[str, Any] | None) -> Outcome:
    """Read one push answer. No answer (None) is not contact (section 3.4)."""
    if not response:
        return Outcome(False, False, ACTION_NONE, False)
    result = response.get("result")
    if result not in ALL_RESULTS:
        return Outcome(False, False, ACTION_NONE, False)

    if result == RESULT_SPOKEN:
        return Outcome(True, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, False)
    if result == RESULT_DRY_RUN:
        return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, False)
    if result == RESULT_DROPPED_QUIET:
        return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, False)
    if result == RESULT_DROPPED_HOME:
        return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, True)

    # rejected
    error = response.get("error")
    if error == ERR_NOT_REGISTERED:
        # Not contact: an unregistered source is not known to House Voice (section 8.5).
        return Outcome(False, False, ACTION_HELLO_THEN_RETRY, False)
    if error == ERR_UNKNOWN_SPEAKER:
        return Outcome(False, True, ACTION_RECHOOSE_SPEAKERS, False)
    if error == ERR_NO_SPEAKERS:
        return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, True)
    return Outcome(False, True, ACTION_FIX_PACKET, True)


def hello_accepted(response: Mapping[str, Any] | None) -> bool:
    """A hello counts only when answered with accepted: true (section 8.3)."""
    if not response:
        return False
    return response.get("accepted") is True
