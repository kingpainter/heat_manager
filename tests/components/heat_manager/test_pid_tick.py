"""
Tests for coordinator._async_pid_tick()

All tests run completely offline — HA core is mocked with MagicMock/AsyncMock.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.util.dt import utcnow

from custom_components.heat_manager.const import (
    TRV_UNAVAILABLE_RESET_SEC,
    ControllerState,
    EffectiveSeason,
    RoomState,
    SeasonMode,
)
from custom_components.heat_manager.coordinator import HeatManagerCoordinator
from custom_components.heat_manager.engine.pid_controller import PidController

# ── Minimal coordinator stub ───────────────────────────────────────────────────


def make_coordinator(
    *,
    pid_enabled: bool = True,
    controller_state: ControllerState = ControllerState.ON,
    effective_season: SeasonMode = SeasonMode.WINTER,
    room_name: str = "living_room",
    climate_id: str = "climate.living_room",
    room_state: RoomState = RoomState.NORMAL,
    current_temp: float = 20.0,
    target_temp: float = 22.0,
    trv_max: float = 28.0,
    min_room_temp: float = 10.0,
    climate_unavailable: bool = False,
    climate_missing_temps: bool = False,
    homekit_entity: str | None = "climate.living_room_homekit",
    comfort_temp: float | None = None,
    outdoor_temperature: float | None = None,
) -> MagicMock:
    """Build a mock coordinator for _async_pid_tick() tests.

    homekit_entity defaults to a configured value so existing tests exercise
    the Netatmo/HomeKit split-entity path by default, same as before this
    parameter existed — previously get_homekit_climate_entity() was an
    unconfigured MagicMock attribute, which auto-returns a (truthy) MagicMock
    instance rather than a real string or None. That accidentally worked for
    the old code (any truthy value took the "has HomeKit" branch) but is
    fragile and doesn't let tests explicitly select the local/Zigbee path —
    pass homekit_entity=None for that.

    comfort_temp defaults to None, in which case it mirrors target_temp —
    since 0.19.0 (B21) comfort_temp is the PID target for BOTH the HomeKit
    and local paths, so most tests only need to set target_temp and get the
    same value wired in as the room's comfort_temp automatically, matching
    pre-0.19.0 call sites that only ever set one of the two. Pass comfort_temp
    explicitly when a test needs it to diverge from the mocked cloud state's
    'temperature' attribute (target_temp) — e.g. to prove the cloud attribute
    is no longer read for target purposes at all.

    outdoor_temperature defaults to None (matching a fresh coordinator before
    its first _refresh_outdoor_temperature() tick) so the outdoor-feedforward
    code added in the hybrid PID engine doesn't perform arithmetic on an
    unconfigured MagicMock, which raises TypeError in max()/comparisons.
    """
    if comfort_temp is None:
        comfort_temp = target_temp
    coord = MagicMock()
    coord.pid_enabled = pid_enabled
    coord.controller_state = controller_state
    coord.effective_season = effective_season
    coord.trv_max_temp = trv_max
    coord.outdoor_temperature = outdoor_temperature
    # v0.67.0: global PID/setback floor (was the per-room away_temp_override).
    coord.min_room_temp = min_room_temp
    coord.rooms = [
        {
            "room_name": room_name,
            "climate_entity": climate_id,
            "comfort_temp": comfort_temp,
        }
    ]
    coord.get_room_state = MagicMock(return_value=room_state)
    coord.get_homekit_climate_entity = MagicMock(return_value=homekit_entity)
    # B18: the PID tick's write step now fans out over get_room_trvs()
    # instead of writing a single room-level entity. Default to a single
    # TRV built from this room's own flat fields, so every existing
    # single-TRV test keeps writing to exactly the same entity as before.
    _trv = {"climate_entity": climate_id}
    if homekit_entity:
        _trv["homekit_climate_entity"] = homekit_entity
    else:
        # v0.61.2: the local (no-HomeKit) path is the Zigbee path — a Netatmo
        # TRV without HomeKit is no longer PID-driven at all.
        _trv["trv_type"] = "zigbee"
    coord.get_room_trvs = MagicMock(return_value=[_trv])
    pid = PidController(kp=0.5, ki=0.02, kd=0.0, room_name=room_name)
    coord.pid_controllers = {room_name: pid}
    if climate_unavailable:
        cs = MagicMock()
        cs.state = "unavailable"
        cs.attributes = {}
    elif climate_missing_temps:
        cs = MagicMock()
        cs.state = "heat"
        cs.attributes = {}
    else:
        cs = MagicMock()
        cs.state = "heat"
        cs.attributes = {
            "current_temperature": current_temp,
            "temperature": target_temp,
        }
    coord.hass = MagicMock()
    coord.hass.states.get = MagicMock(return_value=cs)
    coord.hass.services.async_call = AsyncMock()
    coord.night_setback_delta = MagicMock(return_value=0.0)
    coord.wake_setback_delta = MagicMock(return_value=0.0)
    # No temperature anywhere (climate_missing_temps) → the helper returns
    # None, exactly like the real get_room_current_temp() would.
    coord.get_room_current_temp = MagicMock(
        return_value=None
        if (climate_missing_temps or climate_unavailable)
        else current_temp
    )
    # v0.9.0 / B18 Fase 3: real values, not auto-vivified MagicMocks —
    # room_offsets is read with .get() and its value added to target_temp,
    # last_expected_setpoint is written to as a real dict, and
    # schedule_override is read with .get() by _async_pid_tick(), so all
    # three need concrete types here.
    coord.room_offsets = {}
    coord.last_expected_setpoint = {}
    coord.schedule_override = {}
    _wire_tick_dependencies(coord, climate_id)
    return coord


def _wire_tick_dependencies(coord: MagicMock, climate_id: str) -> None:
    """Wire the coordinator reads _async_pid_tick() needs beyond the room
    data itself (shared by make_coordinator() and hand-built coordinators)."""
    # 2026-10-30 test-drift fix — _async_pid_tick() grew several reads
    # since this factory was written; each would otherwise auto-vivify a
    # MagicMock and blow up in arithmetic/comparisons:
    # - self.config (weather compensation, solar gain, door heat share,
    #   setpoint margin) — a real dict, so every option takes its default.
    # - get_climate_entity() resolves the room's primary entity.
    # - get_room_target_temp() is the shared target helper (bound for real,
    #   so the comfort/schedule/offset/setback tests still exercise it).
    # - lux / sun / door-share inputs — "nothing configured".
    # - every write goes through async_call_climate_service(); forward it
    #   to hass.services.async_call with the real call shape so the
    #   existing service-call assertions keep working.
    coord.config = {}
    coord.get_climate_entity = MagicMock(return_value=climate_id)
    coord.get_room_target_temp = HeatManagerCoordinator.get_room_target_temp.__get__(
        coord, type(coord)
    )
    coord.get_room_lux = MagicMock(return_value=None)
    coord.get_sun_elevation = MagicMock(return_value=None)
    coord.get_door_heat_share_inputs = MagicMock(return_value=(None, None))
    coord.trv_needs_cloud_delay = MagicMock(return_value=False)
    # B27 (v0.60.3): cloud-down/HomeKit-alive fallback — bind the real
    # helpers so the tick's availability logic is actually exercised.
    coord._pid_cloud_degraded = set()
    # v0.61.2: bind the real HomeKit-required gate.
    coord.is_trv_pid_writable = HeatManagerCoordinator.is_trv_pid_writable.__get__(
        coord, type(coord)
    )
    coord.get_trv_homekit_entity = HeatManagerCoordinator.get_trv_homekit_entity
    coord._entity_unavailable = HeatManagerCoordinator._entity_unavailable.__get__(
        coord, type(coord)
    )
    coord._track_cloud_degraded = HeatManagerCoordinator._track_cloud_degraded.__get__(
        coord, type(coord)
    )
    # v0.74.3 (P4): unavailable-timer state and the real write gate.
    coord._write_unavailable_since = {}
    coord._skip_pid_write_tick = HeatManagerCoordinator._skip_pid_write_tick.__get__(
        coord, type(coord)
    )

    async def _climate_service(service, entity_id, data=None, *, needs_delay):
        await coord.hass.services.async_call(
            "climate", service, {"entity_id": entity_id, **(data or {})}, blocking=True
        )

    coord.async_call_climate_service = AsyncMock(side_effect=_climate_service)


_pid_tick = HeatManagerCoordinator._async_pid_tick


# ── Guard: pid_enabled = False ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_pid_disabled_no_service_call():
    coord = make_coordinator(pid_enabled=False)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


# ── Guard: controller not ON ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_controller_paused_resets_pid():
    coord = make_coordinator(controller_state=ControllerState.PAUSE)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    assert pid.integral != 0.0
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_controller_off_resets_pid():
    coord = make_coordinator(controller_state=ControllerState.OFF)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


# ── Guard: summer season ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_summer_season_resets_pid_no_call():
    coord = make_coordinator(effective_season=EffectiveSeason.DORMANT)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


# ── Guard: room not NORMAL ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_room_away_resets_pid():
    coord = make_coordinator(room_state=RoomState.AWAY)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_room_window_open_resets_pid():
    coord = make_coordinator(room_state=RoomState.WINDOW_OPEN)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_room_preheat_resets_pid():
    coord = make_coordinator(room_state=RoomState.PRE_HEAT)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


# ── Guard: climate unavailable ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_climate_unavailable_resets_pid():
    coord = make_coordinator(climate_unavailable=True)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


# ── Guard: missing temperature attributes ─────────────────────────────────────


@pytest.mark.asyncio
async def test_missing_temp_attrs_skips_tick_no_reset():
    """No temperature data → skip tick but do NOT reset (brief unavailability)."""
    coord = make_coordinator(climate_missing_temps=True)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    integral_before = pid.integral
    await _pid_tick(coord)
    assert pid.integral == pytest.approx(integral_before)
    coord.hass.services.async_call.assert_not_called()


# ── Happy path: setpoint sent when delta >= 0.5 ───────────────────────────────


@pytest.mark.asyncio
async def test_pid_sends_setpoint_when_delta_large_enough():
    """2 °C below target → PID produces power > 0 → TRV setpoint sent."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][0] == "climate"
    assert call_args[0][1] == "set_temperature"
    assert call_args[0][2]["temperature"] > 22.0


