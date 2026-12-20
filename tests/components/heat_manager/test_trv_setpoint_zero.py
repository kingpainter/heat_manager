"""
Tests for treating a TRV setpoint of 0 as unreadable (0.73.6).

Netatmo reports `temperature: 0` for a moment right after a schedule switch.
Before 0.73.6 the PID read that as the real setpoint and re-sent its target
every tick. Now 0 counts as unreadable, so the PID falls back to the setpoint
it last wrote.

Reuses the coordinator factory from test_pid_tick.py, the same way
test_pid_dedupe_fallback.py does.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from test_pid_tick import _pid_tick, make_coordinator

from custom_components.heat_manager.engine.pid_controller import PidController
from custom_components.heat_manager.engine.trv_reading import readable_trv_setpoint

_HK = "climate.living_room_homekit"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (21.0, 21.0),
        ("17.5", 17.5),
        (10, 10.0),
        (0, None),
        (0.0, None),
        (-3.0, None),
        (None, None),
        ("abc", None),
    ],
)
def test_readable_trv_setpoint(raw, expected):
    assert readable_trv_setpoint(raw) == expected


def _set_hk(coord: MagicMock, attrs: dict) -> MagicMock:
    """Point the HomeKit write entity at a mutable state with `attrs`."""
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = attrs
    cloud = coord.hass.states.get.return_value
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: hk if eid == _HK else cloud
    )
    return hk


@pytest.mark.asyncio
async def test_zero_setpoint_does_not_resend_target():
    """A transient 0 on the TRV, with the setpoint unchanged since the last
    write, must not cause a new write."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.pid_controllers["living_room"] = PidController(
        kp=0.5, ki=0.0, kd=0.0, room_name="living_room"
    )
    coord.trv_last_written_setpoint = {}
    hk = _set_hk(coord, {"current_temperature": 20.0})

    await _pid_tick(coord)
    assert coord.hass.services.async_call.await_count == 1
    coord.hass.services.async_call.reset_mock()

    hk.attributes = {"current_temperature": 20.0, "temperature": 0.0}
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_real_setpoint_change_still_sends():
    """A readable setpoint that differs by >= 0.5 from the computed value
    still triggers a write, so the fix does not hide real changes."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    _set_hk(coord, {"current_temperature": 20.0, "temperature": 15.0})

    await _pid_tick(coord)

    coord.hass.services.async_call.assert_called_once()
