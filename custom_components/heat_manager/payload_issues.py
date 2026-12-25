"""Heat Manager — the status line's list of active issues.

build_active_issues() turns the live state into the issues shown in the
panel's status line and on the card. Split out of websocket_payload.py so
the state snapshot module stays focused on heat_manager/get_state. Pure
move: no behaviour changes."""

from __future__ import annotations

import contextlib
import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.util.dt import utcnow

from .coordinator.status_engine import StatusEngine
from .engine.readings import seconds_since_report
from .frontend_translations import text_ref

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)


ISSUE_TEMPLATES: dict[str, str] = {
    "cloud_down": "Netatmo cloud/gateway down — all rooms unavailable",
    "cloud_unavailable": "Netatmo unavailable: {rooms}",
    "cloud_stale": "Netatmo data not updated for 10+ min: {rooms}",
    "valve_offline": "Valve offline: {rooms}",
    "battery_low": "Low battery: {rooms}",
    "webhook_down": "Netatmo real-time (webhook) down — updated every minute",
    "entities_unavailable_one": "{room}: {count} sensor(s)/device(s) unavailable",
    "entities_unavailable_many": (
        "{count} rooms have unavailable sensors/devices ({total} in total): {rooms}"
    ),
    "mold_risk_one": "Mould risk — {room}",
    "mold_risk_many": "Mould risk ({count} rooms): {rooms}",
    "window_open_one": "Window open — {room}",
    "window_open_many": "Window open ({count} rooms): {rooms}",
    "heatup_anomaly_one": "{room}: heating slower than normal — possibly a stuck valve",
    "heatup_anomaly_many": (
        "{count} rooms heating slower than normal — possibly a stuck valve: {rooms}"
    ),
    "boost": "Boost active — {minutes} min left",
    "boost_rooms": "Boost active ({rooms}) — {minutes} min left",
    "pid_needs_homekit": "PID requires HomeKit — following the Netatmo schedule: {rooms}",
    "remote_action": "{description}",
    "remote_action_rooms": "{description} — {rooms}",
}


def _issue_text(key: str, **params: Any) -> dict[str, Any]:
    """`message` (English) + `key`/`params` for the frontend's translation.

    A param may be a text reference ({"key": …, "params": …}, see
    frontend_translations.text_ref) for the frontend; `_english` then holds
    the English replacements used for `message`.
    """
    english = params.pop("_english", None) or {}
    return {
        "message": ISSUE_TEMPLATES[key].format(**{**params, **english}),
        "key": key,
        "params": params,
    }


