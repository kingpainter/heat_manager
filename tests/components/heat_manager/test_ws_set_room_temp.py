"""
Tests for the panel's manual room temperature (heat_manager/set_room_temp):
the no_write_entity error (0.73.2) and the manual temperature state that
the panel shows (manual_temp, 0.73.4).

The WebSocket handler is unwrapped to its coroutine, so the test calls it
directly with a stub coordinator instead of a real WebSocket connection.
"""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.heat_manager import websocket as ws_module
from custom_components.heat_manager.const import RoomState
from custom_components.heat_manager.coordinator import HeatManagerCoordinator

_ROOM = "Køkken"
_EID = "climate.kitchen"


def _handler():
    return inspect.unwrap(ws_module.ws_set_room_temp)


def _coord(trvs: list[dict], write_entity: str | None) -> MagicMock:
    coord = MagicMock()
    coord.rooms = [{"room_name": _ROOM}]
    coord.get_room_trvs = MagicMock(return_value=trvs)
    coord.get_trv_write_entity = MagicMock(return_value=write_entity)
    coord.trv_needs_cloud_delay = MagicMock(return_value=False)
    coord.async_call_climate_service = AsyncMock()
    coord.async_release_netatmo_room = AsyncMock()
    coord.log_message = MagicMock()
    coord.room_override_source = {}
    coord.room_manual_temp = {}
    coord.room_override_expires_at = {}
    coord.set_room_state = MagicMock()
    return coord


async def _call(monkeypatch, coord: MagicMock, **msg_extra) -> MagicMock:
    entry = MagicMock()
    entry.runtime_data = coord
    monkeypatch.setattr(ws_module, "_get_entry", lambda hass: entry)
    connection = MagicMock()
    msg = {"id": 1, "room_name": _ROOM, **msg_extra}
    await _handler()(MagicMock(), connection, msg)
    return connection


@pytest.mark.asyncio
async def test_no_writable_trv_reports_no_write_entity(monkeypatch):
    coord = _coord([{"climate_entity": _EID}], write_entity=None)

    connection = await _call(monkeypatch, coord, temperature=21.0)

    connection.send_error.assert_called_once()
    assert connection.send_error.call_args.args[1] == "no_write_entity"
    coord.async_call_climate_service.assert_not_called()
    connection.send_result.assert_not_called()


@pytest.mark.asyncio
async def test_set_temperature_writes_and_marks_room_manual(monkeypatch):
    coord = _coord([{"climate_entity": _EID}], write_entity=_EID)

    connection = await _call(monkeypatch, coord, temperature=21.5, duration_min=60)

    coord.async_call_climate_service.assert_awaited_once()
    call = coord.async_call_climate_service.await_args
    assert call.args == ("set_temperature", _EID, {"temperature": 21.5})
    assert call.kwargs == {"needs_delay": False}
    coord.set_room_state.assert_called_once_with(_ROOM, RoomState.OVERRIDE)
    assert coord.room_manual_temp[_ROOM] == 21.5
    assert coord.room_override_source[_ROOM] == "panel"
    assert _ROOM in coord.room_override_expires_at
    result = connection.send_result.call_args.args[1]
    assert result["success"] is True
    assert result["write_entity"] == _EID


@pytest.mark.asyncio
async def test_permanent_override_has_no_expiry(monkeypatch):
    coord = _coord([{"climate_entity": _EID}], write_entity=_EID)
    coord.room_override_expires_at[_ROOM] = MagicMock()

    await _call(monkeypatch, coord, temperature=20.0, duration_min=0)

    assert _ROOM not in coord.room_override_expires_at
    assert coord.room_manual_temp[_ROOM] == 20.0


@pytest.mark.asyncio
async def test_restore_zigbee_room_sends_heat_mode(monkeypatch):
    coord = _coord([{"climate_entity": _EID, "trv_type": "zigbee"}], write_entity=_EID)

    connection = await _call(monkeypatch, coord, temperature=None)

    call = coord.async_call_climate_service.await_args
    assert call.args[0] == "set_hvac_mode"
    assert call.args[2] == {"hvac_mode": "heat"}
    assert connection.send_result.call_args.args[1]["success"] is True


@pytest.mark.asyncio
async def test_unknown_room_is_not_found(monkeypatch):
    coord = _coord([{"climate_entity": _EID}], write_entity=_EID)

    connection = await _call(monkeypatch, coord, room_name="Ukendt", temperature=21.0)

    assert connection.send_error.call_args.args[1] == "not_found"
    coord.async_call_climate_service.assert_not_called()


def test_manual_temp_is_kept_in_override_and_cleared_on_leaving():
    """Uses the real set_room_state(): the panel's manual temperature stays
    while the room is in OVERRIDE and is dropped when it returns to normal."""
    coord = MagicMock()
    coord.room_states = {}
    coord.room_override_source = {_ROOM: "panel"}
    coord.room_override_expires_at = {}
    coord.room_override_since = {}
    coord.room_manual_temp = {_ROOM: 21.5}
    coord.async_update_listeners = MagicMock()
    coord.set_room_state = HeatManagerCoordinator.set_room_state.__get__(
        coord, type(coord)
    )

    coord.set_room_state(_ROOM, RoomState.OVERRIDE)
    assert coord.room_manual_temp[_ROOM] == 21.5

    coord.set_room_state(_ROOM, RoomState.NORMAL)
    assert _ROOM not in coord.room_manual_temp
    assert _ROOM not in coord.room_override_source


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [0.0, 33.0, "warm"])
async def test_out_of_range_temperature_is_rejected(monkeypatch, bad):
    """Audit 12.4: set_room_temp bounds the requested temperature."""
    coord = _coord([{"climate_entity": _EID}], write_entity=_EID)

    connection = await _call(monkeypatch, coord, temperature=bad)

    connection.send_error.assert_called_once()
    assert connection.send_error.call_args[0][1] == "invalid_value"
    coord.async_call_climate_service.assert_not_called()
