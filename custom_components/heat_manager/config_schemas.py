"""Schemas for the config flow and options flow (pure builders, no state)."""

from __future__ import annotations

import logging
from typing import (
    Any,
)

import probatio
from homeassistant.core import (
    HomeAssistant,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers import (
    selector,
)

from .const import (
    CONF_AUTO_OFF_TEMP_DAYS,
    CONF_AUTO_OFF_TEMP_THRESHOLD,
    CONF_BATTERY_SENSOR,
    CONF_BOOST_DEFAULT_MINUTES,
    CONF_BOOST_DEFAULT_TEMP,
    CONF_BUTTON_MODE_TOGGLE_ENTITY,
    CONF_BUTTON_TEMP_DOWN_ENTITY,
    CONF_BUTTON_TEMP_UP_ENTITY,
    CONF_CALIBRATION_ENTITY,
    CONF_CLIMATE_ENTITY,
    CONF_CO2_SENSOR,
    CONF_CO2_THRESHOLD,
    CONF_COMFORT_TEMP,
    CONF_DOOR_HEAT_SHARE_ENABLED,
    CONF_DOOR_HEAT_SHARE_MAX_REDUCTION,
    CONF_DOOR_HEAT_SHARE_MIN_NEIGHBOR_POWER,
    CONF_DOOR_HEAT_SHARE_MIN_TEMP_DIFF,
    CONF_DOOR_HEAT_SHARE_WEIGHT,
    CONF_DOOR_ROOM_A,
    CONF_DOOR_ROOM_B,
    CONF_DOOR_SENSOR,
    CONF_DOOR_STYLED_SENSORS,
    CONF_FF_MAX_CONTRIBUTION,
    CONF_FF_REFERENCE_OUTDOOR_TEMP,
    CONF_FF_WEIGHT,
    CONF_GRACE_DAY_MIN,
    CONF_GRACE_NIGHT_MIN,
    CONF_HEATED_DOOR_SENSORS,
    CONF_HOMEKIT_CLIMATE_ENTITY,
    CONF_HOUSE_VOICE_ENABLED,
    CONF_HUMIDITY_SENSOR,
    CONF_HV_FALLBACK_SPEAKER,
    CONF_INDOOR_WAKE_SENSOR,
    CONF_INDOOR_WAKE_THRESHOLD,
    CONF_ISSUE_ESCALATION_MINUTES,
    CONF_LUX_SENSOR,
    CONF_MIN_ROOM_TEMP,
    CONF_NETATMO_BACKEND,
    CONF_NIGHT_END_HOUR,
    CONF_NIGHT_SETBACK_ENABLED,
    CONF_NIGHT_SETBACK_TEMP,
    CONF_NIGHT_START_HOUR,
    CONF_NOTIFY_ISSUE_ESCALATION,
    CONF_NOTIFY_MOLD_RISK,
    CONF_NOTIFY_PREHEAT,
    CONF_NOTIFY_PRESENCE,
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_WINDOW_WARNING_30,
    CONF_NOTIFY_WINDOWS,
    CONF_OUTDOOR_HUMIDITY_SENSOR,
    CONF_OUTDOOR_TEMP_SENSOR,
    CONF_PAUSE_DURATION_MIN,
    CONF_PERSON_ENTITY,
    CONF_PERSON_TRACKING,
    CONF_PI_DEMAND_ENTITY,
    CONF_PID_ENABLED,
    CONF_PID_KD,
    CONF_PID_KI,
    CONF_PID_KP,
    CONF_PID_SETPOINT_MARGIN,
    CONF_PRECIPITATION_SENSOR,
    CONF_PREHEAT_LEAD_TIME_MIN,
    CONF_REMOTE_OVERRIDE_DURATION_MIN,
    CONF_ROOM_NAME,
    CONF_ROOM_PIR,
    CONF_ROOM_SPEAKER,
    CONF_ROOM_TEMP_SENSOR,
    CONF_SCHEDULE_ENTITY,
    CONF_SOLAR_GAIN_ENABLED,
    CONF_SOLAR_GAIN_LUX_THRESHOLD,
    CONF_SOLAR_GAIN_MAX_REDUCTION,
    CONF_SOLAR_GAIN_WEIGHT,
    CONF_SYNC_MODE,
    CONF_TRV_MAX_TEMP,
    CONF_TRV_TYPE,
    CONF_TRV_WINDOW_DETECTION,
    CONF_WAKE_MIN_OUTDOOR_TEMP,
    CONF_WAKE_SETBACK_TEMP,
    CONF_WEATHER_COMPENSATION_ENABLED,
    CONF_WEATHER_ENTITY,
    CONF_WIND_SPEED_SENSOR,
    CONF_WINDOW_DELAY_DEFAULT_MIN,
    CONF_WINDOW_DELAY_MIN,
    CONF_WINDOW_OFF_TEMP,
    CONF_WINDOW_SENSORS,
    CONF_WINDOW_WARNING_MIN,
    DEFAULT_AUTO_OFF_TEMP_DAYS,
    DEFAULT_AUTO_OFF_TEMP_THRESHOLD,
    DEFAULT_BOOST_MINUTES,
    DEFAULT_BOOST_TEMP,
    DEFAULT_CO2_VENTILATION_THRESHOLD,
    DEFAULT_COMFORT_TEMP,
    DEFAULT_DOOR_HEAT_SHARE_ENABLED,
    DEFAULT_GRACE_DAY_MIN,
    DEFAULT_GRACE_NIGHT_MIN,
    DEFAULT_INDOOR_WAKE_THRESHOLD,
    DEFAULT_ISSUE_ESCALATION_MINUTES,
    DEFAULT_MIN_ROOM_TEMP,
    DEFAULT_NETATMO_BACKEND,
    DEFAULT_NIGHT_END_HOUR,
    DEFAULT_NIGHT_SETBACK_ENABLED,
    DEFAULT_NIGHT_SETBACK_TEMP,
    DEFAULT_NIGHT_START_HOUR,
    DEFAULT_PAUSE_DURATION_MIN,
    DEFAULT_PID_KD,
    DEFAULT_PID_KI,
    DEFAULT_PID_KP,
    DEFAULT_PREHEAT_LEAD_TIME_MIN,
    DEFAULT_REMOTE_OVERRIDE_DURATION_MIN,
    DEFAULT_SOLAR_GAIN_ENABLED,
    DEFAULT_SYNC_MODE,
    DEFAULT_TRV_MAX_TEMP,
    DEFAULT_WAKE_MIN_OUTDOOR_TEMP,
    DEFAULT_WAKE_SETBACK_TEMP,
    DEFAULT_WEATHER_COMPENSATION_ENABLED,
    DEFAULT_WINDOW_DELAY_DEFAULT_MIN,
    DEFAULT_WINDOW_DELAY_MIN,
    DEFAULT_WINDOW_OFF_TEMP,
    DEFAULT_WINDOW_WARNING_MIN,
    DOOR_HEAT_SHARE_MAX_REDUCTION,
    DOOR_HEAT_SHARE_MIN_NEIGHBOR_POWER,
    DOOR_HEAT_SHARE_MIN_TEMP_DIFF,
    DOOR_HEAT_SHARE_WEIGHT,
    FF_MAX_CONTRIBUTION,
    FF_REFERENCE_OUTDOOR_TEMP,
    FF_WEIGHT,
    MIN_ROOM_TEMP_RANGE,
    NETATMO_BACKEND_AUTO,
    NETATMO_BACKEND_OPTIONS,
    PID_SETPOINT_MARGIN,
    SOLAR_GAIN_LUX_THRESHOLD,
    SOLAR_GAIN_MAX_REDUCTION,
    SOLAR_GAIN_WEIGHT,
    SYNC_MODE_DISABLED,
    SYNC_MODE_LOCK,
    SYNC_MODE_MIRROR,
    TRV_TYPE_NETATMO,
)
from .engine.netatmo_backend import (
    NetatmoBackend,
    available_backends,
    resolve_backend,
)

_LOGGER = logging.getLogger(__name__)


# ── Shared schemas ────────────────────────────────────────────────────────────


def _installed_netatmo_backends(hass: HomeAssistant) -> set[NetatmoBackend]:
    """Netatmo integrations (core / NET-TRV) with at least one config entry
    that is not disabled (v0.65.1: async_entries() includes disabled ones)."""
    return available_backends(
        backend.value
        for backend in NetatmoBackend
        if any(
            entry.disabled_by is None
            for entry in hass.config_entries.async_entries(backend.value)
        )
    )


def _show_netatmo_backend_choice(hass: HomeAssistant, current: dict[str, Any]) -> bool:
    """v0.61.1: only ask when there is something to choose — both core and
    NET-TRV installed — or when an explicit choice is already stored (so the
    user can switch back to Auto after one integration is removed)."""
    stored = current.get(CONF_NETATMO_BACKEND, DEFAULT_NETATMO_BACKEND)
    return len(_installed_netatmo_backends(hass)) > 1 or (
        stored != NETATMO_BACKEND_AUTO
    )


def _validate_trv_input(
    hass: HomeAssistant, user_input: dict[str, Any], backend_choice: str | None
) -> dict[str, str]:
    """Validate one TRV form submission (shared by all four TRV steps).

    v0.61.1: with an explicit Netatmo backend choice, a Netatmo TRV must use
    a climate entity owned by that integration — read from the entity
    registry platform, never the entity name. "auto" accepts either.
    """
    climate = user_input.get(CONF_CLIMATE_ENTITY, "")
    if hass.states.get(climate) is None:
        return {CONF_CLIMATE_ENTITY: "entity_not_found"}
    if user_input.get(CONF_TRV_TYPE, TRV_TYPE_NETATMO) != TRV_TYPE_NETATMO:
        return {}
    wanted = resolve_backend(backend_choice)
    if wanted is None:
        return {}
    entry = er.async_get(hass).async_get(climate)
    actual = resolve_backend(entry.platform if entry else None)
    if actual is not None and actual is not wanted:
        return {CONF_CLIMATE_ENTITY: "netatmo_backend_mismatch"}
    return {}


# v0.69.3: optional entity pickers are pre-filled with
# description={"suggested_value": ...} instead of default=<current value>.
# Clearing such a field in the HA form omits the key from user_input; with a
# default, the schema silently filled the old entity back in, so a sensor
# could never be removed from a room (or a remote button, weather entity,
# outdoor sensor ...). Steps that merge user_input over the stored options
# must also drop those keys when the user cleared them — see
# _merge_clearing().
def _clearable_keys(schema: probatio.Schema) -> set[str]:
    """Optional fields without a default: absent from user_input = cleared."""
    return {
        str(key.schema)
        for key in schema.schema
        if isinstance(key, probatio.Optional) and key.default is probatio.UNDEFINED
    }


def _merge_clearing(
    current: dict[str, Any], user_input: dict[str, Any], schema: probatio.Schema
) -> dict[str, Any]:
    """current + user_input, minus clearable fields the user emptied."""
    merged = {**current, **user_input}
    for key in _clearable_keys(schema) - set(user_input):
        merged.pop(key, None)
    return merged


def _step1_schema(
    defaults: dict[str, Any] | None = None, *, show_netatmo_backend: bool = False
) -> probatio.Schema:
    defaults = defaults or {}
    fields: dict[Any, Any] = {}
    if show_netatmo_backend:
        fields[
            probatio.Optional(
                CONF_NETATMO_BACKEND,
                default=defaults.get(CONF_NETATMO_BACKEND, DEFAULT_NETATMO_BACKEND),
            )
        ] = selector.selector(
            {
                "select": {
                    "options": NETATMO_BACKEND_OPTIONS,
                    "translation_key": CONF_NETATMO_BACKEND,
                    "mode": "list",
                }
            }
        )
    if defaults.get(CONF_HOUSE_VOICE_ENABLED):
        # Reserve speaker for briefings when a room has no speaker of its own.
        fields[
            probatio.Optional(
                CONF_HV_FALLBACK_SPEAKER,
                description={"suggested_value": defaults.get(CONF_HV_FALLBACK_SPEAKER)},
            )
        ] = selector.selector({"entity": {"domain": "media_player"}})
    return probatio.Schema(
        {
            **fields,
            # No default (never "" — the entity selector rejects "" as an
            # invalid entity ID, B17); pre-filled via suggested_value so the
            # field can also be cleared (v0.69.3, see _clearable_keys()).
            probatio.Optional(
                CONF_WEATHER_ENTITY,
                description={"suggested_value": defaults.get(CONF_WEATHER_ENTITY)},
            ): selector.selector({"entity": {"domain": "weather"}}),
            # 2026-09-11 UX fix: these four were left on a raw text box (type
            # the entity_id yourself, no autocomplete, easy to typo) because
            # the entity selector used to reject an empty default outright.
            # CONF_WEATHER_ENTITY above and CONF_SCHEDULE_ENTITY below already
            # proved the fix (an empty-capable picker instead of a text box;
            # since v0.69.3 pre-filled via suggested_value, see
            # _clearable_keys()) — so there's no reason left for these four
            # to be worse pickers than every other entity field in this flow.
            # Also makes it trivial to find e.g. an Indeklima room sensor:
            # type "indeklima" or the room name into the picker's own search.
            probatio.Optional(
                CONF_OUTDOOR_TEMP_SENSOR,
                description={"suggested_value": defaults.get(CONF_OUTDOOR_TEMP_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),
            probatio.Optional(
                CONF_OUTDOOR_HUMIDITY_SENSOR,
                description={
                    "suggested_value": defaults.get(CONF_OUTDOOR_HUMIDITY_SENSOR)
                },
            ): selector.selector({"entity": {"domain": "sensor"}}),
            probatio.Optional(
                CONF_PRECIPITATION_SENSOR,
                description={
                    "suggested_value": defaults.get(CONF_PRECIPITATION_SENSOR)
                },
            ): selector.selector({"entity": {"domain": "sensor"}}),
            probatio.Optional(
                CONF_WIND_SPEED_SENSOR,
                description={"suggested_value": defaults.get(CONF_WIND_SPEED_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),
            probatio.Optional(
                CONF_NOTIFY_SERVICE, default=defaults.get(CONF_NOTIFY_SERVICE, "")
            ): selector.selector({"text": {}}),
            probatio.Optional(
                CONF_WINDOW_WARNING_MIN,
                default=defaults.get(
                    CONF_WINDOW_WARNING_MIN, DEFAULT_WINDOW_WARNING_MIN
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 5,
                        "max": 180,
                        "step": 5,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            # ── Window delay/off-temp defaults (v0.33.0) ─────────────────
            # window_delay_default_min is the ONE knob every room's window
            # open-delay actually uses today (window_engine.py no longer
            # reads the old per-room CONF_WINDOW_DELAY_MIN). window_off_temp
            # is the setpoint written on open — deliberately separate from
            # CONF_MIN_ROOM_TEMP below, which floors the PID's own idle
            # output and the night/wake setback. See const.py.
            probatio.Optional(
                CONF_WINDOW_DELAY_DEFAULT_MIN,
                default=defaults.get(
                    CONF_WINDOW_DELAY_DEFAULT_MIN, DEFAULT_WINDOW_DELAY_DEFAULT_MIN
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 0,
                        "max": 60,
                        "step": 1,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            probatio.Optional(
                CONF_WINDOW_OFF_TEMP,
                default=defaults.get(CONF_WINDOW_OFF_TEMP, DEFAULT_WINDOW_OFF_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": 5,
                        "max": 20,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            # v0.67.0: global lowest room temperature (replaces the
            # per-room away_temp_override).
            probatio.Optional(
                CONF_MIN_ROOM_TEMP,
                default=defaults.get(CONF_MIN_ROOM_TEMP, DEFAULT_MIN_ROOM_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": MIN_ROOM_TEMP_RANGE[0],
                        "max": MIN_ROOM_TEMP_RANGE[1],
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_GRACE_DAY_MIN,
                default=defaults.get(CONF_GRACE_DAY_MIN, DEFAULT_GRACE_DAY_MIN),
            ): selector.selector(
                {
                    "number": {
                        "min": 5,
                        "max": 120,
                        "step": 5,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            probatio.Optional(
                CONF_GRACE_NIGHT_MIN,
                default=defaults.get(CONF_GRACE_NIGHT_MIN, DEFAULT_GRACE_NIGHT_MIN),
            ): selector.selector(
                {
                    "number": {
                        "min": 5,
                        "max": 60,
                        "step": 5,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            probatio.Optional(
                CONF_AUTO_OFF_TEMP_THRESHOLD,
                default=defaults.get(
                    CONF_AUTO_OFF_TEMP_THRESHOLD, DEFAULT_AUTO_OFF_TEMP_THRESHOLD
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 10,
                        "max": 30,
                        "step": 1,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_AUTO_OFF_TEMP_DAYS,
                default=defaults.get(
                    CONF_AUTO_OFF_TEMP_DAYS, DEFAULT_AUTO_OFF_TEMP_DAYS
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 1,
                        "max": 14,
                        "step": 1,
                        "unit_of_measurement": "days",
                    }
                }
            ),
            probatio.Optional(
                CONF_NIGHT_SETBACK_ENABLED,
                default=defaults.get(
                    CONF_NIGHT_SETBACK_ENABLED, DEFAULT_NIGHT_SETBACK_ENABLED
                ),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_NIGHT_SETBACK_TEMP,
                default=defaults.get(
                    CONF_NIGHT_SETBACK_TEMP, DEFAULT_NIGHT_SETBACK_TEMP
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 0.5,
                        "max": 5.0,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_NIGHT_START_HOUR,
                default=defaults.get(CONF_NIGHT_START_HOUR, DEFAULT_NIGHT_START_HOUR),
            ): selector.selector(
                {
                    "number": {
                        "min": 18,
                        "max": 23,
                        "step": 1,
                        "unit_of_measurement": "h",
                    }
                }
            ),
            probatio.Optional(
                CONF_NIGHT_END_HOUR,
                default=defaults.get(CONF_NIGHT_END_HOUR, DEFAULT_NIGHT_END_HOUR),
            ): selector.selector(
                {"number": {"min": 4, "max": 10, "step": 1, "unit_of_measurement": "h"}}
            ),
            probatio.Optional(
                CONF_HOUSE_VOICE_ENABLED,
                default=defaults.get(CONF_HOUSE_VOICE_ENABLED, False),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_PAUSE_DURATION_MIN,
                default=defaults.get(
                    CONF_PAUSE_DURATION_MIN, DEFAULT_PAUSE_DURATION_MIN
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 15,
                        "max": 480,
                        "step": 15,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            # ── Boost defaults (2026-09-13) ─────────────────────────────
            # Used by heat_manager.boost_start / heat_manager/boost_start
            # whenever the caller doesn't specify its own temperature/
            # duration_minutes — same bounds as services.yaml's own
            # boost_start selectors.
            probatio.Optional(
                CONF_BOOST_DEFAULT_TEMP,
                default=defaults.get(CONF_BOOST_DEFAULT_TEMP, DEFAULT_BOOST_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": 15,
                        "max": 32,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_BOOST_DEFAULT_MINUTES,
                default=defaults.get(CONF_BOOST_DEFAULT_MINUTES, DEFAULT_BOOST_MINUTES),
            ): selector.selector(
                {
                    "number": {
                        "min": 1,
                        "max": 240,
                        "step": 1,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            # ── PID controller ─────────────────────────────────────────
            probatio.Optional(
                CONF_PID_ENABLED,
                default=defaults.get(CONF_PID_ENABLED, True),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_PID_KP,
                default=defaults.get(CONF_PID_KP, DEFAULT_PID_KP),
            ): selector.selector({"number": {"min": 0, "max": 5, "step": 0.05}}),
            probatio.Optional(
                CONF_PID_KI,
                default=defaults.get(CONF_PID_KI, DEFAULT_PID_KI),
            ): selector.selector({"number": {"min": 0, "max": 0.5, "step": 0.01}}),
            probatio.Optional(
                CONF_PID_KD,
                default=defaults.get(CONF_PID_KD, DEFAULT_PID_KD),
            ): selector.selector({"number": {"min": 0, "max": 2, "step": 0.05}}),
            probatio.Optional(
                CONF_TRV_MAX_TEMP,
                default=defaults.get(CONF_TRV_MAX_TEMP, DEFAULT_TRV_MAX_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": 20,
                        "max": 32,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            # 2026-09-15 (overshoot investigation) — see const.py's
            # CONF_PID_SETPOINT_MARGIN for the full rationale: caps the
            # setpoint actually written to a TRV at target_temp + this
            # margin, per room, rather than letting 100% PID power jump
            # straight to the single global trv_max above regardless of
            # how close that sits to the room's own target.
            probatio.Optional(
                CONF_PID_SETPOINT_MARGIN,
                default=defaults.get(CONF_PID_SETPOINT_MARGIN, PID_SETPOINT_MARGIN),
            ): selector.selector(
                {
                    "number": {
                        "min": 0.5,
                        "max": 6.0,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            # ── Weather compensation curve (2026-09-13, architecture review
            # #5) — the outdoor-temperature PID feedforward existed already
            # (const.py's FF_REFERENCE_OUTDOOR_TEMP/FF_WEIGHT/FF_MAX_CONTRIBUTION,
            # "Conservative defaults, not yet exposed in the UI") but was a
            # hardcoded, always-on constant with no toggle and no per-install
            # tuning. Defaults below match those exact hardcoded values, so an
            # existing install's behaviour is unchanged until it's actually
            # edited — only "exposed", nothing silently switched off.
            probatio.Optional(
                CONF_WEATHER_COMPENSATION_ENABLED,
                default=defaults.get(
                    CONF_WEATHER_COMPENSATION_ENABLED,
                    DEFAULT_WEATHER_COMPENSATION_ENABLED,
                ),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_FF_REFERENCE_OUTDOOR_TEMP,
                default=defaults.get(
                    CONF_FF_REFERENCE_OUTDOOR_TEMP, FF_REFERENCE_OUTDOOR_TEMP
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": -10,
                        "max": 22,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_FF_WEIGHT,
                default=defaults.get(CONF_FF_WEIGHT, FF_WEIGHT),
            ): selector.selector({"number": {"min": 0, "max": 0.1, "step": 0.005}}),
            probatio.Optional(
                CONF_FF_MAX_CONTRIBUTION,
                default=defaults.get(CONF_FF_MAX_CONTRIBUTION, FF_MAX_CONTRIBUTION),
            ): selector.selector({"number": {"min": 0, "max": 0.6, "step": 0.05}}),
            # ── Solar gain (2026-09-14, punkt 7) ────────────────────
            # Per-room lux sensor (CONF_LUX_SENSOR, set on the room itself —
            # see _room_schema below) reduces PID power while the sun is up
            # and the room reads bright. Off by default — unlike weather
            # compensation above, there is no prior always-on behaviour to
            # preserve, so an upgrading install sees no change until this is
            # turned on AND at least one room has a lux sensor configured.
            probatio.Optional(
                CONF_SOLAR_GAIN_ENABLED,
                default=defaults.get(
                    CONF_SOLAR_GAIN_ENABLED, DEFAULT_SOLAR_GAIN_ENABLED
                ),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_SOLAR_GAIN_LUX_THRESHOLD,
                default=defaults.get(
                    CONF_SOLAR_GAIN_LUX_THRESHOLD, SOLAR_GAIN_LUX_THRESHOLD
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 500,
                        "max": 30000,
                        "step": 500,
                        "unit_of_measurement": "lux",
                    }
                }
            ),
            probatio.Optional(
                CONF_SOLAR_GAIN_WEIGHT,
                default=defaults.get(CONF_SOLAR_GAIN_WEIGHT, SOLAR_GAIN_WEIGHT),
            ): selector.selector({"number": {"min": 0, "max": 0.5, "step": 0.01}}),
            probatio.Optional(
                CONF_SOLAR_GAIN_MAX_REDUCTION,
                default=defaults.get(
                    CONF_SOLAR_GAIN_MAX_REDUCTION, SOLAR_GAIN_MAX_REDUCTION
                ),
            ): selector.selector({"number": {"min": 0, "max": 0.8, "step": 0.05}}),
            # ── Door heat sharing (2026-09-16, punkt 8) ────────────
            # See const.py's CONF_DOOR_HEAT_SHARE_ENABLED for the full
            # rationale. Off by default — no prior always-on behaviour to
            # preserve, and it only ever activates once both an interior
            # door (CONF_DOORS) is open AND the warmer neighbour is
            # actively heating.
            probatio.Optional(
                CONF_DOOR_HEAT_SHARE_ENABLED,
                default=defaults.get(
                    CONF_DOOR_HEAT_SHARE_ENABLED, DEFAULT_DOOR_HEAT_SHARE_ENABLED
                ),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_DOOR_HEAT_SHARE_MIN_NEIGHBOR_POWER,
                default=defaults.get(
                    CONF_DOOR_HEAT_SHARE_MIN_NEIGHBOR_POWER,
                    DOOR_HEAT_SHARE_MIN_NEIGHBOR_POWER,
                ),
            ): selector.selector({"number": {"min": 0, "max": 1.0, "step": 0.05}}),
            probatio.Optional(
                CONF_DOOR_HEAT_SHARE_MIN_TEMP_DIFF,
                default=defaults.get(
                    CONF_DOOR_HEAT_SHARE_MIN_TEMP_DIFF, DOOR_HEAT_SHARE_MIN_TEMP_DIFF
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 0.5,
                        "max": 6.0,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_DOOR_HEAT_SHARE_WEIGHT,
                default=defaults.get(
                    CONF_DOOR_HEAT_SHARE_WEIGHT, DOOR_HEAT_SHARE_WEIGHT
                ),
            ): selector.selector({"number": {"min": 0, "max": 0.5, "step": 0.01}}),
            probatio.Optional(
                CONF_DOOR_HEAT_SHARE_MAX_REDUCTION,
                default=defaults.get(
                    CONF_DOOR_HEAT_SHARE_MAX_REDUCTION, DOOR_HEAT_SHARE_MAX_REDUCTION
                ),
            ): selector.selector({"number": {"min": 0, "max": 0.8, "step": 0.05}}),
            # ── Wake / WAKING phase ────────────────────────────────────
            probatio.Optional(
                CONF_INDOOR_WAKE_SENSOR,
                description={"suggested_value": defaults.get(CONF_INDOOR_WAKE_SENSOR)},
            ): selector.selector(
                {"entity": {"domain": "sensor"}}
            ),  # shared indoor temperature probe
            probatio.Optional(
                CONF_INDOOR_WAKE_THRESHOLD,
                default=defaults.get(
                    CONF_INDOOR_WAKE_THRESHOLD, DEFAULT_INDOOR_WAKE_THRESHOLD
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 15,
                        "max": 25,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_WAKE_MIN_OUTDOOR_TEMP,
                default=defaults.get(
                    CONF_WAKE_MIN_OUTDOOR_TEMP, DEFAULT_WAKE_MIN_OUTDOOR_TEMP
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": -10,
                        "max": 25,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            probatio.Optional(
                CONF_WAKE_SETBACK_TEMP,
                default=defaults.get(CONF_WAKE_SETBACK_TEMP, DEFAULT_WAKE_SETBACK_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": 0.5,
                        "max": 5.0,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
        }
    )


def _trv_schema(defaults: dict[str, Any] | None = None) -> probatio.Schema:
    """Schema for a single physical TRV within a room — see CONF_TRVS."""
    defaults = defaults or {}
    return probatio.Schema(
        {
            probatio.Required(
                CONF_CLIMATE_ENTITY, default=defaults.get(CONF_CLIMATE_ENTITY, "")
            ): selector.selector({"entity": {"domain": "climate"}}),
            probatio.Optional(
                CONF_HOMEKIT_CLIMATE_ENTITY,
                default=defaults.get(CONF_HOMEKIT_CLIMATE_ENTITY, ""),
            ): selector.selector({"text": {}}),
            probatio.Optional(
                CONF_TRV_TYPE, default=defaults.get(CONF_TRV_TYPE, TRV_TYPE_NETATMO)
            ): selector.selector(
                {
                    "select": {
                        "options": [
                            {
                                "value": "netatmo",
                                "label": "Netatmo NRV (preset_mode: away/schedule)",
                            },
                            {
                                "value": "zigbee",
                                "label": "Zigbee TRV via Z2M (hvac_mode: off/heat)",
                            },
                        ]
                    }
                }
            ),
            probatio.Optional(
                CONF_PI_DEMAND_ENTITY, default=defaults.get(CONF_PI_DEMAND_ENTITY, "")
            ): selector.selector({"text": {}}),
            # ── Calibration & Sync (v0.9.0) ─────────────────────────────────────
            # number.* entity the TRV's own integration exposes to correct its
            # internal reading (e.g. Zigbee2MQTT local_temperature_calibration).
            # Only used when the room's CONF_ROOM_TEMP_SENSOR is also set —
            # see engine/calibration_engine.py.
            # No default (never "" — the entity selector rejects "" as an
            # invalid entity ID, B17); pre-filled via suggested_value so the
            # field can also be cleared (v0.69.3, see _clearable_keys()).
            probatio.Optional(
                CONF_CALIBRATION_ENTITY,
                description={"suggested_value": defaults.get(CONF_CALIBRATION_ENTITY)},
            ): selector.selector({"entity": {"domain": "number"}}),
            probatio.Optional(
                CONF_SYNC_MODE,
                default=defaults.get(CONF_SYNC_MODE, DEFAULT_SYNC_MODE),
            ): selector.selector(
                {
                    "select": {
                        "options": [
                            {
                                "value": SYNC_MODE_DISABLED,
                                "label": "Disabled — ignore manual changes",
                            },
                            {
                                "value": SYNC_MODE_MIRROR,
                                "label": "Mirror — accept manual changes (switches room to override)",
                            },
                            {
                                "value": SYNC_MODE_LOCK,
                                "label": "Lock — revert manual changes back to the expected setpoint",
                            },
                        ]
                    }
                }
            ),
        }
    )


def _room_speaker_fields(defaults: dict[str, Any]) -> dict[Any, Any]:
    """House Voice speaker override for the room. Shown only when House Voice is on."""
    return {
        probatio.Optional(
            CONF_ROOM_SPEAKER,
            description={"suggested_value": defaults.get(CONF_ROOM_SPEAKER)},
        ): selector.selector({"entity": {"domain": "media_player"}}),
    }


def _room_schema(
    defaults: dict[str, Any] | None = None, *, hv_enabled: bool = False
) -> probatio.Schema:
    """Schema for a room's own fields — its TRVs are managed separately
    through the room-TRV sub-flow (see _trv_schema and CONF_TRVS)."""
    defaults = defaults or {}
    return probatio.Schema(
        {
            probatio.Required(
                CONF_ROOM_NAME, default=defaults.get(CONF_ROOM_NAME, "")
            ): selector.selector({"text": {}}),
            probatio.Optional(
                CONF_WINDOW_SENSORS, default=defaults.get(CONF_WINDOW_SENSORS, [])
            ): selector.selector(
                {"entity": {"domain": "binary_sensor", "multiple": True}}
            ),
            # 2026-09-15 (window vs door labeling) -- purely cosmetic subset
            # of CONF_WINDOW_SENSORS above: same grace/off-temp/warning
            # behaviour either way, only the label/icon changes. See
            # const.py's CONF_DOOR_STYLED_SENSORS for the full rationale.
            probatio.Optional(
                CONF_DOOR_STYLED_SENSORS,
                default=defaults.get(CONF_DOOR_STYLED_SENSORS, []),
            ): selector.selector(
                {"entity": {"domain": "binary_sensor", "multiple": True}}
            ),
            # 2026-09-15 -- a separate list: exterior doors leading to a
            # heated/enclosed buffer space (e.g. a front door onto a heated
            # stairwell). No grace period, no off-temp, no 30-min warning --
            # visibility + event log only. See const.py's
            # CONF_HEATED_DOOR_SENSORS for the full rationale.
            probatio.Optional(
                CONF_HEATED_DOOR_SENSORS,
                default=defaults.get(CONF_HEATED_DOOR_SENSORS, []),
            ): selector.selector(
                {"entity": {"domain": "binary_sensor", "multiple": True}}
            ),
            # House Voice speaker choice (see coordinator/speaker_selection.py).
            # Both are optional; without a presence sensor the room counts as occupied.
            probatio.Optional(
                CONF_ROOM_PIR,
                description={"suggested_value": defaults.get(CONF_ROOM_PIR)},
            ): selector.selector({"entity": {"domain": "binary_sensor"}}),
            **(_room_speaker_fields(defaults) if hv_enabled else {}),
            # v0.64.0 -- opt-in: use the Netatmo valve's own open-window
            # detection (NET-TRV `open_window`) as a window sensor for rooms
            # without a contact sensor. See const.py.
            probatio.Optional(
                CONF_TRV_WINDOW_DETECTION,
                default=defaults.get(CONF_TRV_WINDOW_DETECTION, False),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_WINDOW_DELAY_MIN,
                default=defaults.get(CONF_WINDOW_DELAY_MIN, DEFAULT_WINDOW_DELAY_MIN),
            ): selector.selector(
                {
                    "number": {
                        "min": 1,
                        "max": 30,
                        "step": 1,
                        "unit_of_measurement": "min",
                    }
                }
            ),
            # PID target temperature — v0.19.0: authoritative for ALL room
            # types, Netatmo included (previously ignored for Netatmo rooms,
            # which used the cloud entity's own schedule setpoint instead).
            probatio.Optional(
                CONF_COMFORT_TEMP,
                default=defaults.get(CONF_COMFORT_TEMP, DEFAULT_COMFORT_TEMP),
            ): selector.selector(
                {
                    "number": {
                        "min": 15,
                        "max": 26,
                        "step": 0.5,
                        "unit_of_measurement": "°C",
                    }
                }
            ),
            # ── Sensor inputs ─────────────────────────────────────────────────
            # 2026-09-11 UX fix: same as _step1_schema above — real entity
            # pickers (searchable, no typos) instead of raw text boxes, now
            # that an optional entity selector without a default is proven
            # safe (pre-filled via suggested_value since v0.69.3). Also makes it trivial to pick
            # e.g. this room's own Indeklima sensor by typing "indeklima" or
            # the room name into the picker's search — no hard dependency on
            # Indeklima, any sensor entity still works exactly as before.
            probatio.Optional(
                CONF_CO2_SENSOR,
                description={"suggested_value": defaults.get(CONF_CO2_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),  # CO₂ in ppm
            probatio.Optional(
                CONF_CO2_THRESHOLD,
                default=defaults.get(
                    CONF_CO2_THRESHOLD, DEFAULT_CO2_VENTILATION_THRESHOLD
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 500,
                        "max": 2000,
                        "step": 50,
                        "unit_of_measurement": "ppm",
                    }
                }
            ),
            probatio.Optional(
                CONF_ROOM_TEMP_SENSOR,
                description={"suggested_value": defaults.get(CONF_ROOM_TEMP_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),  # room temp °C
            probatio.Optional(
                CONF_BATTERY_SENSOR,
                description={"suggested_value": defaults.get(CONF_BATTERY_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),  # TRV battery %
            probatio.Optional(
                CONF_HUMIDITY_SENSOR,
                description={"suggested_value": defaults.get(CONF_HUMIDITY_SENSOR)},
            ): selector.selector(
                {"entity": {"domain": "sensor"}}
            ),  # relative humidity %
            # Lux/illuminance sensor (2026-09-14, punkt 7 — solar gain) —
            # optional. See const.py's CONF_LUX_SENSOR for the full
            # rationale. Has no effect at all unless the global
            # CONF_SOLAR_GAIN_ENABLED toggle (Season & global settings) is
            # also on.
            probatio.Optional(
                CONF_LUX_SENSOR,
                description={"suggested_value": defaults.get(CONF_LUX_SENSOR)},
            ): selector.selector({"entity": {"domain": "sensor"}}),  # illuminance, lux
            # ── Schedule / calendar override (v0.9.0, Fase D) ───────────────────
            # schedule.* or calendar.* entity — see engine/schedule_engine.py.
            # While a block/event is active, its temperature overrides this
            # room's normal target. Optional; leave empty to disable.
            # No default (never "" — the entity selector rejects "" as an
            # invalid entity ID, B17); pre-filled via suggested_value so the
            # field can also be cleared (v0.69.3, see _clearable_keys()).
            probatio.Optional(
                CONF_SCHEDULE_ENTITY,
                description={"suggested_value": defaults.get(CONF_SCHEDULE_ENTITY)},
            ): selector.selector({"entity": {"domain": ["schedule", "calendar"]}}),
        }
    )


def _person_schema(defaults: dict[str, Any] | None = None) -> probatio.Schema:
    defaults = defaults or {}
    return probatio.Schema(
        {
            probatio.Required(
                CONF_PERSON_ENTITY, default=defaults.get(CONF_PERSON_ENTITY, "")
            ): selector.selector({"entity": {"domain": "person"}}),
            probatio.Optional(
                CONF_PERSON_TRACKING, default=defaults.get(CONF_PERSON_TRACKING, True)
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_PREHEAT_LEAD_TIME_MIN,
                default=defaults.get(
                    CONF_PREHEAT_LEAD_TIME_MIN, DEFAULT_PREHEAT_LEAD_TIME_MIN
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 5,
                        "max": 90,
                        "step": 5,
                        "unit_of_measurement": "min",
                    }
                }
            ),
        }
    )


def _rename_room_in_doors(
    doors: list[dict[str, Any]], old_name: str, new_name: str
) -> list[dict[str, Any]]:
    """Point every door that referred to old_name at new_name."""
    renamed: list[dict[str, Any]] = []
    for door in doors:
        door = dict(door)
        if door.get(CONF_DOOR_ROOM_A) == old_name:
            door[CONF_DOOR_ROOM_A] = new_name
        if door.get(CONF_DOOR_ROOM_B) == old_name:
            door[CONF_DOOR_ROOM_B] = new_name
        renamed.append(door)
    return renamed


def _door_schema(
    defaults: dict[str, Any] | None = None, room_names: list[str] | None = None
) -> probatio.Schema:
    """Schema for one interior door — a contact sensor plus the two rooms it
    connects (see CONF_DOORS in const.py for the modeling rationale: unlike
    CONF_WINDOW_SENSORS, a door belongs to a PAIR of rooms, not one)."""
    defaults = defaults or {}
    room_names = room_names or []
    room_options = [{"value": name, "label": name} for name in room_names]
    return probatio.Schema(
        {
            probatio.Required(
                CONF_DOOR_SENSOR, default=defaults.get(CONF_DOOR_SENSOR, "")
            ): selector.selector({"entity": {"domain": "binary_sensor"}}),
            probatio.Required(
                CONF_DOOR_ROOM_A, default=defaults.get(CONF_DOOR_ROOM_A, "")
            ): selector.selector({"select": {"options": room_options}}),
            probatio.Required(
                CONF_DOOR_ROOM_B, default=defaults.get(CONF_DOOR_ROOM_B, "")
            ): selector.selector({"select": {"options": room_options}}),
        }
    )


def _notifications_schema(defaults: dict[str, Any] | None = None) -> probatio.Schema:
    defaults = defaults or {}
    return probatio.Schema(
        {
            probatio.Optional(
                CONF_NOTIFY_PRESENCE, default=defaults.get(CONF_NOTIFY_PRESENCE, True)
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_NOTIFY_WINDOWS, default=defaults.get(CONF_NOTIFY_WINDOWS, True)
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_NOTIFY_WINDOW_WARNING_30,
                default=defaults.get(CONF_NOTIFY_WINDOW_WARNING_30, True),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_NOTIFY_PREHEAT, default=defaults.get(CONF_NOTIFY_PREHEAT, True)
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_NOTIFY_MOLD_RISK,
                default=defaults.get(CONF_NOTIFY_MOLD_RISK, True),
            ): selector.selector({"boolean": {}}),
            # 2026-09-13 (architecture review #4) — generic escalation net on
            # top of every category above (plus categories with no dedicated
            # notifier of their own, e.g. heat-up-rate anomaly): one push once
            # an issue's been continuously active this many minutes. See
            # coordinator.py's _report_issue().
            probatio.Optional(
                CONF_NOTIFY_ISSUE_ESCALATION,
                default=defaults.get(CONF_NOTIFY_ISSUE_ESCALATION, True),
            ): selector.selector({"boolean": {}}),
            probatio.Optional(
                CONF_ISSUE_ESCALATION_MINUTES,
                default=defaults.get(
                    CONF_ISSUE_ESCALATION_MINUTES, DEFAULT_ISSUE_ESCALATION_MINUTES
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 10,
                        "max": 360,
                        "step": 10,
                        "unit_of_measurement": "min",
                    }
                }
            ),
        }
    )


def _remote_control_schema(defaults: dict[str, Any] | None = None) -> probatio.Schema:
    """Global physical remote (e.g. Aqara Climate Sensor W100) — see
    const.py's "Remote button control" section and engine/remote_button_engine.py.
    All 3 fields are optional `event.*` entities, independently configurable
    so any button/remote hardware can be assigned, not just one specific model.
    """
    defaults = defaults or {}
    return probatio.Schema(
        {
            probatio.Optional(
                CONF_BUTTON_TEMP_UP_ENTITY,
                description={
                    "suggested_value": defaults.get(CONF_BUTTON_TEMP_UP_ENTITY)
                },
            ): selector.selector({"entity": {"domain": "event"}}),
            probatio.Optional(
                CONF_BUTTON_TEMP_DOWN_ENTITY,
                description={
                    "suggested_value": defaults.get(CONF_BUTTON_TEMP_DOWN_ENTITY)
                },
            ): selector.selector({"entity": {"domain": "event"}}),
            probatio.Optional(
                CONF_BUTTON_MODE_TOGGLE_ENTITY,
                description={
                    "suggested_value": defaults.get(CONF_BUTTON_MODE_TOGGLE_ENTITY)
                },
            ): selector.selector({"entity": {"domain": "event"}}),
            # v0.59.0: auto-restore countdown for rooms the remote put into
            # manual — see coordinator.set_remote_override_expiry().
            probatio.Optional(
                CONF_REMOTE_OVERRIDE_DURATION_MIN,
                default=defaults.get(
                    CONF_REMOTE_OVERRIDE_DURATION_MIN,
                    DEFAULT_REMOTE_OVERRIDE_DURATION_MIN,
                ),
            ): selector.selector(
                {
                    "number": {
                        "min": 0,
                        "max": 720,
                        "step": 15,
                        "unit_of_measurement": "min",
                        "mode": "box",
                    }
                }
            ),
        }
    )
