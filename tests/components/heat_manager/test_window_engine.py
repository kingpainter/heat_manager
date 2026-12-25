"""Tests for engine/window_engine.py — B1, B2, B3 regression + core behaviour."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from _texts import english_text

from custom_components.heat_manager.const import (
    CONF_TRVS,
    ControllerState,
    RoomState,
)
from custom_components.heat_manager.engine.window_engine import WindowEngine
from custom_components.heat_manager.migrations import migrate_room_to_trvs

# ── Coordinator factory ───────────────────────────────────────────────────────


def _make_coordinator(rooms=None, someone_home=True, config=None):
    coordinator = MagicMock()
    coordinator.house_voice.async_wants_mobile_fallback = AsyncMock(return_value=True)
    coordinator.text = english_text
    coordinator.hass = MagicMock()
    coordinator.hass.services.async_call = AsyncMock()

    # v0.64.0: window sources (contact sensors + opt-in Netatmo open_window)
    # are resolved by the coordinator — bind the real helpers.
    from custom_components.heat_manager.coordinator import (
        HeatManagerCoordinator as _HMC,
    )

    for _name in ("get_room_window_sources", "is_window_source_open"):
        setattr(
            coordinator,
            _name,
            getattr(_HMC, _name).__get__(coordinator, type(coordinator)),
        )

    # 2026-09: production code now routes every climate service call through
    # coordinator.async_call_climate_service() (shared Netatmo lock/pacing —
    # see coordinator.py) instead of calling hass.services.async_call
    # directly. Forward it exactly like the real method does, so every
    # existing assertion on coordinator.hass.services.async_call below
    # keeps working unchanged; needs_delay is ignored here since these
    # tests don't assert on pacing/timing.
    async def _async_call_climate_service(
        service, entity_id, data=None, *, needs_delay=True
    ):
        call_data = {"entity_id": entity_id, **(data or {})}
        return await coordinator.hass.services.async_call(
            "climate", service, call_data, blocking=True
        )

    coordinator.async_call_climate_service = AsyncMock(
        side_effect=_async_call_climate_service
    )

    # v0.63.0: per-room Netatmo restore goes through
    # async_release_netatmo_room() (clear_temperature_setting on the owning
    # integration) instead of the home-level preset_mode: schedule.
    async def _release(entity_id):
        return await coordinator.hass.services.async_call(
            "net_trv",
            "clear_temperature_setting",
            {"entity_id": entity_id},
            blocking=True,
        )

    coordinator.async_release_netatmo_room = AsyncMock(side_effect=_release)

    coordinator.rooms = rooms or []
    coordinator.config = config or {
        "notify_service": "",
        "notify_windows": False,
        "window_warning_min": 30,
    }

    coordinator.someone_home = MagicMock(return_value=someone_home)
    coordinator.get_climate_entity = MagicMock(return_value="climate.kitchen")
    coordinator.get_write_entity = MagicMock(return_value="climate.kitchen")
    coordinator.get_room_co2_threshold = MagicMock(return_value=900)
    coordinator.get_room_co2 = MagicMock(return_value=None)
    coordinator.is_raining = MagicMock(return_value=False)
    coordinator.get_precipitation = MagicMock(return_value=None)
    coordinator.get_wind_speed = MagicMock(return_value=None)
    coordinator.set_room_state = MagicMock()
    coordinator.get_room_state = MagicMock(return_value=RoomState.NORMAL)
    coordinator.async_update_listeners = MagicMock()

    coordinator.controller = MagicMock()
    coordinator.controller.state = ControllerState.ON
    coordinator.controller.manual_away = False

    # B18: window_engine now fans commands out over get_room_trvs() /
    # get_room_write_entities() instead of reading room-level flat fields
    # directly. Default to the same flat-mirror migration the real
    # coordinator uses at read time, so every existing single-TRV test
    # (built with _make_room()'s flat fields) keeps sending to exactly the
    # same entity as before.
    def _room_trvs(room_name):
        room = next(
            (r for r in coordinator.rooms if r.get("room_name") == room_name), None
        )
        if room is None:
            return []
        return migrate_room_to_trvs(room).get(CONF_TRVS, [])

    def _room_write_entities(room_name):
        entities = [
            trv.get("homekit_climate_entity") or trv.get("climate_entity")
            for trv in _room_trvs(room_name)
        ]
        return [e for e in entities if e]

    coordinator.get_room_trvs = MagicMock(side_effect=_room_trvs)
    coordinator.get_room_write_entities = MagicMock(side_effect=_room_write_entities)

    return coordinator


def _make_room(
    name="Kitchen",
    climate="climate.kitchen",
    sensors=None,
    away_temp=10.0,
    delay=5,
):
    return {
        "room_name": name,
        "climate_entity": climate,
        "window_sensors": sensors or ["binary_sensor.kitchen_window"],
        "away_temp_override": away_temp,
        "window_delay_min": delay,
    }


def _sensor_state(is_open: bool) -> MagicMock:
    state = MagicMock()
    state.state = "on" if is_open else "off"
    return state


# ── Bug B1: entity ID typo prevention ────────────────────────────────────────


def test_bug_b1_sensor_map_strips_no_leading_dots():
    """
    Regression test for B1.
    The old YAML had '.binary_sensor.lukas_vindue_contact' (leading dot).
    Entity IDs in config now come from the HA entity selector — they never
    contain a leading dot. This test verifies that the sensor map built by
    the engine stores the IDs exactly as configured, with no transformation
    that could hide a bad entity ID.
    """
    rooms = [
        _make_room(
            name="Lukas",
            sensors=["binary_sensor.lukas_vindue_contact"],
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)
    engine = WindowEngine(coordinator)

    assert "binary_sensor.lukas_vindue_contact" in engine._sensor_to_room
    assert engine._sensor_to_room["binary_sensor.lukas_vindue_contact"] == "Lukas"


def test_bug_b1_leading_dot_entity_id_is_not_found_in_sensor_map():
    """
    If someone somehow passes a leading-dot entity ID, it will not match any
    real HA state and will simply not appear in sensor_to_room as a valid key.
    This verifies the engine does not silently paper over bad IDs.
    """
    rooms = [
        _make_room(
            name="Lukas",
            sensors=[".binary_sensor.lukas_vindue_contact"],  # Bad ID
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)
    engine = WindowEngine(coordinator)

    # The bad ID is stored as-is — it will never match a real HA state
    assert ".binary_sensor.lukas_vindue_contact" in engine._sensor_to_room
    # The correct ID should NOT be there
    assert "binary_sensor.lukas_vindue_contact" not in engine._sensor_to_room


# ── Bug B2: 30-min warning actually fires ────────────────────────────────────


@pytest.mark.asyncio
async def test_bug_b2_warning_sent_after_30_minutes():
    """
    Regression test for B2.
    Old behaviour: 30-min trigger was defined but had no choose-branch.
    New behaviour: async_tick sends an escalation notification after threshold.
    """
    from homeassistant.util.dt import utcnow

    rooms = [_make_room()]
    coordinator = _make_coordinator(
        rooms=rooms,
        config={
            "notify_service": "notify.test",
            "notify_windows": True,
            "window_warning_min": 30,
        },
    )
    engine = WindowEngine(coordinator)

    # Simulate window has been open for 35 minutes
    engine._window_opened_at["Kitchen"] = utcnow() - timedelta(minutes=35)
    engine._warning_sent["Kitchen"] = False

    await engine.async_tick()

    # Warning notification should have been sent
    coordinator.hass.services.async_call.assert_awaited_once()
    call_args = coordinator.hass.services.async_call.call_args
    assert "notify" in call_args.args[0]
    assert (
        "35" in call_args.args[2]["message"]
        or "Kitchen" in call_args.args[2]["message"]
    )
    assert engine._warning_sent["Kitchen"] is True


@pytest.mark.asyncio
async def test_bug_b2_warning_not_sent_twice():
    """B2: Warning must only be sent once per window-open event."""
    from homeassistant.util.dt import utcnow

    rooms = [_make_room()]
    coordinator = _make_coordinator(
        rooms=rooms,
        config={
            "notify_service": "notify.test",
            "notify_windows": True,
            "window_warning_min": 30,
        },
    )
    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = utcnow() - timedelta(minutes=40)
    engine._warning_sent["Kitchen"] = True  # Already sent

    await engine.async_tick()

    # Should NOT send again
    coordinator.hass.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_bug_b2_no_warning_before_threshold():
    """B2: No warning should fire before the 30-min threshold."""
    from homeassistant.util.dt import utcnow

    rooms = [_make_room()]
    coordinator = _make_coordinator(
        rooms=rooms,
        config={
            "notify_service": "notify.test",
            "notify_windows": True,
            "window_warning_min": 30,
        },
    )
    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = utcnow() - timedelta(minutes=10)
    engine._warning_sent["Kitchen"] = False

    await engine.async_tick()

    coordinator.hass.services.async_call.assert_not_awaited()


# ── Bug B3: window close checks presence before restoring ────────────────────


@pytest.mark.asyncio
async def test_bug_b3_window_close_restores_schedule_when_someone_home():
    """
    Regression test for B3.
    Old behaviour: closing a window always restored to 'schedule'.
    New behaviour: restores only if someone is home.
    """
    rooms = [_make_room(sensors=["binary_sensor.kitchen_window"])]
    coordinator = _make_coordinator(rooms=rooms, someone_home=True)

    # Sensor is closed
    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))

    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = MagicMock()
    engine._warning_sent["Kitchen"] = False

    await engine._close_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_awaited_once_with(
        "net_trv",
        "clear_temperature_setting",
        {"entity_id": "climate.kitchen"},
        blocking=True,
    )
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.NORMAL)


@pytest.mark.asyncio
async def test_bug_b3_window_close_leaves_away_when_nobody_home():
    """
    B3 FIX: If nobody is home when the window closes, the room must
    stay in AWAY state — not be restored to schedule.
    """
    rooms = [_make_room(sensors=["binary_sensor.kitchen_window"])]
    coordinator = _make_coordinator(rooms=rooms, someone_home=False)

    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))

    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = MagicMock()

    await engine._close_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    # Climate service must NOT be called
    coordinator.hass.services.async_call.assert_not_awaited()
    # Room state should be set to AWAY, not NORMAL
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.AWAY)


# ── Window open: sets temperature ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_open_after_delay_sets_away_temperature():
    rooms = [_make_room(away_temp=10.0)]
    coordinator = _make_coordinator(rooms=rooms)

    sensor_state = MagicMock()
    sensor_state.state = "on"
    coordinator.hass.states.get = MagicMock(return_value=sensor_state)

    engine = WindowEngine(coordinator)

    await engine._open_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_awaited_once_with(
        "climate",
        "set_temperature",
        {"entity_id": "climate.kitchen", "temperature": 10.0},
        blocking=True,
    )
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.WINDOW_OPEN)


@pytest.mark.asyncio
async def test_open_aborts_if_sensor_already_closed():
    """If the sensor closed during the delay, no action should be taken."""
    rooms = [_make_room()]
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))

    engine = WindowEngine(coordinator)
    await engine._open_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_not_awaited()


# ── get_open_windows ──────────────────────────────────────────────────────────


def test_get_open_windows_returns_only_open_rooms():
    rooms = [
        _make_room("Kitchen", sensors=["binary_sensor.kitchen_window"]),
        _make_room(
            "Lukas", climate="climate.lukas", sensors=["binary_sensor.lukas_window"]
        ),
    ]
    coordinator = _make_coordinator(rooms=rooms)

    def state_for(entity_id):
        if entity_id == "binary_sensor.lukas_window":
            return _sensor_state(is_open=True)
        return _sensor_state(is_open=False)

    coordinator.hass.states.get = MagicMock(side_effect=state_for)

    engine = WindowEngine(coordinator)
    result = engine.get_open_windows()

    assert result == ["Lukas"]
    assert "Kitchen" not in result


# ── Guarded: blocked when OFF ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_open_after_delay_blocked_when_controller_off():
    rooms = [_make_room()]
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.controller.state = ControllerState.OFF

    sensor_state = MagicMock()
    sensor_state.state = "on"
    coordinator.hass.states.get = MagicMock(return_value=sensor_state)

    engine = WindowEngine(coordinator)
    await engine._open_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_close_after_delay_blocked_when_controller_paused():
    rooms = [_make_room()]
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.controller.state = ControllerState.PAUSE

    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))

    engine = WindowEngine(coordinator)
    await engine._close_after_delay("binary_sensor.kitchen_window", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_not_awaited()


# ── Bug B16: multi-sensor rooms must not restore heating early ─────────────────


@pytest.mark.asyncio
async def test_bug_b16_close_does_not_restore_while_second_sensor_still_open():
    """
    Regression test for B16.
    Room has two window sensors. Sensor A closes (triggering this call) but
    sensor B is still open. Heating must NOT be restored yet.
    """
    rooms = [
        _make_room(
            sensors=["binary_sensor.kitchen_window_a", "binary_sensor.kitchen_window_b"]
        )
    ]
    coordinator = _make_coordinator(rooms=rooms, someone_home=True)

    def state_for(entity_id):
        if entity_id == "binary_sensor.kitchen_window_a":
            return _sensor_state(is_open=False)  # just closed
        if entity_id == "binary_sensor.kitchen_window_b":
            return _sensor_state(is_open=True)  # still open
        return None

    coordinator.hass.states.get = MagicMock(side_effect=state_for)

    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = MagicMock()
    engine._warning_sent["Kitchen"] = False

    await engine._close_after_delay("binary_sensor.kitchen_window_a", "Kitchen", 0)

    # Heating must stay suppressed — no service call, no state change
    coordinator.hass.services.async_call.assert_not_awaited()
    coordinator.set_room_state.assert_not_called()
    # Window-open bookkeeping must NOT be cleared while B is still open
    assert "Kitchen" in engine._window_opened_at


@pytest.mark.asyncio
async def test_bug_b16_close_restores_once_all_sensors_closed():
    """
    B16: Once every sensor in the room reports closed, heating is restored
    as before (B3 behaviour unaffected for the fully-closed case).
    """
    rooms = [
        _make_room(
            sensors=["binary_sensor.kitchen_window_a", "binary_sensor.kitchen_window_b"]
        )
    ]
    coordinator = _make_coordinator(rooms=rooms, someone_home=True)
    coordinator.hass.states.get = MagicMock(
        return_value=_sensor_state(is_open=False)  # both sensors closed
    )

    engine = WindowEngine(coordinator)
    engine._window_opened_at["Kitchen"] = MagicMock()
    engine._warning_sent["Kitchen"] = False

    await engine._close_after_delay("binary_sensor.kitchen_window_b", "Kitchen", 0)

    coordinator.hass.services.async_call.assert_awaited_once_with(
        "net_trv",
        "clear_temperature_setting",
        {"entity_id": "climate.kitchen"},
        blocking=True,
    )
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.NORMAL)
    assert "Kitchen" not in engine._window_opened_at


def test_bug_b16_all_room_sensors_closed_helper():
    """Direct unit test of the new _all_room_sensors_closed() helper."""
    rooms = [
        _make_room(
            name="Lukas",
            climate="climate.lukas",
            sensors=["binary_sensor.lukas_window_a", "binary_sensor.lukas_window_b"],
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)

    def state_for(entity_id):
        if entity_id == "binary_sensor.lukas_window_a":
            return _sensor_state(is_open=False)
        if entity_id == "binary_sensor.lukas_window_b":
            return _sensor_state(is_open=True)
        return None

    coordinator.hass.states.get = MagicMock(side_effect=state_for)
    engine = WindowEngine(coordinator)

    assert engine._all_room_sensors_closed("Lukas") is False

    # Now both closed
    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))
    assert engine._all_room_sensors_closed("Lukas") is True


# ── Bug B19: closing one sensor must not disturb a still-needed suppression ─


@pytest.mark.asyncio
async def test_bug_b19_close_does_not_cancel_pending_open_task_while_second_sensor_still_open():
    """
    Regression test for B19.
    Room has two window sensors. Sensor A closes (triggering _schedule_close)
    while sensor B is still open. The room's pending open-suppression task
    must be left untouched, and no close countdown should start — otherwise
    heating is never turned down even though B remains open (this is what
    happened in the field: a room aired out for 20 minutes never had its
    TRV turned down because a sibling sensor's close event cancelled the
    pending open-suppression task without anything replacing it).
    """
    rooms = [
        _make_room(
            sensors=["binary_sensor.kitchen_window_a", "binary_sensor.kitchen_window_b"]
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)

    def state_for(entity_id):
        if entity_id == "binary_sensor.kitchen_window_a":
            return _sensor_state(is_open=False)  # just closed
        if entity_id == "binary_sensor.kitchen_window_b":
            return _sensor_state(is_open=True)  # still open
        return None

    coordinator.hass.states.get = MagicMock(side_effect=state_for)

    engine = WindowEngine(coordinator)

    pending_open_task = MagicMock()
    pending_open_task.done.return_value = False
    engine._open_tasks["Kitchen"] = pending_open_task

    await engine._schedule_close("binary_sensor.kitchen_window_a")

    # The pending open task must survive untouched.
    pending_open_task.cancel.assert_not_called()
    assert engine._open_tasks["Kitchen"] is pending_open_task
    # No close countdown should have been started either.
    assert "Kitchen" not in engine._close_tasks


@pytest.mark.asyncio
async def test_bug_b19_close_proceeds_when_all_sensors_closed():
    """
    B19: When the closing sensor is genuinely the last open one in the room,
    _schedule_close() must still cancel the (now-stale) open task and start
    the close countdown, exactly as before this fix.
    """
    rooms = [
        _make_room(
            sensors=["binary_sensor.kitchen_window_a", "binary_sensor.kitchen_window_b"]
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.hass.states.get = MagicMock(
        return_value=_sensor_state(is_open=False)  # both sensors closed
    )

    engine = WindowEngine(coordinator)

    pending_open_task = MagicMock()
    pending_open_task.done.return_value = False
    engine._open_tasks["Kitchen"] = pending_open_task

    await engine._schedule_close("binary_sensor.kitchen_window_b")

    pending_open_task.cancel.assert_called_once()
    assert "Kitchen" in engine._close_tasks


# ── B18: multi-TRV grouping — same command fanned out to every TRV ───────────


def _make_room_with_trvs(name, trvs, sensors=None):
    return {
        "room_name": name,
        "trvs": trvs,
        "window_sensors": sensors or ["binary_sensor.kitchen_window"],
        "away_temp_override": 10.0,
        "window_delay_min": 5,
    }


@pytest.mark.asyncio
async def test_open_after_delay_sends_to_every_trv_in_multi_trv_room():
    rooms = [
        _make_room_with_trvs(
            "Living room",
            [
                {"climate_entity": "climate.living_room"},
                {"climate_entity": "climate.living_room_trv2"},
            ],
        )
    ]
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.get_climate_entity = MagicMock(return_value="climate.living_room")

    sensor_state = MagicMock()
    sensor_state.state = "on"
    coordinator.hass.states.get = MagicMock(return_value=sensor_state)

    engine = WindowEngine(coordinator)
    await engine._open_after_delay("binary_sensor.kitchen_window", "Living room", 0)

    calls = coordinator.hass.services.async_call.await_args_list
    assert len(calls) == 2
    sent = {c.args[2]["entity_id"]: c.args[2]["temperature"] for c in calls}
    assert set(sent) == {"climate.living_room", "climate.living_room_trv2"}
    assert sent["climate.living_room"] == sent["climate.living_room_trv2"]
    coordinator.set_room_state.assert_called_once_with(
        "Living room", RoomState.WINDOW_OPEN
    )


@pytest.mark.asyncio
async def test_close_after_delay_sends_to_every_trv_in_multi_trv_room():
    rooms = [
        _make_room_with_trvs(
            "Living room",
            [
                {"climate_entity": "climate.living_room", "trv_type": "netatmo"},
                {
                    "climate_entity": "climate.living_room_trv2",
                    "trv_type": "zigbee",
                },
            ],
        )
    ]
    coordinator = _make_coordinator(rooms=rooms, someone_home=True)
    coordinator.hass.states.get = MagicMock(return_value=_sensor_state(is_open=False))

    engine = WindowEngine(coordinator)
    engine._window_opened_at["Living room"] = MagicMock()
    engine._warning_sent["Living room"] = False

    await engine._close_after_delay("binary_sensor.kitchen_window", "Living room", 0)

    calls = coordinator.hass.services.async_call.await_args_list
    assert len(calls) == 2
    by_entity = {c.args[2]["entity_id"]: c for c in calls}
    assert by_entity["climate.living_room"].args[1] == "clear_temperature_setting"
    assert by_entity["climate.living_room_trv2"].args[1] == "set_hvac_mode"
    coordinator.set_room_state.assert_called_once_with("Living room", RoomState.NORMAL)
