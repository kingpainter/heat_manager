"""
Tests for the PID write-entity gate (v0.74.3, P4).

A short `unavailable` on the write entity only skips the tick and keeps the
PID integral. `off` resets at once, and a long outage resets after
TRV_UNAVAILABLE_RESET_SEC. The helper is tested directly with a controlled
clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from custom_components.heat_manager.const import TRV_UNAVAILABLE_RESET_SEC
from custom_components.heat_manager.coordinator import HeatManagerCoordinator
from custom_components.heat_manager.coordinator import pid as pid_module

_T0 = datetime(2026, 12, 20, 18, 0, 0, tzinfo=timezone.utc)
_ID = "climate.kitchen_homekit"


@pytest.fixture
def clock(monkeypatch):
    now = {"t": _T0}
    monkeypatch.setattr(pid_module, "utcnow", lambda: now["t"])
    return now


def _coord() -> MagicMock:
    coord = MagicMock()
    coord._write_unavailable_since = {}
    coord._skip_pid_write_tick = HeatManagerCoordinator._skip_pid_write_tick.__get__(
        coord, type(coord)
    )
    return coord


def _state(value: str | None) -> MagicMock | None:
    if value is None:
        return None
    st = MagicMock()
    st.state = value
    return st


def test_usable_state_writes_and_clears_timer(clock):
    coord = _coord()
    coord._write_unavailable_since[_ID] = _T0 - timedelta(seconds=100)
    pid = MagicMock()

    assert coord._skip_pid_write_tick(pid, _ID, _state("heat")) is False
    assert _ID not in coord._write_unavailable_since
    pid.reset.assert_not_called()


def test_short_unavailable_skips_tick_without_reset(clock):
    coord = _coord()
    pid = MagicMock()

    assert coord._skip_pid_write_tick(pid, _ID, _state("unavailable")) is True
    pid.reset.assert_not_called()


def test_unavailable_still_short_at_just_under_threshold_no_reset(clock):
    coord = _coord()
    pid = MagicMock()
    coord._skip_pid_write_tick(pid, _ID, _state("unavailable"))

    clock["t"] = _T0 + timedelta(seconds=TRV_UNAVAILABLE_RESET_SEC - 1)
    assert coord._skip_pid_write_tick(pid, _ID, _state("unavailable")) is True
    pid.reset.assert_not_called()


def test_unavailable_at_threshold_resets(clock):
    coord = _coord()
    pid = MagicMock()
    coord._skip_pid_write_tick(pid, _ID, _state("unavailable"))

    clock["t"] = _T0 + timedelta(seconds=TRV_UNAVAILABLE_RESET_SEC)
    assert coord._skip_pid_write_tick(pid, _ID, _state("unavailable")) is True
    pid.reset.assert_called_once()


def test_unknown_is_treated_like_unavailable(clock):
    coord = _coord()
    pid = MagicMock()

    assert coord._skip_pid_write_tick(pid, _ID, _state("unknown")) is True
    pid.reset.assert_not_called()


def test_missing_entity_is_treated_like_unavailable(clock):
    coord = _coord()
    pid = MagicMock()

    assert coord._skip_pid_write_tick(pid, _ID, None) is True
    pid.reset.assert_not_called()


def test_off_resets_at_once_and_clears_timer(clock):
    coord = _coord()
    coord._write_unavailable_since[_ID] = _T0 - timedelta(seconds=50)
    pid = MagicMock()

    assert coord._skip_pid_write_tick(pid, _ID, _state("off")) is True
    pid.reset.assert_called_once()
    assert _ID not in coord._write_unavailable_since


def test_recovery_restarts_the_timer(clock):
    coord = _coord()
    pid = MagicMock()
    coord._skip_pid_write_tick(pid, _ID, _state("unavailable"))

    clock["t"] = _T0 + timedelta(seconds=100)
    assert coord._skip_pid_write_tick(pid, _ID, _state("heat")) is False

    # A new outage must count from its own start, not from the first one.
    clock["t"] = _T0 + timedelta(seconds=150)
    coord._skip_pid_write_tick(pid, _ID, _state("unavailable"))
    clock["t"] = _T0 + timedelta(seconds=200)
    assert coord._skip_pid_write_tick(pid, _ID, _state("unavailable")) is True
    pid.reset.assert_not_called()
