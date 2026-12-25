import { iconHTML, iconifyText } from "/api/heat_manager-icons.js";
// Heat Manager — configuration tab for heat-manager-panel.js.
//
// Methods are mixed into HeatManagerPanel.prototype by the panel module
// (Object.assign). Served by panel.py at /api/heat_manager-panel-config.js.
// They rely on panel methods such as this._t(), this._esc() and
// this._stateColor(), and on the static ALARM_STATES getter in the panel class.

export const configTabMethods = {
  // Fase 2, del 1 (2026-09-13) — "Indstillinger": shared row builders used by
  // the PID/Boost/Vindue/Nat-sætpunkt/Grace/Auto-off section-boxes below.
  // One generic save-field/toggle-field click handler in _attachEvents()
  // handles every row these produce — see planning/heat_manager_fase2_spec.
  _cfgNumberRow(label, field, value, { min, max, step, unit = "", desc = "", cast = "float" } = {}) {
    // 2026-09-19 (consistent description style): this used to be an (i)
    // hover icon (_infoIcon) — hidden until hovered/tapped, unlike
    // _cfgToggleRow's always-visible description under the label. Now the
    // same pattern in both: the description sits directly under the label
    // row, never hidden. Applies to every call across all 14 Settings
    // sections — one change here, no call site needs touching.
    return `
      <div class="cfg-edit-row-wrap">
        <div class="cfg-edit-row">
          <span class="cfg-edit-label" style="flex:0 0 150px">${this._esc(label)}</span>
          <input class="cfg-edit-input" type="number"
            id="cfg-${field}-input" min="${min}" max="${max}" step="${step}"
            value="${this._esc(value)}">
          ${unit ? `<span class="cfg-edit-label" style="flex-shrink:0">${this._esc(unit)}</span>` : ""}
          <button class="cfg-save-btn" data-action="save-field" data-field="${field}" data-cast="${cast}">${this._t("common.save")}</button>
          <span class="cfg-save-ok" id="cfg-${field}-ok">${iconHTML("✔")}</span>
        </div>
        ${desc ? `<div class="cfg-edit-desc">${this._esc(desc)}</div>` : ""}
      </div>`;
  },
  _alarmStateLabel(state) {
    return this.constructor.ALARM_STATES.includes(state) ? this._t(`alarm.${state}`) : state;
  },
  _alarmStatesHTML(states) {
    const active = new Set(states ?? ["armed_away"]);
    return `
      <div class="cfg-edit-row-wrap" style="padding:4px 0 10px">
        <div class="cfg-edit-desc" style="margin-bottom:6px">${this._t("alarm.turns_off_at")}</div>
        <div class="alarm-state-chips">
          ${this.constructor.ALARM_STATES.map((key) => [key, this._alarmStateLabel(key)]).map(([key, label]) => `
            <button type="button" class="toggle-btn alarm-state-chip${active.has(key) ? " active" : ""}"
              data-action="toggle-alarm-state" data-state="${key}"
              aria-pressed="${active.has(key)}">${label}</button>`).join("")}
        </div>
      </div>`;
  },
  _alarmFooterText(states) {
    const list = (states ?? ["armed_away"]).map(s => this._alarmStateLabel(s));
    const strong = (t) => `<strong style="color:var(--text)">${this._esc(t)}</strong>`;
    if (!list.length) {
      return this._t("alarm.none_selected");
    }
    return this._t("alarm.footer", { states: list.map(strong).join(this._t("alarm.or")) });
  },
  // v0.67.0: Netatmo's home-level away temperature (NET-TRV number on the
  // relay). Written straight to Netatmo with number.set_value — it is the same
  // value as in the Netatmo app, stored on the active schedule. Without
  // NET-TRV (core netatmo) there is no such entity: say where it is set.
  _awayTempRowHTML(minRoomTemp) {
    const a = this._data?.netatmo_away_temp;
    if (!a) {
      return `
      <div class="cfg-edit-row-wrap">
        <div class="cfg-edit-row">
          <span class="cfg-edit-label" style="flex:0 0 150px">${this._t("away.label")}</span>
          <span class="cfg-edit-label">${this._t("away.in_app")}</span>
        </div>
        <div class="cfg-edit-desc">${this._t("away.in_app_desc")}</div>
      </div>`;
    }
    const low = a.value != null && minRoomTemp != null && a.value < minRoomTemp;
    const sched = a.schedule ? this._t("away.schedule", { schedule: this._esc(a.schedule) }) : "";
    return `
      <div class="cfg-edit-row-wrap">
        <div class="cfg-edit-row">
          <span class="cfg-edit-label" style="flex:0 0 150px">${this._t("away.label")}</span>
          <input class="cfg-edit-input" type="number" id="cfg-netatmo-away-input"
            min="${a.min ?? 7}" max="${a.max ?? 30}" step="${a.step ?? 0.5}"
            value="${a.value ?? ""}">
          <span class="cfg-edit-label" style="flex-shrink:0">°C</span>
          <button class="cfg-save-btn" data-action="save-netatmo-away"
            data-entity="${this._esc(a.entity_id)}">${this._t("common.save")}</button>
          <span class="cfg-save-ok" id="cfg-netatmo-away-ok">${iconHTML("✔")}</span>
        </div>
        <div class="cfg-edit-desc">${this._t("away.desc", { schedule: sched })}</div>
        ${low ? `<div class="cfg-edit-desc" style="color:var(--amber)">${iconifyText(this._t("away.too_low", { away: a.value, min: minRoomTemp }))}</div>` : ""}
      </div>`;
  },
  // v0.33.0 (point 4 — tooltips): a small "i" mark that shows a short
  // explanation of what a setting/column actually does. Hover/focus reveal
  // it via CSS alone (:hover/:focus); the shared click listener bound once
  // in connectedCallback() toggles an .open class for tap support on
  // mobile, and closes it again on any click elsewhere.
  _infoIcon(text) {
    return `<span class="info-icon" tabindex="0" role="note" aria-label="${this._esc(text)}">${iconHTML("ⓘ")}<span class="info-popover">${this._esc(text)}</span></span>`;
  },
  // 2026-09-19: stable per-section collapse-state class, keyed by the same
  // id used for data-section-id — see this._expandedConfigSections in the
  // constructor and the toggle-section click handler in _attachEvents().
  _cfgSectionClass(id) {
    return "section-box" + (this._expandedConfigSections.has(id) ? "" : " collapsed");
  },
  // 2026-09-19 (ønske #2): a small colour dot alongside the existing
  // Aktiv/Inaktiv text — quicker to scan at a glance than reading the word,
  // especially once most sections sit collapsed showing only their header.
  _cfgStatusDot(active) {
    return `<span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:${active ? "#22c55e" : "#64748b"};margin-right:5px;vertical-align:middle;flex-shrink:0"></span>`;
  },
  _cfgToggleRow(label, field, value, desc = "") {
    return `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 16px">
        <div>
          <div style="font-size:13px;font-weight:600">${this._esc(label)}</div>
          ${desc ? `<div style="font-size:11px;color:var(--sub);margin-top:2px;line-height:1.4">${this._esc(desc)}</div>` : ""}
        </div>
        <button class="toggle-btn${value ? " active" : ""}" style="flex-shrink:0" data-action="toggle-field" data-field="${field}">
          ${this._t(value ? "common.turn_off" : "common.turn_on")}
        </button>
      </div>`;
  },
  _configTabHTML() {
    const d   = this._data?.config ?? {};
    const cfg = [
      [this._t("cfg.weather_entity"),      d.weather_entity           ?? "–"],
      [this._t("cfg.outdoor_temp_sensor"), d.outdoor_temp_sensor      ?? "–"],
    ];
    return `
      <div class="config-grid">
      <div class="${this._cfgSectionClass('global')}" data-section-id="global">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.global.title")}</div>
        </div>
        ${cfg.map(([k,v]) =>
          `<div class="cfg-row"><span class="cfg-k">${k}</span><span class="cfg-v">${this._esc(v)}</span></div>`
        ).join("")}
        <div class="section-box-footer">${this._t("cfg.sec.global.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('alarm')}" data-section-id="alarm">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.alarm.title")}</div>
          <div class="section-box-badge" style="background:rgba(249,115,22,0.12);color:var(--amber)">
            ${this._cfgStatusDot(!!d.alarm_panel)}${this._t(d.alarm_panel ? "common.configured" : "common.not_set")}
          </div>
        </div>
        <div class="cfg-edit-row" style="padding-top:12px">
          <input class="cfg-edit-input" id="cfg-alarm-input"
            placeholder="alarm_control_panel.my_alarm"
            value="${this._esc(d.alarm_panel ?? '')}">
          <button class="cfg-save-btn" data-action="save-alarm">${this._t("common.save")}</button>
          <span class="cfg-save-ok" id="cfg-alarm-ok">${iconHTML("✔")}</span>
        </div>
        ${this._alarmStatesHTML(d.alarm_away_states)}
        <div class="section-box-footer">${this._alarmFooterText(d.alarm_away_states)}</div>
      </div>

      <div class="${this._cfgSectionClass('manual_trv')}" data-section-id="manual_trv">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.manual_trv.title")}</div>
          <div class="section-box-badge" style="background:${this._manualControlEnabled?'rgba(99,102,241,0.15)':'rgba(71,85,105,0.15)'};color:${this._manualControlEnabled?'#818cf8':'var(--sub)'}">
            ${this._cfgStatusDot(this._manualControlEnabled)}${this._t(this._manualControlEnabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        <div style="padding:14px 16px">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
            <div>
              <div style="font-size:13px;font-weight:600;margin-bottom:4px">${this._t("cfg.manual_trv.label")}</div>
              <div style="font-size:12px;color:var(--sub);line-height:1.5">
                ${this._t("cfg.manual_trv.desc")}
              </div>
            </div>
            <button class="toggle-btn${this._manualControlEnabled?' active':''}"
              style="flex-shrink:0" data-action="toggle-manual-control">
              ${this._t(this._manualControlEnabled ? "common.turn_off" : "common.turn_on")}
            </button>
          </div>
        </div>
        <div class="section-box-footer">${this._t("cfg.sec.manual_trv.footer")}</div>
      </div>

      <!-- Phase 2, part 1 (2026-09-13) — "Settings": operating parameters
           that could previously only be changed through the options flow's
           click-through dialog, moved here with the same live-save pattern
           as the alarm board above. The options flow keeps the same fields
           unchanged (fallback for first-time setup) — see
           planning/heat_manager_fase2_spec_2026-09-11.md, "Del 1". -->

      <div class="${this._cfgSectionClass('pid')}" data-section-id="pid">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.pid.title")}</div>
          <div class="section-box-badge" data-badge-field="pid_enabled" style="background:${d.pid_enabled ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)"};color:${d.pid_enabled ? "#818cf8" : "var(--sub)"}">
            ${this._cfgStatusDot(!!d.pid_enabled)}${this._t(d.pid_enabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        ${this._cfgToggleRow(this._t("cfg.pid_enabled.label"), "pid_enabled", !!d.pid_enabled)}
        ${this._cfgNumberRow(this._t("cfg.pid_kp.label"), "pid_kp", d.pid_kp ?? "", {
          min: 0, max: 5, step: 0.05, cast: "float",
          desc: this._t("cfg.pid_kp.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.pid_ki.label"), "pid_ki", d.pid_ki ?? "", {
          min: 0, max: 0.5, step: 0.01, cast: "float",
          desc: this._t("cfg.pid_ki.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.pid_kd.label"), "pid_kd", d.pid_kd ?? "", {
          min: 0, max: 2, step: 0.05, cast: "float",
          desc: this._t("cfg.pid_kd.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.pid_setpoint_margin.label"), "pid_setpoint_margin", d.pid_setpoint_margin ?? "", {
          min: 0.5, max: 6.0, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.pid_setpoint_margin.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.pid.footer")}</div>
      </div>

      <!-- 2026-09-13 (architecture review #5) — the weather compensation
           curve (outdoor temperature → proactive power on top of the PID)
           already existed as a fixed, always-on constant. Now configurable,
           with defaults = the previously hard-coded values, so existing
           installations behave unchanged until the fields are edited here. -->
      <div class="${this._cfgSectionClass('weather_comp')}" data-section-id="weather_comp">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.weather_comp.title")}</div>
          <div class="section-box-badge" data-badge-field="weather_compensation_enabled" style="background:${d.weather_compensation_enabled ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)"};color:${d.weather_compensation_enabled ? "#818cf8" : "var(--sub)"}">
            ${this._cfgStatusDot(!!d.weather_compensation_enabled)}${this._t(d.weather_compensation_enabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        ${this._cfgToggleRow(this._t("cfg.weather_compensation_enabled.label"), "weather_compensation_enabled", !!d.weather_compensation_enabled)}
        ${this._cfgNumberRow(this._t("cfg.ff_reference_outdoor_temp.label"), "ff_reference_outdoor_temp", d.ff_reference_outdoor_temp ?? "", {
          min: -10, max: 22, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.ff_reference_outdoor_temp.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.ff_weight.label"), "ff_weight", d.ff_weight ?? "", {
          min: 0, max: 0.1, step: 0.005, cast: "float",
          desc: this._t("cfg.ff_weight.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.ff_max_contribution.label"), "ff_max_contribution", d.ff_max_contribution ?? "", {
          min: 0, max: 0.6, step: 0.05, cast: "float",
          desc: this._t("cfg.ff_max_contribution.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.weather_comp.footer")}</div>
      </div>

      <!-- 2026-09-14 (item 7) — solar gain: reduces the PID power per room
           while sun.sun is above the horizon and the room's lux sensor
           (configured per room when editing the room) shows light. Reuses
           the same generic toggle/number rows (and so the same save logic)
           as Weather compensation above. -->
      <div class="${this._cfgSectionClass('solar_gain')}" data-section-id="solar_gain">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.solar_gain.title")}</div>
          <div class="section-box-badge" data-badge-field="solar_gain_enabled" style="background:${d.solar_gain_enabled ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)"};color:${d.solar_gain_enabled ? "#818cf8" : "var(--sub)"}">
            ${this._cfgStatusDot(!!d.solar_gain_enabled)}${this._t(d.solar_gain_enabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        ${this._cfgToggleRow(this._t("cfg.solar_gain_enabled.label"), "solar_gain_enabled", !!d.solar_gain_enabled)}
        ${this._cfgNumberRow(this._t("cfg.solar_gain_lux_threshold.label"), "solar_gain_lux_threshold", d.solar_gain_lux_threshold ?? "", {
          min: 500, max: 30000, step: 500, unit: "lux", cast: "float",
          desc: this._t("cfg.solar_gain_lux_threshold.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.solar_gain_weight.label"), "solar_gain_weight", d.solar_gain_weight ?? "", {
          min: 0, max: 0.5, step: 0.01, cast: "float",
          desc: this._t("cfg.solar_gain_weight.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.solar_gain_max_reduction.label"), "solar_gain_max_reduction", d.solar_gain_max_reduction ?? "", {
          min: 0, max: 0.8, step: 0.05, cast: "float",
          desc: this._t("cfg.solar_gain_max_reduction.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.solar_gain.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('door_heat_share')}" data-section-id="door_heat_share">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.door_heat_share.title")}</div>
          <div class="section-box-badge" data-badge-field="door_heat_share_enabled" style="background:${d.door_heat_share_enabled ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)"};color:${d.door_heat_share_enabled ? "#818cf8" : "var(--sub)"}">
            ${this._cfgStatusDot(!!d.door_heat_share_enabled)}${this._t(d.door_heat_share_enabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        ${this._cfgToggleRow(this._t("cfg.door_heat_share_enabled.label"), "door_heat_share_enabled", !!d.door_heat_share_enabled)}
        ${this._cfgNumberRow(this._t("cfg.door_heat_share_min_neighbor_power.label"), "door_heat_share_min_neighbor_power", d.door_heat_share_min_neighbor_power ?? "", {
          min: 0, max: 1.0, step: 0.05, cast: "float",
          desc: this._t("cfg.door_heat_share_min_neighbor_power.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.door_heat_share_min_temp_diff.label"), "door_heat_share_min_temp_diff", d.door_heat_share_min_temp_diff ?? "", {
          min: 0.5, max: 6.0, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.door_heat_share_min_temp_diff.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.door_heat_share_weight.label"), "door_heat_share_weight", d.door_heat_share_weight ?? "", {
          min: 0, max: 0.5, step: 0.01, cast: "float",
          desc: this._t("cfg.door_heat_share_weight.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.door_heat_share_max_reduction.label"), "door_heat_share_max_reduction", d.door_heat_share_max_reduction ?? "", {
          min: 0, max: 0.8, step: 0.05, cast: "float",
          desc: this._t("cfg.door_heat_share_max_reduction.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.door_heat_share.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('boost')}" data-section-id="boost">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.boost.title")}</div>
        </div>
        ${this._cfgNumberRow(this._t("cfg.boost_default_temp.label"), "boost_default_temp", d.boost_default_temp ?? "", {
          min: 15, max: 32, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.boost_default_temp.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.boost_default_minutes.label"), "boost_default_minutes", d.boost_default_minutes ?? "", {
          min: 1, max: 240, step: 1, unit: "min", cast: "float",
          desc: this._t("cfg.boost_default_minutes.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.boost.footer", { service: `<span style="font-family:'DM Mono',monospace">heat_manager.boost_start</span>` })}</div>
      </div>

      <div class="${this._cfgSectionClass('temp_limits')}" data-section-id="temp_limits">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.temp_limits.title")}</div>
        </div>
        ${this._cfgNumberRow(this._t("cfg.min_room_temp.label"), "min_room_temp", d.min_room_temp ?? "", {
          min: 5, max: 22, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.min_room_temp.desc"),
        })}
        ${this._awayTempRowHTML(d.min_room_temp)}
        <div class="section-box-footer">${this._t("cfg.sec.temp_limits.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('window')}" data-section-id="window">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.window.title")}</div>
        </div>
        ${this._cfgNumberRow(this._t("cfg.window_delay_default_min.label"), "window_delay_default_min", d.window_delay_default_min ?? "", {
          min: 0, max: 60, step: 1, unit: "min", cast: "int",
          desc: this._t("cfg.window_delay_default_min.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.window_off_temp.label"), "window_off_temp", d.window_off_temp ?? "", {
          min: 5, max: 20, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.window_off_temp.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.window_warning_min.label"), "window_warning_min", d.window_warning_min ?? "", {
          min: 5, max: 180, step: 5, unit: "min", cast: "int",
          desc: this._t("cfg.window_warning_min.desc"),
        })}
        ${this._cfgToggleRow(this._t("cfg.notify_windows.label"), "notify_windows", !!d.notify_windows, this._t("cfg.notify_windows.desc"))}
        ${this._cfgToggleRow(this._t("cfg.notify_window_warning_30.label"), "notify_window_warning_30", !!d.notify_window_warning_30, this._t("cfg.notify_window_warning_30.desc"))}
        <div class="section-box-footer">${this._t("cfg.sec.window.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('night_setback')}" data-section-id="night_setback">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.night_setback.title")}</div>
          <div class="section-box-badge" data-badge-field="night_setback_enabled" style="background:${d.night_setback_enabled ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)"};color:${d.night_setback_enabled ? "#818cf8" : "var(--sub)"}">
            ${this._cfgStatusDot(!!d.night_setback_enabled)}${this._t(d.night_setback_enabled ? "common.active" : "common.inactive")}
          </div>
        </div>
        ${this._cfgToggleRow(this._t("cfg.night_setback_enabled.label"), "night_setback_enabled", !!d.night_setback_enabled)}
        ${this._cfgNumberRow(this._t("cfg.night_setback_temp.label"), "night_setback_temp", d.night_setback_temp ?? "", {
          min: 0.5, max: 5.0, step: 0.5, unit: "°C", cast: "float",
          desc: this._t("cfg.night_setback_temp.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.night_start_hour.label"), "night_start_hour", d.night_start_hour ?? "", {
          min: 18, max: 23, step: 1, unit: "h", cast: "int",
          desc: this._t("cfg.night_start_hour.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.night_end_hour.label"), "night_end_hour", d.night_end_hour ?? "", {
          min: 4, max: 10, step: 1, unit: "h", cast: "int",
          desc: this._t("cfg.night_end_hour.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.night_setback.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('grace')}" data-section-id="grace">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.grace.title")}</div>
        </div>
        ${this._cfgNumberRow(this._t("cfg.grace_day_min.label"), "grace_day_min", d.grace_day_min ?? "", {
          min: 5, max: 120, step: 5, unit: "min", cast: "int",
          desc: this._t("cfg.grace_day_min.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.grace_night_min.label"), "grace_night_min", d.grace_night_min ?? "", {
          min: 5, max: 60, step: 5, unit: "min", cast: "int",
          desc: this._t("cfg.grace_night_min.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.grace.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('auto_off')}" data-section-id="auto_off">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.auto_off.title")}</div>
        </div>
        ${this._cfgNumberRow(this._t("cfg.auto_off_temp_threshold.label"), "auto_off_temp_threshold", d.auto_off_temp_threshold ?? "", {
          min: 10, max: 30, step: 1, unit: "°C", cast: "float",
          desc: this._t("cfg.auto_off_temp_threshold.desc"),
        })}
        ${this._cfgNumberRow(this._t("cfg.auto_off_temp_days.label"), "auto_off_temp_days", d.auto_off_temp_days ?? "", {
          min: 1, max: 14, step: 1, unit: this._t("cfg.unit_days"), cast: "int",
          desc: this._t("cfg.auto_off_temp_days.desc"),
        })}
        <div class="section-box-footer">${this._t("cfg.sec.auto_off.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('notifications')}" data-section-id="notifications">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.notifications.title")}</div>
        </div>
        <div style="display:grid;grid-template-columns:1fr${d.house_voice_enabled ? ' 1fr' : ''};gap:0">

          <!-- Left: push notifications -->
          <div style="padding:14px 16px 16px;${d.house_voice_enabled ? 'border-right:1px solid var(--div)' : ''}">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
              <div style="width:30px;height:30px;background:linear-gradient(135deg,var(--accent),var(--accent2));border-radius:8px;display:flex;align-items:center;justify-content:center;font-size:15px;flex-shrink:0">${iconHTML("📱")}</div>
              <div>
                <div style="font-size:13px;font-weight:600;color:var(--text)">${this._t("cfg.push.title")}</div>
                <div style="font-size:11px;color:var(--sub);margin-top:1px">${d.notify_service ? `<span style="color:#10b981">${iconHTML("●")} ${this._t("common.configured")}</span>` : `<span style="color:var(--sub)">${iconHTML("●")} ${this._t("common.not_set")}</span>`}</div>
              </div>
            </div>
            <div style="font-size:11px;color:var(--sub);line-height:1.6;margin-bottom:12px">
              ${this._t("cfg.push.desc")}
            </div>
            <div style="display:flex;align-items:center;gap:6px">
              <input class="cfg-edit-input" id="cfg-notify-input" style="flex:1;min-width:0"
                placeholder="notify.mobile_app_my_phone"
                value="${this._esc(d.notify_service ?? '')}">
              <button class="cfg-save-btn" data-action="save-notify">${this._t("common.save")}</button>
              <span class="cfg-save-ok" id="cfg-notify-ok">${iconHTML("✔")}</span>
            </div>
            <div style="margin-top:4px">
              ${this._cfgToggleRow(this._t("cfg.notify_presence.label"), "notify_presence", !!d.notify_presence, this._t("cfg.notify_presence.desc"))}
              ${this._cfgToggleRow(this._t("cfg.notify_preheat.label"), "notify_preheat", !!d.notify_preheat, this._t("cfg.notify_preheat.desc"))}
              ${this._cfgToggleRow(this._t("cfg.notify_mold_risk.label"), "notify_mold_risk", !!d.notify_mold_risk, this._t("cfg.notify_mold_risk.desc"))}
              ${this._cfgToggleRow(this._t("cfg.notify_issue_escalation.label"), "notify_issue_escalation", !!d.notify_issue_escalation, this._t("cfg.notify_issue_escalation.desc"))}
              ${this._cfgNumberRow(this._t("cfg.issue_escalation_minutes.label"), "issue_escalation_minutes", d.issue_escalation_minutes ?? "", {
                min: 10, max: 360, step: 10, unit: "min", cast: "int",
                desc: this._t("cfg.issue_escalation_minutes.desc"),
              })}
            </div>
          </div>

          <!-- Right: House Voice (only when enabled) -->
          ${d.house_voice_enabled ? `
          <div style="padding:14px 16px 16px">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
              <div style="width:30px;height:30px;background:linear-gradient(135deg,#14b8a6,#34d399);border-radius:8px;display:flex;align-items:center;justify-content:center;font-size:15px;flex-shrink:0">${iconHTML("🔊")}</div>
              <div>
                <div style="font-size:13px;font-weight:600;color:var(--text)">House Voice</div>
                <div style="font-size:11px;margin-top:1px"><span style="color:#14b8a6">${iconHTML("●")} ${this._t("common.active")}</span></div>
              </div>
            </div>
            <div style="font-size:11px;color:var(--sub);line-height:1.6;margin-bottom:12px">
              ${this._t("cfg.voice.desc")}
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px">
              <span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:20px;font-size:11px;font-weight:500;background:rgba(20,184,166,0.1);color:#14b8a6;border:1px solid rgba(20,184,166,0.2)">${iconHTML("⏸")} ${this._t("cfg.voice.pause")}</span>
              <span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:20px;font-size:11px;font-weight:500;background:rgba(20,184,166,0.1);color:#14b8a6;border:1px solid rgba(20,184,166,0.2)">${iconHTML("⏹")} ${this._t("cfg.voice.off")}</span>
              <span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:20px;font-size:11px;font-weight:500;background:rgba(20,184,166,0.1);color:#14b8a6;border:1px solid rgba(20,184,166,0.2)">${iconHTML("☀")} ${this._t("cfg.voice.summer")}</span>
              <span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:20px;font-size:11px;font-weight:500;background:rgba(20,184,166,0.1);color:#14b8a6;border:1px solid rgba(20,184,166,0.2)">${iconHTML("❄")} ${this._t("cfg.voice.winter")}</span>
            </div>
          </div>` : ''}

        </div>
        <div class="section-box-footer">${this._t("cfg.sec.notifications.footer")}</div>
      </div>

      <div class="${this._cfgSectionClass('rooms_summary')}" data-section-id="rooms_summary">
        <div class="section-box-header collapsible" data-action="toggle-section">
          <div class="section-box-title">${this._t("cfg.sec.rooms_summary.title")}</div>
        </div>
        ${(this._data?.rooms ?? []).map(r => {
          // v0.9.0: read-only summary of the optional per-room engines —
          // configure these via the config-flow wizard (reconfigure flow),
          // not from this panel.
          const extras = [];
          if (r.calibration_entity) extras.push(`${iconHTML("🎚")} ${this._esc(this._t("cfg.rooms.calibration"))}`);
          if (r.sync_mode && r.sync_mode !== "disabled") extras.push(`${iconHTML("🔄")} ${this._esc(this._t("cfg.rooms.sync", { mode: this._syncModeLabel(r.sync_mode) }))}`);
          if (r.schedule_entity) extras.push(`${iconHTML("🗓")} ${this._esc(this._t("room_card.schedule"))}`);
          return `<div class="cfg-row">
            <span class="cfg-k">${this._esc(r.name)}</span>
            <span class="cfg-v" style="color:${this._stateColor(r.state ?? "normal")}">${this._esc(r.climate_entity ?? "–")}</span>
          </div>` + (extras.length ? `<div class="cfg-row" style="padding-top:0">
            <span class="cfg-k"></span>
            <span class="cfg-v" style="font-size:11px;font-weight:400;color:var(--sub)">${extras.join(" · ")}</span>
          </div>` : "");
        }).join("") || `<div class="empty">${this._t("cfg.rooms.none")}</div>`}
        <div class="section-box-footer">${this._t("cfg.sec.rooms_summary.footer")}</div>
      </div>
      </div>`;
  },
};
