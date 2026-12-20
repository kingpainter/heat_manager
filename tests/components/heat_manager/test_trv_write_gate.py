"""
Tests for the cloud write rate limit (v0.74.0, P3).

The pure decision function is tested directly with explicit times. One PID
test checks that a cloud write inside the interval is held back, and that a
local write is never gated.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from homeassistant.util.dt import utcnow
from test_pid_tick import _pid_tick, make_coordinator

from custom_components.heat_manager.engine.pid_controller import PidController
from custom_components.heat_manager.engine.trv_write_gate import should_write_setpoint

_T0 = datetime(2026, 12, 20, 18, 0, 0, tzinfo=timezone.utc)
_HK = "climate.living_room_homekit"


def _gate(**overrides) -> bool:
    args = {
        "now": _T0,
        "last_write_at": _T0 - timedelta(seconds=600),
        "last_written": 22.0,
        "new_setpoint": 22.5,
        "current_temp": 20.0,
        "min_interval_sec": 300.0,
        "min_state_sec": 600.0,
        "bypass_delta": 2.0,
    }
    args.update(overrides)
    return should_write_setpoint(**args)


def test_first_write_always_allowed():
    assert _gate(last_write_at=None, last_written=None)


def test_no_previous_value_allowed_even_if_recent():
    assert _gate(last_written=None, last_write_at=_T0)


def test_inside_interval_small_change_blocked():
    assert not _gate(last_write_at=_T0 - timedelta(seconds=120))


def test_exactly_at_interval_allowed():
    assert _gate(last_write_at=_T0 - timedelta(seconds=300))


def test_big_change_bypasses_interval():
    assert _gate(
        last_write_at=_T0 - timedelta(seconds=10),
        last_written=22.0,
        new_setpoint=24.5,
    )


def test_change_exactly_at_bypass_delta_bypasses():
    assert _gate(
        last_write_at=_T0 - timedelta(seconds=10),
        last_written=22.0,
        new_setpoint=24.0,
    )


def test_state_flip_inside_state_window_blocked():
    # Last write 400 s ago (past the 300 s interval, before the 600 s state
    # window). 20.5 is heating against a 20.0 room, 19.9 is released. The
    # change is 0.6 °C, below the 2 °C bypass, so only the state rule applies.
    assert not _gate(
        last_write_at=_T0 - timedelta(seconds=400),
        last_written=20.5,
        new_setpoint=19.9,
        current_temp=20.0,
    )


def test_state_flip_after_state_window_allowed():
    assert _gate(
        last_write_at=_T0 - timedelta(seconds=700),
        last_written=20.5,
        new_setpoint=19.9,
        current_temp=20.0,
    )


def test_same_state_within_state_window_allowed_after_interval():
    # Both heating (above 20 °C), past the interval: no flip, so allowed.
    assert _gate(
        last_write_at=_T0 - timedelta(seconds=400),
        last_written=22.0,
        new_setpoint=22.2,
        current_temp=20.0,
    )


@pytest.mark.asyncio
async def test_cloud_write_inside_interval_is_held_back():
    """Netatmo-style room: a small change 60 s after the last cloud write is
    not sent. The PID still runs and last_expected_setpoint is still set."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.pid_controllers["living_room"] = PidController(
        kp=0.5, ki=0.0, kd=0.0, room_name="living_room"
    )
    coord.trv_needs_cloud_delay = MagicMock(return_value=True)
    coord.trv_last_written_setpoint = {_HK: 23.0}
    coord.trv_last_write_at = {_HK: utcnow() - timedelta(seconds=60)}
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = {"current_temperature": 20.0, "temperature": 10.0}
    cloud = coord.hass.states.get.return_value
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: hk if eid == _HK else cloud
    )

    await _pid_tick(coord)

    coord.hass.services.async_call.assert_not_called()
    coord.record_trv_write_blocked.assert_called_once()
    blocked_id, blocked_value = coord.record_trv_write_blocked.call_args.args
    assert blocked_id == _HK
    assert blocked_value == coord.last_expected_setpoint["living_room"]
    assert coord.last_expected_setpoint["living_room"] > 0.0


@pytest.mark.asyncio
async def test_local_write_is_never_gated():
    """needs_delay False (local HomeKit/Zigbee): the same recent write does
    not block the write."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.pid_controllers["living_room"] = PidController(
        kp=0.5, ki=0.0, kd=0.0, room_name="living_room"
    )
    coord.trv_needs_cloud_delay = MagicMock(return_value=False)
    coord.trv_last_written_setpoint = {_HK: 23.0}
    coord.trv_last_write_at = {_HK: utcnow() - timedelta(seconds=60)}
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = {"current_temperature": 20.0, "temperature": 10.0}
    cloud = coord.hass.states.get.return_value
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: hk if eid == _HK else cloud
    )

    await _pid_tick(coord)

    coord.hass.services.async_call.assert_called_once()
    coord.record_trv_write_blocked.assert_not_called()