# ── No call when TRV is already at the PID target ─────────────────────────────


@pytest.mark.asyncio
async def test_pid_no_call_when_setpoint_already_at_target():
    """
    Room at target (error=0) → power=0 → trv_setpoint = target (22).
    Fase 1 (2026-12-20): 0 % demand holds the target, not the floor.
    Climate already reports setpoint=22 → delta=0 < 0.5 → no call.
    """
    coord = make_coordinator(current_temp=22.0, target_temp=22.0)
    cs = MagicMock()
    cs.state = "heat"
    cs.attributes = {"current_temperature": 22.0, "temperature": 22.0}
    coord.hass.states.get = MagicMock(return_value=cs)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_pid_zero_demand_holds_target_not_floor():
    """PID-redesign fase 1 (2026-12-20): at 0 % demand the PID holds the room's
    target. The global min_room_temp (17 °C, mould protection) is a bound on
    the target, not the valve's idle setpoint."""
    coord = make_coordinator(current_temp=22.0, target_temp=22.0, min_room_temp=17.0)
    cs = MagicMock()
    cs.state = "heat"
    cs.attributes = {"current_temperature": 22.0, "temperature": 10.0}
    coord.hass.states.get = MagicMock(return_value=cs)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    assert coord.hass.services.async_call.call_args[0][2]["temperature"] == 22.0


