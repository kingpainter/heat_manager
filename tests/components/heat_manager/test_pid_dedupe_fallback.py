"""
Tests for the PID dedupe fallback when a TRV's `temperature` attribute is
missing or unreadable (0.73.2).

Before 0.73.2 a missing attribute was read as 0.0, so every tick re-sent the
setpoint to the cloud. Now the PID compares against the setpoint it last
wrote to that TRV (coordinator.trv_last_written_setpoint).

Reuses the coordinator factory from test_pid_tick.py (same directory, no
package __init__, so the import works under pytest's default prepend mode).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.heat_manager.engine.pid_controller import PidController
from test_pid_tick import _pid_tick, make_coordinator

_HK = "climate.living_room_homekit"


def _setup_missing_attr(coord: MagicMock) -> None:
    """Make the HomeKit write entity report no `temperature` attribute."""
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = {"current_temperature": 20.0}
    cloud = coord.hass.states.get.return_value
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: hk if eid == _HK else cloud
    )
    coord.trv_last_written_setpoint = {}


@pytest.mark.asyncio
async def test_missing_temperature_attr_sends_and_records_setpoint():
    """No readable setpoint and nothing written yet -> send, then remember it."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    _setup_missing_attr(coord)

    await _pid_tick(coord)

    coord.hass.services.async_call.assert_called_once()
    sent = coord.hass.services.async_call.call_args[0][2]["temperature"]
    assert sent > 20.0
    assert coord.trv_last_written_setpoint[_HK] == pytest.approx(sent)


@pytest.mark.asyncio
async def test_missing_temperature_attr_does_not_resend_unchanged_setpoint():
    """Attribute still missing, setpoint unchanged since last write -> no call.

    Uses ki=0 so the proportional-only setpoint is identical on both ticks.
    """
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.pid_controllers["living_room"] = PidController(
        kp=0.5, ki=0.0, kd=0.0, room_name="living_room"
    )
    _setup_missing_attr(coord)

    await _pid_tick(coord)
    assert coord.hass.services.async_call.await_count == 1
    coord.hass.services.async_call.reset_mock()

    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_missing_temperature_attr_sends_when_setpoint_moved():
    """Attribute missing, but the computed setpoint differs from the last
    write by >= 0.5 -> send again."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    _setup_missing_attr(coord)
    coord.trv_last_written_setpoint = {_HK: 10.0}

    await _pid_tick(coord)

    coord.hass.services.async_call.assert_called_once()
