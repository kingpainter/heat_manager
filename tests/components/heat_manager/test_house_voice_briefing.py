"""Tests for coordinator/house_voice_briefing.py: packet format (section 4), due
check (section 2.3), result handling (section 5.2) and contact (section 8.5).
Pure logic, no Home Assistant needed."""

from __future__ import annotations

import pytest

from custom_components.heat_manager.coordinator.house_voice_briefing import (
    ACTION_FIX_PACKET,
    ACTION_HELLO_THEN_RETRY,
    ACTION_NONE,
    ACTION_RECHOOSE_SPEAKERS,
    ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN,
    DEFAULT_COOLDOWN_SEC,
    PUSH_NOTIFICATIONS,
    VOICE_NOTIFICATIONS,
    BriefingMemory,
    PacketError,
    build_packet,
    fingerprint,
    hello_accepted,
    interpret_response,
)

SPEAKER = "media_player.stue_hoejtaler"


def _packet(text: str = "Vinduet står åbent i køkkenet.") -> dict:
    return build_packet([("warn", text)], source="heat_manager", lang="da")


# build_packet


def test_packet_has_version_source_lang_and_items() -> None:
    packet = _packet()
    assert packet == {
        "version": 1,
        "source": "heat_manager",
        "lang": "da",
        "items": [{"status": "warn", "text": "Vinduet står åbent i køkkenet."}],
    }


def test_items_are_sorted_alarm_warn_ok_and_keep_order_within_status() -> None:
    packet = build_packet(
        [
            ("ok", "Varmen er tændt igen."),
            ("warn", "Første advarsel."),
            ("alarm", "Alarm."),
            ("warn", "Anden advarsel."),
        ],
        source="heat_manager",
        lang="da",
    )
    assert [i["status"] for i in packet["items"]] == ["alarm", "warn", "warn", "ok"]
    assert [i["text"] for i in packet["items"]][1:3] == [
        "Første advarsel.",
        "Anden advarsel.",
    ]


def test_text_is_stripped() -> None:
    assert _packet("  Døren er åben.  ")["items"][0]["text"] == "Døren er åben."


def test_ok_only_packet_is_allowed_by_contract() -> None:
    packet = build_packet(
        [("ok", "Varmen er tændt igen.")], source="heat_manager", lang="da"
    )
    assert packet["items"][0]["status"] == "ok"


def test_too_many_items_names_items() -> None:
    items = [("ok", f"Tekst {i}.") for i in range(11)]
    with pytest.raises(PacketError) as err:
        build_packet(items, source="heat_manager", lang="da")
    assert err.value.path == "items"


def test_no_items_names_items() -> None:
    with pytest.raises(PacketError) as err:
        build_packet([], source="heat_manager", lang="da")
    assert err.value.path == "items"


def test_bad_status_names_the_item() -> None:
    with pytest.raises(PacketError) as err:
        build_packet(
            [("ok", "Fint."), ("info", "Forkert.")], source="heat_manager", lang="da"
        )
    assert err.value.path == "items[1].status"


def test_empty_text_names_the_item() -> None:
    with pytest.raises(PacketError) as err:
        build_packet([("ok", "   ")], source="heat_manager", lang="da")
    assert err.value.path == "items[0].text"


def test_text_longer_than_200_characters_is_rejected() -> None:
    with pytest.raises(PacketError) as err:
        build_packet([("ok", "a" * 201)], source="heat_manager", lang="da")
    assert err.value.path == "items[0].text"


def test_text_of_200_characters_is_allowed() -> None:
    build_packet([("ok", "a" * 200)], source="heat_manager", lang="da")


def test_multiline_text_is_rejected() -> None:
    with pytest.raises(PacketError) as err:
        build_packet(
            [("ok", "Første linje.\nAndn linje.")], source="heat_manager", lang="da"
        )
    assert err.value.path == "items[0].text"


@pytest.mark.parametrize("lang", ["en-US", "D", "DA", "d1", "æø"])
def test_bad_lang_is_rejected(lang: str) -> None:
    with pytest.raises(PacketError) as err:
        build_packet([("ok", "Fint.")], source="heat_manager", lang=lang)
    assert err.value.path == "lang"


@pytest.mark.parametrize("source", ["", "Heat_Manager", "heat manager"])
def test_bad_source_is_rejected(source: str) -> None:
    with pytest.raises(PacketError) as err:
        build_packet([("ok", "Fint.")], source=source, lang="da")
    assert err.value.path == "source"


# fingerprint


def test_fingerprint_depends_on_packet_and_speakers_not_their_order() -> None:
    packet = _packet()
    a = fingerprint(packet, ["media_player.a", "media_player.b"])
    b = fingerprint(packet, ["media_player.b", "media_player.a"])
    assert a == b
    assert a != fingerprint(packet, ["media_player.a"])
    assert a != fingerprint(
        _packet("En anden tekst."), ["media_player.a", "media_player.b"]
    )


# BriefingMemory: due check


def test_first_push_is_due() -> None:
    memory = BriefingMemory()
    assert memory.is_due("door", fingerprint(_packet(), [SPEAKER]), now=0.0)