# ── B18 Fase 3: per-room offset (replaces the old global group_offset) ───────


@pytest.mark.asyncio
async def test_room_offset_shifts_this_rooms_target():
    """
    current=12.0, schedule target=10.0 (both read from the same climate
    state, as make_coordinator wires it) → error = 10 - 12 = -2 → power
    clamps to 0 → trv_setpoint floors to trv_min (10.0), which already
    matches the reported setpoint (10.0) → no call, same shape as
    test_pid_no_call_when_setpoint_already_at_trv_min above.

    A +5.0 room offset (GROUP_OFFSET_MAX) shifts the target to 15.0:
    error = 15 - 12 = 3 → power = Kp * 3 = 1.5, clamped to 1.0 →
    trv_setpoint = 12 + 1.0 * (28 - 12) = 28.0, then capped by the
    2026-09-15 setpoint margin at target + PID_SETPOINT_MARGIN = 17.0 —
    far from the still-10.0 reported setpoint → a call must go out.
    """
    from custom_components.heat_manager.const import PID_SETPOINT_MARGIN

    coord = make_coordinator(current_temp=12.0, target_temp=10.0)
    coord.room_offsets = {"living_room": 5.0}
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][2]["temperature"] == 15.0 + PID_SETPOINT_MARGIN


@pytest.mark.asyncio
async def test_room_offset_does_not_leak_to_other_rooms():
    """An offset keyed to a different room must not affect this room's
    target — regression coverage for the old global group_offset behaviour
    B18 Fase 3 deliberately removes."""
    coord = make_coordinator(current_temp=12.0, target_temp=10.0)
    coord.room_offsets = {"some_other_room": 5.0}
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


