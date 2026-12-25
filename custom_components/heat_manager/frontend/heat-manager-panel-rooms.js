import { iconHTML, iconifyText } from "/api/heat_manager-icons.js";
// Heat Manager — rooms tab for heat-manager-panel.js.
//
// Room detail rows, the Netatmo block, expand/collapse state and room-card
// event wiring. Methods are mixed into HeatManagerPanel.prototype by the panel
// module (Object.assign). Served by panel.py at /api/heat_manager-panel-rooms.js.
// They rely on panel methods such as this._t(), this._esc() and this._stateColor(),
// as the config tab does.

export const roomsTabMethods = {
  // Manual-control slider/send/reset (existing) + B18 Fase 3 per-room
  // offset slider / group-toggle button. Extracted from _attachEvents() so
  // _patchRoomsTab() can call it again after every poll-driven rebuild of
  // .rooms-detail-container (a full innerHTML replace, which drops
  // whatever listeners were attached to the previous row elements).
  _attachRoomDetailEvents() {
    const root = this.shadowRoot;

    // v0.67.1: collapse/expand a room card (click or Enter/Space on its head).
    root.querySelectorAll(".rd-head[data-action='toggle-room']").forEach(head => {
      const toggle = () => {
        const row = head.closest(".room-detail-row");
        this._setRoomExpanded(row, !row.classList.contains("expanded"));
        this._saveExpandedRooms();
        this._updateFoldAllButton();
      };
      head.addEventListener("click", toggle);
      head.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
      });
    });
    // The fold-all button lives outside the rebuilt container: wire it once.
    const foldAll = root.querySelector("#rooms-fold-all");
    if (foldAll && !foldAll.dataset.wired) {
      foldAll.dataset.wired = "1";
      foldAll.addEventListener("click", () => {
        const expand = foldAll.dataset.mode !== "collapse";
        root.querySelectorAll(".room-detail-row").forEach(row => this._setRoomExpanded(row, expand));
        this._saveExpandedRooms();
        this._updateFoldAllButton();
      });
    }
    this._updateFoldAllButton();

    // Manual-control: slider live update + gradient fill
    root.querySelectorAll(".room-manual-slider").forEach(slider => {
      const updateSlider = () => {
        const min = parseFloat(slider.min), max = parseFloat(slider.max);
        const val = parseFloat(slider.value);
        const pct = ((val - min) / (max - min) * 100).toFixed(1) + "%";
        slider.style.setProperty("--pct", pct);
        const row  = slider.closest(".room-manual-row");
        const valEl = row?.querySelector(".room-manual-val");
        if (valEl) valEl.textContent = val + "°C";
      };
      updateSlider();
      slider.addEventListener("input", updateSlider);
      // 2026-09-07 audit fix (4.3): _patchRoomsTab() used to unconditionally
      // rebuild the whole tab via innerHTML on every poll, which could rip
      // this slider out from under the user's finger mid-drag. Track drag
      // state so the poll-driven rebuild can defer itself until release.
      slider.addEventListener("pointerdown", () => { this._roomsTabDragging = true; });
      slider.addEventListener("pointerup",   () => { this._roomsTabDragging = false; });
      slider.addEventListener("change",      () => { this._roomsTabDragging = false; });
    });

    // Manual-control: send button — set_room_temp WS
    root.querySelectorAll(".room-manual-send").forEach(btn => {
      btn.addEventListener("click", async () => {
        const roomName = btn.dataset.room;
        const row      = btn.closest(".room-manual");
        const slider   = row?.querySelector(".room-manual-slider");
        const durSel   = row?.querySelector(".room-manual-dur");
        if (!slider || !roomName) return;
        const temp     = parseFloat(slider.value);
        const duration = parseInt(durSel?.value ?? "60", 10);
        btn.classList.add("sending");
        try {
          await this._hass.callWS({
            type: "heat_manager/set_room_temp",
            room_name: roomName,
            temperature: temp,
            duration_min: duration,
          });
          btn.innerHTML = iconHTML("✓") + " " + this._esc(this._t("rooms.sent"));
          setTimeout(() => { btn.textContent = this._t("rooms.set"); btn.classList.remove("sending"); }, 2000);
        } catch (e) {
          btn.innerHTML = iconHTML("✗") + " " + this._esc(this._t("rooms.error"));
          setTimeout(() => { btn.textContent = this._t("rooms.set"); btn.classList.remove("sending"); }, 2000);
          this._showToast(this._t("rooms.set_failed", { room: roomName }), "error"); // v0.3.9
          console.error("[HeatManager] set_room_temp failed:", e);
        }
      });
    });

    // Manual-control: reset button — restore to schedule
    root.querySelectorAll(".room-manual-reset").forEach(btn => {
      btn.addEventListener("click", async () => {
        const roomName = btn.dataset.room;
        if (!roomName) return;
        btn.innerHTML = iconHTML("↺") + " ...";
        try {
          await this._hass.callWS({
            type: "heat_manager/set_room_temp",
            room_name: roomName,
            temperature: null,   // null = restore schedule
            duration_min: 0,
          });
          btn.innerHTML = iconHTML("↺") + " " + this._esc(this._t("ctrl.ok"));
        } catch (e) {
          btn.innerHTML = iconHTML("↺") + " " + this._esc(this._t("rooms.error"));
          this._showToast(this._t("rooms.reset_failed", { room: roomName }), "error"); // v0.3.9
          console.error("[HeatManager] reset_room_temp failed:", e);
        }
        setTimeout(() => { btn.innerHTML = iconHTML("↺") + " " + this._esc(this._t("rooms.back_to_auto")); }, 1500);
      });
    });

    // 2026-09-07 audit fix (1.3): heat_manager.force_room_on existed as a
    // service since presence_engine.py's earliest version but had no UI
    // element calling it anywhere — advanced-users-only via Developer
    // Tools. Simple per-room button, same pattern as room-manual-reset.
    root.querySelectorAll(".room-manual-force").forEach(btn => {
      btn.addEventListener("click", async () => {
        const roomName = btn.dataset.room;
        if (!roomName) return;
        btn.innerHTML = iconHTML("⚡") + " ...";
        try {
          await this._hass.callService("heat_manager", "force_room_on", {
            room_name: roomName,
          });
          btn.innerHTML = iconHTML("⚡") + " " + this._esc(this._t("ctrl.ok"));
        } catch (e) {
          btn.innerHTML = iconHTML("⚡") + " " + this._esc(this._t("rooms.error"));
          this._showToast(this._t("rooms.force_failed", { room: roomName }), "error");
          console.error("[HeatManager] force_room_on failed:", e);
        }
        setTimeout(() => { btn.innerHTML = iconHTML("⚡") + " " + this._esc(this._t("rooms.force_on")); }, 1500);
      });
    });

    // 2026-09-11: global Target Temp — send the slider's value to every
    // controllable room (climate_entity set) via the same
    // heat_manager/set_room_temp WS command the per-room "Send ↗" button
    // uses, one room at a time (sequential await, not Promise.all — see
    // _globalManualHTML()'s comment on why). Distinct #global-manual-send
    // id, not the generic .room-manual-send class-based handler above (that
    // one no-ops here since this button has no data-room).
    const globalSendBtn = root.querySelector("#global-manual-send");
    if (globalSendBtn) {
      globalSendBtn.addEventListener("click", async () => {
        const slider = root.querySelector(".global-manual-slider");
        const durSel = root.querySelector(".global-manual-dur");
        if (!slider) return;
        const temp = parseFloat(slider.value);
        const duration = parseInt(durSel?.value ?? "60", 10);
        const rooms = (this._data?.rooms ?? []).filter(r => r.climate_entity);
        if (!rooms.length) {
          this._showToast(this._t("rooms.no_valve_rooms"), "error");
          return;
        }
        globalSendBtn.classList.add("sending");
        globalSendBtn.textContent = this._t("rooms.sending", { done: 0, total: rooms.length });
        let ok = 0;
        const failed = [];
        for (const room of rooms) {
          try {
            await this._hass.callWS({
              type: "heat_manager/set_room_temp",
              room_name: room.name,
              temperature: temp,
              duration_min: duration,
            });
            ok++;
          } catch (e) {
            failed.push(room.name);
            console.error("[HeatManager] global set_room_temp failed for", room.name, e);
          }
          globalSendBtn.textContent = this._t("rooms.sending", { done: ok + failed.length, total: rooms.length });
        }
        globalSendBtn.classList.remove("sending");
        globalSendBtn.textContent = this._t("rooms.set_all");
        if (failed.length) {
          this._showToast(this._t("rooms.set_all_partial", { ok, total: rooms.length, temp, failed: failed.join(", ") }), "error");
        } else {
          this._showToast(this._t("rooms.set_all_ok", { ok, temp }), "success");
        }
      });
    }

    const globalResetBtn = root.querySelector("#global-manual-reset");
    if (globalResetBtn) {
      globalResetBtn.addEventListener("click", async () => {
        const rooms = (this._data?.rooms ?? []).filter(r => r.climate_entity);
        if (!rooms.length) return;
        globalResetBtn.classList.add("sending");
        globalResetBtn.innerHTML = iconHTML("↺") + " ...";
        let ok = 0;
        const failed = [];
        for (const room of rooms) {
          try {
            await this._hass.callWS({
              type: "heat_manager/set_room_temp",
              room_name: room.name,
              temperature: null,
              duration_min: 0,
            });
            ok++;
          } catch (e) {
            failed.push(room.name);
            console.error("[HeatManager] global reset_room_temp failed for", room.name, e);
          }
        }
        globalResetBtn.classList.remove("sending");
        globalResetBtn.innerHTML = iconHTML("↺") + " " + this._esc(this._t("rooms.all_back_to_auto"));
        if (failed.length) {
          this._showToast(this._t("rooms.reset_all_partial", { ok, total: rooms.length, failed: failed.join(", ") }), "error");
        } else {
          this._showToast(this._t("rooms.reset_all_ok", { ok }), "success");
        }
      });
    }

    // B18 Fase 3: per-room offset slider — live label while dragging,
    // number.set_value on release (same UX as the old global slider).
    root.querySelectorAll(".room-offset-slider").forEach(slider => {
      const updateLabel = () => {
        const val = parseFloat(slider.value);
        slider.style.setProperty("--pct", Math.max(0, Math.min(100, (val + 5) / 10 * 100)) + "%");
        const row   = slider.closest(".room-offset-row");
        const valEl = row?.querySelector(".room-offset-val");
        if (valEl) valEl.textContent = (val >= 0 ? "+" : "") + val.toFixed(1) + "°C";
      };
      updateLabel();
      slider.addEventListener("input", updateLabel);
      slider.addEventListener("pointerdown", () => { this._roomsTabDragging = true; });
      slider.addEventListener("pointerup",   () => { this._roomsTabDragging = false; });
      slider.addEventListener("change", async () => {
        this._roomsTabDragging = false; // safety net for keyboard-driven changes
        const roomName = slider.dataset.room;
        if (!roomName) return;
        const entityId = this._roomOffsetEntityId(roomName);
        if (!entityId) {
          this._showToast(this._t("rooms.offset_entity_missing", { room: roomName }), "error");
          return;
        }
        const val = parseFloat(slider.value);
        try {
          await this._hass.callService("number", "set_value", { entity_id: entityId, value: val });
          const room = (this._data?.rooms ?? []).find(r => r.name === roomName);
          if (room) room.offset = val;
        } catch (e) {
          this._showToast(this._t("rooms.offset_failed", { room: roomName }), "error");
          console.error("[HeatManager] set room offset failed:", e);
        }
      });
    });

    // B18 Fase 3: per-room group toggle — switch.turn_on/turn_off on the
    // room's RoomGroupToggleSwitch.
    root.querySelectorAll("[data-action='toggle-room-group']").forEach(btn => {
      btn.addEventListener("click", async () => {
        const roomName = btn.dataset.room;
        if (!roomName) return;
        const entityId = this._roomGroupToggleEntityId(roomName);
        if (!entityId) {
          this._showToast(this._t("rooms.group_entity_missing", { room: roomName }), "error");
          return;
        }
        const turningOn = !btn.classList.contains("active");
        btn.disabled = true;
        try {
          await this._hass.callService("switch", turningOn ? "turn_on" : "turn_off", {
            entity_id: entityId,
          });
          const room = (this._data?.rooms ?? []).find(r => r.name === roomName);
          if (room) room.group_enabled = turningOn;
          this._patchRoomsTab();
        } catch (e) {
          this._showToast(this._t("rooms.group_failed", { room: roomName }), "error");
          console.error("[HeatManager] toggle room group failed:", e);
        } finally {
          btn.disabled = false;
        }
      });
    });

    // Punkt 3 (2026-09-13): inline per-room Target temp / Away temp override
    // save — see roomCfgHTML in _roomDetailRowHTML() and ws_update_room_config()
    // in websocket.py. Same optimistic-checkmark pattern as the Indstillinger
    // tab's generic save-field handler (_attachEvents()), but scoped by
    // data-room + the button's own closest .cfg-edit-row instead of a
    // per-field id — this tab renders one such row per room, all at once, so
    // ids would collide across rooms the way _cfgNumberRow()'s don't need to.
    root.querySelectorAll("[data-action='save-room-cfg']").forEach((btn) => {
      btn.addEventListener("click", async () => {
        // v0.66.0: one "Gem" for both per-room fields (comfort + away temp),
        // sent in a single ws_update_room_config call.
        const roomName = btn.dataset.room;
        const box      = btn.closest(".room-cfg-edit");
        const ok       = box?.querySelector(".room-cfg-ok");
        if (!box || !roomName) return;
        const payload = {};
        for (const input of box.querySelectorAll(".room-cfg-input")) {
          if (input.value === "") continue;
          const val = parseFloat(input.value);
          if (Number.isNaN(val)) {
            this._showToast(this._t("common.invalid_value"), "error");
            return;
          }
          payload[input.dataset.field] = val;
        }
        if (!Object.keys(payload).length) return;
        btn.disabled = true;
        try {
          const res = await this._hass.callWS({
            type: "heat_manager/update_room_config",
            room_name: roomName,
            ...payload,
          });
          if (res?.updated !== false) {
            const room = (this._data?.rooms ?? []).find(r => r.name === roomName);
            if (room) Object.assign(room, payload);
            ok?.classList.add("visible");
            setTimeout(() => ok?.classList.remove("visible"), 2500);
          }
        } catch (e) {
          this._showToast(this._t("rooms.save_failed", { room: roomName }), "error");
          console.error("[HeatManager] save room config failed for", roomName, e);
        }
        btn.disabled = false;
      });
    });
  },

  _roomDetailRowHTML(room) {
    // v0.66.0: rebuilt into named sections (temperature / valve / indoor
    // climate / room settings / temporary change) with one distinct
    // name per value. The old layout showed "Target temp" three times with
    // three different meanings (live target, comfort setting, manual slider).
    // Rooms without a valve ("Sensors only") show measurements only.
    const state    = room.state ?? "normal";
    const color    = this._stateColor(state);
    const esc      = (v) => this._esc(v);
    const fmtT     = (v) => v != null ? `${Math.round(v * 10) / 10}°C` : "–";
    const hasTrv   = !!room.climate_entity;
    const roomName = esc(room.name);

    // ── Header ────────────────────────────────────────────────────────────
    const trvBadge = room.trv_type
      ? this._trvBadgeHTML(room.trv_type, room.netatmo_backend)
      : `<span class="rd-badge-sensor">${this._t("rd.sensors_only")}</span>`;
    const boostBadge = room.boost_active
      ? `<span style="font-size:9px;font-weight:700;padding:2px 6px;border-radius:4px;background:rgba(168,85,247,0.15);color:#c084fc;margin-left:4px">${iconHTML("⚡")} BOOST</span>`
      : "";
    const stateBadge = hasTrv
      ? `<span style="font-size:10px;font-weight:700;padding:2px 7px;border-radius:4px;background:${color}22;color:${color}">${this._stateLabel(state, room.override_source)}</span>`
      : "";
    const overrideInfo = this._overrideInfoText(room);
    const unavailableList = room.unavailable_entities ?? [];
    const unavailableHTML = unavailableList.length
      ? `<div class="rd-warn" title="${esc(unavailableList.join(", "))}">${iconifyText(this._t(unavailableList.length > 1 ? "rd.unavailable_many" : "rd.unavailable_one", { count: unavailableList.length, list: esc(unavailableList.join(", ")) }))}</div>`
      : "";

    // Small building blocks.
    const section = (title) => `<div class="rd-sec">${title}</div>`;
    const stat = (label, value, sub = "", desc = "") => `
      <div class="rd-stat">
        <div class="rd-stat-l">${label}${desc ? this._infoIcon(desc) : ""}</div>
        <div class="rd-stat-v">${value}</div>
        ${sub ? `<div class="rd-stat-s">${sub}</div>` : ""}
      </div>`;
    const row = (label, value, valueStyle = "", desc = "") => `
      <div class="rd-row">
        <span class="rd-row-l">${label}${desc ? this._infoIcon(desc) : ""}</span>
        <span class="rd-row-v" style="${valueStyle}">${value}</span>
      </div>`;

    // ── Temperatur ────────────────────────────────────────────────────────
    const roomTempDesc = this._t("rd.room_temp_desc");
    const targetDesc = this._t("rd.target_desc");
    const sentDesc = this._t("rd.sent_desc");
    const radiatorDesc = this._t("rd.radiator_desc");
    const setpt     = this._roomSetpoint(room);
    const trvTemp   = hasTrv ? this._climateTemp(room.climate_entity) : null;
    const comfortSub = room.comfort_temp != null ? this._t("rd.comfort_sub", { temp: Math.round(room.comfort_temp * 10) / 10 }) : "";
    const tempHTML = hasTrv
      ? `${section(this._t("rd.sec_temperature"))}
         <div class="rd-grid">
           ${stat(this._t("rd.in_room"), fmtT(room.current_temp), "", roomTempDesc)}
           ${stat(this._t("rd.target_now"), setpt ?? "–", comfortSub, targetDesc)}
           ${stat(this._t("rd.sent_to_valve"), fmtT(room.trv_setpoint), this._t(room.trv_setpoint != null ? "rd.pid_setpoint" : "rd.not_in_auto"), sentDesc)}
           ${stat(this._t("rd.at_radiator"), trvTemp ?? "–", this._t("rd.valve_reading"), radiatorDesc)}
         </div>`
      : `${section(this._t("rd.sec_temperature"))}
         <div class="rd-grid" style="max-width:220px">${stat(this._t("rd.in_room"), fmtT(room.current_temp), "", roomTempDesc)}</div>`;

    // ── Ventil ────────────────────────────────────────────────────────────
    let valveHTML = "";
    if (hasTrv) {
      const valve  = room.valve_position != null ? Math.round(room.valve_position) : null;
      const isHeat = valve != null && valve > 0;
      const valveBar = valve != null
        ? `<div class="rd-row">
             <span class="rd-row-l">${this._t("rd.opening")}</span>
             <div class="rd-bar"><div style="width:${valve}%;background:${isHeat ? "#f97316" : "#475569"}"></div></div>
             <span class="rd-row-v" style="min-width:42px;text-align:right;color:${isHeat ? "#f97316" : "var(--sub)"}">${valve}%${isHeat ? " " + iconHTML("🔥") : ""}</span>
           </div>`
        : "";
      const battery = room.battery_level != null ? Math.round(room.battery_level) : null;
      const batteryColor = battery == null ? "" : battery <= 15 ? "color:var(--red)" : battery <= 30 ? "color:var(--amber)" : "";
      const calib = room.calibration_offset != null
        ? `${room.calibration_offset >= 0 ? "+" : ""}${room.calibration_offset.toFixed(1)}°C`
        : null;
      valveHTML = `${section(this._t("rd.sec_valve"))}
        ${valveBar}
        ${room.pid_power != null ? row(this._t("rd.heat_demand"), `${Math.round(room.pid_power)}%`, "", this._t("rd.heat_demand_desc")) : ""}
        ${calib ? row(this._t("rd.calibration"), calib) : ""}
        ${battery != null ? row(this._t("rd.battery"), `${battery}%`, batteryColor) : ""}
        ${this._netatmoRowsHTML(room, row)}`;
    }

    // ── Indeklima ─────────────────────────────────────────────────────────
    const doors = (this._data?.doors ?? []).filter(d => d.room_a === room.name || d.room_b === room.name);
    const doorRows = doors.map(d => {
      const other = d.room_a === room.name ? d.room_b : d.room_a;
      const value = this._t(d.available === false ? "rd.door_unavailable" : (d.is_open ? "rd.open" : "rd.closed"));
      return row(this._t("rd.door_to", { room: esc(other) }), value, d.is_open ? "color:var(--amber)" : "");
    }).join("");
    const climateRows = [
      room.humidity != null ? row(this._t("rd.humidity"), `${Math.round(room.humidity * 10) / 10}%`) : "",
      room.co2 != null ? row(this._t("rd.co2"), `${Math.round(room.co2)} ppm`) : "",
      room.lux != null ? row(this._t("rd.light"), `${Math.round(room.lux)} lux`) : "",
      room.window_duration_today != null ? row(this._t("rd.window_today"), `${room.window_duration_today} min`) : "",
      doorRows,
      room.has_heated_doors ? row(this._t("rd.outer_door"), this._t(room.heated_door_open ? "rd.open" : "rd.closed"), room.heated_door_open ? "color:var(--amber)" : "") : "",
    ].join("");
    const climateHTML = climateRows.trim() ? `${section(this._t("rd.sec_climate"))}${climateRows}` : "";

    // ── Rummets indstillinger ─────────────────────────────────────────────
    // Inline editing of the room's comfort temperature (ws_update_room_config).
    // v0.67.0: the per-room "away temp" is gone — it was really the PID/setback
    // floor and is now the global "Laveste rumtemperatur" in Indstillinger.
    const comfortDesc = this._t("rd.comfort_desc");
    const settingsHTML = hasTrv ? `${section(this._t("rd.sec_settings"))}
         <div class="room-cfg-edit" data-room="${roomName}">
           <div class="rd-row">
             <span class="rd-row-l">${this._t("rd.comfort")}${this._infoIcon(comfortDesc)}</span>
             <input class="cfg-edit-input room-cfg-input" type="number" min="15" max="26" step="0.5"
               value="${esc(room.comfort_temp ?? "")}" data-field="comfort_temp">
             <span class="rd-unit">°C</span>
             <button class="cfg-save-btn" data-action="save-room-cfg" data-room="${roomName}">${this._t("common.save")}</button>
             <span class="cfg-save-ok room-cfg-ok">${iconHTML("✔")}</span>
           </div>
         </div>` : "";

    // ── Temporary change ──────────────────────────────────────────────────
    const manualHTML = (hasTrv && this._manualControlEnabled) ? `
      <div class="room-manual" data-room="${roomName}">
        <div class="rd-sec" style="margin-top:0">${this._t("rd.sec_temporary")}</div>
        <div class="room-manual-row">
          <span class="room-manual-lbl">${this._t("rd.temperature")}</span>
          <input class="room-manual-slider" type="range" min="10" max="28" step="0.5"
            value="${setpt ? parseFloat(setpt) : 20}"
            data-room="${roomName}">
          <span class="room-manual-val">${setpt ? parseFloat(setpt) : 20}°C</span>
        </div>
        <div class="room-manual-row" style="margin-top:6px">
          <span class="room-manual-lbl">${this._t("rd.duration")}</span>
          <select class="room-manual-dur" data-room="${roomName}">
            <option value="30">${this._t("ctrl.dur_30m")}</option>
            <option value="60" selected>${this._t("ctrl.dur_1h")}</option>
            <option value="120">${this._t("ctrl.dur_2h")}</option>
            <option value="0">${this._t("rd.until_further")}</option>
          </select>
          <button class="room-manual-send" data-room="${roomName}">${this._t("rooms.set")}</button>
        </div>
        <div class="room-manual-row" style="margin-top:6px">
          <span class="room-manual-lbl"></span>
          <button class="room-manual-reset" data-room="${roomName}"
            title="${this._t("rd.reset_title")}">${iconHTML("↺")} ${this._t("rooms.back_to_auto")}</button>
          <button class="room-manual-force" data-room="${roomName}"
            title="${this._t("rd.force_title")}">${iconHTML("⚡")} ${this._t("rooms.force_on")}</button>
        </div>
      </div>` : "";

    // B18 Fase 3: grouping controls — only rendered for rooms with 2+
    // physical TRVs (RoomOffsetNumber/RoomGroupToggleSwitch only exist for
    // those). group_enabled defaults true (matches coordinator.py's
    // room_group_enabled.get(name, True)).
    const trvCount     = room.trv_count ?? 1;
    const groupEnabled = room.group_enabled !== false;
    const roomOffset   = room.offset ?? 0;
    const groupingHTML = (hasTrv && trvCount > 1) ? `
      <div class="room-grouping" data-room="${roomName}">
        <div class="rd-sec" style="margin-top:0">${this._t("rd.sec_valve_group")}</div>
        <div class="room-group-row">
          <span class="room-group-lbl">${iconHTML("🔗")} ${this._t("rd.valves", { count: trvCount })}</span>
          <button class="toggle-btn room-group-toggle${groupEnabled ? " active" : ""}"
            data-action="toggle-room-group" data-room="${roomName}">
            ${this._t(groupEnabled ? "rd.grouped" : "rd.released")}
          </button>
        </div>
        <div class="room-offset-row" style="margin-top:8px">
          <span class="room-offset-label">${this._t("rd.offset")}</span>
          <input class="room-offset-slider" type="range" min="-5" max="5" step="0.5"
            value="${roomOffset}" data-room="${roomName}">
          <span class="room-offset-val" data-room="${roomName}">${(roomOffset >= 0 ? "+" : "") + roomOffset.toFixed(1)}°C</span>
        </div>
        ${!groupEnabled ? `<div style="font-size:10px;color:var(--sub);margin-top:6px;line-height:1.5">${this._t("rd.released_note")}</div>` : ""}
      </div>` : "";

    // ── Collapsed summary (v0.67.1) ───────────────────────────────────────
    // One line with what matters at a glance; everything else sits in the
    // .rd-body blocks that only show when the card is expanded.
    const summaryParts = [];
    if (room.current_temp != null) {
      summaryParts.push(hasTrv && setpt
        ? `<span><b>${fmtT(room.current_temp)}</b>&nbsp;${iconHTML("→")} ${this._t("rd.sum_target", { temp: setpt })}</span>`
        : `<b>${fmtT(room.current_temp)}</b>`);
    }
    if (hasTrv && room.valve_position != null) {
      const v = Math.round(room.valve_position);
      const vt = this._t("rd.sum_valve", { value: v });
      summaryParts.push(v > 0 ? `<span style="color:#f97316">${vt}</span>` : vt);
    }
    if (room.humidity != null) summaryParts.push(this._t("rd.sum_humidity", { value: Math.round(room.humidity) }));
    if (room.co2 != null) summaryParts.push(`CO₂ ${Math.round(room.co2)} ppm`);
    if (doors.some(d => d.is_open) || room.heated_door_open) {
      summaryParts.push(`<span style="color:var(--amber)">${this._t("rd.sum_door_open")}</span>`);
    }
    if (hasTrv && room.battery_level != null && room.battery_level <= 30) {
      summaryParts.push(`<span style="color:var(--amber)">${this._t("rd.sum_battery", { value: Math.round(room.battery_level) })}</span>`);
    }
    const expanded = this._expandedRooms.has(room.name);

    return `
      <div class="room-detail-row${expanded ? " expanded" : ""}" data-room="${roomName}" style="border-bottom:1px solid var(--div)">
        <div style="padding:12px 16px">
          <div class="rd-head" data-action="toggle-room" data-room="${roomName}"
            role="button" tabindex="0" aria-expanded="${expanded}"
            title="${this._t(expanded ? "rd.collapse" : "rd.show_details")}">
            <div style="display:flex;align-items:center;gap:6px;min-width:0">
              <span class="rd-chevron" aria-hidden="true">${iconHTML("›")}</span>
              <span style="font-size:14px;font-weight:600">${roomName}</span>
              ${trvBadge}
              ${boostBadge}
            </div>
            ${stateBadge}
          </div>
          <div class="rd-summary">${summaryParts.join('<span class="rd-dot">·</span>')}</div>
          ${overrideInfo ? `<div class="room-override-info">${iconifyText(esc(overrideInfo))}</div>` : ""}
          ${unavailableHTML}
          <div class="rd-body">
            ${tempHTML}
            ${valveHTML}
            ${climateHTML}
            ${settingsHTML}
          </div>
        </div>
        <div class="rd-body">
          ${manualHTML}
          ${groupingHTML}
        </div>
      </div>`;
  },

  _loadExpandedRooms() {
    try {
      const raw = sessionStorage.getItem("heat_manager_expanded_rooms");
      const list = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(list) ? list : []);
    } catch (_e) {
      return new Set();
    }
  },

  _saveExpandedRooms() {
    try {
      sessionStorage.setItem("heat_manager_expanded_rooms", JSON.stringify([...this._expandedRooms]));
    } catch (_e) { /* storage unavailable — state just isn't remembered */ }
  },

  // v0.67.1: expand/collapse without rebuilding — flip the class on the row.
  _setRoomExpanded(row, expanded) {
    const name = row?.dataset.room;
    if (!name) return;
    row.classList.toggle("expanded", expanded);
    const head = row.querySelector(".rd-head");
    head?.setAttribute("aria-expanded", String(expanded));
    head?.setAttribute("title", this._t(expanded ? "rd.collapse" : "rd.show_details"));
    if (expanded) this._expandedRooms.add(name); else this._expandedRooms.delete(name);
  },

  _updateFoldAllButton() {
    const btn = this.shadowRoot.querySelector("#rooms-fold-all");
    if (!btn) return;
    const rows = [...this.shadowRoot.querySelectorAll(".room-detail-row")];
    const allOpen = rows.length > 0 && rows.every(r => r.classList.contains("expanded"));
    btn.textContent = this._t(allOpen ? "rd.collapse_all" : "rd.expand_all");
    btn.dataset.mode = allOpen ? "collapse" : "expand";
  },

  // v0.66.0: Netatmo's own view of the room as plain translated rows — who
  // controls it ("Following schedule «Winter»", "Manual until 18:30"), whether it
  // is heating, and Netatmo's own setpoint with a written-out warning when
  // it differs from Heat Manager's target. Only for rooms with a Netatmo
  // cloud entity (all cloud_* fields are null otherwise).
  _netatmoRowsHTML(room, row) {
    const modeLabel = this._netatmoModeLabel(room);
    const sched = room.cloud_selected_schedule;
    const parts = [];
    const mode = room.cloud_setpoint_mode;
    if (mode === "schedule" || mode === "home") {
      parts.push(sched ? this._t("rd.follows_schedule_named", { schedule: this._esc(sched) }) : this._t("rd.follows_schedule"));
    } else if (modeLabel) {
      parts.push(this._esc(modeLabel.charAt(0).toUpperCase() + modeLabel.slice(1)));
    } else if (room.cloud_preset_mode) {
      parts.push(this._t("rd.preset", { preset: this._esc(room.cloud_preset_mode) }) + (sched ? ` («${this._esc(sched)}»)` : ""));
    } else if (sched) {
      parts.push(this._t("rd.schedule_named", { schedule: this._esc(sched) }));
    }
    const action = room.cloud_hvac_action;
    if (action) {
      parts.push(["heating", "idle", "off"].includes(action) ? this._t(`rd.hvac_${action}`) : this._esc(action));
    }
    let html = parts.length ? row("Netatmo", parts.join(" · "), "color:var(--text)") : "";
    if (room.cloud_temperature != null) {
      // Compare with what Heat Manager actually sent to the valve when known
      // (the PID setpoint can sit above the target on purpose); fall back to
      // the target otherwise. Comparing with the target alone flagged normal
      // PID operation as a mismatch.
      const cloud = Math.round(room.cloud_temperature * 10) / 10;
      const ref = room.trv_setpoint ?? room.target_temp;
      const diverges = ref != null && Math.abs(room.cloud_temperature - ref) >= 0.5;
      html += row(this._t("rd.netatmo_setpoint"), `${cloud}°C`, diverges ? "color:var(--amber)" : "",
        this._t("rd.netatmo_setpoint_desc"));
      if (diverges) {
        const refVal = Math.round(ref * 10) / 10;
        const key = room.trv_setpoint != null ? "rd.netatmo_diverge_sent" : "rd.netatmo_diverge_wants";
        html += `<div class="rd-note">${iconifyText(this._t(key, { cloud, ref: refVal }))}</div>`;
      }
    }
    return html;
  }
};
