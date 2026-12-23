# Heat Manager

**Intelligent heating control for Home Assistant.**

Heat Manager replaces manual YAML automations with a fully configurable
custom integration. It manages presence-based heating, open window detection,
pre-heating on arrival, seasonal on/off control, mold risk monitoring, and
weather-aware PID control — all from the UI.

[![Version](https://img.shields.io/badge/version-0.74.13-blue)](https://github.com/kingpainter/heat-manager/releases)
[![HA min version](https://img.shields.io/badge/Home%20Assistant-%3E%3D2026.9-blue)](https://www.home-assistant.io)
[![HACS](https://img.shields.io/badge/HACS-Custom-orange)](https://hacs.xyz)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

---

## What it does

Heat Manager watches who is home and what windows are open, then makes
intelligent decisions about your heating — so you don't have to think about it.

When everyone leaves, it waits a configurable grace period then puts the house
in away mode (Netatmo's own away temperature; Zigbee valves are switched off).
When someone arrives, it checks windows are closed before resuming the schedule.
If a window is open in a specific room, only that room's heating drops — not
the whole house.

The integration has a top-level **On / Pause / Off** controller. Pause
freezes all logic temporarily (with a timer) while preserving room states.
Off shuts everything down permanently — with the correct fallback per season.
On, Off and Fravær (away) each need two presses in the panel: the first press arms the button for 3 seconds, and a second press confirms.

---

## Features

- **Presence engine** — grace periods configurable per time of day (day/night), alarm panel integration with selectable "house empty" alarm states (e.g. armed away but not armed home)
- **Window detection** — per-room state machine with weather-aware notifications: CO₂ context, rain (🌧️) and wind (💨) override
- **Adaptive window delay** — reduces to 1 min automatically when wind ≥ 6 m/s or it is raining
- **Season engine** — AUTO mode detects Winter/Summer from outdoor temperature history. In winter an optional WAKING phase lowers every target while the house is already warm (indoor sensor at or above a threshold) **and** it is mild outside (`wake_min_outdoor_temp`, v0.70.0); the panel shows why the effective season is what it is
- **Lowest room temperature and away temperature** *(v0.67.0)* — one global lowest room temperature (default 17 °C, a common minimum against mould) floors the PID's setpoint and the night setback in every room. Netatmo's own away temperature (NET-TRV `number.<relay>_away_temperature`) is shown and editable in the panel's settings, with a warning when it is below the lowest room temperature
- **ON / PAUSE / OFF controller** — manual and automatic (season + sustained outdoor temp)
- **Pre-heat engine** — starts heating before arrival using `sensor.<person>_travel_time_home`, per-person lead time up to 90 min
- **PID controller** — discrete-time PI controller sends proportional setpoints every 60 s via HomeKit (local LAN)
- **PID adjustments** — weather compensation adds power only while a room is below its target (v0.69.1); optional solar gain (`sun.sun` + per-room lux sensor) and door heat sharing (open door to a warmer, actively heated room) only ever reduce it. None of them change the room's target
- **Boost** — timed comfort boost from the panel or the mobile card, which asks for 1, 1.5 or 2 hours; a service or a long press on the remote uses the configured default temperature and duration
- **House Voice** *(opt-in)* — spoken announcements via the House Voice integration for controller pause/off and summer/winter switches
- **Night setback** — optional: reduce PID target by N°C during configured night hours (default 23:00–07:00, disabled by default)
- **HomeKit-first write routing** — all `set_temperature` writes prefer the local HomeKit entity over the Netatmo cloud, eliminating 429 rate-limit errors for those calls
- **Netatmo open-window detection** *(v0.64.0, opt-in per room)* — the valve's own `open_window` (NET-TRV) can count as a window sensor for rooms without a contact sensor; same suppression, warning and restore as a contact sensor, no extra delay
- **Clear room cards in the panel** *(v0.66.0)* — each room in the Rooms tab is split into named sections (temperature, valve, indoor climate, room settings, temporary change), with one distinct name per value: current room temperature, the target right now, the setpoint sent to the valve and the valve's own reading. Rooms without a valve are marked "sensors only" and show measurements only — no PID, target or manual controls. Since v0.67.1 the cards are collapsed by default to a one-line summary (temperature, target, valve, humidity, open doors) and expand on click; "expand/collapse all" sits in the section header. The mobile card's press-and-hold room sheet uses the same sections and names *(v0.67.2)*
- **Netatmo control mode in the panel** *(v0.65.3)* — each room's Netatmo line shows who controls the room right now (schedule / manual until HH:MM / boost / away / frost guard), from NET-TRV's `netatmo_setpoint_mode` and `setpoint_end_time`
- **Room-only schedule restore** *(v0.63.0)* — handing one room back to its Netatmo schedule (window closed, override ended, controller OFF) uses the owning integration's `clear_temperature_setting`, so away / frost guard for the rest of the house is never cancelled; home-level away/schedule is sent once instead of once per valve
- **Best room temperature source** *(v0.62.1)* — without an external room sensor, NET-TRV rooms read the cloud entity first (webhook push, 0.1 °C) and fall back to HomeKit; core netatmo rooms keep HomeKit first (local, live)
- **Netatmo valve health** *(v0.62.0)* — the status line warns about an offline valve, a low battery and a NET-TRV webhook that is down (polling only), using the Netatmo integration's own connectivity/battery sensors found on the valve's device; offline valves are skipped by the PID
- **Netatmo backend detection** *(v0.61.0)* — detects whether each Netatmo valve is owned by the core `netatmo` integration or by NET-TRV (`net_trv`), read from the entity registry, and shows it in diagnostics and the panel data. Global choice Auto / NET-TRV / core *(v0.61.1)*
- **Zigbee TRV support** — full TRV-type routing (Netatmo vs Z2M) throughout all engines
- **Valve protection** — weekly valve exercise at 02:00–03:00 when controller is OFF, prevents calcification
- **Mold risk sensor** — per-room binary sensor, DIN 4108-2 (Magnus dewpoint formula); outdoor humidity shown as context attribute
- **Repair issues** — HA Repairs panel shows a warning when a configured climate entity has been missing for 5 minutes; it clears by itself as soon as the entity is back *(v0.65.4)*. Heat Manager starts after core `netatmo` / NET-TRV when they are set up, so a normal restart does not raise it
- **Device registry** — entities grouped by room device in HA Settings → Devices
- **Cloud availability sensor** — `binary_sensor.cloud_available` for use in HA automations
- **PID power sensor** — per-room diagnostic sensor showing the power the valve setpoint is computed from, 0–100 % (PID + weather compensation − solar gain − door heat, v0.69.1); the PID term alone is in the `pid_output` attribute
- **Netatmo weather station** — outdoor humidity, precipitation and wind speed sensors optionally used for smarter window logic and mold risk context
- **Cloud status banner** — panel auto-detects Netatmo outages via entity state and staleness; links to health.netatmo.com
- **Inline config editing** — alarm panel, alarm states and notify service editable directly in the panel's settings tab
- **Season mode persistence** — manual season override survives HA restarts
- **Sidebar panel** — Indeklima design language: SVG controller ring, room state grid, smart status line, event log
- **Lovelace card** — matching design: amber heat palette, SVG ring, room state chips. Rooms are matched by name, or by `climate_entity` when the card's room name differs from Heat Manager's (v0.69.2); a room that matches neither is labelled as unknown
- **Diagnostics** — downloadable snapshot from Settings → Heat Manager → ⋮ → Download diagnostics
- **English as the default language, with a Danish translation** — config flow, entities, repairs, the sidebar panel, the Lovelace card, the status line and the event log follow the language in your Home Assistant profile; push notifications follow the system language *(panel and card since v0.71.0, event log and notifications since v0.72.0)*
- **Device calibration** *(v0.9.0)* — optional per-room: writes the delta between an external room sensor and a TRV's own raw reading to the TRV's own `number.*` calibration entity (e.g. Zigbee2MQTT `local_temperature_calibration`), so the device's internal loop stays accurate even when Heat Manager isn't actively writing to it
- **Sync modes** *(v0.9.0)* — optional per-room: `mirror` or `lock` reacts to a manual/external change on a room's write entity (Netatmo app, TRV dial, another automation) — mirror hands control to the existing override switch, lock reverts the change back
- **Group offset** *(v0.9.0)* — `number.heat_manager_group_offset`, a ±5 °C slider layered non-destructively on every room's target, persists across restarts, auto-resets on boost
- **Schedule / calendar integration** *(v0.9.0)* — optional per-room: a native `schedule.*` helper or `calendar.*` entity overrides the room's target temperature while a block/event is active
- **Physical remote control** *(v0.14.0, Matter support v0.58.4)* — three optional `event.*` buttons (e.g. an Aqara Climate Sensor W100 paired via Matter or Zigbee2MQTT): temperature up/down for every room at once (single press ±0.5 °C, double press ±1.0 °C) and an auto/manual toggle. Rooms the remote puts into manual return to automatic on their own after a configurable time (default 2 hours, every press restarts it)
- **Auto/manual visibility** *(v0.59.0)* — `sensor.heat_manager_control_mode` (auto / manual / mixed) and per-room "manual since/until" with who set it (remote, panel, switch or the radiator itself) in both panel and card
- **Smart status line** *(v0.60.0)* — one line under the panel header that says what matters most right now in a full sentence, with forecasts (when the coldest room reaches its target, time to night setback), a countdown ring for anything that ends on its own, a 10-second acknowledgement of every remote press (including skipped rooms and why), situation-specific actions (+1 hour, back to auto, hide a warning for an hour) and a fold-out with every warning, a plain-language "why" for each room and the latest events. The Lovelace card has a compact version
- **Self-reporting diagnostics** *(v0.9.0)* — `blocking_sources` attribute on the controller and every room's state sensor lists exactly what's currently preventing heat (off/paused/window/away)

---

## Requirements

- Home Assistant 2026.9 or newer (schema validation uses probatio, which Home Assistant ships from 2026.9)
- At least one `climate.*` entity per room
- `person.*` entities for presence tracking
- `binary_sensor.*` entities for window/door sensors (optional but recommended)
- `weather.*` entity for adaptive temperature and season auto-detection (optional)

---

## Installation

### Via HACS (recommended)

1. Open HACS in Home Assistant.
2. Go to **Integrations** → three-dot menu → **Custom repositories**.
3. Add: `https://github.com/kingpainter/heat-manager` — Category: **Integration**.
4. Search for "Heat Manager" and click **Download**.
5. Restart Home Assistant.
6. Go to **Settings → Devices & Services → Add Integration** → search "Heat Manager".

### Manual

1. Download the latest release from [GitHub Releases](https://github.com/kingpainter/heat-manager/releases).
2. Copy the `custom_components/heat_manager` folder to your HA config directory.
3. Restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration** → search "Heat Manager".

---

## Configuration

Heat Manager is configured entirely through the UI. After adding the integration,
a 4-step wizard guides you through setup. Alarm panel and notify service can also
be changed at any time from the sidebar panel's settings tab without a restart.

Optional entity fields can be cleared in the options flow to remove a sensor
(v0.69.3).

### Step 1 — Season & global settings

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `netatmo_backend` | select | `auto` | *(v0.61.1)* Which integration controls Netatmo valves: `auto` (NET-TRV if installed, else core), `net_trv` or `netatmo`. Only shown when both are installed. An explicit choice rejects Netatmo valves from the other integration and raises a repair if the chosen one is removed |
| `weather_entity` | entity | — | Weather entity for outdoor temperature and season detection |
| `outdoor_temp_sensor` | sensor | — | **Optional.** Local outdoor temperature sensor. Overrides weather entity |
| `outdoor_humidity_sensor` | sensor | — | **Optional.** Outdoor humidity (%). Used for mold risk context |
| `precipitation_sensor` | sensor | — | **Optional.** Precipitation (mm/h). Triggers faster window delay |
| `wind_speed_sensor` | sensor | — | **Optional.** Wind speed (m/s). Triggers faster window delay above 6 m/s |
| `notify_service` | string | — | HA notify service, e.g. `notify.mobile_app_my_phone`. Also editable in panel |
| `alarm_panel` | entity | — | `alarm_control_panel.*` — entering one of `alarm_away_states` triggers instant away mode. Also editable in panel |
| `alarm_away_states` | list | `armed_away` | *(v0.68.0)* Alarm states that mean "house empty": any of `armed_away`, `armed_vacation`, `armed_night`, `armed_home`, `armed_custom_bypass`. Disarmed or any other armed state resumes heating when someone is home. Also editable in the panel (alarm board) |
| `window_off_temp` | °C | 10.0 | Setpoint sent to a room's valve while its window is open |
| `min_room_temp` | °C | 17.0 | *(v0.67.0)* Lowest room temperature in every room: floor for the PID's setpoint and the night setback. Also editable in panel |
| `grace_day_min` | min | 30 | Grace period before away mode (daytime) |
| `grace_night_min` | min | 15 | Grace period before away mode (night, 23:00–07:00) |
| `auto_off_temp_threshold` | °C | 18.0 | Sustained outdoor temperature that triggers auto-off |
| `auto_off_temp_days` | days | 5 | Consecutive days above threshold before auto-off fires |
| `night_setback_enabled` | bool | false | Enable night setback mode (disabled by default) |
| `night_setback_temp` | °C | 2.0 | Degrees subtracted from PID target during night hours |
| `night_start_hour` | 0–23 | 23 | Night window start hour |
| `night_end_hour` | 0–23 | 7 | Night window end hour |
| `indoor_wake_sensor` | sensor | — | **Optional.** Shared indoor temperature (e.g. a house average) for the WAKING phase |
| `indoor_wake_threshold` | °C | 21.0 | WAKING when the indoor sensor is at or above this… |
| `wake_min_outdoor_temp` | °C | 10.0 | *(v0.70.0)* …**and** it is at least this warm outside. Keeps the heating's own warmth on a cold day from triggering WAKING |
| `wake_setback_temp` | °C | 2.0 | Degrees subtracted from every room's target while in WAKING |

### Step 2 — Rooms (repeatable)

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `room_name` | string | — | Display name (e.g. "Stue") |
| `climate_entity` | entity | — | Primary (cloud) climate entity — schedule setpoint source |
| `homekit_climate_entity` | entity | — | HomeKit local entity. PID and window setpoints written here (local LAN, <100 ms, no rate limits). **Required for PID on Netatmo valves** *(v0.61.2)* — without it the valve follows its Netatmo schedule and PID never writes via the cloud |
| `window_sensors` | entity list | [] | Window/door sensors for this room |
| `trv_window_detection` | boolean | `false` | *(v0.64.0)* Also use the Netatmo valve's own open-window detection (`open_window`, NET-TRV) as a window sensor for this room |
| `window_delay_min` | min | 5 | Minutes open before heating drops (auto-reduced by rain/wind) |
| `trv_type` | select | netatmo | `netatmo` (preset_mode) or `zigbee` (hvac_mode) |
| `pi_demand_entity` | sensor | — | **Optional.** Z2M `pi_heating_demand` sensor, shown as the room's valve demand |
| `co2_sensor` | sensor | — | **Optional.** CO₂ (ppm) — context-aware window notifications |
| `co2_threshold` | ppm | 900 | **Optional.** Per-room CO₂ ventilation threshold. Overrides global 900 ppm default. Higher = more tolerant (e.g. bedrooms) |
| `room_temp_sensor` | sensor | — | **Optional.** Wall probe for PID feedback — avoids radiator-body bias of TRV built-in sensor |
| `humidity_sensor` | sensor | — | **Optional.** Indoor humidity (%) for mold risk detection |
| `battery_sensor` | sensor | — | **Optional.** TRV battery level (%), shown in the room details and the room overview cards. Falls back to the climate entity's own `battery_level` attribute when unset |

### Step 3 — Persons (repeatable)

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `person_entity` | entity | — | The `person.*` entity |
| `person_tracking` | bool | true | Enable presence tracking for this person |
| `preheat_lead_time_min` | min | 20 | Minutes before ETA to start pre-heating (per person, max 90 min) |

### Step 4 — Notifications

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `notify_presence` | bool | true | Notify on presence-based heating changes |
| `notify_windows` | bool | true | Notify when a window drops heating |
| `notify_window_warning_30` | bool | true | Warning if window open 30+ minutes |
| `notify_preheat` | bool | true | Notify when pre-heat starts |

### Remote control (options flow)

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `button_temp_up_entity` | `event.*` | — | Raises every eligible room's setpoint (single press +0.5 °C, double +1.0 °C) |
| `button_temp_down_entity` | `event.*` | — | Lowers every eligible room's setpoint |
| `button_mode_toggle_entity` | `event.*` | — | Toggles every eligible room between automatic and manual |
| `remote_override_duration_min` | int (min) | 120 | Manual rooms set by the remote return to automatic after this long; every press restarts it. 0 = never |

Long presses *(v0.60.0)*: hold temperature up = start boost; hold auto/manual = every room back to automatic, whoever set it manual. Temperature down has no long-press action.

Rooms with an open window or in away mode are never touched by the remote. Accepted press types: `multi_press_1`/`multi_press_2` (Matter) and `single`/`double` or `single_<button>`/`double_<button>` (Zigbee2MQTT). If your buttons don't react, check the raw value in Developer Tools → Template with `{{ state_attr('event.your_button', 'event_type') }}`.

---

## Services

### `heat_manager.set_controller_state`

```yaml
action: heat_manager.set_controller_state
data:
  state: "off"   # on / pause / off
```

### `heat_manager.set_away_mode`

Forces away mode on every room (`enabled: true`), or releases it back to
automatic control (`enabled: false`). Pressing On also releases it.

```yaml
action: heat_manager.set_away_mode
data:
  enabled: true
```

### `heat_manager.pause`

```yaml
action: heat_manager.pause
data:
  duration_minutes: 60
```

### `heat_manager.resume`

```yaml
action: heat_manager.resume
```

### `heat_manager.force_room_on`

Force a specific room back to heating, bypassing window/away state.

```yaml
action: heat_manager.force_room_on
data:
  room_name: "Stue"
```

---

## Entities

| Entity | Type | Default | Description |
|--------|------|---------|-------------|
| `select.heat_manager_controller_state` | Select | **on** | On / Pause / Off — main control |
| `select.heat_manager_season_mode` | Select | disabled | Auto / Winter / Spring / Summer / Autumn — persists across restarts |
| `select.heat_manager_<room>_netatmo_preset_mode` | Select | **on** | Netatmo away/frost_guard/boost/schedule — one per room with a Netatmo TRV *(v0.27.0)* |
| `sensor.heat_manager_pause_remaining` | Sensor | disabled | Minutes left in pause (DIAGNOSTIC) |
| `sensor.heat_manager_status` | Sensor | **on** | off / paused / window_open / boost / manual / auto — the house's headline status, translated *(v0.60.0)* |
| `sensor.heat_manager_control_mode` | Sensor | **on** | auto / manual / mixed — attributes list the manual rooms, who set them and when they return to auto *(v0.59.0)* |
| `sensor.heat_manager_<room>_state` | Sensor | **on** | normal / window_open / away / pre_heat / override — attributes `override_source`, `override_since`, `override_expires_at` |
| `sensor.heat_manager_<room>_window_duration` | Sensor | disabled | Minutes window open today (DIAGNOSTIC) |
| `sensor.heat_manager_<room>_pid_power` | Sensor | disabled | Applied power 0–100 % (PID + feed-forward − solar − door); attribute `pid_output` = PID term — only for rooms with a valve (DIAGNOSTIC) |
| `binary_sensor.heat_manager_any_window_open` | Binary | **on** | True when any configured window is open |
| `binary_sensor.heat_manager_cloud_available` | Binary | **on** | False when Netatmo cloud is unavailable or has not reported for ≥ 10 min (newest of `last_updated`/`last_reported`) |
| `binary_sensor.heat_manager_<room>_window` | Binary | disabled | Per-room window open (DIAGNOSTIC) |
| `binary_sensor.heat_manager_<room>_mold_risk` | Binary | **on** | Mold risk: RH ≥ 70 % AND T ≤ dewpoint + 1 °C — requires `humidity_sensor` |
| `switch.heat_manager_<room>_override` | Switch | disabled | Manual heating override per room (CONFIG) |
| `number.heat_manager_group_offset` | Number | **on** | Global ±5 °C shift applied to every room's target *(v0.9.0)* |
| `sensor.heat_manager_<room>_calibration_offset` | Sensor | disabled | Last offset written to `calibration_entity` (DIAGNOSTIC) *(v0.9.0)* |

---

## Advanced per-room layers (v0.9.0)

Four opt-in fields, added to a room in Step 2 of the config wizard (or its
options-flow equivalent). None of them do anything until configured — a
room that leaves them blank behaves exactly as in 0.7.x/0.8.0.

| Field | Points at | Effect while set/active |
|---|---|---|
| `calibration_entity` | `number.*` — the TRV's own offset entity | With `room_temp_sensor` also set: `CalibrationEngine` writes `room_temp_sensor − TRV raw reading` to it every tick (+ a 30 min heartbeat resend) |
| `sync_mode` | — (`disabled` / `mirror` / `lock`) | Reacts to a manual/external change on the room's write entity — `mirror` switches the room to override, `lock` reverts it |
| `schedule_entity` | `schedule.*` or `calendar.*` | While a block/event is active, its `temperature` replaces the room's normal target for the duration |

`schedule.*` blocks use HA's own native "Additional data" field (Settings →
time block → Advanced settings), e.g.:
```yaml
temperature: 21.5
```
`calendar.*` events read the same `key: value` YAML from the event's
**Description** field — keep that field to just the YAML, no other text.

Both layers apply *before* the group offset and night/wake setbacks, so
those still stack on top — e.g. a schedule block at 21.5 °C plus a +1 °C
group offset heats to 22.5 °C.

Not yet supported (left for a later pass): `hvac_mode`/`turn_off` per slot,
a bypass priority layer, and per-slot meta-keys (`sync_mode`, `window_mode`,
`presence_mode`, …) — schedule blocks/events only ever set `temperature`
today.

---

## Sensor input hierarchy

### Outdoor temperature (for season, weather compensation and auto-off)
```
1. outdoor_temp_sensor    — local station, fastest
2. weather.* attribute    — forecast fallback
```

### Room temperature (for PID feedback)
```
1. room_temp_sensor       — wall probe, best accuracy (always wins)
2. NET-TRV rooms:  climate_entity (webhook, 0.1 °C) → homekit_climate_entity
   other rooms:    homekit_climate_entity (local HAP) → climate_entity
```
Readings outside -20 … 50 °C are ignored.

### TRV battery (room details / room overview cards)
```
1. battery_sensor         — dedicated sensor.* entity (typical for Zigbee)
2. climate_entity.battery_level attribute — some Netatmo setups expose it this way
3. — (not shown)
```

### Write channel (for set_temperature)
```
1. homekit_climate_entity — local LAN, no rate limits  ← preferred
2. climate_entity         — Netatmo cloud              ← fallback
Home-level presets (away / frost guard / schedule) go to the cloud entity,
once per sweep. Handing one room back to its schedule uses the owning
integration's clear_temperature_setting (room only), never a home preset.
```

---

## Troubleshooting

### Heating not turning on after arriving home

1. Check that the person entity shows `home` in Developer Tools → States.
2. Check all window sensors show `off` (closed).
3. Check `select.heat_manager_controller_state` — should be `on`.
4. Check `auto_off_reason` attribute on the controller select.
5. Enable debug logging and check HA logs.

### PID under-heating a Zigbee TRV room

The TRV's built-in sensor sits on the hot valve body and reads 1–3 °C above actual room temperature. Fix: add a wall-mounted probe (e.g. Aqara, Sonoff SNZB-02) and configure it as `room_temp_sensor`.

### Netatmo cloud banner showing in panel

The panel shows a cloud status banner when all cloud climate entities are `unavailable` or have not reported for 10 minutes (a stable value that is still reported does not count as stale). Check [health.netatmo.com](https://health.netatmo.com) for outages. The banner dismisses itself automatically once cloud recovers. You can also use `binary_sensor.heat_manager_cloud_available` in an automation to get notified.

### Window delay not reducing despite wind/rain

Check that `wind_speed_sensor` / `precipitation_sensor` are configured in Step 1 and that the sensors are available in HA Developer Tools → States.

### Enable debug logging

```yaml
logger:
  default: warning
  logs:
    custom_components.heat_manager: debug
```

---

## Known limitations

- Pre-heat requires a `sensor.<person>_travel_time_home` sensor in HA (e.g. from Google Maps or Waze integration).
- PID writes via HomeKit require the Netatmo Relay paired as HomeKit Controller in HA.
- If the Netatmo cloud entity goes unavailable (internet or cloud outage), the PID keeps running on the HomeKit entity alone; presets, schedules and cloud-only features pause until the cloud entity is back.
- Valve protection fires once per ISO week at 02:00–03:00 local time, only when the controller is OFF. From v0.65.0 a valve whose motor moved within the last week (NET-TRV `valve_position` sensor, `netatmo_ts`) is skipped; without that sensor every valve is exercised.

---

## Translations

English is the default language; every other language is a translation.

- Config flow, entities and repairs: `custom_components/heat_manager/translations/<language>.json` (Home Assistant's own mechanism).
- Sidebar panel, Lovelace card, event log and push notifications: `custom_components/heat_manager/frontend/translations/<language>.json`, served to the frontend by the WebSocket command `heat_manager/get_translations`. A missing language, or a missing string in a language, falls back to English.

To add a language, copy both `en.json` files to `<language>.json` (e.g. `de.json`), translate the values, keep the keys and `{placeholders}` unchanged, and restart Home Assistant. The test suite checks that every translation has exactly the keys and placeholders of English.

The event log is shown in each viewer's language (new entries since v0.72.0). Push notifications and Heat Manager's own repair texts use the Home Assistant system language, read at startup — restart Home Assistant after changing it.

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for the full version history.

---

## License

MIT — see [LICENSE](LICENSE).
