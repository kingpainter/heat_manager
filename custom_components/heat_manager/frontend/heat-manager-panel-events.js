// Heat Manager — event wiring for heat-manager-panel.js.
//
// Attaches the click, change and keyboard handlers for the whole panel.
// Mixed into HeatManagerPanel.prototype by the panel module (Object.assign).
// Served by panel.py at /api/heat_manager-panel-events.js. It relies on panel
// methods such as this._t(), this._showToast() and this._load(), as the other
// tab mixins do.

export const eventsMethods = {
  _attachEvents() {
    const root = this.shadowRoot;
    root.querySelectorAll(".tab").forEach(btn => btn.addEventListener("click", () => {
      this._tab = btn.dataset.tab;
      // 2026-09-19 (all 14 sections should look the same when you land on
      // the page): the fold state used to be remembered indefinitely (see
      // v0.57.1) — handy so a save doesn't collapse the section you are in,
      // but it also meant a section opened long ago was open again every
      // time you came back, looking different from the rest. Now reset each
      // time the Settings tab is entered — all 14 start collapsed, while a
      // section you are editing stays open until you leave the tab.
      if (this._tab === "config") this._expandedConfigSections.clear();
      if (this._tab === "history" && !this._history) this._loadHistory().then(() => this._scheduleRender());
      else this._scheduleRender();
    }));
    root.querySelector("[data-action='refresh']")?.addEventListener("click", () => this._load(true));
    // 2026-09-16 ("Sæson"-kontrol): mirrors controller_state's own
    // set_controller_state service call, but season_mode has no equivalent
    // custom service — calling HA's built-in select.select_option directly
    // on the existing select.<entry>_season_mode entity (already tracked in
    // this._seasonEntityId for the read-only display above) does exactly
    // what select.py's own SeasonModeSelect.async_select_option does, with
    // no backend changes needed. Bound once here since the <select> element
    // itself persists across _patchControllerHero() polls (only its
    // .value is patched, never replaced).
    root.querySelector(".ctrl-season-select")?.addEventListener("change", async (e) => {
      const option = e.target.value;
      const seasonLabel = ["auto", "winter", "spring", "summer", "autumn"].includes(option) ? this._t(`season.${option}`) : option;
      if (!this._seasonEntityId) {
        this._showToast(this._t("toast.season_entity_missing"), "error");
        return;
      }
      try {
        await this._hass.callService("select", "select_option", { entity_id: this._seasonEntityId, option });
        if (this._data) this._data.season_mode = option;
        this._showToast(this._t("toast.season_set", { season: seasonLabel }), "success");
      } catch (err) {
        this._showToast(this._t("toast.season_failed"), "error");
      }
    });
    root.querySelector("[data-action='on']"    )?.addEventListener("click", (e) =>
      this._armedClick(e.currentTarget, () => this._t("ctrl.btn_on_confirm"), () => this._setController("on")));
    root.querySelector("[data-action='away']"  )?.addEventListener("click", (e) =>
      this._armedClick(e.currentTarget, () => this._t("ctrl.btn_away_confirm"), () => this._setAway(true)));
    // 2026-09-07 audit fix (UI/UX-5): "Sluk hele huset" had no confirmation
    // at all — one misclick turned off heating for every room. Click-to-arm
    // instead of a blocking native confirm(), consistent with the rest of
    // this panel's non-blocking UI (toasts, inline patches).
    root.querySelector("[data-action='off']"   )?.addEventListener("click", (e) =>
      this._armedClick(e.currentTarget, () => this._t("ctrl.btn_off_confirm"), () => this._setController("off")));
    root.querySelector("[data-action='resume']")?.addEventListener("click", () => this._resume());
    root.querySelector("[data-action='pause']" )?.addEventListener("click", () => {
      const min = parseInt(root.querySelector("#pause-dur")?.value ?? "120", 10);
      this._pause(min);
    });

    // B18 Fase 3: the old global group_offset slider is gone — per-room
    // offset sliders + group toggles are wired in _attachRoomDetailEvents(),
    // called both here and from _patchRoomsTab() since that rebuilds the
    // rows' innerHTML on every poll.

    // Boost button active-state + countdown syncing now lives in
    // _patchControllerHero(), called on every refresh via _patchAll() —
    // see that method for why the old one-time sync here was insufficient.

    // D) Boost button. Starting boost asks for a duration (v0.74.6: 1, 1.5 or
    // 2 hours) instead of using the global default. Stopping is one press.
    root.querySelector("[data-action='boost']")?.addEventListener("click", async () => {
      const btn = root.querySelector("#ctrl-btn-boost");
      if (!btn) return;
      if (btn.classList.contains("active")) {
        await this._boostCall(btn, null);
      } else {
        this._pickBoostDuration(btn);
      }
    });
    // v0.60.0: the smart status line's clicks are delegated from the root
    // listener in connectedCallback() (bound once) — not here, since this
    // method runs on every full render and shadowRoot is never recreated.

    // Manual TRV control toggle — persisted server-side since 2026-09-13
    // (was a plain JS field, reset on every page reload).
    root.querySelector("[data-action='toggle-manual-control']")?.addEventListener("click", async () => {
      const newVal = !this._manualControlEnabled;
      this._manualControlEnabled = newVal;      // optimistic — reflect immediately
      this._scheduleRender();
      try {
        await this._hass.callWS({
          type: "heat_manager/update_config",
          manual_trv_control: newVal,
        });
        if (this._data?.config) this._data.config.manual_trv_control = newVal;
      } catch (e) {
        this._manualControlEnabled = !newVal;   // revert — save failed
        this._scheduleRender();
        this._showToast(this._t("toast.save_manual_trv_failed"), "error");
        console.error("Heat Manager: save manual_trv_control failed", e);
      }
    });

    // Manual-control slider/send/reset + B18 Fase 3 grouping controls — see
    // _attachRoomDetailEvents(): extracted so _patchRoomsTab() can re-wire
    // them too, since it rebuilds .rooms-detail-container's innerHTML on
    // every poll (losing whatever listeners were attached here otherwise).
    this._attachRoomDetailEvents();

    // Punkt 5 (2026-09-14) — sammenklappelige sektioner i Konfiguration-
    // fanen. 2026-09-19 fix: state is now ALSO tracked in
    // this._expandedConfigSections (keyed by each section's stable
    // data-section-id), not just the DOM's .collapsed class — a full
    // rebuild of _configTabHTML() (which every field save triggers, via
    // _scheduleRender()) used to hardcode every section back to collapsed,
    // snapping shut whatever the user had just opened right as they
    // clicked a toggle inside it. See heat-manager-panel.css for the matching collapse rule.
    root.querySelectorAll(".section-box-header.collapsible").forEach((header) => {
      header.addEventListener("click", () => {
        const box = header.closest(".section-box");
        if (!box) return;
        const isNowCollapsed = box.classList.toggle("collapsed");
        const sectionId = box.dataset.sectionId;
        if (sectionId) {
          if (isNowCollapsed) this._expandedConfigSections.delete(sectionId);
          else this._expandedConfigSections.add(sectionId);
        }
      });
    });

    // G) History manual refresh
    root.querySelector("[data-action='refresh-history']")?.addEventListener("click", async () => {
      this._history = null;
      this._historyFetchedAt = null;
      await this._loadHistory();
      this._patchHistoryTab();
    });

    // v0.3.9: event-type filter chips (Historik tab). Delegated on the wrapper
    // so the listener survives _patchHistoryTab() rebuilding the chip buttons.
    root.querySelector("#hist-filter-row")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest(".hist-filter-chip");
      if (!btn) return;
      this._historyFilter = btn.dataset.filter;
      this._patchHistoryTab();
    });

    // ── Config tab inline save ────────────────────────────────────────────
    root.querySelector("[data-action='save-alarm']")?.addEventListener("click", async () => {
      const input = root.querySelector("#cfg-alarm-input");
      const ok    = root.querySelector("#cfg-alarm-ok");
      const btn   = root.querySelector("[data-action='save-alarm']");
      if (!input) return;
      btn.disabled = true;
      try {
        const res = await this._hass.callWS({
          type: "heat_manager/update_config",
          alarm_panel: input.value.trim(),
        });
        if (res?.updated !== false) {
          if (this._data?.config) this._data.config.alarm_panel = input.value.trim();
          ok.classList.add("visible");
          setTimeout(() => ok.classList.remove("visible"), 2500);
        }
      } catch(e) {
        this._showToast(this._t("toast.save_alarm_failed"), "error"); // v0.3.9
        console.error("Heat Manager: save alarm failed", e);
      }
      btn.disabled = false;
    });

    root.querySelectorAll("[data-action='toggle-alarm-state']").forEach((chip) => {
      chip.addEventListener("click", async () => {
        const chips = [...root.querySelectorAll("[data-action='toggle-alarm-state']")];
        chip.classList.toggle("active");
        const states = chips.filter(c => c.classList.contains("active")).map(c => c.dataset.state);
        chips.forEach(c => { c.disabled = true; });
        try {
          await this._hass.callWS({ type: "heat_manager/update_config", alarm_away_states: states });
          if (this._data?.config) this._data.config.alarm_away_states = states;
          chip.setAttribute("aria-pressed", String(chip.classList.contains("active")));
          const footer = chip.closest("[data-section-id='alarm']")?.querySelector(".section-box-footer");
          if (footer) footer.innerHTML = this._alarmFooterText(states);
        } catch (e) {
          chip.classList.toggle("active"); // revert
          this._showToast(this._t("toast.save_alarm_states_failed"), "error");
          console.error("Heat Manager: save alarm states failed", e);
        }
        chips.forEach(c => { c.disabled = false; });
      });
    });

    root.querySelector("[data-action='save-notify']")?.addEventListener("click", async () => {
      const input = root.querySelector("#cfg-notify-input");
      const ok    = root.querySelector("#cfg-notify-ok");
      const btn   = root.querySelector("[data-action='save-notify']");
      if (!input) return;
      btn.disabled = true;
      try {
        const res = await this._hass.callWS({
          type: "heat_manager/update_config",
          notify_service: input.value.trim(),
        });
        if (res?.updated !== false) {
          if (this._data?.config) this._data.config.notify_service = input.value.trim();
          ok.classList.add("visible");
          setTimeout(() => ok.classList.remove("visible"), 2500);
        }
      } catch(e) {
        this._showToast(this._t("toast.save_notify_failed"), "error"); // v0.3.9
        console.error("Heat Manager: save notify failed", e);
      }
      btn.disabled = false;
    });

    // ── Config tab: "Indstillinger" generic field save (Fase 2, del 1, 2026-09-13) ──
    // One handler for every numeric field the settings sections above add
    // (PID, Boost, Vindue, Nat-sætpunkt, Grace, Auto-off), instead of a
    // hand-written save-* handler per field like save-alarm/save-notify
    // above — see _cfgNumberRow()/_cfgToggleRow() and websocket.py's
    // matching _NUMERIC_CONFIG_FIELDS/_BOOL_CONFIG_FIELD_DEFAULTS tables.
    root.querySelectorAll("[data-action='save-netatmo-away']").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const entityId = btn.dataset.entity;
        const input = root.querySelector("#cfg-netatmo-away-input");
        const ok    = root.querySelector("#cfg-netatmo-away-ok");
        const value = parseFloat(input?.value ?? "");
        if (!entityId || Number.isNaN(value)) {
          this._showToast(this._t("common.invalid_value"), "error");
          return;
        }
        btn.disabled = true;
        try {
          await this._hass.callService("number", "set_value", { entity_id: entityId, value });
          if (this._data?.netatmo_away_temp) this._data.netatmo_away_temp.value = value;
          ok?.classList.add("visible");
          setTimeout(() => ok?.classList.remove("visible"), 2500);
        } catch (e) {
          this._showToast(this._t("toast.save_away_failed"), "error");
          console.error("Heat Manager: set Netatmo away temperature failed", e);
        }
        btn.disabled = false;
      });
    });

    root.querySelectorAll("[data-action='save-field']").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const field = btn.dataset.field;
        const cast  = btn.dataset.cast || "float";
        const input = root.querySelector(`#cfg-${field}-input`);
        const ok    = root.querySelector(`#cfg-${field}-ok`);
        if (!input) return;
        const raw   = cast === "int" ? parseInt(input.value, 10) : parseFloat(input.value);
        if (Number.isNaN(raw)) {
          this._showToast(this._t("common.invalid_value"), "error");
          return;
        }
        btn.disabled = true;
        try {
          const res = await this._hass.callWS({
            type: "heat_manager/update_config",
            [field]: raw,
          });
          if (res?.updated !== false) {
            if (this._data?.config) this._data.config[field] = raw;
            ok?.classList.add("visible");
            setTimeout(() => ok?.classList.remove("visible"), 2500);
          }
        } catch (e) {
          this._showToast(this._t("toast.save_field_failed", { field }), "error");
          console.error(`Heat Manager: save ${field} failed`, e);
        }
        btn.disabled = false;
      });
    });

    // Generic boolean toggle save — mirrors toggle-manual-control above
    // (optimistic update, revert + toast on failure), for every bool field
    // added by _cfgToggleRow() (PID enabled, night setback enabled, window/
    // presence/preheat notify toggles).
    // 2026-09-19 (fold-tilstand-fix, endelig version): this used to call
    // _scheduleRender() on both the optimistic update AND any revert —
    // regenerating the WHOLE Konfiguration tab from scratch every single
    // toggle. Even with the per-section fold-state Set (v0.57.1) and the
    // per-tab-entry reset (v0.58.1), a full rebuild is simply the wrong
    // tool for "one boolean changed": it's the root cause of every
    // collapse/expand confusion this evening, since ANY full render
    // reapplies the ENTIRE section list from the template literal. Fixed
    // properly this time by never touching the DOM tree at all beyond the
    // one button and its section's own badge (via the new data-badge-field
    // attribute on the five Aktiv/Inaktiv-badged sections) — the section's
    // open/closed state literally cannot change, because nothing about the
    // section's own DOM node is ever replaced.
    root.querySelectorAll("[data-action='toggle-field']").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const field   = btn.dataset.field;
        const current = !!(this._data?.config?.[field] ?? false);
        const newVal  = !current;

        const applyVisual = (on) => {
          btn.textContent = this._t(on ? "common.turn_off" : "common.turn_on");
          btn.classList.toggle("active", on);
          const badge = btn.closest(".section-box")?.querySelector(
            `[data-badge-field="${field}"]`
          );
          if (badge) {
            badge.style.background = on ? "rgba(99,102,241,0.15)" : "rgba(71,85,105,0.15)";
            badge.style.color = on ? "#818cf8" : "var(--sub)";
            badge.innerHTML = `${this._cfgStatusDot(on)}${this._t(on ? "common.active" : "common.inactive")}`;
          }
        };

        if (this._data?.config) this._data.config[field] = newVal; // optimistic
        applyVisual(newVal);
        try {
          await this._hass.callWS({
            type: "heat_manager/update_config",
            [field]: newVal,
          });
        } catch (e) {
          if (this._data?.config) this._data.config[field] = current; // revert
          applyVisual(current);
          this._showToast(this._t("toast.save_field_failed", { field }), "error");
          console.error(`Heat Manager: save ${field} failed`, e);
        }
      });
    });
  },
};
