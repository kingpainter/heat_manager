"""Tests for repeat-merging in the event log (coordinator/event_log.py).

Pure functions, so no Home Assistant fixtures are needed.
"""

import importlib.util
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path

_SRC = (
    Path(__file__).resolve().parents[3]
    / "custom_components"
    / "heat_manager"
    / "coordinator"
    / "event_log.py"
)
_spec = importlib.util.spec_from_file_location("event_log_under_test", _SRC)
event_log = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(event_log)
merge_repeat = event_log.merge_repeat
EVENT_MERGE_SCAN = event_log.EVENT_MERGE_SCAN

T0 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def _event(key="window_open", room="Kokken", reason="window"):
    return {
        "description": f"{key} {room}",
        "reason": "",
        "type": "window",
        "key": key,
        "params": {"room": room},
        "reason_key": reason,
    }


def _logged(event, at):
    return {
        "time": at.strftime("%H:%M"),
        **event,
        "timestamp": at.isoformat(),
        "count": 1,
    }


def test_empty_log_does_not_merge():
    log = deque(maxlen=200)
    assert merge_repeat(log, _event(), T0) is False


def test_repeat_within_window_merges_and_moves_to_top():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(room="Badevaerelse"), T0))
    log.appendleft(
        _logged(_event(key="door_closed_between", room="X"), T0 + timedelta(minutes=1))
    )
    later = T0 + timedelta(minutes=5)
    assert merge_repeat(log, _event(room="Badevaerelse"), later) is True
    assert len(log) == 2
    top = log[0]
    assert top["key"] == "window_open"
    assert top["count"] == 2
    assert top["timestamp"] == later.isoformat()
    assert top["time"] == "12:05"


def test_repeat_chain_keeps_counting():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(), T0))
    for minutes in (5, 10, 15):
        assert merge_repeat(log, _event(), T0 + timedelta(minutes=minutes)) is True
    assert len(log) == 1
    assert log[0]["count"] == 4


def test_different_params_do_not_merge():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(room="Kokken"), T0))
    assert merge_repeat(log, _event(room="Stuen"), T0 + timedelta(minutes=1)) is False


def test_different_key_or_reason_do_not_merge():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(key="window_open"), T0))
    assert (
        merge_repeat(log, _event(key="window_closed"), T0 + timedelta(minutes=1))
        is False
    )
    assert merge_repeat(log, _event(reason="door"), T0 + timedelta(minutes=1)) is False


def test_outside_window_does_not_merge():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(), T0))
    late = T0 + event_log.EVENT_MERGE_WINDOW + timedelta(seconds=1)
    assert merge_repeat(log, _event(), late) is False


def test_match_beyond_scan_depth_does_not_merge():
    log = deque(maxlen=200)
    log.appendleft(_logged(_event(), T0))
    for i in range(EVENT_MERGE_SCAN):
        log.appendleft(
            _logged(_event(key="other", room=f"R{i}"), T0 + timedelta(seconds=i + 1))
        )
    assert merge_repeat(log, _event(), T0 + timedelta(minutes=1)) is False


def test_entry_without_timestamp_does_not_merge_or_crash():
    log = deque(maxlen=200)
    log.appendleft(
        {
            "key": "window_open",
            "params": {"room": "Kokken"},
            "reason_key": "window",
            "type": "window",
        }
    )
    assert merge_repeat(log, _event(), T0) is False


def test_restored_entry_without_count_starts_at_two():
    log = deque(maxlen=200)
    restored = _logged(_event(), T0)
    del restored["count"]
    log.appendleft(restored)
    assert merge_repeat(log, _event(), T0 + timedelta(minutes=2)) is True
    assert log[0]["count"] == 2