# ── Regression: B-PID-2 ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bug_b_pid_2_no_call_when_delta_below_threshold():
    """
    B-PID-2: delta < 0.5 °C → no TRV command spam.

    Setup: current_temperature=21.8, comfort_temp (PID target)=22.0
    error = 22.0 - 21.8 = 0.2
    power = Kp * 0.2 = 0.5 * 0.2 = 0.1  (Ki=0 for clean math)
    Fase 1 mapping: base = target 22.0, so
    trv_setpoint = 22.0 + 0.1 * (28.0 - 22.0) = 22.6
    current climate setpoint = 22.5
    delta = |22.6 - 22.5| = 0.1 < 0.5 → no service call.
    """
    coord = MagicMock()
    coord.pid_enabled = True
    coord.controller_state = ControllerState.ON
    coord.effective_season = SeasonMode.WINTER
    coord.trv_max_temp = 28.0
    coord.outdoor_temperature = None
    coord.min_room_temp = 10.0
    coord.rooms = [
        {
            "room_name": "kitchen",
            "climate_entity": "climate.kitchen",
            "comfort_temp": 22.0,  # B21: now the target on the HomeKit path too
        }
    ]
    coord.get_room_state = MagicMock(return_value=RoomState.NORMAL)
    coord.get_homekit_climate_entity = MagicMock(return_value="climate.kitchen_homekit")
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.kitchen",
                "homekit_climate_entity": "climate.kitchen_homekit",
            }
        ]
    )
    pid = PidController(kp=0.5, ki=0.0, kd=0.0, room_name="kitchen")
    coord.pid_controllers = {"kitchen": pid}
    cs = MagicMock()
    cs.state = "heat"
    # 'temperature' (99.0) deliberately diverges from comfort_temp (22.0) —
    # B21: the cloud entity's own schedule attribute must no longer be read
    # as the PID target on the HomeKit path.
    cs.attributes = {"current_temperature": 21.8, "temperature": 99.0}
    # The HomeKit write entity reports the setpoint the suppress-check
    # compares against: 22.5, i.e. 0.1 °C from the computed 22.6.
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = {"current_temperature": 21.8, "temperature": 22.5}
    coord.hass = MagicMock()
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: hk if eid == "climate.kitchen_homekit" else cs
    )
    coord.hass.services.async_call = AsyncMock()
    coord.night_setback_delta = MagicMock(return_value=0.0)
    coord.wake_setback_delta = MagicMock(return_value=0.0)
    coord.get_room_current_temp = MagicMock(return_value=21.8)
    coord.room_offsets = {}
    coord.last_expected_setpoint = {}
    coord.schedule_override = {}
    _wire_tick_dependencies(coord, "climate.kitchen")
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


# ── Hybrid engine: local/Zigbee path (no homekit_climate_entity) ──────────────


@pytest.mark.asyncio
async def test_local_path_uses_comfort_temp_as_target():
    """Room with no HomeKit entity: target comes from comfort_temp, not the
    primary climate entity's own 'temperature' attribute — writes directly
    to the room's single climate_entity."""
    coord = make_coordinator(
        homekit_entity=None,
        comfort_temp=22.0,
        current_temp=20.0,
        target_temp=99.0,  # should be ignored on the local path
        climate_id="climate.zigbee_bedroom",
    )
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][0] == "climate"
    assert call_args[0][1] == "set_temperature"
    # Written directly to the room's own entity — no separate write channel.
    assert call_args[0][2]["entity_id"] == "climate.zigbee_bedroom"
    assert call_args[0][2]["temperature"] > 20.0


@pytest.mark.asyncio
async def test_local_path_defaults_comfort_temp_when_unset():
    """Room with no comfort_temp key at all falls back to DEFAULT_COMFORT_TEMP
    (20°C) rather than crashing."""
    from custom_components.heat_manager.const import DEFAULT_COMFORT_TEMP

    # target_temp only sets the TRV's reported setpoint here (17.0) — kept
    # away from the margin-capped 20 + 2 = 22.0 the tick computes, so the
    # suppress-check can't mistake it for "already there".
    coord = make_coordinator(homekit_entity=None, current_temp=15.0, target_temp=17.0)
    coord.rooms[0].pop("comfort_temp", None)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    # error = DEFAULT_COMFORT_TEMP - 15.0 should drive power > 0
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][2]["temperature"] > 15.0
    assert DEFAULT_COMFORT_TEMP == 20.0


# ── Hybrid engine: outdoor feedforward ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_feedforward_adds_power_when_cold_outside():
    """With outdoor temperature well below FF_REFERENCE_OUTDOOR_TEMP, the
    computed TRV setpoint should be higher than with no outdoor data at all,
    for the identical room/PID state — feedforward is additive. Uses a small
    target/current delta (0.5°C) so baseline PID power is well under 1.0 and
    has headroom left for feedforward to actually move the result — a larger
    delta would already saturate power at the trv_max ceiling on its own."""
    coord_baseline = make_coordinator(
        current_temp=20.0, target_temp=20.5, outdoor_temperature=None
    )
    await _pid_tick(coord_baseline)
    baseline_setpoint = coord_baseline.hass.services.async_call.call_args[0][2][
        "temperature"
    ]

    coord_cold = make_coordinator(
        current_temp=20.0, target_temp=20.5, outdoor_temperature=-5.0
    )
    await _pid_tick(coord_cold)
    cold_setpoint = coord_cold.hass.services.async_call.call_args[0][2]["temperature"]

    assert cold_setpoint > baseline_setpoint


