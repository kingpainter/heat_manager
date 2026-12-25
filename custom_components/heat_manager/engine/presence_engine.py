"""
Heat Manager — Presence Engine

Phase 3: log_event() calls added at every significant state transition.
FIX: asyncio.ensure_future → hass.async_create_task throughout.
FIX B-429-RESTORE-RACE: _restore_lock serialises concurrent restore callers.
FIX B-LOG-RESTORE-SPAM: per-room NORMAL idempotency skips redundant API calls
  and prevents repeated WARNING log entries.
FIX B11-INITIAL-PRESENCE: _check_initial_presence() reads current person
  state at startup and syncs heating accordingly, since
  async_track_state_change_event only fires on future changes.

2026-09-11 restart-noise fix: HA fires a state_changed event for a person/
  alarm entity the first time its real state becomes known again after a
  restart or reload (old_state None/"unknown"/"unavailable"), even though
  nothing actually changed. Before this fix, that produced false "Heating
  resumed — welcome home" / "Heating off — alarm armed" / "Heating resumed
  — alarm disarmed" log entries on every single HA restart. The listeners
  now ignore transitions from an unknown/unavailable old_state; the
  already-current state is instead synced silently (no log, no
  notification) by _check_initial_presence() and the new
  _check_initial_alarm(). See window_engine.py for the matching fix on the
  window/door side.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..const import (
    ACTION_DISMISS,
    ACTION_FORCE_HEATING_ON,
    ACTION_VIEW_WINDOWS,
    ALARM_ARMED_STATES,
    CONF_ALARM_AWAY_STATES,
    CONF_CLIMATE_ENTITY,
    CONF_GRACE_DAY_MIN,
    CONF_GRACE_NIGHT_MIN,
    CONF_NIGHT_END_HOUR,
    CONF_NIGHT_START_HOUR,
    CONF_NOTIFY_PRESENCE,
    CONF_NOTIFY_SERVICE,
    CONF_PERSON_ENTITY,
    CONF_PERSON_TRACKING,
    CONF_TRV_TYPE,
    DEFAULT_ALARM_AWAY_STATES,
    DEFAULT_GRACE_DAY_MIN,
    DEFAULT_GRACE_NIGHT_MIN,
    DEFAULT_NIGHT_END_HOUR,
    DEFAULT_NIGHT_START_HOUR,
    HVAC_OFF,
    PRESET_AWAY,
    PRESET_SCHEDULE,
    TRV_TYPE_ZIGBEE,
    RoomState,
)
from .clock import local_now, utcnow
from .controller import guarded

if TYPE_CHECKING:
    from ..coordinator import HeatManagerCoordinator

_LOGGER = logging.getLogger(__name__)


class PresenceEngine:
    """
    Monitors person and alarm entities, applies grace periods, and
    controls climate preset modes based on who is home.
    """

    def __init__(self, coordinator: HeatManagerCoordinator) -> None:
        self.coordinator = coordinator
        self._lock = asyncio.Lock()
        # Serialises concurrent _restore_all_schedule() callers (e.g. arrival
        # racing with window-close).  Without this, two callers iterate all
        # rooms simultaneously, producing N*rooms Netatmo API calls in quick
        # succession and reliably triggering 429 errors on setthermmode.
        self._restore_lock = asyncio.Lock()
        self._all_left_at: datetime | None = None
        # v0.74.5: True while presence or alarm away has been applied to the
        # rooms. Cleared by _restore_all_schedule(). Read by the panel so the
        # Fravær button lights up for away that did not come from a press.
        self.away_active: bool = False
        self._grace_timer_task: asyncio.Task | None = None  # type: ignore[type-arg]
        self._unsubs: list[Any] = []
        self._register_listeners()
        self._check_initial_presence()
        self._check_initial_alarm()

    # ── Listener registration ─────────────────────────────────────────────────

    def _register_listeners(self) -> None:

        person_entity_ids = [
            p[CONF_PERSON_ENTITY]
            for p in self.coordinator.persons
            if p.get(CONF_PERSON_TRACKING, True) and p.get(CONF_PERSON_ENTITY)
        ]

        if person_entity_ids:
            self._unsubs.append(
                self.coordinator.track_state_changes(
                    person_entity_ids, self._handle_person_change
                )
            )
            _LOGGER.debug("Tracking persons: %s", person_entity_ids)

        self._alarm_unsub: Any = None
        alarm = self.coordinator.alarm_panel
        if alarm:
            self._alarm_unsub = self.coordinator.track_state_changes(
                [alarm], self._handle_alarm_change
            )
            self._unsubs.append(self._alarm_unsub)
            _LOGGER.debug("Tracking alarm panel: %s", alarm)

    def rebuild_alarm_listener(self) -> None:
        """Re-subscribe the alarm-panel listener to the current
        CONF_ALARM_PANEL entity.

        2026-09 audit fix: the alarm entity was only ever read once, in
        __init__ — changing it in the options flow (Alarm/security step) had
        no effect until the next full integration reload, which only
        happens today when rooms/persons change (see __init__.py's
        _async_update_listener). CONF_PERSONS changes already trigger that
        full reload — which re-creates this engine from scratch — so only
        the alarm listener needs an explicit rebuild path here; person
        tracking is intentionally left untouched.
        """
        if self._alarm_unsub is not None:
            self._alarm_unsub()
            if self._alarm_unsub in self._unsubs:
                self._unsubs.remove(self._alarm_unsub)
            self._alarm_unsub = None

        alarm = self.coordinator.alarm_panel
        if alarm:
            self._alarm_unsub = self.coordinator.track_state_changes(
                [alarm], self._handle_alarm_change
            )
            self._unsubs.append(self._alarm_unsub)
            _LOGGER.debug("Tracking alarm panel (rebuilt): %s", alarm)
        else:
            _LOGGER.debug("Alarm panel unset — listener not re-registered")

    def _check_initial_presence(self) -> None:
        """Sync heating state with current presence at startup (B11 fix).

        ``async_track_state_change_event`` only fires on *future* state
        changes, so after a HA restart PresenceEngine has no knowledge of
        who is currently home until the next person state change — which
        could be hours away. Without this check, heating could remain on
        full schedule with nobody home, or stay stuck in away mode while
        someone is actually home.

        Scheduled as background tasks so __init__ stays synchronous; the
        guarded handlers below run once the event loop is free.
        """
        if self.coordinator.controller.manual_away:
            # v0.73.0: a manual away survives a restart. The rooms start in
            # NORMAL in memory, so put them back into AWAY before the PID
            # tick can heat them.
            self.coordinator.hass.async_create_task(
                self._set_all_away(log=False),
                name="heat_manager_initial_manual_away",
            )
            return
        if not self.coordinator.persons:
            return
        if self.coordinator.someone_home():
            _LOGGER.debug("PresenceEngine: someone home at startup — syncing schedule")
            self.coordinator.hass.async_create_task(
                self._restore_all_schedule(force=True, notify=False),
                name="heat_manager_initial_presence_restore",
            )
        else:
            _LOGGER.debug("PresenceEngine: nobody home at startup — syncing away mode")
            self.coordinator.hass.async_create_task(
                self._set_all_away(),
                name="heat_manager_initial_presence_away",
            )

    def _check_initial_alarm(self) -> None:
        """Sync heating with the alarm panel's already-current state at startup.

        Mirrors _check_initial_presence() (B11) for the same reason: the
        alarm listener below only reacts to FUTURE changes and — as of the
        2026-09-11 restart-noise fix — now deliberately ignores the
        artifact state_changed event HA fires when the alarm entity's
        platform re-establishes itself after a restart (old_state None/
        "unknown"/"unavailable"). Without this check, a house that was
        armed-away before an HA restart would silently start heating on
        schedule again with nobody home. Silent by design (log=False, no
        notification) — this is a resync, not a genuine arm event.
        """
        alarm = self.coordinator.alarm_panel
        if not alarm:
            return
        state = self.coordinator.hass.states.get(alarm)
        if state and state.state in self._alarm_away_states():
            _LOGGER.debug(
                "PresenceEngine: alarm already armed-away at startup — syncing away mode"
            )
            self.coordinator.hass.async_create_task(
                self._set_all_away(log=False),
                name="heat_manager_initial_alarm_away",
            )

    # ── Person state changes ──────────────────────────────────────────────────

    def _handle_person_change(self, event: Any) -> None:
        self.coordinator.hass.async_create_task(
            self._async_handle_person_change(event),
            name="heat_manager_person_change",
        )

    @guarded
    async def _async_handle_person_change(self, event: Any) -> None:
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if new_state is None:
            return

        # 2026-09-11 restart-noise fix: same shape as WindowEngine's sensor
        # listener — ignore the state_changed event HA fires when this
        # person entity's platform re-establishes itself after a restart
        # and its already-current state becomes known again. Already-home
        # is synced silently by _check_initial_presence() instead.
        old = old_state.state if old_state else None
        if old in (None, "unknown", "unavailable"):
            return

        entity_id = event.data.get("entity_id", "")
        _LOGGER.debug("Person change: %s → %s", entity_id, new_state.state)

        if new_state.state == "home":
            await self._handle_arrival()
        else:
            # Any state other than "home" (not_home, zone names like
            # "arbejde", "skole", etc.) counts as away.
            await self._handle_departure()

    async def _handle_arrival(self) -> None:
        async with self._lock:
            self._cancel_grace_timer()
            self._all_left_at = None

        if self.coordinator.controller.manual_away:
            return

        if self.coordinator.any_window_open():
            await self._notify_windows_blocking_heat()
        else:
            await self._restore_all_schedule()

    async def _handle_departure(self) -> None:
        async with self._lock:
            if self.coordinator.someone_home():
                return
            if self._all_left_at is not None:
                return
            self._all_left_at = utcnow()
            grace = self._grace_period_minutes()
            _LOGGER.info("Everyone left — starting %d min grace period", grace)
            self._grace_timer_task = self.coordinator.hass.async_create_task(
                self._grace_period_task(grace),
                name="heat_manager_grace_timer",
            )

    async def _grace_period_task(self, minutes: int) -> None:
        try:
            await asyncio.sleep(minutes * 60)
        except asyncio.CancelledError:
            return
        if not self.coordinator.someone_home():
            await self._set_all_away()
            self.coordinator.log_message(
                "away_nobody_home", "away", "grace_period", minutes=minutes
            )
            if self.coordinator.config.get(CONF_NOTIFY_PRESENCE, True):
                await self._notify(
                    title="Heat Manager",
                    message=self.coordinator.text(
                        "notify.away_nobody_home", minutes=minutes
                    ),
                )

    # ── Alarm changes (fixes B4) ──────────────────────────────────────────────

    def _handle_alarm_change(self, event: Any) -> None:
        self.coordinator.hass.async_create_task(
            self._async_handle_alarm_change(event),
            name="heat_manager_alarm_change",
        )

    @guarded
    async def _async_handle_alarm_change(self, event: Any) -> None:
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if new_state is None:
            return

        # 2026-09-11 restart-noise fix: ignore the state_changed event HA
        # fires when the alarm entity's platform re-establishes itself
        # after an HA restart/reload and its already-current state becomes
        # known again — that isn't a real arm/disarm. Before this guard, a
        # house that happened to be armed-away (or disarmed) across a
        # restart got a false "Heating off — alarm armed" / "Heating
        # resumed — alarm disarmed" log + push notification every single
        # time. Already-armed-away is instead synced silently by
        # _check_initial_alarm(); "someone home → restore schedule" is
        # already covered by _check_initial_presence() regardless of alarm
        # state. Only a genuine transition between two KNOWN states should
        # reach the logic below.
        old = old_state.state if old_state else None
        if old in (None, "unknown", "unavailable"):
            return

        alarm_state = new_state.state
        _LOGGER.debug("Alarm state: %s", alarm_state)

        away_states = self._alarm_away_states()
        if alarm_state in away_states:
            async with self._lock:
                self._cancel_grace_timer()
            await self._set_all_away()
            self.coordinator.log_message("alarm_armed", "away", "alarm")
            if self.coordinator.config.get(CONF_NOTIFY_PRESENCE, True):  # noqa: SIM102 - voice follows the same presence toggle
                if await self.coordinator.house_voice.async_wants_mobile_fallback(
                    3, "ok", "notify.alarm_armed"
                ):
                    await self._notify(
                        title="Heat Manager",
                        message=self.coordinator.text("notify.alarm_armed"),
                    )

        elif (
            (
                alarm_state == "disarmed"
                or (
                    alarm_state in ALARM_ARMED_STATES and alarm_state not in away_states
                )
            )
            and self.coordinator.someone_home()
            and not (self.coordinator.controller.manual_away)
        ):
            # B4 FIX: re-evaluate presence on alarm disarm
            if self.coordinator.any_window_open():
                await self._notify_windows_blocking_heat()
            else:
                self.coordinator.log_message("alarm_disarmed", "normal", "alarm")
                await self._restore_all_schedule()
                if self.coordinator.config.get(CONF_NOTIFY_PRESENCE, True):  # noqa: SIM102 - voice follows the same presence toggle
                    if await self.coordinator.house_voice.async_wants_mobile_fallback(
                        4, "ok", "notify.alarm_disarmed"
                    ):
                        await self._notify(
                            title="Heat Manager",
                            message=self.coordinator.text("notify.alarm_disarmed"),
                        )

    def _alarm_away_states(self) -> frozenset[str]:
        """v0.67.7: the alarm states that put the house in away (config
        ``alarm_away_states``, default armed_away only)."""
        raw = self.coordinator.config.get(
            CONF_ALARM_AWAY_STATES, DEFAULT_ALARM_AWAY_STATES
        )
        if isinstance(raw, str):
            raw = [raw]
        return frozenset(s for s in raw if s in ALARM_ARMED_STATES)

    # ── Manual away (v0.73.0) ─────────────────────────────────────────────────

    async def async_apply_manual_away(self) -> None:
        """Put every room in away mode because the user forced away."""
        await self._set_all_away(log=True)

    async def async_release_manual_away(self) -> None:
        """Leave manual away: back to the schedule if someone is home.

        An alarm in an away state still counts as away, so the rooms stay
        away. Nobody home leaves the rooms as presence already set them.
        """
        alarm = self.coordinator.alarm_panel
        alarm_state = self.coordinator.hass.states.get(alarm) if alarm else None
        if alarm_state is not None and alarm_state.state in self._alarm_away_states():
            await self._set_all_away(log=False)
            return
        if self.coordinator.someone_home():
            await self._restore_all_schedule(force=True, notify=False)

    # ── Climate control ───────────────────────────────────────────────────────

    @guarded
    async def _set_all_away(self, log: bool = True) -> None:
        """
        Set all rooms to away / heating-off.

        TRV type routing (per physical TRV — B18 grouping):
        - netatmo (default): climate.set_preset_mode preset_mode=away
        - zigbee (Z2M):      climate.set_hvac_mode   hvac_mode=off
          Zigbee TRVs via Z2M expose hvac_modes=[auto, heat, off] but have
          no preset_mode concept.  Sending hvac_mode=off fully closes the
          valve, which is the correct away behaviour.

        A room with 2+ TRVs gets the same away command sent to every
        physical TRV it owns, each routed by its own trv_type.

        log
        ---
        2026-09-11 restart-noise fix: when False, the per-room "Away mode —
        <room>" event log entries below are suppressed while the actual
        away-mode action still happens. Used by _check_initial_alarm() for
        the silent startup resync — mirrors _restore_all_schedule()'s
        notify=False for the equivalent presence-side case.
        """
        self.away_active = True
        hass = self.coordinator.hass
        # v0.63.0 (F6): Netatmo's away preset is HOME-level — one call sets
        # every room. Send it once and only mark the remaining rooms.
        home_away_sent = False
        for room in self.coordinator.rooms:
            room_name = room.get("room_name", room.get(CONF_CLIMATE_ENTITY, ""))
            for trv in self.coordinator.get_room_trvs(room_name):
                entity_id = trv.get(CONF_CLIMATE_ENTITY, "")
                if not entity_id:
                    continue
                trv_type = trv.get(CONF_TRV_TYPE, "netatmo")
                state = hass.states.get(entity_id)
                if trv_type != TRV_TYPE_ZIGBEE and home_away_sent:
                    self.coordinator.set_room_state(room_name, RoomState.AWAY)
                    continue
                if trv_type == TRV_TYPE_ZIGBEE:
                    # Skip if already off
                    if state and state.state == HVAC_OFF:
                        continue
                    try:
                        # Always paced+locked (needs_delay=True): hvac_mode
                        # calls to a Z2M TRV may still be cloud-bridged for
                        # some setups, so this stays conservative like the
                        # pre-lock code did (H-6 comment below, unchanged).
                        await self.coordinator.async_call_climate_service(
                            "set_hvac_mode",
                            entity_id,
                            {"hvac_mode": HVAC_OFF},
                            needs_delay=True,
                        )
                        self.coordinator.set_room_state(room_name, RoomState.AWAY)
                        if log:
                            self.coordinator.log_message(
                                "away_room_off", "away", "presence", room=room_name
                            )
                    # broad-except-rationale: one entity failing must not abort the others in this loop
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning(
                            "Failed to set away (Z2M) on %s: %s", entity_id, err
                        )
                else:
                    # Netatmo: preset_mode: away — must go to cloud entity
                    if state and state.attributes.get("preset_mode") == PRESET_AWAY:
                        continue
                    try:
                        # H-6: preset_mode calls are always cloud — delay applies
                        await self.coordinator.async_call_climate_service(
                            "set_preset_mode",
                            entity_id,
                            {"preset_mode": PRESET_AWAY},
                            needs_delay=True,
                        )
                        home_away_sent = True
                        self.coordinator.set_room_state(room_name, RoomState.AWAY)
                        if log:
                            self.coordinator.log_message(
                                "away_room", "away", "presence", room=room_name
                            )
                    # broad-except-rationale: one entity failing must not abort the others in this loop
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning("Failed to set away on %s: %s", entity_id, err)

    @guarded
    async def _restore_all_schedule(
        self, force: bool = False, notify: bool = True
    ) -> None:
        """
        Restore all rooms to schedule / heating-on.

        TRV type routing:
        - netatmo (default): climate.set_preset_mode preset_mode=schedule
        - zigbee (Z2M):      climate.set_hvac_mode   hvac_mode=heat
          Z2M TRVs in hvac_mode=heat self-regulate to their current setpoint.

        Race-condition guard
        --------------------
        _restore_lock ensures only one restore sweep runs at a time.  Without
        it, concurrent callers (e.g. arrival event + window-close event firing
        within the same ~2-second window) each iterate all rooms, multiplying
        Netatmo API calls and triggering 429 rate-limit errors.

        Per-room idempotency
        --------------------
        Rooms already in NORMAL state skip the API call entirely.  This
        eliminates repeated WARNING logs when a second concurrent caller
        would otherwise attempt (and fail with 429) on rooms already restored.

        force
        -----
        When True, the NORMAL-state idempotency skip is bypassed (B11 fix).
        Used for the initial presence sync at startup, where in-memory
        room_states default to NORMAL even though the physical device may
        still be stuck in away/off from before the restart.

        notify
        ------
        B20 FIX: When False, the "welcome home" push notification below is
        suppressed even if rooms were actually restored. Used by
        _check_initial_presence() so a HA/integration restart — which calls
        this with force=True purely to re-sync already-correct heating
        state — never pushes a notification to the phone. A genuine arrival
        (_handle_arrival) or alarm disarm still calls this with the default
        notify=True and keeps notifying as before.

        2026-09-11 restart-noise fix: the "Heating resumed — welcome home"
        EVENT LOG entry below used to fire unconditionally, even when
        notify=False — so every single HA restart (while someone was home,
        which is nearly always) logged a "welcome home" event that never
        actually happened, purely from the startup resync. Now gated behind
        `notify` too, so the silent resync path stays silent everywhere,
        not just on the push notification.
        """
        if self.coordinator.controller.manual_away:
            _LOGGER.debug("_restore_all_schedule: skipping — manual away is active")
            return
        if self._restore_lock.locked():
            _LOGGER.debug(
                "_restore_all_schedule: skipping — restore already in progress"
            )
            return
        async with self._restore_lock:
            self.away_active = False
            any_restored = False
            # v0.63.0 (F6): preset_mode: schedule is HOME-level in Netatmo —
            # one call lifts away/frost guard for every room. Send it once.
            home_schedule_sent = False
            for room in self.coordinator.rooms:
                room_name = room.get("room_name", room.get(CONF_CLIMATE_ENTITY, ""))
                if self.coordinator.get_room_state(room_name) == RoomState.WINDOW_OPEN:
                    continue
                # Idempotency: skip rooms already in normal heating state,
                # unless force=True (initial startup sync, B11 — see docstring).
                if (
                    not force
                    and self.coordinator.get_room_state(room_name) == RoomState.NORMAL
                ):
                    _LOGGER.debug(
                        "_restore_all_schedule: %s already NORMAL — skipping", room_name
                    )
                    continue
                trvs = self.coordinator.get_room_trvs(room_name)
                room_restored = False
                for trv in trvs:
                    entity_id = trv.get(CONF_CLIMATE_ENTITY, "")
                    if not entity_id:
                        continue
                    trv_type = trv.get(CONF_TRV_TYPE, "netatmo")
                    # H-6: preset_mode/hvac_mode to cloud needs stagger+lock;
                    # HomeKit doesn't. For restore we always write to the
                    # cloud entity (preset_mode), so this is True for
                    # Netatmo rooms.
                    delay = self.coordinator.needs_cloud_delay(room_name)
                    try:
                        if trv_type == TRV_TYPE_ZIGBEE:
                            await self.coordinator.async_call_climate_service(
                                "set_hvac_mode",
                                entity_id,
                                {"hvac_mode": "heat"},
                                needs_delay=delay,
                            )
                        elif not home_schedule_sent:
                            await self.coordinator.async_call_climate_service(
                                "set_preset_mode",
                                entity_id,
                                {"preset_mode": PRESET_SCHEDULE},
                                needs_delay=delay,
                            )
                            home_schedule_sent = True
                        room_restored = True
                    # broad-except-rationale: one entity failing must not abort the others in this loop
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning(
                            "Failed to restore schedule on %s: %s", entity_id, err
                        )

                if room_restored:
                    self.coordinator.set_room_state(room_name, RoomState.NORMAL)
                    any_restored = True

            if any_restored and notify:
                self.coordinator.log_message("welcome_home", "normal", "presence")
                if self.coordinator.config.get(CONF_NOTIFY_PRESENCE, True):  # noqa: SIM102 - voice follows the same presence toggle
                    if await self.coordinator.house_voice.async_wants_mobile_fallback(
                        5, "ok", "notify.welcome_home"
                    ):
                        await self._notify(
                            title="Heat Manager",
                            message=self.coordinator.text("notify.welcome_home"),
                        )

    @guarded
    async def force_room_on(self, room_name: str) -> None:
        """
        Force a specific room back to heating, bypassing window/away state.
        Routes each of the room's TRVs by its own trv_type (B18 grouping —
        every physical TRV in the room is forced on, not just the primary).
        """
        trvs = self.coordinator.get_room_trvs(room_name)
        if not trvs:
            _LOGGER.warning("force_room_on: room '%s' not found", room_name)
            return
        any_ok = False
        for trv in trvs:
            entity_id = trv.get(CONF_CLIMATE_ENTITY, "")
            if not entity_id:
                continue
            trv_type = trv.get(CONF_TRV_TYPE, "netatmo")
            # Same 429-race gap this room-level loop had for every other
            # multi-TRV Netatmo write in this file — closed the same way.
            delay = self.coordinator.needs_cloud_delay(room_name)
            try:
                if trv_type == TRV_TYPE_ZIGBEE:
                    await self.coordinator.async_call_climate_service(
                        "set_hvac_mode",
                        entity_id,
                        {"hvac_mode": "heat"},
                        needs_delay=delay,
                    )
                else:
                    await self.coordinator.async_call_climate_service(
                        "set_preset_mode",
                        entity_id,
                        {"preset_mode": PRESET_SCHEDULE},
                        needs_delay=delay,
                    )
                any_ok = True
                _LOGGER.info("Force-on: %s → heating (%s)", entity_id, trv_type)
            # broad-except-rationale: one entity failing must not abort the others in this loop
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("force_room_on failed for %s: %s", entity_id, err)

        if any_ok:
            self.coordinator.set_room_state(room_name, RoomState.NORMAL)
            windows_open = self.coordinator.any_window_open()
            self.coordinator.log_message(
                "forced_on_windows_open" if windows_open else "forced_on",
                "override",
                "override",
                room=room_name,
            )
            key = (
                "notify.forced_on_windows_open" if windows_open else "notify.forced_on"
            )
            if await self.coordinator.house_voice.async_wants_mobile_fallback(
                6, "warn", key, {"room": room_name}, room_name=room_name
            ):
                await self._notify(
                    title="Heat Manager",
                    message=self.coordinator.text(key, room=room_name),
                )

    # ── Notifications ─────────────────────────────────────────────────────────

    async def _notify_windows_blocking_heat(self) -> None:
        if not self.coordinator.config.get(CONF_NOTIFY_PRESENCE, True):
            return
        if await self.coordinator.house_voice.async_wants_mobile_fallback(
            7, "warn", "notify.windows_block_heat"
        ):
            await self._notify(
                title="Heat Manager",
                message=self.coordinator.text("notify.windows_block_heat"),
                actions=[
                    {
                        "action": ACTION_FORCE_HEATING_ON,
                        "title": self.coordinator.text("notify.action_heat_anyway"),
                    },
                    {
                        "action": ACTION_VIEW_WINDOWS,
                        "title": self.coordinator.text("notify.action_show_windows"),
                    },
                    {"action": ACTION_DISMISS, "title": "OK"},
                ],
            )

    async def _notify(
        self, title: str, message: str, actions: list[dict[str, str]] | None = None
    ) -> None:
        service = self.coordinator.config.get(CONF_NOTIFY_SERVICE, "")
        if not service:
            return
        domain, _, service_name = service.partition(".")
        if not service_name:
            _LOGGER.warning("Invalid notify service: %s", service)
            return
        data: dict[str, Any] = {"message": message, "title": title}
        if actions:
            data["data"] = {"actions": actions}
        try:
            await self.coordinator.hass.services.async_call(
                domain, service_name, data, blocking=True
            )
        # broad-except-rationale: one entity failing must not abort the others in this loop
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Notification failed (%s): %s", service, err)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _grace_period_minutes(self) -> int:
        # 2026-09-16 (deep-dive audit fix): this used utcnow().hour to decide
        # day vs. night grace period — but CONF_NIGHT_START_HOUR/
        # CONF_NIGHT_END_HOUR are configured as LOCAL wall-clock hours (the
        # same fields coordinator.is_night_setback_active() compares against
        # using homeassistant.util.dt.now(), correctly, for the exact same
        # config values). Comparing against UTC instead shifted the day/
        # night boundary by Denmark's UTC offset (1h CET / 2h CEST) — e.g. a
        # configured night_start of 22 (22:00 local) only actually took
        # effect at 23:00/00:00 local time, and ended equally late.
        hour = local_now().hour
        night_start = self.coordinator.config.get(
            CONF_NIGHT_START_HOUR, DEFAULT_NIGHT_START_HOUR
        )
        night_end = self.coordinator.config.get(
            CONF_NIGHT_END_HOUR, DEFAULT_NIGHT_END_HOUR
        )
        is_night = hour >= night_start or hour < night_end
        key = CONF_GRACE_NIGHT_MIN if is_night else CONF_GRACE_DAY_MIN
        default = DEFAULT_GRACE_NIGHT_MIN if is_night else DEFAULT_GRACE_DAY_MIN
        return int(self.coordinator.config.get(key, default))

    def _cancel_grace_timer(self) -> None:
        if self._grace_timer_task and not self._grace_timer_task.done():
            self._grace_timer_task.cancel()
            _LOGGER.debug("Grace timer cancelled")
        self._grace_timer_task = None
        self._all_left_at = None

    async def async_tick(self) -> None:
        """No-op — all presence logic is event-driven."""

    async def async_shutdown(self) -> None:
        self._cancel_grace_timer()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        _LOGGER.debug("PresenceEngine shut down")