def build_active_issues(
    coordinator: Any, rooms: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return every currently-active status/warning/error as
    {"id", "severity": "critical"|"warning"|"info", "icon", "message" (English),
    "key", "params"}, ordered critical -> warning -> info (stable within each
    severity)."""
    hass = coordinator.hass
    issues: list[dict[str, Any]] = []

    # 1. Netatmo/cloud TRV connectivity — mirrors binary_sensor.py's
    # CloudAvailableSensor algorithm (kept independent rather than importing
    # the binary_sensor platform module from here). A
    # room's HomeKit-local twin is excluded — that one being briefly
    # unavailable isn't a cloud/gateway problem.
    unavailable_rooms: list[str] = []
    stale_rooms: list[str] = []
    total = 0
    for room in coordinator.rooms:
        room_name = room.get("room_name", "")
        climate_id = coordinator.get_climate_entity(room_name) or ""
        hk_id = coordinator.get_homekit_climate_entity(room_name) or ""
        if not climate_id or climate_id == hk_id:
            continue
        total += 1
        state = hass.states.get(climate_id)
        if state is None or state.state in ("unavailable", "unknown"):
            unavailable_rooms.append(room_name)
            continue
        # v0.69.1: newest of last_updated/last_reported — see
        # engine/readings.seconds_since_report() for why.
        age = seconds_since_report(
            utcnow(), state.last_updated, getattr(state, "last_reported", None)
        )
        if age is not None and age >= 600:
            stale_rooms.append(room_name)

    # v0.62.0: valve health from the Netatmo integration's own sensors. A
    # room whose valve is reported offline gets that precise cause below
    # instead of the generic "Netatmo utilgængelig" line.
    health = coordinator.get_netatmo_health()
    offline_rooms: list[str] = list(health.get("offline_rooms", []))
    if offline_rooms and len(unavailable_rooms) < total:
        unavailable_rooms = [r for r in unavailable_rooms if r not in offline_rooms]

    if total and unavailable_rooms and len(unavailable_rooms) == total:
        issues.append(
            {
                "id": "cloud_down",
                "severity": "critical",
                "icon": "☁️",
                **_issue_text("cloud_down"),
            }
        )
    elif unavailable_rooms:
        issues.append(
            {
                "id": _issue_id("cloud_unavailable", unavailable_rooms),
                "severity": "warning",
                "icon": "☁️",
                **_issue_text("cloud_unavailable", rooms=", ".join(unavailable_rooms)),
            }
        )
    elif stale_rooms:
        issues.append(
            {
                "id": _issue_id("cloud_stale", stale_rooms),
                "severity": "warning",
                "icon": "☁️",
                **_issue_text("cloud_stale", rooms=", ".join(stale_rooms)),
            }
        )

    if offline_rooms:
        issues.append(
            {
                "id": _issue_id("valve_offline", offline_rooms),
                "severity": "warning",
                "icon": "📡",
                **_issue_text("valve_offline", rooms=", ".join(offline_rooms)),
            }
        )
    low_battery_rooms: list[str] = list(health.get("low_battery_rooms", []))
    if low_battery_rooms:
        issues.append(
            {
                "id": _issue_id("battery_low", low_battery_rooms),
                "severity": "warning",
                "icon": "🪫",
                **_issue_text("battery_low", rooms=", ".join(low_battery_rooms)),
            }
        )
    if health.get("webhook_down"):
        issues.append(
            {
                "id": "webhook_down",
                "severity": "info",
                "icon": "⏱️",
                **_issue_text("webhook_down"),
            }
        )

    # 2. Other unavailable entities per room (window/humidity/CO2/battery/
    # secondary TRVs) — reuses each room's own "unavailable_entities" already
    # computed above in this same payload, just filtered to non-climate.
    # 2026-09-14 (punkt 3, dedup): collapsed into ONE grouped line once more
    # than one room is affected, instead of one separate line per room — "5
    # rum har utilgængelige sensorer" reads far better than 5 near-identical
    # lines drowning out the rest of the status center.
    unavailable_entity_rooms: list[tuple[str, int]] = []
    for room in rooms:
        others = [
            e
            for e in room.get("unavailable_entities", [])
            if not e.startswith("climate.")
        ]
        if others:
            unavailable_entity_rooms.append((room["name"], len(others)))
    if len(unavailable_entity_rooms) == 1:
        room_name, count = unavailable_entity_rooms[0]
        issues.append(
            {
                "id": _issue_id("entities_unavailable", [room_name]),
                "severity": "warning",
                "icon": "⚠️",
                **_issue_text("entities_unavailable_one", room=room_name, count=count),
            }
        )
    elif unavailable_entity_rooms:
        total_entities = sum(c for _, c in unavailable_entity_rooms)
        names = ", ".join(n for n, _ in unavailable_entity_rooms)
        issues.append(
            {
                "id": _issue_id(
                    "entities_unavailable", [n for n, _ in unavailable_entity_rooms]
                ),
                "severity": "warning",
                "icon": "⚠️",
                **_issue_text(
                    "entities_unavailable_many",
                    count=len(unavailable_entity_rooms),
                    total=total_entities,
                    rooms=names,
                ),
            }
        )

    # 3. Mold risk (already computed per room above) — grouped, see punkt 3
    # above: one line total once more than one room is at risk.
    mold_rooms = [room["name"] for room in rooms if room.get("mold_risk")]
    if len(mold_rooms) == 1:
        issues.append(
            {
                "id": _issue_id("mold_risk", mold_rooms),
                "severity": "warning",
                "icon": "💧",
                **_issue_text("mold_risk_one", room=mold_rooms[0]),
            }
        )
    elif mold_rooms:
        issues.append(
            {
                "id": _issue_id("mold_risk", mold_rooms),
                "severity": "warning",
                "icon": "💧",
                **_issue_text(
                    "mold_risk_many", count=len(mold_rooms), rooms=", ".join(mold_rooms)
                ),
            }
        )

    # 4. Windows currently open (already computed per room above) — grouped.
    window_rooms = [room["name"] for room in rooms if room.get("windows_open")]
    if len(window_rooms) == 1:
        issues.append(
            {
                "id": _issue_id("window_open", window_rooms),
                "severity": "warning",
                "icon": "🪟",
                **_issue_text("window_open_one", room=window_rooms[0]),
            }
        )
    elif window_rooms:
        issues.append(
            {
                "id": _issue_id("window_open", window_rooms),
                "severity": "warning",
                "icon": "🪟",
                **_issue_text(
                    "window_open_many",
                    count=len(window_rooms),
                    rooms=", ".join(window_rooms),
                ),
            }
        )

    # 4b. Heat-up-rate anomaly (2026-09-13, architecture review #3) — a room
    # heating markedly slower than its OWN learned baseline for several
    # samples in a row. See CalibrationEngine.get_room_heatup_anomaly().
    # Grouped the same way as 3/4 above.
    anomaly_rooms = [
        room.get("room_name", "")
        for room in coordinator.rooms
        if room.get("room_name")
        and coordinator.calibration_engine.get_room_heatup_anomaly(
            room.get("room_name", "")
        )
    ]
    if len(anomaly_rooms) == 1:
        issues.append(
            {
                "id": _issue_id("heatup_anomaly", anomaly_rooms),
                "severity": "warning",
                "icon": "🐌",
                **_issue_text("heatup_anomaly_one", room=anomaly_rooms[0]),
            }
        )
    elif anomaly_rooms:
        issues.append(
            {
                "id": _issue_id("heatup_anomaly", anomaly_rooms),
                "severity": "warning",
                "icon": "🐌",
                **_issue_text(
                    "heatup_anomaly_many",
                    count=len(anomaly_rooms),
                    rooms=", ".join(anomaly_rooms),
                ),
            }
        )

    # 5. Boost active (info — not a problem, just currently-notable state)
    remaining = coordinator.boost_remaining_minutes
    if remaining and remaining > 0:
        active_rooms = sorted(
            name for name, active in coordinator.boost_active_rooms.items() if active
        )
        issues.append(
            {
                "id": "boost",
                "severity": "info",
                "icon": "🔥",
                **(
                    _issue_text(
                        "boost_rooms", rooms=", ".join(active_rooms), minutes=remaining
                    )
                    if active_rooms
                    else _issue_text("boost", minutes=remaining)
                ),
            }
        )

    # 5b. v0.61.2: PID enabled but a room's Netatmo valves have no HomeKit
    # entity — the room follows the Netatmo schedule instead of the PID.
    pid_hk_rooms = coordinator.get_rooms_pid_needs_homekit()
    if pid_hk_rooms:
        issues.append(
            {
                "id": _issue_id("pid_needs_homekit", pid_hk_rooms),
                "severity": "info",
                "icon": "🏠",
                **_issue_text("pid_needs_homekit", rooms=", ".join(pid_hk_rooms)),
            }
        )

    # 6. Remote last action (info, < 30 min old) — folds the removed
    # Oversigt-only #remote-last-action-box into the header so it's visible
    # from every tab, not just Oversigt (same 30-min freshness window the
    # old box used).
    rla = coordinator.remote_last_action
    if rla and rla.get("timestamp"):
        age_min: float | None = None
        with contextlib.suppress(TypeError, ValueError):
            age_min = (
                utcnow() - datetime.fromisoformat(rla["timestamp"])
            ).total_seconds() / 60
        if age_min is not None and 0 <= age_min < 30:
            description = rla.get("description", "")
            # B26: RemoteButtonEngine's own descriptions already list the
            # rooms ("... — Stue → 21.5°C, Køkken → 21.5°C"); appending them
            # again doubled every room name in the header. Only append the
            # room list when the description doesn't already name them.
            rla_room_names = [
                r for r in (rla.get("rooms") or []) if r not in description
            ]
            rla_rooms = ", ".join(rla_room_names)
            # v0.72.0: the remote's own event text, in the viewer's language.
            desc_param: Any = (
                text_ref(f"event.{rla['key']}", **(rla.get("params") or {}))
                if rla.get("key")
                else description
            )
            issues.append(
                {
                    "id": "remote_action",
                    "severity": "info",
                    "icon": "📡",
                    **(
                        _issue_text(
                            "remote_action_rooms",
                            description=desc_param,
                            rooms=rla_rooms,
                            _english={"description": description},
                        )
                        if rla_rooms
                        else _issue_text(
                            "remote_action",
                            description=desc_param,
                            _english={"description": description},
                        )
                    ),
                }
            )

    # v0.60.0: snoozed issues stay in the list (the panel shows them dimmed
    # in its expanded view) but are flagged, so the status line and the
    # status sensor skip them. Critical issues can never be snoozed.
    for issue in issues:
        until = coordinator.get_issue_snoozed_until(issue.get("id", ""))
        snoozed = until is not None and issue["severity"] != "critical"
        issue["snoozed"] = snoozed
        issue["snoozed_until"] = until.isoformat() if snoozed and until else None

    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order.get(i["severity"], 3))
    return issues


def _issue_id(category: str, rooms: list[str]) -> str:
    """Stable id for an active issue (v0.60.0): category + the rooms it
    covers. Including the rooms means a snoozed "window open — Bad" comes
    straight back if another room's window opens too."""
    return f"{category}:{','.join(sorted(rooms))}"


def _smooth_active_issues(
    coordinator: Any, raw: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """v0.74.29: apply the status engine's appear/clear rules (status_engine.py).

    Falls back to the raw list when the coordinator has no real engine, e.g.
    in tests that pass a mock coordinator.
    """
    engine = getattr(coordinator, "status_engine", None)
    if not isinstance(engine, StatusEngine):
        return raw
    return engine.update(raw, time.monotonic())
