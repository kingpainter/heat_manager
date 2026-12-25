"""Options-flow schemas for House Voice speaker choice.

The presence sensor is optional and always shown on a room. The speaker
override and the hub fallback appear only when House Voice is on. Needs the
Home Assistant test environment (probatio, selector), so it runs in CI only.
"""

from __future__ import annotations

import probatio

from custom_components.heat_manager.config_schemas import _room_schema, _step1_schema
from custom_components.heat_manager.const import (
    CONF_HOUSE_VOICE_ENABLED,
    CONF_HV_FALLBACK_SPEAKER,
    CONF_ROOM_PIR,
    CONF_ROOM_SPEAKER,
)


def _keys(schema: probatio.Schema) -> set[str]:
    return {str(key.schema) for key in schema.schema}


def _optional(schema: probatio.Schema, name: str) -> bool:
    return any(
        isinstance(key, probatio.Optional) and str(key.schema) == name
        for key in schema.schema
    )


def test_room_presence_sensor_is_always_shown_and_optional() -> None:
    assert CONF_ROOM_PIR in _keys(_room_schema())
    assert CONF_ROOM_PIR in _keys(_room_schema(hv_enabled=True))
    assert _optional(_room_schema(), CONF_ROOM_PIR)


def test_room_speaker_override_only_when_house_voice_is_on() -> None:
    assert CONF_ROOM_SPEAKER not in _keys(_room_schema())
    assert CONF_ROOM_SPEAKER not in _keys(_room_schema(hv_enabled=False))
    assert CONF_ROOM_SPEAKER in _keys(_room_schema(hv_enabled=True))
    assert _optional(_room_schema(hv_enabled=True), CONF_ROOM_SPEAKER)


def test_hub_fallback_speaker_only_when_house_voice_is_on() -> None:
    assert CONF_HV_FALLBACK_SPEAKER not in _keys(_step1_schema({}))
    assert CONF_HV_FALLBACK_SPEAKER not in _keys(
        _step1_schema({CONF_HOUSE_VOICE_ENABLED: False})
    )
    schema = _step1_schema({CONF_HOUSE_VOICE_ENABLED: True})
    assert CONF_HV_FALLBACK_SPEAKER in _keys(schema)
    assert _optional(schema, CONF_HV_FALLBACK_SPEAKER)
