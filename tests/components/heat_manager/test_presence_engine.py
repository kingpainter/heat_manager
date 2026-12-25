"""Tests for engine/presence_engine.py — B4 regression + core behaviour."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.heat_manager.const import (
    CONF_TRVS,
    ControllerState,
    RoomState,
)
from custom_components.heat_manager.engine.presence_engine import PresenceEngine
from custom_components.heat_manager.migrations import migrate_room_to_trvs

# ── Coordinator factory ───────────────────────────────────────────────────────


def _make_coordinator(
    persons=None,
    rooms=None,
    someone_home=False,
    any_window_open=False,
    alarm_panel=None,
    config=None,
):
    coordinator = MagicMock()
    coordinator.house_voice.async_wants_mobile_fallback = AsyncMock(return_value=True)
    coordinator.hass = MagicMock()
    coordinator.hass.services.async_call = AsyncMock()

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
    coordinator.hass.states.get = MagicMock(return_value=None)

    coordinator.persons = persons or []
    coordinator.rooms = rooms or []
    coordinator.alarm_panel = alarm_panel
    coordinator.config = config or {
        "notify_service": "",
        "notify_presence": False,
        "grace_day_min": 30,
        "grace_night_min": 15,
        "night_start_hour": 23,
        "night_end_hour": 7,
    }

    coordinator.someone_home = MagicMock(return_value=someone_home)
    coordinator.any_window_open = MagicMock(return_value=any_window_open)
    coordinator.get_climate_entity = MagicMock(return_value="climate.kitchen")
    coordinator.get_write_entity = MagicMock(return_value="climate.kitchen")
    coordinator.get_room_state = MagicMock(
        return_value=RoomState.AWAY
    )  # must be AWAY to trigger restore
    coordinator.set_room_state = MagicMock()
    coordinator.async_update_listeners = MagicMock()

    coordinator.controller = MagicMock()
    coordinator.controller.state = ControllerState.ON
    coordinator.controller.manual_away = False

    # B18: presence_engine now fans commands out over get_room_trvs()
    # instead of reading room-level flat fields directly. Default to the
    # same flat-mirror migration the real coordinator uses at read time,
    # so every existing single-TRV test (built with _make_room()'s flat
    # fields) keeps sending to exactly the same entity as before.
    def _default_get_room_trvs(room_name):
        room = next(
            (r for r in coordinator.rooms if r.get("room_name") == room_name), None
        )
        if room is None:
            return []
        return migrate_room_to_trvs(room).get(CONF_TRVS, [])

    coordinator.get_room_trvs = MagicMock(side_effect=_default_get_room_trvs)

    return coordinator


def _make_person(entity_id="person.flemming", tracking=True):
    return {"person_entity": entity_id, "person_tracking": tracking}


def _make_room(name="Kitchen", climate="climate.kitchen"):
    return {"room_name": name, "climate_entity": climate, "window_sensors": []}


# ── Arrival: windows closed → schedule restored ───────────────────────────────


@pytest.mark.asyncio
async def test_arrival_with_windows_closed_restores_schedule():
    coordinator = _make_coordinator(
        persons=[_make_person()],
        rooms=[_make_room()],
        someone_home=True,
        any_window_open=False,
    )
    engine = PresenceEngine(coordinator)

    await engine._handle_arrival()

    coordinator.hass.services.async_call.assert_awaited_once_with(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.kitchen", "preset_mode": "schedule"},
        blocking=True,
    )
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.NORMAL)


# ── Arrival: windows open → notify, no schedule restore ──────────────────────


@pytest.mark.asyncio
async def test_arrival_with_windows_open_does_not_restore_schedule():
    coordinator = _make_coordinator(
        persons=[_make_person()],
        rooms=[_make_room()],
        someone_home=True,
        any_window_open=True,
        config={
            "notify_service": "notify.test",
            "notify_presence": True,
            "grace_day_min": 30,
            "grace_night_min": 15,
            "night_start_hour": 23,
            "night_end_hour": 7,
        },
    )
    engine = PresenceEngine(coordinator)

    await engine._handle_arrival()

    # Climate set_preset_mode must NOT have been called — windows are open
    # (a notification call to notify.test IS expected, but no climate control)
    climate_calls = [
        c
        for c in coordinator.hass.services.async_call.await_args_list
        if c.args[0] == "climate"
    ]
    assert len(climate_calls) == 0


# ── Departure: everyone left → grace timer starts ────────────────────────────


@pytest.mark.asyncio
async def test_departure_starts_grace_timer_when_nobody_home():
    coordinator = _make_coordinator(
        persons=[_make_person()],
        rooms=[_make_room()],
        someone_home=False,
    )
    engine = PresenceEngine(coordinator)

    await engine._handle_departure()

    assert engine._all_left_at is not None
    assert engine._grace_timer_task is not None
    engine._cancel_grace_timer()


# ── Departure: someone still home → no timer ─────────────────────────────────


@pytest.mark.asyncio
async def test_departure_does_not_start_timer_if_someone_home():
    coordinator = _make_coordinator(
        persons=[_make_person()],
        someone_home=True,
    )
    engine = PresenceEngine(coordinator)

    await engine._handle_departure()

    assert engine._all_left_at is None
    assert engine._grace_timer_task is None


# ── Away: correct preset called on all rooms ──────────────────────────────────


@pytest.mark.asyncio
async def test_set_all_away_sends_home_preset_once_and_marks_all_rooms():
    """v0.63.0 (F6): away is a HOME-level Netatmo preset — one call, but
    every room is marked AWAY."""
    rooms = [
        _make_room("Kitchen", "climate.kitchen"),
        _make_room("Living room", "climate.living_room"),
    ]
    coordinator = _make_coordinator(rooms=rooms)

    state_mock = MagicMock()
    state_mock.attributes = {"preset_mode": "schedule"}
    coordinator.hass.states.get = MagicMock(return_value=state_mock)

    engine = PresenceEngine(coordinator)
    await engine._set_all_away()

    assert coordinator.hass.services.async_call.await_count == 1
    marked = {c.args[0] for c in coordinator.set_room_state.call_args_list}
    assert marked == {"Kitchen", "Living room"}


# ── restore_all_schedule: skips WINDOW_OPEN rooms ────────────────────────────


@pytest.mark.asyncio
async def test_restore_all_schedule_skips_window_open_rooms():
    rooms = [
        _make_room("Kitchen", "climate.kitchen"),
        _make_room("Lukas", "climate.lukas"),
    ]
    coordinator = _make_coordinator(rooms=rooms)

    def get_room_state(name):
        if name == "Lukas":
            return RoomState.WINDOW_OPEN
        return RoomState.AWAY

    coordinator.get_room_state = MagicMock(side_effect=get_room_state)

    engine = PresenceEngine(coordinator)
    await engine._restore_all_schedule()

    # Only Kitchen should have been restored — Lukas is WINDOW_OPEN
    calls = coordinator.hass.services.async_call.await_args_list
    entity_ids = [c.args[2]["entity_id"] for c in calls]
    assert "climate.kitchen" in entity_ids
    assert "climate.lukas" not in entity_ids


# ── Bug B4: alarm disarmed → re-evaluates presence ───────────────────────────


@pytest.mark.asyncio
async def test_bug_b4_alarm_disarmed_restores_heating_when_someone_home():
    """
    Regression test for B4.
    Old behaviour: alarm disarm had no handler — heating stayed off forever.
    New behaviour: disarm re-evaluates presence and restores if someone is home.
    """
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        someone_home=True,
        any_window_open=False,
        alarm_panel="alarm_control_panel.alarmo",
    )
    engine = PresenceEngine(coordinator)

    # Simulate alarm disarmed event
    new_state = MagicMock()
    new_state.state = "disarmed"
    event = MagicMock()
    event.data = {
        "entity_id": "alarm_control_panel.alarmo",
        "new_state": new_state,
        "old_state": MagicMock(state="armed_away"),
    }

    await engine._async_handle_alarm_change(event)

    # Heating should have been restored to schedule
    coordinator.hass.services.async_call.assert_awaited_once_with(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.kitchen", "preset_mode": "schedule"},
        blocking=True,
    )


@pytest.mark.asyncio
async def test_bug_b4_alarm_disarmed_does_nothing_when_nobody_home():
    """
    B4 edge case: alarm disarms but nobody is actually home yet.
    Heating should NOT be restored.
    """
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        someone_home=False,
        alarm_panel="alarm_control_panel.alarmo",
    )
    engine = PresenceEngine(coordinator)

    new_state = MagicMock()
    new_state.state = "disarmed"
    event = MagicMock()
    event.data = {
        "entity_id": "alarm_control_panel.alarmo",
        "new_state": new_state,
        "old_state": MagicMock(state="armed_away"),
    }

    await engine._async_handle_alarm_change(event)

    coordinator.hass.services.async_call.assert_not_awaited()


# ── v0.67.7: configurable alarm away states ─────────────────────────────────


def _alarm_event(new: str, old: str) -> MagicMock:
    event = MagicMock()
    event.data = {
        "entity_id": "alarm_control_panel.alarmo",
        "new_state": MagicMock(state=new),
        "old_state": MagicMock(state=old),
    }
    return event


@pytest.mark.asyncio
async def test_armed_home_does_not_set_away_by_default():
    """Default away states = armed_away only: arming 'home' leaves heat on."""
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        someone_home=False,
        alarm_panel="alarm_control_panel.alarmo",
    )
    engine = PresenceEngine(coordinator)
    engine._set_all_away = AsyncMock()

    await engine._async_handle_alarm_change(_alarm_event("armed_home", "disarmed"))

    engine._set_all_away.assert_not_awaited()


@pytest.mark.asyncio
async def test_custom_away_state_sets_away():
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        alarm_panel="alarm_control_panel.alarmo",
        config={"alarm_away_states": ["armed_away", "armed_night"]},
    )
    engine = PresenceEngine(coordinator)
    engine._set_all_away = AsyncMock()

    await engine._async_handle_alarm_change(_alarm_event("armed_night", "disarmed"))

    engine._set_all_away.assert_awaited_once()


@pytest.mark.asyncio
async def test_unselected_armed_state_resumes_heating_when_someone_home():
    """armed_away → armed_home (not selected) resumes heating, like disarm."""
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        someone_home=True,
        alarm_panel="alarm_control_panel.alarmo",
        config={"alarm_away_states": ["armed_away"]},
    )
    engine = PresenceEngine(coordinator)
    engine._set_all_away = AsyncMock()
    engine._restore_all_schedule = AsyncMock()

    await engine._async_handle_alarm_change(_alarm_event("armed_home", "armed_away"))

    engine._set_all_away.assert_not_awaited()
    engine._restore_all_schedule.assert_awaited_once()


@pytest.mark.asyncio
async def test_selected_armed_home_does_not_resume_heating():
    """If the user picks armed_home as 'away', it must not also resume."""
    coordinator = _make_coordinator(
        rooms=[_make_room()],
        someone_home=True,
        alarm_panel="alarm_control_panel.alarmo",
        config={"alarm_away_states": ["armed_away", "armed_home"]},
    )
    engine = PresenceEngine(coordinator)
    engine._set_all_away = AsyncMock()
    engine._restore_all_schedule = AsyncMock()

    await engine._async_handle_alarm_change(_alarm_event("armed_home", "disarmed"))

    engine._set_all_away.assert_awaited_once()
    engine._restore_all_schedule.assert_not_awaited()


def test_alarm_away_states_ignores_unknown_and_accepts_string():
    coordinator = _make_coordinator(config={"alarm_away_states": "armed_vacation"})
    assert PresenceEngine(coordinator)._alarm_away_states() == {"armed_vacation"}
    coordinator = _make_coordinator(config={"alarm_away_states": ["bogus"]})
    assert PresenceEngine(coordinator)._alarm_away_states() == frozenset()


# ── force_room_on service ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_force_room_on_sets_schedule():
    coordinator = _make_coordinator(rooms=[_make_room()])
    coordinator.any_window_open = MagicMock(return_value=False)
    engine = PresenceEngine(coordinator)

    await engine.force_room_on("Kitchen")

    coordinator.hass.services.async_call.assert_awaited_once_with(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.kitchen", "preset_mode": "schedule"},
        blocking=True,
    )
    coordinator.set_room_state.assert_called_once_with("Kitchen", RoomState.NORMAL)


@pytest.mark.asyncio
async def test_force_room_on_unknown_room_logs_warning():
    coordinator = _make_coordinator()
    coordinator.get_climate_entity = MagicMock(return_value=None)
    engine = PresenceEngine(coordinator)

    # Should not raise — just log a warning
    await engine.force_room_on("NonExistentRoom")

    coordinator.hass.services.async_call.assert_not_awaited()


# ── Grace period day/night selection ─────────────────────────────────────────


def test_grace_period_returns_night_value_during_night_hours():
    coordinator = _make_coordinator(
        config={
            "grace_day_min": 30,
            "grace_night_min": 15,
            "night_start_hour": 23,
            "night_end_hour": 7,
            "notify_service": "",
        }
    )
    engine = PresenceEngine(coordinator)

    # 2026-09-16: day/night is decided on LOCAL time (local_now), not UTC —
    # night_start/end_hour are local wall-clock hours.
    with patch(
        "custom_components.heat_manager.engine.presence_engine.local_now"
    ) as mock_now:
        mock_now.return_value.hour = 2  # 02:00 — night
        result = engine._grace_period_minutes()

    assert result == 15


def test_grace_period_returns_day_value_during_day_hours():
    coordinator = _make_coordinator(
        config={
            "grace_day_min": 30,
            "grace_night_min": 15,
            "night_start_hour": 23,
            "night_end_hour": 7,
            "notify_service": "",
        }
    )
    engine = PresenceEngine(coordinator)

    with patch(
        "custom_components.heat_manager.engine.presence_engine.local_now"
    ) as mock_now:
        mock_now.return_value.hour = 14  # 14:00 — day
        result = engine._grace_period_minutes()

    assert result == 30


# ── Guarded: blocked when OFF ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_set_all_away_blocked_when_controller_off():
    coordinator = _make_coordinator(rooms=[_make_room()])
    coordinator.controller.state = ControllerState.OFF
    engine = PresenceEngine(coordinator)

    await engine._set_all_away()

    coordinator.hass.services.async_call.assert_not_awaited()


# ── B18: multi-TRV grouping — same command fanned out to every TRV ───────────


def _make_room_with_trvs(name, trvs):
    """A room shaped by the config/options flow's per-TRV UI (CONF_TRVS
    present) — no flat mirror fields needed, matching what
    migrate_room_to_trvs() produces after a room is edited that way."""
    return {"room_name": name, "trvs": trvs, "window_sensors": []}


@pytest.mark.asyncio
async def test_set_all_away_sends_to_every_trv_in_multi_trv_room():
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
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.hass.states.get = MagicMock(return_value=None)
    engine = PresenceEngine(coordinator)

    await engine._set_all_away()

    calls = coordinator.hass.services.async_call.await_args_list
    assert len(calls) == 2
    by_entity = {c.args[2]["entity_id"]: c for c in calls}
    assert by_entity["climate.living_room"].args[1] == "set_preset_mode"
    assert by_entity["climate.living_room"].args[2]["preset_mode"] == "away"
    assert by_entity["climate.living_room_trv2"].args[1] == "set_hvac_mode"
    assert by_entity["climate.living_room_trv2"].args[2]["hvac_mode"] == "off"
    coordinator.set_room_state.assert_called_with("Living room", RoomState.AWAY)


@pytest.mark.asyncio
async def test_restore_all_schedule_sends_to_every_trv_in_multi_trv_room():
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
    coordinator = _make_coordinator(rooms=rooms)
    engine = PresenceEngine(coordinator)

    await engine._restore_all_schedule()

    calls = coordinator.hass.services.async_call.await_args_list
    assert len(calls) == 2
    entity_ids = {c.args[2]["entity_id"] for c in calls}
    assert entity_ids == {"climate.living_room", "climate.living_room_trv2"}
    coordinator.set_room_state.assert_called_once_with("Living room", RoomState.NORMAL)


@pytest.mark.asyncio
async def test_force_room_on_multi_trv_sends_to_every_trv():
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
    coordinator = _make_coordinator(rooms=rooms)
    coordinator.any_window_open = MagicMock(return_value=False)
    engine = PresenceEngine(coordinator)

    await engine.force_room_on("Living room")

    calls = coordinator.hass.services.async_call.await_args_list
    assert len(calls) == 2
    entity_ids = {c.args[2]["entity_id"] for c in calls}
    assert entity_ids == {"climate.living_room", "climate.living_room_trv2"}
    coordinator.set_room_state.assert_called_once_with("Living room", RoomState.NORMAL)


# ── Bug B20: HA/integration restart must not spam a "welcome home" push ─────


@pytest.mark.asyncio
async def test_bug_b20_initial_presence_restore_is_scheduled_with_notify_false():
    """
    Regression test for B20.
    _check_initial_presence() (run once from __init__ on every HA restart
    and every integration reload) must schedule _restore_all_schedule()
    with notify=False. Before this fix it called _restore_all_schedule()
    with only force=True, which meant every restart while someone was home
    pushed "Heating resumed — welcome home" to the phone even though
    nothing had actually happened — heating was simply being re-synced.
    """
    # _check_initial_presence() is a no-op without any tracked persons
    # (nothing to sync against), so the fixture needs one.
    coordinator = _make_coordinator(
        persons=[_make_person()], rooms=[_make_room()], someone_home=True
    )

    with patch.object(
        PresenceEngine, "_restore_all_schedule", MagicMock()
    ) as mock_restore:
        PresenceEngine(coordinator)

    mock_restore.assert_called_once_with(force=True, notify=False)


@pytest.mark.asyncio
async def test_bug_b20_restore_all_schedule_notify_false_still_restores_but_does_not_notify():
    """
    B20: notify=False must still perform the real climate restore calls
    (the startup re-sync itself is still needed — a TRV can genuinely be
    stuck in away/off from before the restart) but must not call the
    notify service.
    """
    rooms = [_make_room()]
    coordinator = _make_coordinator(
        rooms=rooms,
        someone_home=True,
        config={
            "notify_service": "notify.mobile_app_flemming_mobil",
            "notify_presence": True,
        },
    )
    coordinator.get_room_state = MagicMock(return_value=RoomState.AWAY)

    engine = PresenceEngine(coordinator)
    await engine._restore_all_schedule(force=True, notify=False)

    calls = coordinator.hass.services.async_call.await_args_list
    # Heating was genuinely restored...
    assert any(c.args[0] == "climate" for c in calls)
    # ...but nothing was sent to the notify service.
    assert not any(c.args[0] == "notify" for c in calls)


@pytest.mark.asyncio
async def test_bug_b20_restore_all_schedule_default_notify_true_unchanged():
    """
    B20: a genuine arrival or alarm disarm calls _restore_all_schedule()
    with the default notify=True and must keep notifying exactly as
    before this fix — only the startup re-sync path is silenced.
    """
    rooms = [_make_room()]
    coordinator = _make_coordinator(
        rooms=rooms,
        someone_home=True,
        config={
            "notify_service": "notify.mobile_app_flemming_mobil",
            "notify_presence": True,
        },
    )
    coordinator.get_room_state = MagicMock(return_value=RoomState.AWAY)

    engine = PresenceEngine(coordinator)
    await engine._restore_all_schedule()

    calls = coordinator.hass.services.async_call.await_args_list
    assert any(c.args[0] == "notify" for c in calls)


# ── v0.74.5: away_active flag for the panel's Fravær button ──────────────────


@pytest.mark.asyncio
async def test_away_active_set_when_rooms_go_away_and_cleared_on_restore():
    rooms = [_make_room("Kitchen", "climate.kitchen")]
    coordinator = _make_coordinator(rooms=rooms, someone_home=True)
    state_mock = MagicMock()
    state_mock.attributes = {"preset_mode": "schedule"}
    coordinator.hass.states.get = MagicMock(return_value=state_mock)

    engine = PresenceEngine(coordinator)
    assert engine.away_active is False

    await engine._set_all_away()
    assert engine.away_active is True

    await engine._restore_all_schedule(force=True, notify=False)
    assert engine.away_active is False
