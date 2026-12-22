"""Deleting or renaming a room must not leave doors or room state behind."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from custom_components.heat_manager.config_flow import _rename_room_in_doors
from custom_components.heat_manager.const import (
    CONF_DOOR_ROOM_A,
    CONF_DOOR_ROOM_B,
    CONF_DOOR_SENSOR,
    CONF_DOORS,
    CONF_ROOM_NAME,
    RoomState,
)
from custom_components.heat_manager.coordinator.base import CoordinatorBase
from custom_components.heat_manager.coordinator.persistence import (
    CoordinatorPersistence,
)


def _door(room_a: str, room_b: str) -> dict[str, str]:
    return {
        CONF_DOOR_SENSOR: f"binary_sensor.{room_a}_{room_b}_door".lower(),
        CONF_DOOR_ROOM_A: room_a,
        CONF_DOOR_ROOM_B: room_b,
    }


def test_doors_property_ignores_doors_whose_room_is_gone() -> None:
    fake = SimpleNamespace(
        rooms=[{CONF_ROOM_NAME: "Kitchen"}, {CONF_ROOM_NAME: "Hall"}],
        config={CONF_DOORS: [_door("Kitchen", "Hall"), _door("Kitchen", "Gone")]},
    )

    doors = CoordinatorBase.doors.fget(fake)

    assert [(d[CONF_DOOR_ROOM_A], d[CONF_DOOR_ROOM_B]) for d in doors] == [
        ("Kitchen", "Hall")
    ]


def test_rename_room_in_doors_updates_both_sides_without_mutating_input() -> None:
    doors = [_door("Kitchen", "Hall"), _door("Hall", "Bath")]

    renamed = _rename_room_in_doors(doors, "Hall", "Lobby")

    assert renamed[0][CONF_DOOR_ROOM_B] == "Lobby"
    assert renamed[1][CONF_DOOR_ROOM_A] == "Lobby"
    assert doors[0][CONF_DOOR_ROOM_B] == "Hall"


def test_restore_override_snapshot_skips_rooms_that_no_longer_exist() -> None:
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    snap = {
        "overrides": {
            "Kitchen": {"source": "switch", "expires_at": None},
            "Gone": {"source": "switch", "expires_at": None},
        },
        "boost_active_rooms": {"Kitchen": True, "Gone": True},
        "boost_expires_at": expires,
    }
    fake = SimpleNamespace(
        entry=SimpleNamespace(options={"_override_snap": json.dumps(snap)}),
        rooms=[{CONF_ROOM_NAME: "Kitchen"}],
        room_states={},
        room_override_expires_at={},
        room_override_source={},
        boost_expires_at=None,
        boost_active_rooms={},
    )

    CoordinatorPersistence._restore_override_snapshot(fake)

    assert fake.room_states == {"Kitchen": RoomState.OVERRIDE}
    assert fake.boost_active_rooms == {"Kitchen": True}