def test_unchanged_push_is_not_due_within_cooldown() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="spoken")
    assert not memory.is_due("door", fp, now=DEFAULT_COOLDOWN_SEC - 1)


def test_unchanged_push_is_due_again_after_cooldown() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="spoken")
    assert memory.is_due("door", fp, now=DEFAULT_COOLDOWN_SEC)


def test_changed_packet_is_due_at_once() -> None:
    memory = BriefingMemory()
    memory.record("door", fingerprint(_packet(), [SPEAKER]), now=0.0, result="spoken")
    assert memory.is_due("door", fingerprint(_packet("Ny tekst."), [SPEAKER]), now=1.0)


def test_changed_speakers_are_due_at_once() -> None:
    memory = BriefingMemory()
    memory.record("door", fingerprint(_packet(), [SPEAKER]), now=0.0, result="spoken")
    assert memory.is_due(
        "door", fingerprint(_packet(), ["media_player.soveværelse"]), now=1.0
    )


def test_keys_are_independent() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="spoken")
    assert memory.is_due("window", fp, now=1.0)


def test_dry_run_is_remembered_and_due_again_only_after_cooldown() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="dry_run")
    assert memory.last_result("door") == "dry_run"
    assert not memory.is_due("door", fp, now=60.0)
    assert memory.is_due("door", fp, now=DEFAULT_COOLDOWN_SEC)


def test_not_registered_is_forgotten_after_hello() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="rejected")
    assert not memory.is_due("door", fp, now=5.0)
    memory.on_hello_accepted()
    assert memory.is_due("door", fp, now=5.0)


def test_hello_does_not_forget_spoken_results() -> None:
    memory = BriefingMemory()
    fp = fingerprint(_packet(), [SPEAKER])
    memory.record("door", fp, now=0.0, result="spoken")
    memory.on_hello_accepted()
    assert not memory.is_due("door", fp, now=5.0)


# interpret_response: result table (section 5.2)


def test_spoken_counts_as_spoken_and_contact() -> None:
    outcome = interpret_response({"result": "spoken"})
    assert outcome.spoken and outcome.contact
    assert outcome.action == ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN
    assert not outcome.fallback_recommended


def test_dry_run_is_contact_but_not_spoken_and_no_fallback() -> None:
    outcome = interpret_response({"result": "dry_run", "text": "Tekst."})
    assert not outcome.spoken
    assert outcome.contact
    assert not outcome.fallback_recommended


def test_quiet_hours_is_contact_but_not_spoken_and_no_fallback() -> None:
    outcome = interpret_response({"result": "dropped_quiet_hours", "rules": {}})
    assert not outcome.spoken and outcome.contact
    assert not outcome.fallback_recommended


def test_nobody_home_is_contact_and_fallback_recommended() -> None:
    outcome = interpret_response({"result": "dropped_nobody_home"})
    assert not outcome.spoken and outcome.contact
    assert outcome.fallback_recommended


def test_not_registered_is_not_contact_and_retries_after_hello() -> None:
    outcome = interpret_response({"result": "rejected", "error": "not_registered"})
    assert not outcome.contact and not outcome.spoken
    assert outcome.action == ACTION_HELLO_THEN_RETRY


def test_unknown_speaker_is_contact_and_asks_for_new_speakers() -> None:
    outcome = interpret_response(
        {
            "result": "rejected",
            "error": "unknown_speaker",
            "speakers": ["media_player.gone"],
        }
    )
    assert outcome.contact
    assert outcome.action == ACTION_RECHOOSE_SPEAKERS


def test_no_speakers_is_contact_and_waits_for_change() -> None:
    outcome = interpret_response({"result": "rejected", "error": "no_speakers"})
    assert outcome.contact and outcome.fallback_recommended
    assert outcome.action == ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN


def test_field_error_is_contact_and_asks_for_a_fixed_packet() -> None:
    outcome = interpret_response({"result": "rejected", "error": "items[0].text"})
    assert outcome.contact
    assert outcome.action == ACTION_FIX_PACKET


def test_no_answer_is_neither_spoken_nor_contact() -> None:
    outcome = interpret_response(None)
    assert not outcome.spoken and not outcome.contact
    assert outcome.action == ACTION_NONE


def test_unknown_result_value_is_not_contact() -> None:
    outcome = interpret_response({"result": "queued"})
    assert not outcome.spoken and not outcome.contact


# hello


def test_hello_counts_only_when_accepted_true() -> None:
    assert hello_accepted({"accepted": True, "timestamp": "t", "rules": {}})
    assert not hello_accepted({"accepted": False, "reason": "contract 2"})
    assert not hello_accepted(None)
    assert not hello_accepted({})


# the 15 notifications: decision from the audit (section 14)


def test_voice_and_push_cover_the_15_notifications_without_overlap() -> None:
    assert {3, 4, 5, 6, 7, 11} == VOICE_NOTIFICATIONS
    assert {1, 2, 8, 9, 10, 12, 13, 14, 15} == PUSH_NOTIFICATIONS
    assert VOICE_NOTIFICATIONS.isdisjoint(PUSH_NOTIFICATIONS)
    assert set(range(1, 16)) == VOICE_NOTIFICATIONS | PUSH_NOTIFICATIONS
