"""House Voice client for Heat Manager: hello, briefing pushes and fallback.

Uses the pure logic in house_voice_briefing.py (packets, due check, results)
and speaker_selection.py (speaker choice). Follows House Voice briefing
contract v2.7, wire contract 1: hello (section 8.3) and push (section 8.4).

Only notifications 3-7 and 11 are spoken (audit section 14). With House Voice
off, every notification goes to the mobile push as before. With it on, a
mobile push is sent only when House Voice recommends a fallback (section 5.2).

Calls to House Voice never raise into the engines: a failure is logged and
treated as "send the mobile push".
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_HOUSE_VOICE_ENABLED,
    CONF_HV_FALLBACK_SPEAKER,
    CONF_ROOM_NAME,
    CONF_ROOM_PIR,
    CONF_ROOM_SPEAKER,
    DOMAIN,
)
from .house_voice_briefing import (
    ACTION_FIX_PACKET,
    ACTION_HELLO_THEN_RETRY,
    ACTION_NONE,
    ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN,
    CONTRACT,
    VOICE_NOTIFICATIONS,
    BriefingMemory,
    Outcome,
    PacketError,
    build_packet,
    fingerprint,
    hello_accepted,
    interpret_response,
)
from .speaker_selection import pick_briefing_speaker, pick_test_speaker, room_is_active

_LOGGER = logging.getLogger(__name__)

HV_STATE_ENTITY = "sensor.house_voice_state"
HV_DOMAIN = "house_voice"
HV_SERVICE_HELLO = "register_integration"
HV_SERVICE_PUSH = "push_briefing"
HV_NAME = "Heat Manager"
DEFAULT_INTERVAL_SEC = 600.0
MIN_INTERVAL_SEC = 30.0
MAX_INTERVAL_SEC = 600.0
_BROKEN_STATES = ("unknown", "unavailable")


def _integration_version() -> str:
    """The version from manifest.json, sent in the hello (section 3.1)."""
    try:
        manifest = Path(__file__).resolve().parent.parent / "manifest.json"
        return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "0"))
    except (OSError, ValueError):
        return "0"


_VERSION = _integration_version()


class HouseVoiceClient:
    """Speaks Heat Manager's voice notifications through House Voice."""

    def __init__(self, coordinator: Any) -> None:
        self._coordinator = coordinator
        self._memory = BriefingMemory()
        self._registered = False
        self._last_hello: float | None = None
        self._hello_timestamp: str | None = None
        self._hello_rules: dict[str, Any] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self._coordinator.config.get(CONF_HOUSE_VOICE_ENABLED, False))

    def _state(self) -> Any:
        return self._coordinator.hass.states.get(HV_STATE_ENTITY)

    def _supports_contract(self) -> bool:
        state = self._state()
        if state is None or state.state in _BROKEN_STATES:
            return False
        return CONTRACT in (state.attributes.get("supported_contracts") or [])

    def _interval(self) -> float:
        state = self._state()
        raw = state.attributes.get("interval") if state is not None else None
        try:
            value = float(raw) if raw is not None else DEFAULT_INTERVAL_SEC
        except (TypeError, ValueError):
            value = DEFAULT_INTERVAL_SEC
        return min(max(value, MIN_INTERVAL_SEC), MAX_INTERVAL_SEC)

    async def async_start(self) -> Callable[[], None]:
        """Say hello now, and again whenever House Voice becomes ready. Returns the stop function.

        Same pattern as Indeklima and plant_seer (API 8.3 and 10.5): hello on
        startup, and hello again at once when sensor.house_voice_state changes
        to a valid state while Heat Manager is not registered.
        """
        unsub = async_track_state_change_event(
            self._coordinator.hass, [HV_STATE_ENTITY], self._on_state_changed
        )
        await self.async_ensure_hello(force=True)
        return unsub

    @callback
    def _on_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """House Voice sensor changed: stop when it is not valid, say hello when it is and we are not registered."""
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state in _BROKEN_STATES:
            self._registered = False
            return
        if not self._registered:
            self._coordinator.hass.async_create_task(
                self.async_ensure_hello(force=True)
            )

    async def async_ensure_hello(self, force: bool = False) -> None:
        """Say hello when enabled. Never raises.

        Without force, a hello is sent only while registered and when `interval`
        seconds have passed (keep-alive). A failed hello is not retried by the
        timer: the next try is at startup or on the next sensor change.
        """
        if not self.enabled:
            return
        if not force:
            if not self._registered:
                return
            now = time.monotonic()
            if (
                self._last_hello is not None
                and now - self._last_hello < self._interval()
            ):
                return
        await self._async_hello(time.monotonic())

    async def _async_hello(self, now: float) -> bool:
        if not self._supports_contract():
            self._registered = False
            return False
        try:
            response = await self._coordinator.hass.services.async_call(
                HV_DOMAIN,
                HV_SERVICE_HELLO,
                {
                    "domain": DOMAIN,
                    "name": HV_NAME,
                    "version": _VERSION,
                    "contract": CONTRACT,
                },
                blocking=True,
                return_response=True,
            )
        # broad-except-rationale: House Voice is opt-in; a failed hello must not stop the coordinator
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("House Voice: hello failed: %s", err)
            self._registered = False
            self._last_hello = now
            return False
        accepted = hello_accepted(response)
        self._registered = accepted
        self._last_hello = now
        if accepted:
            self._memory.on_hello_accepted()
            # Section 8.3, step 4: store the timestamp and rules from the answer.
            self._hello_timestamp = str(response.get("timestamp") or "") or None
            rules = response.get("rules")
            self._hello_rules = dict(rules) if isinstance(rules, dict) else None
            _LOGGER.info(
                "House Voice: hello accepted (contract %s, timestamp %s)",
                CONTRACT,
                self._hello_timestamp or "none",
            )
        else:
            _LOGGER.warning("House Voice: hello not accepted: %s", response)
        return accepted

    def _choose_speakers(self, state: Any, room_name: str | None) -> list[str]:
        room = None
        if room_name:
            room = next(
                (
                    r
                    for r in self._coordinator.rooms
                    if r.get(CONF_ROOM_NAME) == room_name
                ),
                None,
            )
        room_active = True
        room_override = None
        if room is not None:
            room_override = room.get(CONF_ROOM_SPEAKER)
            pir = room.get(CONF_ROOM_PIR)
            pir_state = self._coordinator.hass.states.get(pir) if pir else None
            seconds = None
            if pir_state is not None:
                seconds = (dt_util.utcnow() - pir_state.last_changed).total_seconds()
            room_active = room_is_active(
                pir_state.state if pir_state is not None else None, seconds
            )
        return pick_briefing_speaker(
            hv_state=state.state,
            room_name=room_name,
            room_override=room_override,
            room_active=room_active,
            speakers=state.attributes.get("speakers") or [],
            fallback=self._coordinator.config.get(CONF_HV_FALLBACK_SPEAKER),
        )

    def _language(self) -> str:
        lang: str = self._coordinator.notify_language
        if len(lang) == 2 and lang.isascii() and lang.isalpha() and lang.islower():
            return lang
        return "en"

    async def _async_push(
        self,
        number: int,
        status: str,
        key: str,
        params: dict[str, Any],
        room_name: str | None,
    ) -> Outcome:
        if not self._supports_contract():
            return Outcome(False, False, ACTION_NONE, True)
        if not self._registered and not await self._async_hello(time.monotonic()):
            return Outcome(False, False, ACTION_NONE, True)

        state = self._state()
        if state.state == "quiet_hours":
            # House Voice would drop it (section 5.2): no mobile push either.
            return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, False)
        if state.state == "away":
            # Nobody home: House Voice drops it, and the mobile push is recommended.
            return Outcome(False, True, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, True)

        speakers = self._choose_speakers(state, room_name)
        if not speakers:
            return Outcome(False, False, ACTION_NONE, True)

        text = self._coordinator.text(key, **params)
        try:
            packet = build_packet(
                [(status, text)], source=DOMAIN, lang=self._language()
            )
        except PacketError as err:
            _LOGGER.warning("House Voice: packet for %s not sent: %s", key, err)
            return Outcome(False, False, ACTION_FIX_PACKET, True)

        memory_key = f"notification.{number}"
        fp = fingerprint(packet, speakers)
        now = time.monotonic()
        if not self._memory.is_due(memory_key, fp, now):
            return Outcome(False, False, ACTION_WAIT_FOR_CHANGE_OR_COOLDOWN, False)

        outcome = await self._async_send(memory_key, fp, packet, speakers)
        if outcome.action == ACTION_HELLO_THEN_RETRY:
            self._registered = False
            if await self._async_hello(time.monotonic()):
                outcome = await self._async_send(memory_key, fp, packet, speakers)
        return outcome

    async def _async_send(
        self,
        memory_key: str,
        fp: str,
        packet: dict[str, Any],
        speakers: list[str],
    ) -> Outcome:
        response = await self._coordinator.hass.services.async_call(
            HV_DOMAIN,
            HV_SERVICE_PUSH,
            {"packet": packet, "speakers": speakers},
            blocking=True,
            return_response=True,
        )
        outcome = interpret_response(response)
        result = (response or {}).get("result") or "no_answer"
        self._memory.record(memory_key, fp, time.monotonic(), str(result))
        # Section 8.4, step 5 and 8.6: every push result is logged.
        error = (response or {}).get("error")
        _LOGGER.info(
            "House Voice: %s -> %s%s",
            memory_key,
            result,
            f" ({error})" if error else "",
        )
        return outcome

    async def async_wants_mobile_fallback(
        self,
        number: int,
        status: str,
        key: str,
        params: dict[str, Any] | None = None,
        *,
        room_name: str | None = None,
    ) -> bool:
        """True when the mobile push should be sent for this notification.

        False when House Voice speaks it, or when it is a duplicate within the
        cooldown, or when quiet hours drop it. Never raises.
        """
        if not self.enabled or number not in VOICE_NOTIFICATIONS:
            return True
        try:
            outcome = await self._async_push(
                number, status, key, params or {}, room_name
            )
        # broad-except-rationale: a failed voice call must not stop the engine
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("House Voice: push for %s failed: %s", key, err)
            return True
        return outcome.fallback_recommended

    async def async_send_test_briefing(self, dry_run: bool = True) -> dict[str, Any]:
        """Send one test briefing so the link can be checked. Never raises.

        With dry_run nothing is spoken. Without it, one speaker says the test
        sentence. The cooldown memory is not touched either way. Returns the
        House Voice answer, or a dict whose `result` says why nothing was sent.
        """
        if not self.enabled:
            return {"result": "disabled"}
        if not self._supports_contract():
            return {"result": "not_available"}
        try:
            if not self._registered and not await self._async_hello(time.monotonic()):
                return {"result": "not_registered"}
            speaker = pick_test_speaker(
                self._state().attributes.get("speakers") or [],
                self._coordinator.config.get(CONF_HV_FALLBACK_SPEAKER),
            )
            if speaker is None:
                return {"result": "no_speaker"}
            packet = build_packet(
                [("ok", self._coordinator.text("notify.hv_test"))],
                source=DOMAIN,
                lang=self._language(),
            )
            response = await self._coordinator.hass.services.async_call(
                HV_DOMAIN,
                HV_SERVICE_PUSH,
                {"packet": packet, "speakers": [speaker], "dry_run": dry_run},
                blocking=True,
                return_response=True,
            )
        # broad-except-rationale: a button press must not raise into the HA UI
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("House Voice: test briefing failed: %s", err)
            return {"result": "error", "error": str(err)}
        answer = dict(response or {"result": "no_answer"})
        _LOGGER.info(
            "House Voice: test briefing (dry_run=%s, %s) -> %s",
            dry_run,
            speaker,
            answer.get("result"),
        )
        return answer
