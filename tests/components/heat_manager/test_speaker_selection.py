"""Tests for coordinator/speaker_selection.py: the same decision order as the
Indeklima integration. Pure logic, no Home Assistant needed."""

from __future__ import annotations

from custom_components.heat_manager.coordinator.speaker_selection import (
    PRESENCE_WINDOW_SEC,
    pick_briefing_speaker,
    pick_test_speaker,
    room_is_active,
)

KITCHEN = "media_player.kitchen"
LIVING = "media_player.living"
HUB = "media_player.hub"


def _sp(entity_id: str, area: str | None, online: bool = True) -> dict:
    return {"entity_id": entity_id, "area": area, "online": online}


def _pick(**overrides) -> list[str]:
    args = {
        "hv_state": "ready",
        "room_name": "Køkken",
        "room_override": None,
        "room_active": True,
        "speakers": [_sp(KITCHEN, "Køkken"), _sp(LIVING, "Stue"), _sp(HUB, None)],
        "fallback": HUB,
    }
    args.update(overrides)
    return pick_briefing_speaker(**args)


# room_is_active


def test_no_sensor_or_unreadable_sensor_is_active() -> None:
    assert room_is_active(None, None) is True
    assert room_is_active("unknown", None) is True
    assert room_is_active("unavailable", 99999.0) is True


def test_sensor_on_is_active() -> None:
    assert room_is_active("on", None) is True


def test_sensor_off_within_window_is_active() -> None:
    assert room_is_active("off", PRESENCE_WINDOW_SEC) is True


def test_sensor_off_past_window_is_inactive() -> None:
    assert room_is_active("off", PRESENCE_WINDOW_SEC + 1) is False


def test_sensor_off_without_change_time_is_inactive() -> None:
    assert room_is_active("off", None) is False


# pick_briefing_speaker: blocked states


def test_away_and_quiet_hours_speak_nothing() -> None:
    assert _pick(hv_state="away") == []
    assert _pick(hv_state="quiet_hours") == []


# pick_briefing_speaker: override and area


def test_online_override_wins_over_area() -> None:
    assert _pick(room_override=LIVING) == [LIVING]


def test_offline_override_falls_back_to_area() -> None:
    speakers = [_sp(LIVING, "Stue", online=False), _sp(KITCHEN, "Køkken")]
    assert _pick(room_override=LIVING, speakers=speakers) == [KITCHEN]


def test_single_area_match_is_chosen() -> None:
    assert _pick() == [KITCHEN]


def test_area_match_ignores_case_and_spaces() -> None:
    speakers = [_sp(KITCHEN, "  KØKKEN ")]
    assert _pick(room_name="køkken", speakers=speakers) == [KITCHEN]


def test_offline_area_match_is_not_chosen() -> None:
    speakers = [_sp(KITCHEN, "Køkken", online=False), _sp(HUB, None)]
    assert _pick(speakers=speakers) == [HUB]


def test_two_online_speakers_in_area_is_ambiguous_and_no_fallback() -> None:
    speakers = [
        _sp(KITCHEN, "Køkken"),
        _sp("media_player.kitchen_2", "Køkken"),
        _sp(HUB, None),
    ]
    assert _pick(speakers=speakers) == []


def test_ambiguous_room_with_valid_override_is_not_ambiguous() -> None:
    speakers = [_sp(KITCHEN, "Køkken"), _sp("media_player.kitchen_2", "Køkken")]
    assert _pick(room_override=KITCHEN, speakers=speakers) == [KITCHEN]


# pick_briefing_speaker: presence and fallback


def test_inactive_room_uses_fallback_not_its_speaker() -> None:
    assert _pick(room_active=False) == [HUB]


def test_inactive_room_with_ambiguous_speakers_still_uses_fallback() -> None:
    speakers = [
        _sp(KITCHEN, "Køkken"),
        _sp("media_player.kitchen_2", "Køkken"),
        _sp(HUB, None),
    ]
    assert _pick(room_active=False, speakers=speakers) == [HUB]


def test_no_room_uses_fallback() -> None:
    assert _pick(room_name=None) == [HUB]


def test_room_without_speaker_uses_fallback() -> None:
    assert _pick(room_name="Badeværelse") == [HUB]


def test_offline_fallback_speaks_nothing() -> None:
    speakers = [_sp(KITCHEN, "Køkken"), _sp(HUB, None, online=False)]
    assert _pick(room_name="Badeværelse", speakers=speakers) == []


def test_no_fallback_configured_speaks_nothing() -> None:
    assert _pick(room_name="Badeværelse", fallback=None) == []


def test_malformed_speaker_entries_are_ignored() -> None:
    speakers = [
        "not a dict",
        {"area": "Køkken", "online": True},
        _sp(KITCHEN, "Køkken"),
    ]
    assert _pick(speakers=speakers) == [KITCHEN]


def test_test_speaker_prefers_online_fallback():
    speakers = [
        {"entity_id": "media_player.a", "online": True},
        {"entity_id": "media_player.b", "online": True},
    ]
    assert pick_test_speaker(speakers, "media_player.b") == "media_player.b"


def test_test_speaker_falls_back_to_first_online_when_fallback_offline():
    speakers = [
        {"entity_id": "media_player.a", "online": False},
        {"entity_id": "media_player.b", "online": True},
    ]
    assert pick_test_speaker(speakers, "media_player.a") == "media_player.b"


def test_test_speaker_none_when_nobody_online():
    speakers = [{"entity_id": "media_player.a", "online": False}]
    assert pick_test_speaker(speakers, None) is None
    assert pick_test_speaker([], "media_player.a") is None