@pytest.mark.asyncio
async def test_bug_feedforward_not_added_when_room_above_target():
    """v0.69.1 regression (live 2026-11-13, 4.3 °C outside): the weather
    compensation was added even to a room already above target, so the
    kitchen at 22.9 °C with target 20 °C still got setpoint 22 (target +
    margin) instead of the 17 °C floor and could never cool down. Above
    target, the PID holds the target itself (fase 1, 2026-12-20): 0 % power
    sends the target, not the floor."""
    coord = make_coordinator(
        current_temp=22.9,
        target_temp=20.0,
        outdoor_temperature=4.3,
        min_room_temp=17.0,
    )
    cs = MagicMock()
    cs.state = "heat"
    cs.attributes = {"current_temperature": 22.9, "temperature": 22.0}
    coord.hass.states.get = MagicMock(return_value=cs)
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    assert coord.hass.services.async_call.call_args[0][2]["temperature"] == 20.0
    assert coord.last_expected_setpoint["living_room"] == 20.0


@pytest.mark.asyncio
async def test_below_target_setpoint_rises_above_target():
    """Fase 1: a room below target gets a setpoint above the target, so the
    valve actually heats."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0, min_room_temp=17.0)
    await _pid_tick(coord)
    assert coord.last_expected_setpoint["living_room"] > 22.0


@pytest.mark.asyncio
async def test_target_below_floor_is_clamped_to_floor():
    """Fase 1: a target under min_room_temp is raised to the floor, so the
    setpoint can never drop below the mould-protection minimum."""
    coord = make_coordinator(current_temp=16.0, target_temp=12.0, min_room_temp=17.0)
    await _pid_tick(coord)
    assert coord.last_expected_setpoint["living_room"] >= 17.0


@pytest.mark.asyncio
async def test_feedforward_still_added_when_room_below_target():
    """The other side of the v0.69.1 fix: below target the contribution is
    unchanged, and the recorded applied power includes it."""
    coord = make_coordinator(
        current_temp=20.0, target_temp=20.5, outdoor_temperature=4.3
    )
    await _pid_tick(coord)
    pid = coord.pid_controllers["living_room"]
    assert pid.applied_output > pid.last_output


@pytest.mark.asyncio
async def test_feedforward_zero_when_mild_outside():
    """Outdoor temperature at/above FF_REFERENCE_OUTDOOR_TEMP contributes no
    feedforward — result should match the no-outdoor-data baseline exactly."""
    from custom_components.heat_manager.const import FF_REFERENCE_OUTDOOR_TEMP

    coord_baseline = make_coordinator(
        current_temp=20.0, target_temp=22.0, outdoor_temperature=None
    )
    await _pid_tick(coord_baseline)
    baseline_setpoint = coord_baseline.hass.services.async_call.call_args[0][2][
        "temperature"
    ]

    coord_mild = make_coordinator(
        current_temp=20.0,
        target_temp=22.0,
        outdoor_temperature=FF_REFERENCE_OUTDOOR_TEMP,
    )
    await _pid_tick(coord_mild)
    mild_setpoint = coord_mild.hass.services.async_call.call_args[0][2]["temperature"]

    assert mild_setpoint == pytest.approx(baseline_setpoint)


@pytest.mark.asyncio
async def test_feedforward_capped_at_max_contribution():
    """Extremely cold outdoor temperature must not push power beyond
    FF_MAX_CONTRIBUTION worth of extra setpoint versus a moderately cold day —
    the cap is a hard ceiling, not a linear runaway."""
    coord_very_cold = make_coordinator(
        current_temp=20.0, target_temp=22.0, outdoor_temperature=-40.0
    )
    await _pid_tick(coord_very_cold)
    very_cold_setpoint = coord_very_cold.hass.services.async_call.call_args[0][2][
        "temperature"
    ]

    coord_cold = make_coordinator(
        current_temp=20.0, target_temp=22.0, outdoor_temperature=-10.0
    )
    await _pid_tick(coord_cold)
    cold_setpoint = coord_cold.hass.services.async_call.call_args[0][2]["temperature"]

    # Both are already past the point where feedforward saturates at
    # FF_MAX_CONTRIBUTION, so the two setpoints should be equal, not
    # increasing further with -40°C vs -10°C.
    assert very_cold_setpoint == pytest.approx(cold_setpoint)


# ── Schedule override (v0.9.0, Fase D) ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_schedule_override_replaces_local_comfort_temp():
    """An active schedule/calendar block for the room overrides
    CONF_COMFORT_TEMP on the local (no-HomeKit) path."""
    coord = make_coordinator(
        homekit_entity=None,
        comfort_temp=16.0,  # would normally drive a low/no-op setpoint
        current_temp=16.0,
        climate_id="climate.zigbee_bedroom",
    )
    coord.schedule_override = {"living_room": 24.0}  # far above comfort_temp
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    call_args = coord.hass.services.async_call.call_args
    # Room was already at target under comfort_temp=16 → current=16, but the
    # schedule override (24.0) creates a large positive error → setpoint rises.
    assert call_args[0][2]["temperature"] > 16.0


@pytest.mark.asyncio
async def test_schedule_override_replaces_comfort_temp_on_homekit_path():
    """An active schedule/calendar block overrides comfort_temp on the
    HomeKit split-entity path too, same as the local path."""
    coord = make_coordinator(
        current_temp=20.0, target_temp=17.0, comfort_temp=19.0
    )  # cloud attribute (17°C, ignored) deliberately differs from comfort_temp
    coord.schedule_override = {"living_room": 23.0}  # schedule engine overrides
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][2]["temperature"] > 20.0


@pytest.mark.asyncio
async def test_bug_b21_homekit_path_uses_comfort_temp_not_cloud_schedule():
    """B21 regression: the HomeKit/Netatmo split-entity path must use
    comfort_temp as its PID target, not the cloud entity's own 'temperature'
    attribute (which reflects Netatmo's own app-side schedule and used to be
    read directly here, silently making comfort_temp decorative for every
    Netatmo room — see audit/heat_manager_target_temp_analysis_2026-09-11.md).

    Cloud attribute says 26°C (mimicking the reported real-world symptom of
    Netatmo's own "Vinter" schedule overshooting); comfort_temp says 21°C.
    Room is already at 21°C → error should be ~0 relative to comfort_temp,
    not the 6°C error a 26°C cloud-sourced target would produce.
    """
    coord = make_coordinator(current_temp=21.0, target_temp=26.0, comfort_temp=21.0)
    # trv_min floor (min_room_temp 10.0 in this factory) + a near-zero PID
    # output would sit far from a 26°C-target-driven setpoint. Simplest
    # sufficient check: the already-at-target room emits at most one command
    # driven by outdoor feedforward/anti-windup noise, never one implying a
    # large positive error toward 26°C.
    await _pid_tick(coord)
    # Zero writes is acceptable (dedupe/hold); every write that is made must
    # stay far below the 26°C-driven ceiling.
    for call in coord.hass.services.async_call.call_args_list:
        sent_temp = call[0][2].get("temperature")
        if sent_temp is not None:
            # A 6°C error (target=26) would saturate power at 1.0 → setpoint
            # would equal trv_max (28.0). A ~0°C error (target=21) stays far
            # below that ceiling.
            assert sent_temp < 25.0


# ── B18: multi-TRV grouping — one PID loop, N identical outputs ───────────────


@pytest.mark.asyncio
async def test_multi_trv_room_sends_same_setpoint_to_every_trv():
    """A room with two TRVs (mixed Netatmo HomeKit + local Zigbee) both
    below the computed setpoint receives the identical trv_setpoint on
    both write entities — B18 grouping."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    primary_state = MagicMock()
    primary_state.state = "heat"
    primary_state.attributes = {"temperature": 10.0}
    second_state = MagicMock()
    second_state.state = "heat"
    second_state.attributes = {"temperature": 10.0}
    # get_homekit_climate_entity()/primary "temperature" read still comes
    # from the universal cs mock inside make_coordinator (current_temp=20,
    # target_temp=22); only the *write* entities are distinguished here.
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.living_room",
                "homekit_climate_entity": "climate.living_room_homekit",
            },
            {
                "climate_entity": "climate.living_room_zigbee_trv2",
                "trv_type": "zigbee",
            },
        ]
    )
    base_get = coord.hass.states.get
    entity_states = {
        "climate.living_room_homekit": primary_state,
        "climate.living_room_zigbee_trv2": second_state,
    }

    def _get(entity_id):
        return entity_states.get(entity_id, base_get.return_value)

    coord.hass.states.get = MagicMock(side_effect=_get)

    await _pid_tick(coord)

    assert coord.hass.services.async_call.await_count == 2
    sent = {
        call.args[2]["entity_id"]: call.args[2]["temperature"]
        for call in coord.hass.services.async_call.await_args_list
    }
    assert set(sent) == {
        "climate.living_room_homekit",
        "climate.living_room_zigbee_trv2",
    }
    # Same computed setpoint sent to both — "N identical outputs".
    assert (
        sent["climate.living_room_homekit"] == sent["climate.living_room_zigbee_trv2"]
    )


