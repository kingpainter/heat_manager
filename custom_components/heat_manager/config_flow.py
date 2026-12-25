"""
Heat Manager — Config Flow

4-step setup wizard:
  Step 1: Season & global settings
  Step 2: Rooms (repeatable)
  Step 3: Persons (repeatable)
  Step 4: Notification preferences

Options flow allows editing global settings, managing rooms,
managing persons, and notification preferences after setup.

FIX: FlowResult → ConfigFlowResult (HA 2024+ correct type)
"""

from __future__ import annotations

import logging
from typing import (
    Any,
)

import probatio
from homeassistant import (
    config_entries,
)
from homeassistant.core import (
    callback,
)
from homeassistant.helpers import (
    selector,
)

from .config_schemas import (
    _merge_clearing,
    _notifications_schema,
    _person_schema,
    _remote_control_schema,
    _rename_room_in_doors,
    _room_schema,
    _show_netatmo_backend_choice,
    _step1_schema,
    _trv_schema,
    _validate_trv_input,
)
from .const import (
    ALARM_ARMED_STATES,
    CONF_ALARM_AWAY_STATES,
    CONF_ALARM_PANEL,
    CONF_CLIMATE_ENTITY,
    CONF_NETATMO_BACKEND,
    CONF_PERSON_ENTITY,
    CONF_PERSONS,
    CONF_ROOM_NAME,
    CONF_ROOMS,
    CONF_TRVS,
    CONF_WEATHER_ENTITY,
    DEFAULT_ALARM_AWAY_STATES,
    DOMAIN,
)
from .migrations import (
    migrate_room_to_trvs,
)
from .options_flow import HeatManagerOptionsFlow

__all__ = [
    "_merge_clearing",
    "_remote_control_schema",
    "_rename_room_in_doors",
    "_room_schema",
    "_show_netatmo_backend_choice",
    "_step1_schema",
    "_trv_schema",
    "_validate_trv_input",
]

_LOGGER = logging.getLogger(__name__)


# ── Config Flow ───────────────────────────────────────────────────────────────


class HeatManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the initial setup wizard."""

    VERSION = 2

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._rooms: list[dict[str, Any]] = []
        self._persons: list[dict[str, Any]] = []
        self._room_draft: dict[str, Any] | None = None
        self._trv_draft: list[dict[str, Any]] = []
        self._editing_trv_index: int | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            weather = user_input.get(CONF_WEATHER_ENTITY, "")
            if weather and self.hass.states.get(weather) is None:
                errors[CONF_WEATHER_ENTITY] = "entity_not_found"
            if not errors:
                self._data.update(user_input)
                return await self.async_step_room()

        return self.async_show_form(
            step_id="user",
            data_schema=_step1_schema(
                user_input or {},
                show_netatmo_backend=_show_netatmo_backend_choice(
                    self.hass, user_input or {}
                ),
            ),
            errors=errors,
        )

    async def async_step_room(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            room_name = user_input.get(CONF_ROOM_NAME, "").strip()

            if room_name:
                existing_names = [r[CONF_ROOM_NAME].lower() for r in self._rooms]
                if room_name.lower() in existing_names:
                    errors[CONF_ROOM_NAME] = "duplicate_room"
                else:
                    user_input[CONF_ROOM_NAME] = room_name
                    self._room_draft = user_input
                    self._trv_draft = []
                    return await self.async_step_room_trvs_menu()

        return self.async_show_form(
            step_id="room",
            data_schema=_room_schema(user_input or {}),
            errors=errors,
            description_placeholders={"room_count": str(len(self._rooms))},
        )

    async def async_step_room_trvs_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Add/edit/delete this room's TRVs before it's saved.

        2026-09-11: zero TRVs is a deliberate, supported choice (a
        monitoring-only room — temp/humidity sensor, no heat source of its
        own, e.g. a hallway) — previously required at least one, mirroring
        CONF_CLIMATE_ENTITY's old Required status at the room level, but
        every engine already tolerates an empty TRV list gracefully."""
        assert self._room_draft is not None

        if user_input is not None:
            action = user_input.get("action")
            if action == "add":
                return await self.async_step_room_trv_add()
            if action and action.startswith("edit:"):
                self._editing_trv_index = int(action[len("edit:") :])
                return await self.async_step_room_trv_edit()
            if action and action.startswith("delete:"):
                del self._trv_draft[int(action[len("delete:") :])]
                return await self.async_step_room_trvs_menu()
            if action in ("done_add_room", "done"):
                self._room_draft[CONF_TRVS] = self._trv_draft
                # 2026-09 audit fix: mirror trvs[0]'s fields back onto the
                # room's flat keys (climate_entity, homekit_climate_entity,
                # trv_type, pi_demand_entity, calibration_entity) at save
                # time. Without this, a room saved through this per-TRV UI
                # had CONF_TRVS but no flat climate_entity at all — every
                # reader now goes through coordinator.get_climate_entity()
                # and friends instead, so this is now purely a compatibility
                # mirror (diagnostics/tests that still read the flat field
                # directly), not a functional dependency.
                self._room_draft = migrate_room_to_trvs(self._room_draft)
                self._rooms.append(self._room_draft)
                self._room_draft = None
                self._trv_draft = []
                if action == "done_add_room":
                    return await self.async_step_room()
                self._data[CONF_ROOMS] = self._rooms
                return await self.async_step_person()

        options = [
            {
                "value": f"edit:{i}",
                "label": f"Edit: {trv[CONF_CLIMATE_ENTITY]}",
            }
            for i, trv in enumerate(self._trv_draft)
        ]
        options += [
            {
                "value": f"delete:{i}",
                "label": f"Delete: {trv[CONF_CLIMATE_ENTITY]}",
            }
            for i, trv in enumerate(self._trv_draft)
        ]
        options.append({"value": "add", "label": "Add a TRV"})
        if self._trv_draft:
            options.append(
                {"value": "done_add_room", "label": "Save room and add another room"}
            )
            options.append({"value": "done", "label": "Save room and continue"})
        else:
            # 2026-09-11: a room with zero TRVs is a deliberate, supported
            # choice — a monitoring-only room (temp/humidity sensor, no
            # heat source of its own, e.g. a hallway connecting every other
            # room) that every engine already tolerates gracefully:
            # get_climate_entity() returns None for it, and every "for trv
            # in get_room_trvs(room_name)" loop across the codebase simply
            # no-ops on an empty list. migrate_room_to_trvs() already had an
            # explicit `if not trvs: return room` early-out for exactly this
            # case. Labelled explicitly here so it reads as an intentional
            # choice on the "Save room" button itself, not a silently
            # accepted gap — see planning/heat_manager_features_2026-09-11.md
            # follow-up conversation (the "Gang" hallway case).
            options.append(
                {
                    "value": "done_add_room",
                    "label": "Save room without a TRV (monitoring only) and add another room",
                }
            )
            options.append(
                {
                    "value": "done",
                    "label": "Save room without a TRV (monitoring only)",
                }
            )

        return self.async_show_form(
            step_id="room_trvs_menu",
            data_schema=probatio.Schema(
                {
                    probatio.Required("action"): selector.selector(
                        {"select": {"options": options}}
                    )
                }
            ),
            description_placeholders={
                "room_name": self._room_draft[CONF_ROOM_NAME],
                "trv_count": str(len(self._trv_draft)),
            },
        )

    async def async_step_room_trv_add(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate_trv_input(
                self.hass, user_input, self._data.get(CONF_NETATMO_BACKEND)
            )
            if not errors:
                self._trv_draft.append(user_input)
                return await self.async_step_room_trvs_menu()

        return self.async_show_form(
            step_id="room_trv_add", data_schema=_trv_schema(), errors=errors
        )

    async def async_step_room_trv_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        idx = self._editing_trv_index
        assert idx is not None

        if user_input is not None:
            errors = _validate_trv_input(
                self.hass, user_input, self._data.get(CONF_NETATMO_BACKEND)
            )
            if not errors:
                self._trv_draft[idx] = user_input
                return await self.async_step_room_trvs_menu()

        return self.async_show_form(
            step_id="room_trv_edit",
            data_schema=_trv_schema(self._trv_draft[idx]),
            errors=errors,
        )

    async def async_step_person(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            action = user_input.pop("_action", "add_more")
            person = user_input.get(CONF_PERSON_ENTITY, "")

            if person:
                existing = [p[CONF_PERSON_ENTITY] for p in self._persons]
                if person in existing:
                    errors[CONF_PERSON_ENTITY] = "duplicate_person"
                elif self.hass.states.get(person) is None:
                    errors[CONF_PERSON_ENTITY] = "entity_not_found"
                else:
                    self._persons.append(dict(user_input))

            if not errors and action == "done":
                self._data[CONF_PERSONS] = self._persons
                return await self.async_step_presence_global()

        schema = probatio.Schema(
            {
                **_person_schema(user_input or {}).schema,
                probatio.Optional("_action", default="add_more"): selector.selector(
                    {
                        "select": {
                            "options": [
                                {
                                    "value": "add_more",
                                    "label": "Save and add another person",
                                },
                                {"value": "done", "label": "Save and continue"},
                            ]
                        }
                    }
                ),
            }
        )

        return self.async_show_form(
            step_id="person",
            data_schema=schema,
            errors=errors,
            description_placeholders={"person_count": str(len(self._persons))},
        )

    async def async_step_presence_global(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_notifications()

        return self.async_show_form(
            step_id="presence_global",
            data_schema=probatio.Schema(
                {
                    # default=probatio.UNDEFINED (not "") — the entity selector
                    # rejects "" as an invalid entity ID, which blocked
                    # saving whenever this optional field was left empty.
                    # See B17.
                    probatio.Optional(
                        CONF_ALARM_PANEL, default=probatio.UNDEFINED
                    ): selector.selector({"entity": {"domain": "alarm_control_panel"}}),
                    # v0.67.7: which armed states mean "house empty".
                    probatio.Optional(
                        CONF_ALARM_AWAY_STATES,
                        default=list(DEFAULT_ALARM_AWAY_STATES),
                    ): selector.selector(
                        {
                            "select": {
                                "options": list(ALARM_ARMED_STATES),
                                "multiple": True,
                                "mode": "list",
                                "translation_key": "alarm_away_states",
                            }
                        }
                    ),
                }
            ),
        )

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            return self.async_create_entry(title="Heat Manager", data=self._data)

        return self.async_show_form(
            step_id="notifications",
            data_schema=_notifications_schema(),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> HeatManagerOptionsFlow:
        return HeatManagerOptionsFlow(config_entry)


# ── Options Flow ──────────────────────────────────────────────────────────────
