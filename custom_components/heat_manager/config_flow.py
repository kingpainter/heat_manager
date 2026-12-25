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
    _door_schema,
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
    CONF_DOOR_ROOM_A,
    CONF_DOOR_ROOM_B,
    CONF_DOOR_SENSOR,
    CONF_DOORS,
    CONF_NETATMO_BACKEND,
    CONF_PERSON_ENTITY,
    CONF_PERSONS,
    CONF_ROOM_NAME,
    CONF_ROOMS,
    CONF_TRVS,
    CONF_WEATHER_ENTITY,
    CONF_WINDOW_SENSORS,
    DEFAULT_ALARM_AWAY_STATES,
    DOMAIN,
)
from .migrations import (
    migrate_room_to_trvs,
)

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


class HeatManagerOptionsFlow(config_entries.OptionsFlow):
    """Post-setup options: edit global, manage rooms/persons, notifications."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry
        self._rooms: list[dict[str, Any]] = []
        self._persons: list[dict[str, Any]] = []
        self._doors: list[dict[str, Any]] = []
        self._editing_room_name: str | None = None
        self._editing_person_entity: str | None = None
        self._editing_door_sensor: str | None = None
        self._room_draft: dict[str, Any] | None = None
        self._trv_draft: list[dict[str, Any]] = []
        self._editing_trv_index: int | None = None

    def _current(self) -> dict[str, Any]:
        return {**self._config_entry.data, **self._config_entry.options}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            section = user_input.get("section")
            if section == "global":
                return await self.async_step_global()
            if section == "rooms":
                return await self.async_step_rooms_menu()
            if section == "persons":
                return await self.async_step_persons_menu()
            if section == "doors":
                return await self.async_step_doors_menu()
            if section == "notifications":
                return await self.async_step_notifications()
            if section == "remote_control":
                return await self.async_step_remote_control()

        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required("section"): selector.selector(
                        {
                            "select": {
                                "options": [
                                    {
                                        "value": "global",
                                        "label": "Season & global settings",
                                    },
                                    {"value": "rooms", "label": "Manage rooms"},
                                    {"value": "persons", "label": "Manage persons"},
                                    {
                                        "value": "doors",
                                        "label": "Manage interior doors",
                                    },
                                    {
                                        "value": "notifications",
                                        "label": "Notification preferences",
                                    },
                                    {
                                        "value": "remote_control",
                                        "label": "Remote control",
                                    },
                                ]
                            }
                        }
                    )
                }
            ),
        )

    async def async_step_global(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        current = self._current()
        schema = _step1_schema(
            current,
            show_netatmo_backend=_show_netatmo_backend_choice(self.hass, current),
        )
        if user_input is not None:
            return self.async_create_entry(
                data=_merge_clearing(current, user_input, schema)
            )
        return self.async_show_form(
            step_id="global",
            data_schema=schema,
        )

    async def async_step_rooms_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        current_rooms = self._current().get(CONF_ROOMS, [])

        if user_input is not None:
            action = user_input.get("action")
            if action == "add":
                self._rooms = list(current_rooms)
                return await self.async_step_room_add()
            if action and action.startswith("edit:"):
                room_name = action[len("edit:") :]
                self._rooms = list(current_rooms)
                self._editing_room_name = room_name
                return await self.async_step_room_edit()
            if action and action.startswith("delete:"):
                room_name = action[len("delete:") :]
                updated = [
                    r for r in current_rooms if r.get(CONF_ROOM_NAME) != room_name
                ]
                # Remove doors that touched the deleted room, so they do not
                # linger in the panel or in the door menu.
                doors = [
                    d
                    for d in self._current().get(CONF_DOORS, [])
                    if d.get(CONF_DOOR_ROOM_A) != room_name
                    and d.get(CONF_DOOR_ROOM_B) != room_name
                ]
                return self.async_create_entry(
                    data={
                        **self._current(),
                        CONF_ROOMS: updated,
                        CONF_DOORS: doors,
                    }
                )

        options = [
            {
                "value": f"edit:{r[CONF_ROOM_NAME]}",
                "label": f"Edit: {r[CONF_ROOM_NAME]}",
            }
            for r in current_rooms
        ]
        options += [
            {
                "value": f"delete:{r[CONF_ROOM_NAME]}",
                "label": f"Delete: {r[CONF_ROOM_NAME]}",
            }
            for r in current_rooms
        ]
        options.append({"value": "add", "label": "Add a new room"})

        return self.async_show_form(
            step_id="rooms_menu",
            data_schema=probatio.Schema(
                {
                    probatio.Required("action"): selector.selector(
                        {"select": {"options": options}}
                    )
                }
            ),
            description_placeholders={"room_count": str(len(current_rooms))},
        )

    async def async_step_room_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        original_name = self._editing_room_name
        current_room = next(
            (r for r in self._rooms if r.get(CONF_ROOM_NAME) == original_name), None
        )
        if current_room is None:
            return await self.async_step_rooms_menu()

        if user_input is not None:
            room_name = user_input.get(CONF_ROOM_NAME, "").strip()
            other_names = [
                r[CONF_ROOM_NAME].lower()
                for r in self._rooms
                if r.get(CONF_ROOM_NAME) != original_name
            ]

            if room_name.lower() in other_names:
                errors[CONF_ROOM_NAME] = "duplicate_room"
            else:
                user_input[CONF_ROOM_NAME] = room_name
                self._room_draft = user_input
                self._trv_draft = list(current_room.get(CONF_TRVS, []))
                return await self.async_step_room_trvs_menu()

        # Read-only summary of this room's already-configured TRVs, shown on
        # this first screen — the actual add/edit/delete UI for them is the
        # next step (room_trvs_menu), but users kept expecting to see what's
        # already there before getting that far.
        trv_summary = (
            ", ".join(
                trv.get(CONF_CLIMATE_ENTITY, "?")
                for trv in current_room.get(CONF_TRVS, [])
            )
            or "none yet"
        )

        return self.async_show_form(
            step_id="room_edit",
            data_schema=_room_schema(current_room),
            errors=errors,
            description_placeholders={
                "room_name": original_name or "",
                "trv_summary": trv_summary,
            },
        )

    async def async_step_room_add(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            room_name = user_input.get(CONF_ROOM_NAME, "").strip()
            existing_names = [r[CONF_ROOM_NAME].lower() for r in self._rooms]

            if room_name.lower() in existing_names:
                errors[CONF_ROOM_NAME] = "duplicate_room"
            else:
                user_input[CONF_ROOM_NAME] = room_name
                self._room_draft = user_input
                self._trv_draft = []
                return await self.async_step_room_trvs_menu()

        return self.async_show_form(
            step_id="room_add",
            data_schema=_room_schema(),
            errors=errors,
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
            if action == "done":
                self._room_draft[CONF_TRVS] = self._trv_draft
                # 2026-09 audit fix — see the identical comment in the
                # initial config flow's async_step_room_trvs_menu().
                self._room_draft = migrate_room_to_trvs(self._room_draft)
                original_name = self._editing_room_name
                if original_name is not None:
                    updated_rooms = [
                        self._room_draft
                        if r.get(CONF_ROOM_NAME) == original_name
                        else r
                        for r in self._rooms
                    ]
                else:
                    updated_rooms = [*self._rooms, self._room_draft]
                doors = self._current().get(CONF_DOORS, [])
                new_name = self._room_draft.get(CONF_ROOM_NAME, "")
                if original_name is not None and new_name != original_name:
                    doors = _rename_room_in_doors(doors, original_name, new_name)
                return self.async_create_entry(
                    data={
                        **self._current(),
                        CONF_ROOMS: updated_rooms,
                        CONF_DOORS: doors,
                    }
                )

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
        # 2026-09-11: a room with zero TRVs is a deliberate, supported choice
        # (monitoring-only room, e.g. a hallway) — see the identical comment
        # in the initial config flow's async_step_room_trvs_menu() for why
        # this is safe everywhere else in the codebase. Always offer "Save
        # room" now, just with a label that makes the zero-TRV case explicit
        # rather than silently allowed.
        options.append(
            {
                "value": "done",
                "label": "Save room"
                if self._trv_draft
                else "Save room without a TRV (monitoring only)",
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
                self.hass, user_input, self._current().get(CONF_NETATMO_BACKEND)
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
                self.hass, user_input, self._current().get(CONF_NETATMO_BACKEND)
            )
            if not errors:
                self._trv_draft[idx] = user_input
                return await self.async_step_room_trvs_menu()

        return self.async_show_form(
            step_id="room_trv_edit",
            data_schema=_trv_schema(self._trv_draft[idx]),
            errors=errors,
        )

    async def async_step_persons_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        current_persons = self._current().get(CONF_PERSONS, [])

        if user_input is not None:
            action = user_input.get("action")
            if action == "add":
                self._persons = list(current_persons)
                return await self.async_step_person_add()
            if action and action.startswith("edit:"):
                entity_id = action[len("edit:") :]
                self._persons = list(current_persons)
                self._editing_person_entity = entity_id
                return await self.async_step_person_edit()
            if action and action.startswith("delete:"):
                entity_id = action[len("delete:") :]
                updated = [
                    p for p in current_persons if p.get(CONF_PERSON_ENTITY) != entity_id
                ]
                return self.async_create_entry(
                    data={**self._current(), CONF_PERSONS: updated}
                )

        options = [
            {
                "value": f"edit:{p[CONF_PERSON_ENTITY]}",
                "label": f"Edit: {p[CONF_PERSON_ENTITY].split('.')[-1]}",
            }
            for p in current_persons
        ]
        options += [
            {
                "value": f"delete:{p[CONF_PERSON_ENTITY]}",
                "label": f"Delete: {p[CONF_PERSON_ENTITY].split('.')[-1]}",
            }
            for p in current_persons
        ]
        options.append({"value": "add", "label": "Add a new person"})

        return self.async_show_form(
            step_id="persons_menu",
            data_schema=probatio.Schema(
                {
                    probatio.Required("action"): selector.selector(
                        {"select": {"options": options}}
                    )
                }
            ),
            description_placeholders={"person_count": str(len(current_persons))},
        )

    async def async_step_person_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        original_entity = self._editing_person_entity
        current_person = next(
            (p for p in self._persons if p.get(CONF_PERSON_ENTITY) == original_entity),
            None,
        )
        if current_person is None:
            return await self.async_step_persons_menu()

        if user_input is not None:
            person = user_input.get(CONF_PERSON_ENTITY, "")
            other_entities = [
                p[CONF_PERSON_ENTITY]
                for p in self._persons
                if p.get(CONF_PERSON_ENTITY) != original_entity
            ]

            if person in other_entities:
                errors[CONF_PERSON_ENTITY] = "duplicate_person"
            elif person and self.hass.states.get(person) is None:
                errors[CONF_PERSON_ENTITY] = "entity_not_found"
            else:
                updated_persons = [
                    dict(user_input)
                    if p.get(CONF_PERSON_ENTITY) == original_entity
                    else p
                    for p in self._persons
                ]
                return self.async_create_entry(
                    data={**self._current(), CONF_PERSONS: updated_persons}
                )

        return self.async_show_form(
            step_id="person_edit",
            data_schema=_person_schema(current_person),
            errors=errors,
            description_placeholders={"person_entity": original_entity or ""},
        )

    async def async_step_person_add(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            person = user_input.get(CONF_PERSON_ENTITY, "")
            existing = [p[CONF_PERSON_ENTITY] for p in self._persons]
            if person in existing:
                errors[CONF_PERSON_ENTITY] = "duplicate_person"
            elif person and self.hass.states.get(person) is None:
                errors[CONF_PERSON_ENTITY] = "entity_not_found"
            else:
                self._persons.append(dict(user_input))
                return self.async_create_entry(
                    data={**self._current(), CONF_PERSONS: self._persons}
                )

        return self.async_show_form(
            step_id="person_add",
            data_schema=_person_schema(),
            errors=errors,
        )

    def _door_room_pair(self, door: dict[str, Any]) -> frozenset[str]:
        return frozenset(
            {str(door.get(CONF_DOOR_ROOM_A, "")), str(door.get(CONF_DOOR_ROOM_B, ""))}
        )

    def _validate_door(
        self, user_input: dict[str, Any], other_doors: list[dict[str, Any]]
    ) -> dict[str, str]:
        """Shared validation for door add/edit. Returns an errors dict (empty
        if valid). Room-pair uniqueness and room_a != room_b are hard errors —
        a door is defined by its pair of rooms, so either mistake silently
        produces a meaningless or duplicate config. A door sensor that is
        ALSO configured as a window sensor elsewhere is only logged (2026-09-11
        proposal, item 1/2: soft warning, not a blocker — some contact sensors
        legitimately sit on a door that is both an interior passage and, in
        some floor plans, worth keeping as a window-suppression trigger too)."""
        errors: dict[str, str] = {}
        sensor = user_input.get(CONF_DOOR_SENSOR, "")
        room_a = user_input.get(CONF_DOOR_ROOM_A, "")
        room_b = user_input.get(CONF_DOOR_ROOM_B, "")

        if room_a and room_b and room_a == room_b:
            errors[CONF_DOOR_ROOM_B] = "same_room"
        elif frozenset({room_a, room_b}) in {
            self._door_room_pair(d) for d in other_doors
        }:
            errors["base"] = "duplicate_door_pair"
        elif sensor and self.hass.states.get(sensor) is None:
            errors[CONF_DOOR_SENSOR] = "entity_not_found"
        elif sensor in {d.get(CONF_DOOR_SENSOR) for d in other_doors}:
            errors[CONF_DOOR_SENSOR] = "duplicate_door_sensor"

        if not errors and sensor:
            current_rooms = self._current().get(CONF_ROOMS, [])
            for room in current_rooms:
                if sensor in room.get(CONF_WINDOW_SENSORS, []):
                    _LOGGER.warning(
                        "Door sensor '%s' is already configured as a window "
                        "sensor on room '%s' — this is allowed, but the same "
                        "contact will now drive both WindowEngine and "
                        "DoorEngine logic.",
                        sensor,
                        room.get(CONF_ROOM_NAME),
                    )
        return errors

    async def async_step_doors_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        current_doors = self._current().get(CONF_DOORS, [])

        def _label(door: dict[str, Any]) -> str:
            sensor_name = door.get(CONF_DOOR_SENSOR, "").split(".")[-1]
            return (
                f"{door.get(CONF_DOOR_ROOM_A)} ↔ {door.get(CONF_DOOR_ROOM_B)} "
                f"({sensor_name})"
            )

        if user_input is not None:
            action = user_input.get("action")
            if action == "add":
                self._doors = list(current_doors)
                return await self.async_step_door_add()
            if action and action.startswith("edit:"):
                sensor_id = action[len("edit:") :]
                self._doors = list(current_doors)
                self._editing_door_sensor = sensor_id
                return await self.async_step_door_edit()
            if action and action.startswith("delete:"):
                sensor_id = action[len("delete:") :]
                updated = [
                    d for d in current_doors if d.get(CONF_DOOR_SENSOR) != sensor_id
                ]
                return self.async_create_entry(
                    data={**self._current(), CONF_DOORS: updated}
                )

        options = [
            {"value": f"edit:{d[CONF_DOOR_SENSOR]}", "label": f"Edit: {_label(d)}"}
            for d in current_doors
        ]
        options += [
            {"value": f"delete:{d[CONF_DOOR_SENSOR]}", "label": f"Delete: {_label(d)}"}
            for d in current_doors
        ]
        options.append({"value": "add", "label": "Add a new interior door"})

        return self.async_show_form(
            step_id="doors_menu",
            data_schema=probatio.Schema(
                {
                    probatio.Required("action"): selector.selector(
                        {"select": {"options": options}}
                    )
                }
            ),
            description_placeholders={"door_count": str(len(current_doors))},
        )

    async def async_step_door_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        original_sensor = self._editing_door_sensor
        current_door = next(
            (d for d in self._doors if d.get(CONF_DOOR_SENSOR) == original_sensor),
            None,
        )
        if current_door is None:
            return await self.async_step_doors_menu()

        other_doors = [
            d for d in self._doors if d.get(CONF_DOOR_SENSOR) != original_sensor
        ]
        room_names = [r[CONF_ROOM_NAME] for r in self._current().get(CONF_ROOMS, [])]

        if user_input is not None:
            errors = self._validate_door(user_input, other_doors)
            if not errors:
                updated_doors = [
                    dict(user_input)
                    if d.get(CONF_DOOR_SENSOR) == original_sensor
                    else d
                    for d in self._doors
                ]
                return self.async_create_entry(
                    data={**self._current(), CONF_DOORS: updated_doors}
                )

        return self.async_show_form(
            step_id="door_edit",
            data_schema=_door_schema(current_door, room_names),
            errors=errors,
            description_placeholders={"door_sensor": original_sensor or ""},
        )

    async def async_step_door_add(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        room_names = [r[CONF_ROOM_NAME] for r in self._current().get(CONF_ROOMS, [])]

        if user_input is not None:
            errors = self._validate_door(user_input, self._doors)
            if not errors:
                self._doors.append(dict(user_input))
                return self.async_create_entry(
                    data={**self._current(), CONF_DOORS: self._doors}
                )

        return self.async_show_form(
            step_id="door_add",
            data_schema=_door_schema(room_names=room_names),
            errors=errors,
        )

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={**self._current(), **user_input})
        return self.async_show_form(
            step_id="notifications",
            data_schema=_notifications_schema(self._current()),
        )

    async def async_step_remote_control(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        current = self._current()
        schema = _remote_control_schema(current)
        if user_input is not None:
            return self.async_create_entry(
                data=_merge_clearing(current, user_input, schema)
            )
        return self.async_show_form(
            step_id="remote_control",
            data_schema=schema,
        )