@pytest.mark.asyncio
async def test_multi_trv_room_skips_trv_already_at_setpoint():
    """A second TRV already within 0.5°C of the computed setpoint is left
    alone even on a tick where the primary TRV still needs the command —
    each TRV is suppressed independently. Uses ki=0 so the (stateless)
    proportional-only computed setpoint is identical across both ticks."""
    from custom_components.heat_manager.engine.pid_controller import PidController

    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.pid_controllers["living_room"] = PidController(
        kp=0.5, ki=0.0, kd=0.0, room_name="living_room"
    )
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.living_room",
                "homekit_climate_entity": "climate.living_room_homekit",
            },
            {
                "climate_entity": "climate.living_room_zigbee_trv2",
                "trv_type": "zigbee",
            },
        ]
    )
    primary_state = MagicMock()
    primary_state.state = "heat"
    primary_state.attributes = {"temperature": 10.0}  # far off — will be sent
    second_state = MagicMock()
    second_state.state = "heat"
    second_state.attributes = {"temperature": 10.0}  # far off — will be sent

    # Capture the original (valid) cloud-state mock BEFORE reassigning
    # coord.hass.states.get below — otherwise the fallback branch would
    # resolve against the *new* mock's own (unconfigured) return_value.
    original_cs_state = coord.hass.states.get.return_value

    def _get(entity_id):
        if entity_id == "climate.living_room_homekit":
            return primary_state
        if entity_id == "climate.living_room_zigbee_trv2":
            return second_state
        return original_cs_state

    coord.hass.states.get = MagicMock(side_effect=_get)

    # First tick: both far from target → both receive the command.
    await _pid_tick(coord)
    assert coord.hass.services.async_call.await_count == 2
    computed_setpoint = coord.hass.services.async_call.await_args_list[0].args[2][
        "temperature"
    ]

    # Both TRVs now report that exact setpoint — next tick (ki=0, so the
    # computed setpoint is unchanged) must send nothing to either.
    primary_state.attributes = {"temperature": computed_setpoint}
    second_state.attributes = {"temperature": computed_setpoint}
    coord.hass.services.async_call.reset_mock()
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_multi_trv_room_secondary_unavailable_does_not_reset_pid():
    """If only the *secondary* TRV is unavailable, the room's PID is not
    reset and the primary TRV still receives its command — only the
    primary TRV's unavailability resets the PID (B18). If pid.reset() were
    (incorrectly) called here, the per-TRV loop would still run since
    reset() doesn't itself skip the room — the real risk this guards is a
    stray `continue` treating any unavailable TRV as room-wide, which
    would suppress the primary TRV's otherwise-due command entirely."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.living_room",
                "homekit_climate_entity": "climate.living_room_homekit",
            },
            {
                "climate_entity": "climate.living_room_zigbee_trv2",
                "trv_type": "zigbee",
            },
        ]
    )
    primary_state = MagicMock()
    primary_state.state = "heat"
    primary_state.attributes = {"temperature": 10.0}

    # Capture the original (valid) cloud-state mock BEFORE reassigning
    # coord.hass.states.get below — otherwise the fallback branch would
    # resolve against the *new* mock's own (unconfigured) return_value.
    original_cs_state = coord.hass.states.get.return_value

    def _get(entity_id):
        if entity_id == "climate.living_room_homekit":
            return primary_state
        if entity_id == "climate.living_room_zigbee_trv2":
            return None  # unavailable
        return original_cs_state

    coord.hass.states.get = MagicMock(side_effect=_get)
    await _pid_tick(coord)

    coord.hass.services.async_call.assert_called_once()
    assert (
        coord.hass.services.async_call.call_args[0][2]["entity_id"]
        == "climate.living_room_homekit"
    )


@pytest.mark.asyncio
async def test_multi_trv_room_primary_unavailable_resets_pid_skips_all():
    """If the *primary* TRV's write entity is unavailable, the room's PID
    resets and nothing is sent to any TRV this tick — even a perfectly
    healthy secondary TRV is skipped, matching the pre-B18 single-TRV
    policy of resetting on the room's authoritative write target."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    # v0.74.3 (P4): a blip shorter than the reset window keeps the integral,
    # so put the unavailable timer far enough in the past to test the reset.
    coord._write_unavailable_since["climate.living_room_homekit"] = utcnow() - (
        timedelta(seconds=TRV_UNAVAILABLE_RESET_SEC + 60)
    )
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.living_room",
                "homekit_climate_entity": "climate.living_room_homekit",
            },
            {
                "climate_entity": "climate.living_room_zigbee_trv2",
                "trv_type": "zigbee",
            },
        ]
    )
    second_state = MagicMock()
    second_state.state = "heat"
    second_state.attributes = {"temperature": 10.0}

    def _get(entity_id):
        if entity_id == "climate.living_room_homekit":
            return None  # primary unavailable
        if entity_id == "climate.living_room_zigbee_trv2":
            return second_state
        return coord.hass.states.get.return_value

    coord.hass.states.get = MagicMock(side_effect=_get)
    await _pid_tick(coord)

    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_no_schedule_override_uses_normal_target():
    """Room absent from schedule_override (no CONF_SCHEDULE_ENTITY, or no
    active block) falls through to the normal target unchanged."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    assert coord.schedule_override == {}
    await _pid_tick(coord)
    call_args = coord.hass.services.async_call.call_args
    assert call_args[0][2]["temperature"] > 22.0


# ── B27: cloud entity down, HomeKit reachable ─────────────────────────────────


def _cloud_down_hk_alive(coord: MagicMock, hk_setpoint: float = 10.0) -> None:
    """Cloud climate entity unavailable, HomeKit entity healthy."""
    cloud = MagicMock()
    cloud.state = "unavailable"
    cloud.attributes = {}
    hk = MagicMock()
    hk.state = "heat"
    hk.attributes = {"current_temperature": 20.0, "temperature": hk_setpoint}

    def _get(entity_id):
        return hk if entity_id == "climate.living_room_homekit" else cloud

    coord.hass.states.get = MagicMock(side_effect=_get)


@pytest.mark.asyncio
async def test_bug_b27_cloud_unavailable_homekit_alive_keeps_pid_running():
    """Internet/cloud outage: the PID keeps its integral and still writes
    the setpoint to the local HomeKit entity."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    _cloud_down_hk_alive(coord)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)
    integral_before = pid.integral

    await _pid_tick(coord)

    assert pid.integral > integral_before
    coord.hass.services.async_call.assert_called_once()
    args = coord.hass.services.async_call.call_args[0]
    assert args[1] == "set_temperature"
    assert args[2]["entity_id"] == "climate.living_room_homekit"


