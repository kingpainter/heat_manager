import { iconHTML, iconifyText } from "/api/heat_manager-icons.js";
// Heat Manager — controller methods for heat-manager-panel.js.
//
// Controller ring and hero patching, boost start/stop, away mode and pause.
// Mixed into HeatManagerPanel.prototype by the panel module (Object.assign).
// Served by panel.py at /api/heat_manager-panel-controller.js.
// They rely on panel methods such as this._t(), this._showToast() and
// this._patchController(), as the other tab mixins do.

export const controllerMethods = {
  // A) Controller ring + title + badge patched in-place
  _patchControllerHero() {
    const root  = this.shadowRoot;
    const ctrl  = this._data?.controller_state ?? "unknown";
    const otemp = this._data?.outdoor_temp;
    const season = this._data?.season_mode ?? "auto";
    const r     = 38;
    const circ  = 2 * Math.PI * r;
    const fill  = ctrl === "on" ? circ : ctrl === "pause" ? circ * 0.5 : 0;
    const dashOffset = circ - fill;
    const ringColor  = ctrl === "on" ? "#f97316" : ctrl === "pause" ? "#eab308" : "#475569";

    const ringFill = root.querySelector(".ctrl-ring-fill");
    if (ringFill) {
      // UX1: style.* triggers CSS transitions; setAttribute does not
      ringFill.style.stroke = ringColor;
      ringFill.style.strokeDashoffset = String(dashOffset);
    }
    const ringIcon = root.querySelector(".ctrl-ring-icon");
    if (ringIcon) ringIcon.innerHTML = iconHTML(this._ctrlIcon(ctrl));

    const ctrlTitle = root.querySelector(".ctrl-title");
    if (ctrlTitle) { ctrlTitle.textContent = this._ctrlTitle(this._heroState(ctrl)); ctrlTitle.style.color = ringColor; }

    const ctrlSub = root.querySelector(".ctrl-sub");
    if (ctrlSub) ctrlSub.textContent = this._t("ctrl.rooms_configured", { count: (this._data?.rooms ?? []).length });

    // Meta chips
    // 2026-09-16 ("Sæson"-kontrol): switched from positional indexing
    // (querySelectorAll(".ctrl-meta-chip strong")[n]) to explicit
    // per-chip classes — the season chip is now a <select>, not a
    // <strong>, which would otherwise have silently shifted every
    // subsequent chip's index by one.
    const outdoorStrong = root.querySelector(".ctrl-chip-outdoor strong");
    if (outdoorStrong) outdoorStrong.textContent = otemp != null ? Math.round(otemp) + "°C" : "–";

    const seasonSelect = root.querySelector(".ctrl-season-select");
    // Never override the value while the user has the dropdown focused/open
    // — a poll landing mid-interaction shouldn't yank the selection away.
    if (seasonSelect && document.activeElement !== seasonSelect) seasonSelect.value = season;

    const statusStrong = root.querySelector(".ctrl-chip-status strong");
    if (statusStrong) {
      const eff = this._effSeasonInfo(this._data?.effective_season); // v0.3.9
      statusStrong.textContent = eff.label;
      const chipIcon = statusStrong.parentElement?.firstChild;
      if (chipIcon && chipIcon.nodeType === Node.TEXT_NODE) chipIcon.textContent = eff.icon + " ";
    }
    // 2026-09-11: 4th chip only exists in the DOM when at least one room had
    // Netatmo cloud data at last full render — see _netatmoCloudSummary().
    const netatmoStrong = root.querySelector(".ctrl-chip-netatmo strong");
    if (netatmoStrong) {
      const summary = this._netatmoCloudSummary();
      if (summary) {
        netatmoStrong.textContent = summary.label;
        const chipEl = netatmoStrong.closest(".ctrl-meta-chip");
        if (chipEl) chipEl.title = summary.title || "";
      }
    }

    // Section badge
    // 2026-09-19 (bugfix): was the unscoped ".section-box-badge" selector,
    // which matched whichever such element came first in the CURRENT tab's
    // DOM — this patch runs on every poll regardless of which tab is
    // active, so viewing Konfiguration (which now has several of its own
    // ".section-box-badge" elements — Alarmtavle, PID, etc.) meant this
    // silently overwrote e.g. Alarmtavle's "Konfigureret"/"Ikke sat" badge
    // with the controller's own status text ("Varme aktiv"). Scoped to the
    // dedicated .ctrl-status-badge class the Controller-hero's own badge
    // now carries alongside .section-box-badge (kept for shared styling).
    const badge = root.querySelector(".ctrl-status-badge");
    if (badge) {
      badge.textContent = this._ctrlTitle(this._heroState(ctrl));
      badge.style.background = `${ringColor}22`;
      badge.style.color = ringColor;
    }

    // v0.9.0: global blocking-sources indicator
    const blockingSrc = this._data?.blocking_sources ?? [];
    const blockingRow = root.querySelector("#ctrl-blocking-row");
    if (blockingRow) {
      blockingRow.style.display = blockingSrc.length ? "flex" : "none";
      blockingRow.innerHTML = blockingSrc.length
        ? iconHTML("⛔") + " " + this._esc(blockingSrc.map(s => this._blockingLabel(s)).join(", "))
        : "";
    }

    // Boost button — active state + remaining-time label, synced on every
    // refresh (not just the one-time initial render). Previously this only
    // lived in _attachEvents(), which runs exactly once at first render, so
    // a boost stopped externally (auto-expiry, heat_manager.boost_stop
    // service, another client) never visually updated the button until the
    // whole panel was reloaded.
    const boostBtn = root.querySelector("#ctrl-btn-boost");
    if (boostBtn) {
      const anyBoostActive = (this._data?.rooms ?? []).some(r => r.boost_active);
      boostBtn.classList.toggle("active", anyBoostActive);
      const remain = this._data?.boost_remaining_minutes;
      boostBtn.innerHTML = anyBoostActive && remain != null && remain > 0
        ? iconHTML("⚡") + " " + this._esc(this._t("ctrl.boost_minutes", { minutes: remain }))
        : iconHTML("⚡") + " Boost";
    }
  },

  // Start (minutes given) or stop (minutes null) boost, then refresh the UI.
  async _boostCall(btn, minutes) {
    const isActive = btn.classList.contains("active");
    const msg = { type: isActive ? "heat_manager/boost_stop" : "heat_manager/boost_start" };
    if (!isActive && minutes != null) msg.duration_minutes = minutes;
    try {
      const result = await this._hass.callWS(msg);
      // Reflect immediately instead of waiting for the next 30 s poll —
      // _load() below will reconcile with authoritative backend data shortly.
      if (this._data) {
        this._data.boost_remaining_minutes = isActive ? 0 : (result?.boost_remaining_minutes ?? minutes ?? 30);
        (this._data.rooms ?? []).forEach(r => { r.boost_active = !isActive; });
      }
      this._patchControllerHero();
      this._startBoostCountdown();
      this._showToast(this._t(isActive ? "toast.boost_off" : "toast.boost_on"), "success"); // v0.3.9
      // Refresh data so room cards update
      setTimeout(() => this._load(), 300);
    } catch (e) {
      btn.style.opacity = "0.4";
      setTimeout(() => { btn.style.opacity = ""; }, 800);
      this._showToast(this._t("toast.boost_failed"), "error"); // v0.3.9
      console.info("[HeatManager] boost WS failed:", e);
    }
  },

  async _setAway(enabled) {
    try {
      await this._hass.callService("heat_manager", "set_away_mode", { enabled });
      if (this._data) {
        this._data.manual_away = enabled;
        this._data.away_active = enabled;
      }
      this._patchController();
      this._patchControllerHero();
      this._patchTopbarBadge();
      setTimeout(() => this._load(), 300);
    } catch (e) {
      console.error("[HeatManager]", e);
      this._showToast(this._t("toast.controller_failed"), "error");
    }
  },

  async _pause(minutes) {
    try {
      await this._hass.callService("heat_manager", "pause", { duration_minutes: minutes });
      if (this._data) { this._data.controller_state = "pause"; this._data.pause_remaining = minutes; }
      this._lastCtrlState = "pause";
      this._patchController();
      this._patchControllerHero();
      this._patchTopbarBadge();
      this._startPauseCountdown();
    } catch (e) {
      console.error("[HeatManager]", e);
      this._showToast(this._t("toast.pause_failed"), "error");
    }
  },
};
