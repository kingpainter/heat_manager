"""
Heat Manager — Controller Engine

Top-level ON / PAUSE / OFF state machine.
All handler methods in other engines are guarded by @guarded.

FIX: async_tick no longer holds _lock while calling private methods.
     Lock is only held for the minimal critical section of reading/writing
     self._state — not for the full await chain. This prevents the lock
     being held across awaits which could block manual transitions.

v0.5.0: Outdoor temperature auto-off logic removed from ControllerEngine.
         SeasonEngine is now the single source of truth for EffectiveSeason.
         ControllerEngine only reacts to coordinator.effective_season.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..const import (
    CONF_CLIMATE_ENTITY,
    CONF_PAUSE_DURATION_MIN,
    DEFAULT_PAUSE_DURATION_MIN,
    HV_EVENT_CONTROLLER_OFF,
    HV_EVENT_CONTROLLER_PAUSED,
    HVAC_OFF,
    AutoOffReason,
    ControllerState,
    EffectiveSeason,
)
from .clock import utcnow

if TYPE_CHECKING:
    from ..coordinator import HeatManagerCoordinator

_LOGGER = logging.getLogger(__name__)

# 2026-09-14 (punkt 1, strict typing): `Callable` on its own (no type
# arguments) is disallowed under mypy --strict ("Missing type arguments for
# generic type"). Every guarded method has a different (self, *args,
# **kwargs) -> Awaitable[Any] shape, so `Callable[..., Any]` (ellipsis =
# "any argument list") is the accurate signature here — a type parameter so
# the decorator's return type stays tied to its input type instead of
# widening every guarded method to the same generic Callable. 2026-10-30:
# PEP 695 syntax (ruff UP047) instead of a module-level TypeVar.


def guarded[F: Callable[..., Any]](func: F) -> F:
    """
    Decorator for engine handler methods.
    Skips execution silently when the controller is OFF or PAUSED.
    """

    @functools.wraps(func)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        # 2026-09-14 (punkt 1, strict typing): getattr's own 3-arg overload
        # returns `Any` (it can't know the attribute exists or its type),
        # so assigning it directly to a `HeatManagerCoordinator`-annotated
        # variable previously typechecked only by accident — mypy --strict
        # correctly flagged it ("Any | None" narrowed from the default,
        # assigned to a non-Optional annotation). Keeping the variable as
        # `Any` here reflects what this genuinely is (an engine instance's
        # optional `coordinator` attribute, read reflectively since
        # `guarded` decorates methods on several different engine classes);
        # the None-check right below is the real runtime type-narrowing.
        coordinator: Any = getattr(self, "coordinator", None)
        if coordinator is None:
            return await func(self, *args, **kwargs)
        state = coordinator.controller.state
        if state == ControllerState.OFF:
            _LOGGER.debug("Guard blocked %s — controller is OFF", func.__name__)
            return None
        if state == ControllerState.PAUSE:
            _LOGGER.debug("Guard blocked %s — controller is PAUSED", func.__name__)
            return None
        return await func(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


class ControllerEngine:
    """Manages the top-level ON / PAUSE / OFF state of Heat Manager."""

    def __init__(self, coordinator: HeatManagerCoordinator) -> None:
        self.coordinator = coordinator
        self._state: ControllerState = ControllerState.ON
        self._auto_off_reason: AutoOffReason = AutoOffReason.NONE
        self._pause_until: datetime | None = None
        # v0.73.0: manual away is a flag on top of ON/PAUSE/OFF — see set_manual_away().
        self._manual_away: bool = False
        # Lock only guards _state reads/writes, not full async chains
        self._lock = asyncio.Lock()
        # 2026-09-15 (restart-safety hardening, round 2): before this, a
        # manual PAUSE or OFF was pure in-memory and silently reverted to ON
        # on the next HA restart — heating could resume exactly when the
        # user had deliberately turned it off (e.g. mid-painting-job, or a
        # deliberate summer OFF). Same entry.options snapshot pattern as
        # coordinator._restore_override_snapshot()/_persist_event_log_
        # snapshot(). See _persist_snapshot()/_restore_snapshot() below.
        self._restore_snapshot()

    # ── Restart-safety persistence (2026-09-15) ─────────────────────────────
    #
    # Same snapshot-into-entry.options pattern as coordinator.
    # _persist_event_log_snapshot()/_persist_override_snapshot() — called on
    # every state-mutating transition (cheap: user/season-triggered only,
    # never per PID tick) plus on shutdown, and restored once in __init__.

    def _persist_snapshot(self) -> None:
        """Persist controller state so a manual PAUSE/OFF survives an HA
        restart instead of silently reverting to ON."""
        import json

        snap = {
            "state": self._state.value,
            "pause_until": self._pause_until.isoformat() if self._pause_until else None,
            "auto_off_reason": self._auto_off_reason.value,
            "manual_away": self._manual_away,
        }
        options = dict(self.coordinator.entry.options)
        options["_controller_snap"] = json.dumps(snap)
        self.coordinator.hass.config_entries.async_update_entry(
            self.coordinator.entry, options=options
        )
        _LOGGER.debug("Controller state persisted: %s", snap)

    def _restore_snapshot(self) -> None:
        """Restore controller state from a persisted snapshot on startup.

        A saved PAUSE whose expiry already passed while HA was down is
        deliberately NOT restored — same "already expired, back to normal"
        rule coordinator._restore_override_snapshot() uses for room
        overrides: the house just starts ON, exactly as if the pause had
        expired normally instead of HA being down at the time.
        """
        import json

        raw = self.coordinator.entry.options.get("_controller_snap")
        if not raw:
            return
        try:
            snap = json.loads(raw)
        except (ValueError, TypeError):
            return

        # v0.73.0: the away flag survives a restart, whatever the state is.
        self._manual_away = bool(snap.get("manual_away", False))

        pause_until: datetime | None = None
        pause_until_raw = snap.get("pause_until")
        if pause_until_raw:
            try:
                pause_until = datetime.fromisoformat(pause_until_raw)
            except (TypeError, ValueError):
                pause_until = None

        try:
            state = ControllerState(snap.get("state"))
        except ValueError:
            return

        if state == ControllerState.PAUSE:
            if pause_until is None or utcnow() >= pause_until:
                return  # expired while HA was down — stays ON
            self._state = ControllerState.PAUSE
            self._pause_until = pause_until
            _LOGGER.info("Restored PAUSE state (until %s)", pause_until)
        elif state == ControllerState.OFF:
            try:
                self._auto_off_reason = AutoOffReason(snap.get("auto_off_reason"))
            except ValueError:
                self._auto_off_reason = AutoOffReason.NONE
            self._state = ControllerState.OFF
            _LOGGER.info("Restored OFF state (reason=%s)", self._auto_off_reason.value)

    # ── Public properties ─────────────────────────────────────────────────────

    @property
    def state(self) -> ControllerState:
        return self._state

    @property
    def auto_off_reason(self) -> AutoOffReason:
        return self._auto_off_reason

    @property
    def manual_away(self) -> bool:
        """True while the user has forced away mode (v0.73.0)."""
        return self._manual_away

    @property
    def pause_remaining_minutes(self) -> int:
        if self._state != ControllerState.PAUSE or self._pause_until is None:
            return 0
        remaining = (self._pause_until - utcnow()).total_seconds()
        return max(0, int(remaining / 60))

    # ── Manual transitions ────────────────────────────────────────────────────

    async def set_state(self, new_state: ControllerState) -> None:
        """Manual state change from UI select or service call.

        v0.73.0: ON also releases a manual away. On is the way back to
        automatic control.
        """
        if new_state == ControllerState.ON and self._manual_away:
            await self.set_manual_away(False)
        async with self._lock:
            old_state = self._state
            if new_state == old_state:
                return
            _LOGGER.info(
                "Controller state: %s → %s (manual)", old_state.value, new_state.value
            )
            if new_state == ControllerState.PAUSE:
                duration = self.coordinator.config.get(
                    CONF_PAUSE_DURATION_MIN, DEFAULT_PAUSE_DURATION_MIN
                )
                self._pause_until = utcnow() + timedelta(minutes=duration)
                _LOGGER.info("Paused for %d min until %s", duration, self._pause_until)
            elif new_state == ControllerState.ON:
                self._pause_until = None
                self._auto_off_reason = AutoOffReason.NONE
            elif new_state == ControllerState.OFF:
                self._auto_off_reason = AutoOffReason.NONE
                self._pause_until = None
            self._state = new_state

        self._persist_snapshot()

        # Run side-effects outside the lock
        if new_state == ControllerState.OFF:
            await self._apply_off_fallback()
            self._reset_room_states()
            await self.coordinator.async_house_voice_say(HV_EVENT_CONTROLLER_OFF)

        if new_state == ControllerState.PAUSE:
            await self.coordinator.async_house_voice_say(HV_EVENT_CONTROLLER_PAUSED)

        self.coordinator.async_update_listeners()

    async def set_manual_away(self, enabled: bool) -> None:
        """Force Heat Manager into away mode, or release it (v0.73.0).

        Away is a flag on top of ON/PAUSE/OFF. Pause and Off leave it alone,
        and it survives an HA restart. Room actions run only while the
        controller is ON, because presence's away path is guarded. Releasing
        the flag returns the rooms to their schedule when someone is home.
        """
        async with self._lock:
            if self._manual_away == enabled:
                return
            self._manual_away = enabled
            is_on = self._state == ControllerState.ON
        _LOGGER.info("Manual away %s", "set" if enabled else "released")
        self._persist_snapshot()
        if is_on:
            presence = self.coordinator.presence_engine
            if enabled:
                await presence.async_apply_manual_away()
            else:
                await presence.async_release_manual_away()
        self.coordinator.async_update_listeners()

    async def _apply_manual_away_if_set(self) -> None:
        """Re-apply away after any move into ON while the flag is set (v0.73.0).

        Pause, pause expiry and auto-resume all turn the controller ON without
        going through set_state(), so they re-apply the away themselves.
        """
        if self._manual_away:
            await self.coordinator.presence_engine.async_apply_manual_away()

    async def pause(self, duration_minutes: int = DEFAULT_PAUSE_DURATION_MIN) -> None:
        """Service call: pause for a specific duration."""
        async with self._lock:
            self._pause_until = utcnow() + timedelta(minutes=duration_minutes)
            self._state = ControllerState.PAUSE
            _LOGGER.info("Paused for %d minutes", duration_minutes)
        self._persist_snapshot()
        self.coordinator.async_update_listeners()

    async def resume(self) -> None:
        """Service call: resume from pause back to ON."""
        async with self._lock:
            if self._state != ControllerState.PAUSE:
                return
            self._state = ControllerState.ON
            self._pause_until = None
            _LOGGER.info("Resumed from pause")
        self._persist_snapshot()
        await self._apply_manual_away_if_set()
        self.coordinator.async_update_listeners()

    # ── Periodic tick ─────────────────────────────────────────────────────────

    async def async_tick(self) -> None:
        """
        Called every SCAN_INTERVAL_SECONDS by the coordinator.
        FIX: State is read once under the lock, then released before awaiting.
        This prevents the lock being held across long await chains.
        """
        async with self._lock:
            current_state = self._state

        if current_state == ControllerState.PAUSE:
            await self._check_pause_expiry()
            return

        await self._check_auto_off()
        await self._check_auto_resume()

    # ── Pause expiry ──────────────────────────────────────────────────────────

    async def _check_pause_expiry(self) -> None:
        if self._pause_until is None:
            return
        if utcnow() >= self._pause_until:
            async with self._lock:
                self._state = ControllerState.ON
                self._pause_until = None
            self._persist_snapshot()
            _LOGGER.info("Pause timer expired — resuming")
            await self._apply_manual_away_if_set()
            self.coordinator.async_update_listeners()

    # ── Auto-off checks ───────────────────────────────────────────────────────

    async def _check_auto_off(self) -> None:
        """Trigger auto-off when SeasonEngine resolves to DORMANT.

        SeasonEngine is the single source of truth for effective season.
        ControllerEngine no longer tracks outdoor temperature directly.
        """
        if self._state == ControllerState.OFF:
            return
        if self.coordinator.effective_season == EffectiveSeason.DORMANT:
            _LOGGER.info("Auto-off triggered: effective_season = DORMANT")
            await self._auto_off(AutoOffReason.SEASON)

    async def _auto_off(self, reason: AutoOffReason) -> None:
        self._auto_off_reason = reason
        await self._apply_off_fallback()
        self._reset_room_states()
        async with self._lock:
            self._state = ControllerState.OFF
        self._persist_snapshot()
        self.coordinator.async_update_listeners()

    # ── Auto-resume checks ────────────────────────────────────────────────────

    async def _check_auto_resume(self) -> None:
        """Auto-resume whenever effective_season leaves DORMANT.

        This covers both calendar-driven (summer end) and temperature-driven
        (sustained warmth reversal) dormancy in a single check.
        """
        if self._state != ControllerState.OFF:
            return
        if self._auto_off_reason == AutoOffReason.NONE:
            return  # Manual OFF — never auto-resume

        if self.coordinator.effective_season != EffectiveSeason.DORMANT:
            _LOGGER.info(
                "Auto-resume: effective_season = %s",
                self.coordinator.effective_season.value,
            )
            async with self._lock:
                self._state = ControllerState.ON
                self._auto_off_reason = AutoOffReason.NONE
            self._persist_snapshot()
            await self._apply_manual_away_if_set()
            self.coordinator.async_update_listeners()

    # ── Climate fallback on OFF ────────────────────────────────────────────────

    async def _apply_off_fallback(self) -> None:
        """Apply climate state when controller transitions to OFF.

        For DORMANT (summer): turn off TRVs via hvac_mode off (HomeKit preferred).
        For WAKING/ACTIVE restore: set preset_mode schedule (cloud entity required).

        H-5: HomeKit entity preferred for hvac_mode writes (local, no rate limit).
        H-6: Delay only applied when writing to Netatmo cloud entity.

        B18: every physical TRV configured for a room receives the same
        fallback command — the DORMANT branch deliberately has no trv_type
        routing (unlike e.g. PresenceEngine), matching this method's
        pre-existing single-TRV behaviour exactly.
        """
        season = self.coordinator.effective_season

        for room in self.coordinator.rooms:
            room_name = room.get("room_name", "")
            for trv in self.coordinator.get_room_trvs(room_name):
                cloud_id = trv.get(CONF_CLIMATE_ENTITY, "")
                if not cloud_id:
                    continue
                try:
                    if season == EffectiveSeason.DORMANT:
                        # H-5: prefer HomeKit for local hvac_mode: off (per TRV)
                        write_id = (
                            self.coordinator.get_trv_write_entity(trv) or cloud_id
                        )
                        # 2026-09 fix: delay/lock decided per the entity we
                        # actually write to (trv_needs_cloud_delay), not the
                        # room-level check — write_id can be this TRV's own
                        # HomeKit entity even when the room's *primary* TRV
                        # (what needs_cloud_delay(room_name) looks at) isn't.
                        await self.coordinator.async_call_climate_service(
                            "set_hvac_mode",
                            write_id,
                            {"hvac_mode": HVAC_OFF},
                            needs_delay=self.coordinator.trv_needs_cloud_delay(trv),
                        )
                    else:
                        # Hand the room back to its Netatmo schedule — a
                        # cloud call (always locked + paced), and per room
                        # only (v0.63.0: never the home-level preset).
                        await self.coordinator.async_release_netatmo_room(cloud_id)
                # broad-except-rationale: one entity failing must not abort the others in this loop
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning(
                        "Failed to set OFF fallback on %s: %s", cloud_id, err
                    )

    # ── Room state reset ──────────────────────────────────────────────────────

    def _reset_room_states(self) -> None:
        if hasattr(self.coordinator, "room_states"):
            self.coordinator.room_states.clear()
            _LOGGER.debug("Room states reset")