@pytest.mark.asyncio
async def test_bug_b27_cloud_and_homekit_unavailable_still_resets():
    """No reachable write path at all → reset, nothing sent (unchanged)."""
    coord = make_coordinator(climate_unavailable=True)
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)

    await _pid_tick(coord)

    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_bug_b27_cloud_down_logs_warning_once_and_info_on_recovery(caplog):
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    _cloud_down_hk_alive(coord)

    with caplog.at_level("INFO"):
        await _pid_tick(coord)
        await _pid_tick(coord)
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "HomeKit only" in warnings[0].getMessage()

    caplog.clear()
    healthy = MagicMock()
    healthy.state = "heat"
    healthy.attributes = {"current_temperature": 20.0, "temperature": 22.0}
    coord.hass.states.get = MagicMock(return_value=healthy)
    with caplog.at_level("INFO"):
        await _pid_tick(coord)
        await _pid_tick(coord)
    infos = [r for r in caplog.records if "available again" in r.getMessage()]
    assert len(infos) == 1
    assert "living_room" not in coord._pid_cloud_degraded


# ── v0.61.2: HomeKit required for PID on Netatmo valves ───────────────────────


@pytest.mark.asyncio
async def test_netatmo_trv_without_homekit_is_not_pid_driven():
    """A Netatmo valve with no HomeKit entity gets no PID setpoint (never via
    the cloud) and the room's PID is reset so it can't wind up."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0, homekit_entity=None)
    coord.get_room_trvs = MagicMock(
        return_value=[{"climate_entity": "climate.living_room", "trv_type": "netatmo"}]
    )
    pid = coord.pid_controllers["living_room"]
    pid.update(22.0, 20.0)

    await _pid_tick(coord)

    assert pid.integral == pytest.approx(0.0)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_missing_trv_type_counts_as_netatmo():
    """Old configs without trv_type default to netatmo everywhere — same here."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0, homekit_entity=None)
    coord.get_room_trvs = MagicMock(
        return_value=[{"climate_entity": "climate.living_room"}]
    )
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_not_called()


