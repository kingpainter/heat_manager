import { iconHTML, iconifyText } from "/api/heat_manager-icons.js";

// Heat Manager — smart line for heat-manager-panel.js.
//
// The status line under the header: messages, detail fold-out, event list,
// rotation and remote-action feedback. Mixed into HeatManagerPanel.prototype
// by the panel module (Object.assign). Served by panel.py at
// /api/heat_manager-panel-smart.js. They rely on panel methods such as this._t(),
// this._patchSmartLine() and this._issueText(), as the other tab mixins do.

export const smartLineMethods = {
  // Clicking the line folds out everything: manual rooms, warnings (with
  // "hide for 1 hour"), a plain-language "why" for every room, and the
  // latest events.

  _smartLineHTML() {
    return `
      <div id="smart-line" class="sl tone-ok">
        <div class="sl-main" data-sl="toggle" role="button" tabindex="0" aria-expanded="false" aria-live="polite"></div>
        <div class="sl-detail" hidden></div>
      </div>`;
  },

  // "1 t 22 min" / "22 min" / "under 1 min"
  _durText(ms) {
    const min = Math.max(0, Math.round(ms / 60000));
    if (min < 1) return this._t("dur.under_1m");
    const h = Math.floor(min / 60), m = min % 60;
    return h ? (m ? this._t("dur.h_m", { h, m }) : this._t("dur.h", { h })) : this._t("dur.m", { m });
  },

  _fmtTemp(v) {
    return v == null || isNaN(v) ? "–" : `${(Math.round(v * 10) / 10).toString().replace(".", this._t("common.decimal_sep"))}°`;
  },

  // Forecast for the room furthest from its target that is still heating:
  // learned heat-up rate (°C/h, CalibrationEngine) → "Living room reaches 21.5° around 19:40".
  _heatupForecast() {
    let best = null;
    for (const r of this._data?.rooms ?? []) {
      if (!r.climate_entity || r.state !== "normal") continue;
      const cur = r.current_temp, tgt = r.target_temp;
      if (cur == null || tgt == null || tgt - cur < 0.3) continue;
      const rate = r.heatup_rate_door_closed ?? r.heatup_rate_door_open;
      if (!rate || rate <= 0) continue;
      const etaMs = ((tgt - cur) / rate) * 3600000;
      if (etaMs > 12 * 3600000) continue;
      if (!best || etaMs > best.etaMs) best = { room: r, etaMs };
    }
    if (!best) return null;
    const at = new Date(Date.now() + best.etaMs);
    return this._t("sl.forecast", { room: best.room.name, temp: this._fmtTemp(best.room.target_temp), time: this._hhmm(at.toISOString()) });
  },

  // "Night setback in 3 h 40 min" / "Night setback until 07:00" (within 12 h).
  _nightSetbackText() {
    const cfg = this._data?.config ?? {};
    if (!cfg.night_setback_enabled) return null;
    const start = Number(cfg.night_start_hour), end = Number(cfg.night_end_hour);
    if (isNaN(start) || isNaN(end)) return null;
    const now = new Date();
    const h = now.getHours() + now.getMinutes() / 60;
    const inNight = start > end ? (h >= start || h < end) : (h >= start && h < end);
    if (inNight) return this._t("sl.night_until", { time: `${String(end).padStart(2, "0")}:00` });
    const next = new Date(now);
    next.setHours(start, 0, 0, 0);
    if (next <= now) next.setDate(next.getDate() + 1);
    const ms = next - now;
    return ms <= 12 * 3600000 ? this._t("sl.night_in", { duration: this._durText(ms) }) : null;
  },

  _roomStateWord(state) {
    return ["window_open", "away", "pre_heat"].includes(state) ? this._t(`state_word.${state}`) : state;
  },

  // Plain-language "why" for one room — short line + longer explanation.
  _roomWhy(room) {
    const st = room.state ?? "normal";
    const blocking = room.blocking_sources ?? [];
    const cur = room.current_temp, tgt = room.target_temp;
    const temps = `${this._fmtTemp(cur)} → ${this._fmtTemp(tgt)}`;
    const valve = room.valve_position != null ? Math.round(room.valve_position) : null;
    const facts = [];
    if (cur != null) facts.push(this._t("why.fact_room", { temp: this._fmtTemp(cur) }));
    if (tgt != null) facts.push(this._t("why.fact_target", { temp: this._fmtTemp(tgt) }));
    if (valve != null) facts.push(this._t("why.fact_valve", { value: valve }));
    if (room.pid_power != null) facts.push(this._t("why.fact_pid", { value: Math.round(room.pid_power) }));
    const facts_ = { facts: facts.join(" · ") };
    if (!room.climate_entity) {
      return { tone: "muted", short: this._t("why.sensors_short"), long: this._t("why.sensors_long") };
    }
    if (blocking.includes("controller_off")) {
      return { tone: "muted", short: this._t("why.off_short"), long: this._t("why.off_long", facts_) };
    }
    if (blocking.includes("controller_pause")) {
      return { tone: "muted", short: this._t("why.pause_short"), long: this._t("why.pause_long", facts_) };
    }
    if (st === "window_open") {
      return { tone: "warning", short: this._t("why.window_short"), long: this._t("why.window_long", facts_) };
    }
    if (st === "away") {
      return { tone: "muted", short: this._t("why.away_short"), long: this._t("why.away_long", facts_) };
    }
    if (st === "pre_heat") {
      return { tone: "info", short: this._t("why.preheat_short"), long: this._t("why.preheat_long", facts_) };
    }
    if (st === "override") {
      const src = (this._overrideSourceName(room.override_source) ?? this._t("why.manual_change")).toLowerCase();
      const until = this._hhmm(room.override_expires_at);
      return {
        tone: "manual",
        short: this._t("why.manual_short", { source: src, expiry: until ? this._t("override_info.until", { time: until }) : this._t("override_info.no_expiry") }),
        long: this._t("why.manual_long", {
          source: src,
          expiry: until ? this._t("why.manual_long_until", { time: until }) : this._t("why.manual_long_forever"),
          facts: facts_.facts,
        }),
      };
    }
    if (room.boost_active) {
      return { tone: "info", short: this._t("why.boost_short"), long: this._t("why.boost_long", facts_) };
    }
    if (cur != null && tgt != null && tgt - cur >= 0.3) {
      const rate = room.heatup_rate_door_closed ?? room.heatup_rate_door_open;
      const eta = rate > 0 ? this._t("why.eta", { time: this._hhmm(new Date(Date.now() + ((tgt - cur) / rate) * 3600000).toISOString()) }) : "";
      return { tone: "ok", short: this._t("why.heating_short", { temps, eta }), long: this._t("why.heating_long", facts_) };
    }
    if (cur != null && tgt != null && cur - tgt >= 0.5) {
      return { tone: "ok", short: this._t("why.above_short", { temps }), long: this._t("why.above_long", facts_) };
    }
    return { tone: "ok", short: this._t("why.on_target_short", { temp: this._fmtTemp(cur ?? tgt) }), long: this._t("why.on_target_long", facts_) };
  },

  // Acknowledgement of a remote press within the last 10 s, or null.
  _remoteAckMessage() {
    const age = this._remoteActionAgeMs();
    const rla = this._data?.remote_last_action;
    if (age == null || age >= 10000 || !rla) return null;
    const n = rla.rooms?.length ?? 0;
    const rooms = this._t("ack.rooms", { count: n });
    const d = rla.delta != null ? `${rla.delta > 0 ? "+" : "−"}${String(Math.abs(rla.delta)).replace(".", this._t("common.decimal_sep"))}°` : null;
    const title = ({
      temp_up:   () => this._t("ack.temp_sent", { delta: d ?? this._t("ack.up"), rooms }),
      temp_down: () => this._t("ack.temp_sent", { delta: d ?? this._t("ack.down"), rooms }),
      manual:    () => this._t("ack.manual", { rooms }),
      auto:      () => this._t("ack.auto", { rooms }),
      boost:     () => this._t("ack.boost", { rooms }),
      release:   () => this._t("ack.release", { rooms }),
    })[rla.action]?.() ?? this._t("ack.received");
    const subs = ["📡 " + this._t("ack.remote_at", { time: this._hhmm(rla.timestamp) })];
    const skipped = Object.entries(rla.skipped ?? {});
    if (skipped.length) {
      subs.push(this._t("ack.skipped", { rooms: skipped.map(([room, st]) => `${room} (${this._roomStateWord(st)})`).join(", ") }));
    }
    return { key: `ack:${rla.timestamp}`, tone: "ack", icon: "✓", title, subs, actions: [] };
  },

  // Every message that could be shown, most important first.
  _smartMessages() {
    const d = this._data ?? {};
    const rooms = d.rooms ?? [];
    const issues = this._activeIssues();
    const msgs = [];
    const issueSubs = (issue) => {
      const subs = [];
      if (issue.id?.startsWith("window_open")) {
        const lowered = rooms.filter(r => r.state === "window_open").map(r => r.name);
        if (lowered.length) subs.push(this._t("sl.window_lowered_in", { rooms: lowered.join(", ") }));
        else subs.push(this._t("sl.window_will_lower"));
      } else if (issue.id?.startsWith("mold_risk")) {
        subs.push(this._t("sl.mold_tip"));
      } else if (issue.id?.startsWith("heatup_anomaly")) {
        subs.push(this._t("sl.heatup_tip"));
      } else if (issue.id?.startsWith("cloud")) {
        subs.push(this._t("sl.cloud_tip"));
      } else if (issue.id?.startsWith("entities_unavailable")) {
        subs.push(this._t("sl.entities_tip"));
      }
      return subs;
    };

    for (const issue of issues.filter(i => i.severity === "critical")) {
      msgs.push({ key: `issue:${issue.id ?? issue.message}`, tone: "critical", icon: issue.icon ?? "!", title: this._issueText(issue), subs: issueSubs(issue), actions: [], pinned: true });
    }

    const ctrl = d.controller_state;
    if (ctrl === "off") {
      msgs.push({ key: "ctrl:off", tone: "off", icon: "⏻", title: this._t("sl.off_title"), subs: [this._t("sl.off_sub")], actions: [] });
    } else if (ctrl === "pause") {
      const left = d.pause_remaining ?? 0;
      msgs.push({ key: "ctrl:pause", tone: "pause", icon: "⏸", title: left ? this._t("sl.pause_title_left", { duration: this._durText(left * 60000) }) : this._t("sl.pause_title"), subs: [this._t("sl.pause_sub")], actions: [] });
    }

    for (const issue of issues.filter(i => i.severity === "warning" && !i.snoozed)) {
      msgs.push({ key: `issue:${issue.id ?? issue.message}`, tone: "warning", icon: issue.icon ?? "!", title: this._issueText(issue), subs: issueSubs(issue), actions: issue.id ? [{ act: "snooze", id: issue.id, label: "🔕 " + this._t("sl.hide_1h") }] : [] });
    }

    const manual = rooms.filter(r => r.state === "override");
    if (manual.length) {
      const controllable = rooms.filter(r => r.climate_entity).length || rooms.length;
      const exp = manual.map(r => r.override_expires_at ? Date.parse(r.override_expires_at) : NaN);
      const allExp = exp.every(t => !isNaN(t));
      const last = allExp ? Math.max(...exp) : NaN;
      const countTxt = manual.length >= controllable ? this._t("sl.manual_all") : this._t("sl.manual_some", { count: manual.length, total: controllable });
      const title = allExp ? this._t("sl.auto_in", { count: countTxt, duration: this._durText(last - Date.now()) }) : this._t("sl.no_expiry", { count: countTxt });
      const sources = [...new Set(manual.map(r => r.override_source))];
      const since = manual.map(r => r.override_since ? Date.parse(r.override_since) : NaN).filter(t => !isNaN(t));
      const firstSince = since.length ? Math.min(...since) : NaN;
      const srcTxt = sources.map(s => (this._overrideSourceName(s) ?? this._t("why.manual_change")).toLowerCase()).join(this._t("sl.and"));
      const subs = [manual.map(r => r.name).join(", "), !isNaN(firstSince)
        ? this._t("sl.set_via_at", { sources: srcTxt, time: this._hhmm(new Date(firstSince).toISOString()) })
        : this._t("sl.set_via", { sources: srcTxt })];
      let ring = null;
      if (allExp && !isNaN(firstSince) && last > firstSince) {
        ring = Math.min(1, Math.max(0, (last - Date.now()) / (last - firstSince)));
      }
      const actions = [];
      if (exp.some(t => !isNaN(t))) actions.push({ act: "extend", label: this._t("sl.plus_1h") });
      actions.push({ act: "release", label: this._t("sl.auto_now") });
      msgs.push({ key: "manual", tone: "manual", icon: this._overrideSourceIcon(sources.length === 1 ? sources[0] : null), title, subs, actions, ring });
    }

    const boostLeft = d.boost_remaining_minutes ?? 0;
    if (boostLeft > 0) {
      const total = Number(d.config?.boost_default_minutes) || 0;
      const boosted = rooms.filter(r => r.boost_active).map(r => r.name);
      msgs.push({ key: "boost", tone: "ack", icon: "⚡", title: this._t("sl.boost_left", { duration: this._durText(boostLeft * 60000) }), subs: boosted.length ? [boosted.join(", ")] : [], actions: [], ring: total > 0 ? Math.min(1, boostLeft / total) : null });
    }

    if (!msgs.length) {
      const heating = rooms.filter(r => r.climate_entity && r.valve_position != null && r.valve_position > 0).length;
      const subs = [];
      const fc = this._heatupForecast();
      if (fc) subs.push(`🕒 ${fc}`);
      const night = this._nightSetbackText();
      if (night) subs.push(`🌙 ${night}`);
      // Outdoor temp + weather moved here from the header sub-line (v0.60.1).
      // 6.0 m/s mirrors const.py's WIND_FAST_MS — keep in sync if that changes.
      const wx = [d.precipitation > 0 ? "🌧️ " + this._t("sl.rain") : null, d.wind_speed != null && d.wind_speed >= 6.0 ? "💨 " + this._t("sl.wind") : null].filter(Boolean);
      if (d.outdoor_temp != null) subs.push(`🌡 ${this._t("sl.outdoor", { temp: this._fmtTemp(d.outdoor_temp) })}${wx.length ? ` · ${wx.join(" · ")}` : ""}`);
      msgs.push({ key: "ok", tone: "ok", icon: "✓", title: heating ? this._t("sl.ok_heating", { count: heating }) : this._t("sl.ok_all_on_target"), subs, actions: [] });
    }
    return msgs;
  },

  _slRingSVG(fraction, tone) {
    const c = 119.38;
    const off = (c * (1 - fraction)).toFixed(1);
    return `<svg class="sl-ring" viewBox="0 0 44 44" aria-hidden="true">
      <circle cx="22" cy="22" r="19" fill="none" class="sl-ring-track" stroke-width="3"/>
      <circle cx="22" cy="22" r="19" fill="none" class="sl-ring-fill tone-${tone}" stroke-width="3" stroke-linecap="round"
        stroke-dasharray="${c}" stroke-dashoffset="${off}" transform="rotate(-90 22 22)"/>
    </svg>`;
  },

  _patchSmartLine() {
    const box = this.shadowRoot.querySelector("#smart-line");
    if (!box) return;
    const ack = this._remoteAckMessage();
    const msgs = this._smartMessages();
    const pinned = msgs.filter(m => m.pinned);
    const pool = ack ? [ack] : (pinned.length ? pinned : msgs);
    const sig = pool.map(m => m.key).join("|");
    if (sig !== this._slSig) { this._slSig = sig; this._slIndex = 0; }
    if (this._slIndex >= pool.length) this._slIndex = 0;
    const m = pool[this._slIndex];

    // Attention: what needs checking, independent of what the rotation shows.
    // Snoozed items do not count. Info is shown in the badge but gives no edge.
    const live = this._activeIssues().filter(i => !i.snoozed);
    const attnCount = live.filter(i => i.severity !== "info").length;
    const infoCount = live.filter(i => i.severity === "info").length;
    const attnLevel = live.some(i => i.severity === "critical") ? "critical"
      : live.some(i => i.severity === "warning") ? "warning"
      : infoCount ? "info" : "";
    const badgeCount = attnCount || infoCount;
    box.className = `sl tone-${m.tone}${this._slOpen ? " open" : ""}${ack ? " ack" : ""}${attnLevel === "critical" || attnLevel === "warning" ? ` attn-${attnLevel}` : ""}`;
    const main = box.querySelector(".sl-main");
    main.setAttribute("aria-expanded", String(!!this._slOpen));
    const tile = `<div class="sl-tile">${m.ring != null ? this._slRingSVG(m.ring, m.tone) : ""}<span class="sl-icon">${iconHTML(m.icon)}</span></div>`;
    const subs = m.subs?.length ? `<div class="sl-sub">${m.subs.map(s => `<span>${iconifyText(this._esc(s))}</span>`).join("")}</div>` : "";
    const actions = (m.actions ?? []).map(a =>
      `<button class="sl-btn act-${a.act}" data-sl-act="${a.act}"${a.id ? ` data-sl-id="${this._esc(a.id)}"` : ""}>${this._esc(a.label)}</button>`).join("");
    const dots = pool.length > 1
      ? `<div class="sl-dots">${pool.map((_, i) => `<button class="sl-dot${i === this._slIndex ? " on" : ""}" data-sl-dot="${i}" aria-label="${this._t("sl.message_n_of", { n: i + 1, total: pool.length })}"></button>`).join("")}</div>`
      : "";
    main.innerHTML = `${tile}
      <div class="sl-body"><div class="sl-title">${this._esc(m.title)}</div>${subs}</div>
      ${actions ? `<div class="sl-actions">${actions}</div>` : ""}
      ${dots}
      <span class="sl-chev" aria-hidden="true">${badgeCount && !this._slOpen ? `<span class="sl-badge sev-${attnLevel}">${badgeCount}</span>` : ""}${iconHTML(this._slOpen ? "▴" : "▾")}</span>`;

    const detail = box.querySelector(".sl-detail");
    detail.hidden = !this._slOpen;
    if (this._slOpen) detail.innerHTML = this._smartDetailHTML();

    this._startSmartRotation(pool.length > 1 && !ack);
    if (ack) this._scheduleAckEnd();
  },

  _smartDetailHTML() {
    const d = this._data ?? {};
    const rooms = d.rooms ?? [];
    const sections = [];

    const manual = rooms.filter(r => r.state === "override");
    if (manual.length) {
      sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_control")}</div>${manual.map(r => {
        const since = this._hhmm(r.override_since), until = this._hhmm(r.override_expires_at);
        return `<div class="sl-row"><span class="sl-row-icon">${iconHTML(this._overrideSourceIcon(r.override_source))}</span>
          <span class="sl-row-text">${this._esc(r.name)} · ${this._esc((this._overrideSourceName(r.override_source) ?? this._t("why.manual_change")).toLowerCase())}</span>
          <span class="sl-row-meta">${since ? this._t("sl.since", { time: since }) : ""}${until ? this._t("sl.auto_at", { time: until }) : this._t("sl.no_expiry_short")}</span></div>`;
      }).join("")}</div>`);
    }

    const issues = this._activeIssues().filter(i => i.severity !== "info");
    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_warnings")}</div>${issues.length ? issues.map(i => `
      <div class="sl-row sev-${i.severity}${i.snoozed ? " snoozed" : ""}">
        <span class="sl-row-icon">${iconHTML(i.icon ?? "!")}</span>
        <span class="sl-row-text">${this._esc(this._issueText(i))}</span>
        ${i.snoozed
          ? `<span class="sl-row-meta">${this._t("sl.hidden_until", { time: this._hhmm(i.snoozed_until) ?? "" })}</span><button class="sl-btn small" data-sl-act="unsnooze" data-sl-id="${this._esc(i.id)}">${this._t("sl.show")}</button>`
          : (i.severity === "warning" && i.id ? `<button class="sl-btn small" data-sl-act="snooze" data-sl-id="${this._esc(i.id)}">${this._t("sl.hide_1h")}</button>` : "")}
      </div>`).join("") : `<div class="sl-empty">${iconifyText(this._t("sl.no_warnings"))}</div>`}</div>`);

    const infoItems = this._activeIssues().filter(i => i.severity === "info");
    if (infoItems.length) {
      sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_info")}</div>${infoItems.map(i => `
      <div class="sl-row sev-info">
        <span class="sl-row-icon">${iconHTML(i.icon ?? "i")}</span>
        <span class="sl-row-text">${this._esc(this._issueText(i))}</span>
      </div>`).join("")}</div>`);
    }

    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_why")} <span class="sl-sec-hint">${this._t("sl.click_details")}</span></div>${rooms.map(r => {
      const why = this._roomWhy(r);
      const open = this._slWhyOpen?.has(r.name);
      return `<div class="sl-why tone-${why.tone}${open ? " open" : ""}" data-sl-why="${this._esc(r.name)}" role="button" tabindex="0" aria-expanded="${open}">
        <div class="sl-why-head"><span class="sl-why-name">${this._esc(r.name)}</span><span class="sl-why-short">${iconifyText(this._esc(why.short))}</span></div>
        ${open ? `<div class="sl-why-long">${this._esc(why.long)}</div>` : ""}
      </div>`;
    }).join("")}</div>`);

    const events = (this._slEvents ?? []).slice(0, 5);
    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_latest")}</div>${events.length ? events.map(e => `
      <div class="sl-row"><span class="sl-row-meta sl-time">${this._esc(e.time ?? "")}</span><span class="sl-row-text">${this._esc(this._eventText(e))}</span></div>`).join("")
      : `<div class="sl-empty">${this._t(this._slEventsLoading ? "sl.fetching" : "sl.no_events")}</div>`}</div>`);

    return sections.join("");
  },

  async _loadSmartEvents() {
    if (this._slEventsLoading) return;
    if (this._slEventsAt && Date.now() - this._slEventsAt < 60000) return;
    this._slEventsLoading = true;
    try {
      const res = await this._hass.callWS({ type: "heat_manager/get_history", days: 1 });
      const events = (res?.events ?? []).slice();
      events.sort((a, b) => (Date.parse(b.timestamp) || 0) - (Date.parse(a.timestamp) || 0));
      this._slEvents = events;
      this._slEventsAt = Date.now();
    } catch (e) {
      this._slEvents = this._slEvents ?? [];
    } finally {
      this._slEventsLoading = false;
    }
    this._patchSmartLine();
  },

  _startSmartRotation(enabled) {
    if (!enabled) {
      clearInterval(this._slTimer);
      this._slTimer = null;
      return;
    }
    if (this._slTimer) return;
    this._slTimer = setInterval(() => {
      if (this._slHover || this._slOpen) return;
      this._slIndex = (this._slIndex ?? 0) + 1;
      this._patchSmartLine();
    }, 6000);
  },

  _scheduleAckEnd() {
    if (this._slAckTimer) return;
    const remaining = 10000 - (this._remoteActionAgeMs() ?? 10000) + 200;
    this._slAckTimer = setTimeout(() => {
      this._slAckTimer = null;
      this._patchSmartLine();
    }, Math.max(remaining, 200));
  },

  // Delegated clicks on the smart line — bound once in connectedCallback,
  // since the line's innerHTML is rebuilt on every patch.
  async _onSmartLineClick(e) {
    const actBtn = e.target.closest?.("[data-sl-act]");
    if (actBtn) {
      e.stopPropagation();
      const act = actBtn.dataset.slAct, id = actBtn.dataset.slId;
      try {
        if (act === "release") {
          await this._releaseOverrides();
          return;
        }
        if (act === "extend") {
          const res = await this._hass.callWS({ type: "heat_manager/extend_overrides", minutes: 60 });
          this._showToast(this._t(res?.rooms_extended?.length ? "toast.extended" : "toast.nothing_to_extend"), "success");
        } else if (act === "snooze" || act === "unsnooze") {
          await this._hass.callWS({ type: "heat_manager/snooze_issue", issue_id: id, minutes: act === "snooze" ? 60 : 0 });
          this._showToast(this._t(act === "snooze" ? "toast.snoozed" : "toast.unsnoozed"), "success");
        }
      } catch (err) {
        this._showToast(this._t("toast.try_again"), "error");
      }
      this._load();
      return;
    }
    const dot = e.target.closest?.("[data-sl-dot]");
    if (dot) {
      e.stopPropagation();
      this._slIndex = Number(dot.dataset.slDot) || 0;
      this._patchSmartLine();
      return;
    }
    const why = e.target.closest?.("[data-sl-why]");
    if (why) {
      this._slWhyOpen = this._slWhyOpen ?? new Set();
      const name = why.dataset.slWhy;
      if (this._slWhyOpen.has(name)) this._slWhyOpen.delete(name); else this._slWhyOpen.add(name);
      this._patchSmartLine();
      return;
    }
    if (e.target.closest?.("[data-sl='toggle']")) {
      this._slOpen = !this._slOpen;
      this._patchSmartLine();
      if (this._slOpen) this._loadSmartEvents();
    }
  },
};
