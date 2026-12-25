"""Tests for coordinator/status_engine.py: appear delay, clear delay, TTL,
restart grace and ordering. Pure logic, no Home Assistant needed."""

from __future__ import annotations

from custom_components.heat_manager.coordinator.status_engine import (
    CLEAR_SEC,
    GRACE_SEC,
    StatusEngine,
)


def _item(iid: str, severity: str = "warning") -> dict:
    return {
        "id": iid,
        "severity": severity,
        "icon": "⚠",
        "message": f"{iid} problem",
        "key": f"issue.{iid}",
        "params": {},
    }


def test_critical_shows_immediately_even_in_grace() -> None:
    eng = StatusEngine(started_at=0.0)
    shown = eng.update([_item("boom", "critical")], now=1.0)
    assert [i["id"] for i in shown] == ["boom"]


def test_warning_waits_for_appear_delay() -> None:
    eng = StatusEngine(started_at=0.0)
    t0 = GRACE_SEC + 100.0
    assert eng.update([_item("w")], now=t0) == []
    assert eng.update([_item("w")], now=t0 + 29.0) == []
    assert [i["id"] for i in eng.update([_item("w")], now=t0 + 30.0)] == ["w"]


def test_flicker_before_appear_restarts_the_clock() -> None:
    eng = StatusEngine(started_at=0.0)
    t0 = GRACE_SEC + 100.0
    eng.update([_item("w")], now=t0)
    eng.update([], now=t0 + 10.0)  # gone before it ever showed
    assert eng.update([_item("w")], now=t0 + 15.0) == []
    assert eng.update([_item("w")], now=t0 + 40.0) == []
    assert [i["id"] for i in eng.update([_item("w")], now=t0 + 45.0)] == ["w"]


def test_shown_item_stays_for_clear_delay_after_it_stops() -> None:
    eng = StatusEngine(started_at=0.0)
    t0 = GRACE_SEC + 100.0
    eng.update([_item("w")], now=t0)
    eng.update([_item("w")], now=t0 + 30.0)  # now visible
    assert eng.update([], now=t0 + 40.0)  # still held
    assert eng.update([], now=t0 + 40.0 + CLEAR_SEC - 1) != []
    assert eng.update([], now=t0 + 40.0 + CLEAR_SEC) == []


def test_reappearing_within_clear_window_keeps_it_visible() -> None:
    eng = StatusEngine(started_at=0.0)
    t0 = GRACE_SEC + 100.0
    eng.update([_item("w")], now=t0)
    eng.update([_item("w")], now=t0 + 30.0)
    eng.update([], now=t0 + 40.0)
    assert [i["id"] for i in eng.update([_item("w")], now=t0 + 80.0)] == ["w"]
    # Gone again: the clear clock starts from the new absence, not the old one.
    assert eng.update([], now=t0 + 100.0) != []


def test_grace_after_start_hides_warnings_but_not_critical() -> None:
    eng = StatusEngine(started_at=0.0)
    eng.update([_item("w"), _item("c", "critical")], now=10.0)
    shown = eng.update([_item("w"), _item("c", "critical")], now=100.0)
    assert [i["id"] for i in shown] == ["c"]
    shown = eng.update([_item("w"), _item("c", "critical")], now=GRACE_SEC + 10.0)
    assert {i["id"] for i in shown} == {"c", "w"}


def test_order_is_critical_then_warning_then_info() -> None:
    eng = StatusEngine(started_at=0.0)
    t0 = GRACE_SEC + 100.0
    raw = [_item("i", "info"), _item("w"), _item("c", "critical")]
    eng.update(raw, now=t0)
    shown = eng.update(raw, now=t0 + 30.0)
    assert [i["severity"] for i in shown] == ["critical", "warning", "info"]


def test_returned_items_keep_the_payload_shape() -> None:
    eng = StatusEngine(started_at=0.0)
    raw = _item("c", "critical")
    shown = eng.update([raw], now=1.0)
    assert shown == [raw]
    assert set(shown[0]) == {"id", "severity", "icon", "message", "key", "params"}