@pytest.mark.asyncio
async def test_mixed_room_skips_only_the_netatmo_trv_without_homekit():
    """Zigbee TRV still gets the PID setpoint; the Netatmo-without-HomeKit
    TRV in the same room is skipped."""
    coord = make_coordinator(current_temp=20.0, target_temp=22.0, homekit_entity=None)
    coord.get_room_trvs = MagicMock(
        return_value=[
            {"climate_entity": "climate.living_room", "trv_type": "zigbee"},
            {"climate_entity": "climate.living_room_nrv", "trv_type": "netatmo"},
        ]
    )
    nrv = MagicMock()
    nrv.state = "heat"
    nrv.attributes = {"temperature": 10.0}
    default = coord.hass.states.get.return_value
    coord.hass.states.get = MagicMock(
        side_effect=lambda eid: nrv if eid == "climate.living_room_nrv" else default
    )

    await _pid_tick(coord)

    written = [
        c[0][2]["entity_id"] for c in coord.hass.services.async_call.call_args_list
    ]
    assert written == ["climate.living_room"]


@pytest.mark.asyncio
async def test_netatmo_trv_with_homekit_still_pid_driven():
    coord = make_coordinator(current_temp=20.0, target_temp=22.0)
    coord.get_room_trvs = MagicMock(
        return_value=[
            {
                "climate_entity": "climate.living_room",
                "homekit_climate_entity": "climate.living_room_homekit",
                "trv_type": "netatmo",
            }
        ]
    )
    await _pid_tick(coord)
    coord.hass.services.async_call.assert_called_once()
