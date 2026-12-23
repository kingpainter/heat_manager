import { configTabMethods } from "/api/heat_manager-panel-config.js";

// Heat Manager — sidebar panel (custom element "heat-manager-panel").
//
// Version: follows manifest.json (panel.py serves this file with the
// integration's version as cache-buster). Change history: CHANGELOG.md.
// Design: Indeklima Designer reference (DM Sans/DM Mono, section-box system,
// amber/orange heat palette).

class HeatManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass           = null;
    this._tab            = "overview";
    this._data           = null;
    this._history        = null;
    this._errCount       = 0;
    this._interval       = null;
    this._loadInFlight    = false;
    this._renderPending   = false;
    this._lastCtrlState   = null;
    // v0.32.0: whether the header status center's detail dropdown is
    // expanded — replaces the old per-chip _showCloudBanner/_showHealthBanner
    // dismiss flags now that all three chips are one consolidated field.
    this._statusCenterOpen = false;
    this._pauseTimer      = null;  // local countdown interval
    this._boostTimer      = null;  // local boost countdown interval
    this._historyLoading  = false; // skeleton guard
    this._historyFetchedAt = null; // timestamp of last history fetch
    this._refreshing      = false; // refresh button spinner guard
    this._lastSyncTime       = null;  // UX3: timestamp of last successful WS fetch
    this._manualControlEnabled = false; // manual TRV control toggle
    // v0.67.1: room cards in the Rum tab are collapsed by default; the names
    // of the expanded ones survive the 60 s rebuild and a page reload in the
    // same browser tab (sessionStorage — a light per-viewer convenience).
    this._expandedRooms = this._loadExpandedRooms();
    this._historyFilter   = "all"; // v0.3.9: event-type filter on Historik tab
    this._toastTimer      = null;  // v0.3.9: auto-dismiss timer for toast
    // 2026-09-19 (bugfix): sections in Konfiguration default collapsed
    // (v0.57.0), but every field save previously triggered a full
    // _configTabHTML() rebuild that hardcoded every section back to
    // collapsed — clicking a toggle inside an open section made that
    // section snap shut immediately, looking like the click had done
    // nothing. Tracked by stable data-section-id (not DOM state, which a
    // rebuild always discards) and consulted when building the class list.
    this._expandedConfigSections = new Set();
    // v0.71.0: UI strings come from frontend/translations/<lang>.json via
    // heat_manager/get_translations (English is the default; the backend
    // fills in English for any key a translation lacks).
    this._i18n     = null;
    this._i18nLang = null;
  }

  // ── i18n (v0.71.0) ────────────────────────────────────────────────────────

  _lang() {
    return this._hass?.locale?.language || this._hass?.language || "en";
  }

  async _loadTranslations() {
    const lang = this._lang();
    if (this._i18n && this._i18nLang === lang) return;
    try {
      const res = await this._hass.callWS({ type: "heat_manager/get_translations", language: lang });
      this._i18n = res?.resources ?? {};
    } catch (e) {
      // An older backend without the command, or a dropped connection: keep
      // whatever we had so the panel still renders (keys show as-is).
      console.error("[HeatManager] translations", e);
      this._i18n = this._i18n ?? {};
    }
    this._i18nLang = lang;
  }

  // Translate `key`, replacing {name} placeholders from `params`. Values in
  // params are inserted as-is — escape user data before passing it when the
  // result goes into innerHTML.
  _t(key, params) {
    let s = this._i18n?.[key];
    if (s == null) s = key;
    if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => {
      const v = params[k];
      if (v == null) return m;
      // v0.72.0: a param can reference another text ({key, params}), rendered
      // in the same language — e.g. "season.winter" inside an event.
      if (typeof v === "object" && v.key) return this._t(v.key, v.params);
      return String(v);
    });
    return s;
  }

  // v0.72.0: an event-log entry in the viewer's language — key/params when
  // the backend stored them, the stored (English/older) text otherwise.
  _eventText(e) {
    if (e?.key) {
      const txt = this._t(`event.${e.key}`, e.params ?? {});
      if (txt !== `event.${e.key}`) return txt;
    }
    return e?.description ?? "";
  }

  _eventReason(e) {
    if (e?.reason_key) {
      const txt = this._t(`reason.${e.reason_key}`);
      if (txt !== `reason.${e.reason_key}`) return txt;
    }
    return e?.reason ?? "";
  }

  set hass(h) {
    const wasNull = !this._hass;
    this._hass = h;
    if (wasNull) { this._load(); return; }
    // v0.71.0: the user switched language in their profile — reload strings
    // and rebuild the panel once they are in.
    if (this._i18nLang && this._lang() !== this._i18nLang) {
      this._loadTranslations().then(() => this._scheduleRender());
    }
    if (!this._data) return;
    this._syncFromEntities();
    this._checkControlModeChange();
    const newCtrl = this._data.controller_state;
    if (newCtrl !== this._lastCtrlState) {
      this._lastCtrlState = newCtrl;
      this._patchController();
      this._patchControllerHero();
      this._patchTopbarBadge();
    }
  }

  // Styles live in heat-manager-panel.css, served by panel.py. The link is
  // added once per shadow root; the version comes from this module's own URL
  // (panel.py loads it as ?v=<version>), so a release gets fresh CSS.
  _appendStyles(root) {
    if (root.querySelector("link[data-hm-styles]")) return;
    let ver = "0";
    try { ver = new URL(import.meta.url).searchParams.get("v") || "0"; } catch (_) { /* keep "0" */ }
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.dataset.hmStyles = "1";
    link.href = `/api/heat_manager-panel-css?v=${encodeURIComponent(ver)}`;
    root.appendChild(link);
  }

  connectedCallback() {
    const root = this.shadowRoot;
    this._appendStyles(root);
    // Root-level listeners (smart status line since v0.60.0; the v0.32
    // status center before it). Bound once here (not in _attachEvents(), which re-runs on every
    // full render) — shadowRoot persists across renders, so a listener
    // added there would accumulate one extra copy per render instead of
    // being replaced with the old DOM.
    // v0.33.0: the same listener also drives the info-icon tooltips (point
    // 4 — hover on PC via CSS :hover/:focus, tap on mobile via this click
    // toggle) — one shared listener instead of a second one accumulating
    // alongside it.
    if (!this._outsideClickBound) {
      this._outsideClickBound = true;
      // v0.60.0: keyboard access to the smart line's toggle and "why" rows,
      // and pausing its rotation while the pointer is over it.
      root.addEventListener("keydown", (e) => {
        if ((e.key === "Enter" || e.key === " ") && e.target.closest?.("[data-sl='toggle'], [data-sl-why]")
            && !e.target.closest?.("[data-sl-act], [data-sl-dot]")) {
          e.preventDefault();
          this._onSmartLineClick(e);
        }
      });
      root.addEventListener("mouseover", (e) => { this._slHover = !!e.target.closest?.("#smart-line"); });
      this.addEventListener("mouseleave", () => { this._slHover = false; });
      root.addEventListener("click", (e) => {
        // v0.60.0: smart status line — its innerHTML is rebuilt on every
        // patch, so all of its clicks are delegated from here (bound once).
        if (e.target.closest?.("#smart-line")) this._onSmartLineClick(e);
        const tappedIcon = e.target.closest?.(".info-icon");
        root.querySelectorAll(".info-icon.open").forEach((icon) => {
          if (icon !== tappedIcon) icon.classList.remove("open");
        });
        if (tappedIcon) {
          e.stopPropagation();
          tappedIcon.classList.toggle("open");
        }
      });
    }
    if (!root.querySelector(".panel")) {
      this._srAppendHTML(`<div class="panel"><div class="loading-wrap"><div class="loading-icon">🔥</div><div class="loading-text">${this._i18n ? this._t("common.loading") : "Heat Manager…"}</div></div></div>`);
    }
    if (this._data) this._scheduleRender();
    // 2026-09-07 audit fix (4.1, UI/UX-1): poll at the same cadence as the
    // backend's own SCAN_INTERVAL_SECONDS (60 s) — polling twice as often
    // as the coordinator ticks only ever re-fetched the same snapshot.
    // Also: never silently give up after repeated failures — that used to
    // freeze the panel on stale data with zero indication anything was
    // wrong. Polling keeps retrying forever; _patchWsErrorChip() (see
    // _load()) is what tells the user a fetch is failing.
    this._interval = setInterval(() => {
      if (document.visibilityState === "visible") this._load();
    }, 60000);
  }

  disconnectedCallback() {
    clearInterval(this._interval);
    clearInterval(this._pauseTimer);
    clearInterval(this._boostTimer);
    clearTimeout(this._pulseTimer);
    this._pulseTimer = null;
    clearTimeout(this._modeRefreshTimer);
    this._modeRefreshTimer = null;
    clearInterval(this._slTimer);
    this._slTimer = null;
    clearTimeout(this._slAckTimer);
    this._slAckTimer = null;
  }

  _srAppendHTML(html) {
    const tmp = document.createElement("div");
    tmp.innerHTML = html;
    const root = this.shadowRoot;
    while (tmp.firstChild) root.appendChild(tmp.firstChild);
  }

  _scheduleRender() {
    if (this._renderPending) return;
    this._renderPending = true;
    setTimeout(() => { this._renderPending = false; this._render(); }, 0);
  }

  // v0.3.9: lightweight toast for action failures/successes (boost, manual
  // TRV, config save). Previously these only logged to console.error and the
  // user saw nothing. Auto-dismisses after 4s or on click of the close button.
  _showToast(message, kind = "error") {
    const container = this.shadowRoot.querySelector("#toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast toast-${kind}`;
    toast.innerHTML = `
      <span class="toast-icon">${kind === "error" ? "⚠️" : "✅"}</span>
      <span class="toast-msg">${this._esc(message)}</span>
      <button class="toast-close" aria-label="${this._t("common.close_message")}">✕</button>`;
    const remove = () => {
      toast.classList.add("toast-out");
      setTimeout(() => toast.remove(), 220);
    };
    toast.querySelector(".toast-close").addEventListener("click", remove);
    setTimeout(remove, 4000);
    container.appendChild(toast);
  }

  // ── Data ──────────────────────────────────────────────────────────────────

  async _load(fromRefreshBtn = false) {
    if (!this._hass || this._loadInFlight) return;
    this._loadInFlight = true;
    if (fromRefreshBtn) { this._refreshing = true; this._patchRefreshBtn(); }
    try {
      await this._loadTranslations();
      this._data     = await this._hass.callWS({ type: "heat_manager/get_state" });
      this._errCount = 0;
      this._wsError  = false;
      this._lastSyncTime = new Date();  // UX3
      // 2026-09-13: "Manuel TRV-kontrol" used to be session-scoped only (this
      // field, never read from the server) — now persisted server-side, so
      // sync it from the authoritative config snapshot on every load instead
      // of always starting at false after a page reload.
      this._manualControlEnabled = !!this._data?.config?.manual_trv_control;
    } catch (e) {
      this._errCount++;
      this._wsError = true;
      this._data = this._entitiesSnapshot();
      // Surface it — previously only console.error, indistinguishable from
      // a quiet, working panel to anyone not watching devtools.
      if (this._errCount === 1 || this._errCount % 5 === 0) {
        this._showToast(this._t("toast.fetch_failed"), "error");
      }
    } finally {
      this._loadInFlight = false;
      if (fromRefreshBtn) { this._refreshing = false; this._patchRefreshBtn(); }
    }
    if (this._tab === "history" && !this._history) await this._loadHistory();
    this._lastCtrlState = this._data?.controller_state ?? null;
    this._startPauseCountdown();
    this._startBoostCountdown();
    // If the panel is already rendered, patch in-place to preserve scroll position.
    // Only fall back to full render on initial load (no .panel-scroll yet).
    if (this.shadowRoot.querySelector(".panel-scroll")) {
      this._patchAll();
    } else {
      this._scheduleRender();
    }
  }

  async _loadHistory() {
    this._historyLoading = true;
    this._patchHistorySkeleton();
    try {
      this._history = await this._hass.callWS({ type: "heat_manager/get_history", days: 7 });
      this._historyFetchedAt = new Date();
    } catch (e) { this._history = { events: [], days: [] }; }
    finally { this._historyLoading = false; }
  }

  _resolveEntityIds() {
    if (this._ctrlEntityId) return;
    const states = this._hass?.states ?? {};
    for (const id of Object.keys(states)) {
      if (id.startsWith("select.") && id.endsWith("_controller_state")) this._ctrlEntityId   = id;
      if (id.startsWith("select.") && id.endsWith("_season_mode"))      this._seasonEntityId = id;
      if (id.startsWith("sensor.") && id.endsWith("_pause_remaining"))  this._pauseEntityId  = id;
    }
  }

  // B18 Fase 3: per-room offset/group-toggle entities — friendly_name
  // match (not entity_id suffix matching) since it's robust to slugify
  // transliteration of accented room names (æ/ø/å). Matches what HA
  // itself computes: has_entity_name=True + device.name == roomName +
  // entity's own _attr_name ("Offset"/"Group") combine to
  // f"{device_name} {name}" = "<room> Offset" / "<room> Group" — see
  // entity.py's _friendly_name_internal(). Capitalization matters here.
  _roomOffsetEntityId(roomName) {
    const states = this._hass?.states ?? {};
    for (const id of Object.keys(states)) {
      if (id.startsWith("number.") && states[id]?.attributes?.friendly_name === `${roomName} Offset`) return id;
    }
    return null;
  }

  _roomGroupToggleEntityId(roomName) {
    const states = this._hass?.states ?? {};
    for (const id of Object.keys(states)) {
      if (id.startsWith("switch.") && states[id]?.attributes?.friendly_name === `${roomName} Group`) return id;
    }
    return null;
  }

  _entitiesSnapshot() {
    this._resolveEntityIds();
    const v = id => (id ? this._hass.states?.[id]?.state : null) ?? "unknown";
    return {
      controller_state: v(this._ctrlEntityId),
      season_mode:      v(this._seasonEntityId),
      pause_remaining:  parseInt((this._pauseEntityId ? this._hass.states?.[this._pauseEntityId]?.state : null) || "0", 10),
      outdoor_temp: null, rooms: [], persons: [],
      auto_off_reason: "none", auto_off_days: 0,
      auto_off_threshold: 18, auto_off_days_required: 5,
    };
  }

  _syncFromEntities() {
    if (!this._data) return;
    this._resolveEntityIds();
    const v = id => (id ? this._hass.states?.[id]?.state : null) ?? "unknown";
    this._data.controller_state = v(this._ctrlEntityId);
    this._data.manual_away      = !!this._hass.states?.[this._ctrlEntityId]?.attributes?.manual_away;
    this._data.season_mode      = v(this._seasonEntityId);
    this._data.pause_remaining  = parseInt((this._pauseEntityId ? this._hass.states?.[this._pauseEntityId]?.state : null) || "0", 10);
  }

  // ── Surgical DOM patches ──────────────────────────────────────────────────

  _patchController() {
    const root      = this.shadowRoot;
    const ctrl      = this._data?.controller_state ?? "unknown";
    const pauseLeft = this._data?.pause_remaining ?? 0;

    const styles = {
      on:    { bg:"rgba(251,146,60,0.18)", border:"#f97316", color:"#fed7aa" },
      pause: { bg:"rgba(234,179,8,0.15)",  border:"#ca8a04", color:"#fef08a" },
      off:   { bg:"rgba(148,163,184,0.12)", border:"rgba(148,163,184,0.4)", color:"#94a3b8" },
      away:  { bg:"rgba(59,130,246,0.15)", border:"#3b82f6", color:"#bfdbfe" },
    };
    const inactive = { bg:"transparent", border:"rgba(148,163,184,0.15)", color:"var(--sub)" };

    // v0.74.5: the Fravær button lights for any away — pressed, or applied
    // by presence/alarm (away_active). While ON and away, the ON button stays
    // unlit, as before.
    const awayOn   = this._awayActive();
    const shownCtl = awayOn && ctrl === "on" ? null : ctrl;
    ["on","pause","off","away"].forEach(name => {
      const btn = root.querySelector(`#ctrl-btn-${name}`);
      if (!btn) return;
      const lit = name === "away" ? awayOn : shownCtl === name;
      const s = lit ? (styles[name] ?? inactive) : inactive;
      btn.style.background  = s.bg;
      btn.style.borderColor = s.border;
      btn.style.color       = s.color;
    });

    const bar = root.querySelector("#pause-bar");
    const txt = root.querySelector("#pause-bar-text");
    if (bar) {
      const show = ctrl === "pause" && pauseLeft > 0;
      bar.style.display = show ? "flex" : "none";
      if (txt && show) txt.textContent = this._t("ctrl.pause_left", { minutes: pauseLeft });
    }
  }

  _patchTopbarBadge() {
    const root  = this.shadowRoot;
    const ctrl  = this._data?.controller_state ?? "unknown";
    const badge = root.querySelector("#topbar-badge");
    if (!badge) return;
    // 2026-09-07 audit fix (UI/UX-7): was "On/Pause/Off" here but "Varme
    // aktiv/Pause/Slukket" everywhere else on the same screen (ctrl ring,
    // controller title) — now shares _ctrlTitle()'s single mapping.
    const colors = {
      on:    { bg:"rgba(251,146,60,0.2)", color:"#fed7aa", border:"#f97316" },
      pause: { bg:"rgba(234,179,8,0.15)", color:"#fef08a", border:"#ca8a04" },
      away:  { bg:"rgba(59,130,246,0.15)", color:"#bfdbfe", border:"#3b82f6" },
      off:   { bg:"rgba(148,163,184,0.1)", color:"#94a3b8", border:"rgba(148,163,184,0.3)" },
    };
    // Colour follows the label: "on" + away shows the Fravær (away) badge.
    const hero = this._heroState(ctrl);
    const c = colors[hero] ?? colors.off;
    badge.textContent       = this._ctrlTitle(hero);
    badge.style.background  = c.bg;
    badge.style.color       = c.color;
    badge.style.borderColor = c.border;
  }

  // ── Orchestrate all surgical patches ─────────────────────────────────────

  _patchAll() {
    this._patchController();
    this._patchControllerHero();
    this._patchTopbarBadge();
    this._patchTopbarVersion();
    this._patchQuickStats();
    this._patchRooms();
    this._patchPersons();
    this._patchAutoOff();
    this._patchStatusCenter(); // v0.32.0 — replaces cloud/health/ws-error chips + remote-last-action box
    this._patchHistoryTab();
    this._patchRoomsTab();    // UX2
    this._patchRefreshBtn();  // UX3
  }

  // ── Status center (v0.32.0) ──────────────────────────────────────────────
  //
  // Replaces #cloud-chip/#health-chip/#ws-error-chip (each independently
  // dismissible, each re-deriving its own "is something wrong" heuristic
  // from raw hass.states — see the 2026-09-11 statustjek history that used
  // to live here) plus the Oversigt-only #remote-last-action-box, with one
  // header field that renders the server-computed `active_issues` list
  // (websocket_payload.py's build_active_issues()) directly. The one thing that
  // still can't come from the server: a dead websocket connection can't be
  // reported *by* the server whose connection is dead, so _activeIssues()
  // injects a synthetic "Ingen forbindelse" entry client-side when
  // this._wsError is set, ahead of everything else (it's the most actionable
  // fact when true — everything else in the list is stale by definition).
  _activeIssues() {
    const issues = (this._data?.active_issues ?? []).slice();
    if (this._wsError) {
      const since = this._lastSyncTime
        ? this._t("conn.last_ok", { time: `${String(this._lastSyncTime.getHours()).padStart(2, "0")}:${String(this._lastSyncTime.getMinutes()).padStart(2, "0")}` })
        : this._t("conn.no_answer");
      issues.unshift({
        severity: "critical",
        icon: "🔌",
        message: this._t("conn.lost", { since }),
      });
    }
    const order = { critical: 0, warning: 1, info: 2 };
    return issues.sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3));
  }

  // v0.71.0: an issue from build_active_issues() in the user's language —
  // `key`/`params` when the backend sends them, the English `message`
  // otherwise (older backend, or the client-side "no connection" entry).
  _issueText(issue) {
    if (issue?.key) {
      const txt = this._t(`issue.${issue.key}`, issue.params ?? {});
      if (txt !== `issue.${issue.key}`) return txt;
    }
    return issue?.message ?? "";
  }

  // v0.60.0: the v0.32 status center now lives inside the smart status
  // line (see _patchSmartLine()) — kept under its old name because both
  // the full-render path and _patchAll() call it.
  _patchStatusCenter() {
    this._patchSmartLine();
  }

  // Update the version/temp/season line in the header without re-rendering topbar.
  // v0.60.1: the header's outdoor/season/weather sub-line is gone (outdoor
  // temp and weather moved into the smart line) — kept as a no-op because
  // _patchAll() still calls it.
  _patchTopbarVersion() {}

  // Update the four quick-stat numbers in the overview Rum section.
  _patchQuickStats() {
    const root  = this.shadowRoot;
    const rooms = this._data?.rooms ?? [];
    const vals  = {
      "qs-active":  { v: rooms.filter(r => r.state === "normal" && r.climate_entity).length, color: "var(--amber)" },
      "qs-passive": { v: rooms.filter(r => r.state === "normal" && !r.climate_entity).length, color: "var(--sub)" },
      "qs-away":    { v: rooms.filter(r => r.state === "away").length,        color: "var(--sub)"   },
      "qs-window":  { v: rooms.filter(r => r.state === "window_open").length, color: null           },
      "qs-preheat": { v: rooms.filter(r => r.state === "pre_heat").length,    color: "var(--teal)"  },
      "qs-doors":   { v: (this._data?.doors ?? []).filter(d => d.is_open).length, color: null           },
    };
    for (const [id, { v, color }] of Object.entries(vals)) {
      const el = root.querySelector(`[data-qs="${id}"]`);
      if (!el) return; // Not on current tab — skip silently
      el.textContent = String(v);
      if (id === "qs-window" || id === "qs-doors") {
        el.style.color = v > 0 ? "var(--red)" : "var(--sub)";
      } else if (color) {
        el.style.color = color;
      }
    }
  }

  // Update room cards in-place. Matches by data-room-id.
  // Falls back to full re-render of the grid container if structure changed.
  _patchRooms() {
    const root  = this.shadowRoot;
    const rooms = this._data?.rooms ?? [];

    // Try surgical update first: update each existing card by room name key
    const grid = root.querySelector(".rooms-grid");
    if (!grid) return;

    const cards = grid.querySelectorAll("[data-room-id]");
    // If room count changed, re-render the whole grid
    if (cards.length !== rooms.length) {
      grid.innerHTML = rooms.length
        ? rooms.map(r => this._roomCardHTML(r)).join("")
        : `<div class="empty">${this._t("overview.no_rooms")}</div>`;
      return;
    }

    // Surgical: update each card
    rooms.forEach(room => {
      const card = grid.querySelector(`[data-room-id="${CSS.escape(room.name)}"]`);
      if (!card) return;
      const state   = room.state ?? "normal";
      const color   = this._stateColor(state);
      const grad    = this._stateGradient(state);
      const label   = this._stateLabel(state, room.override_source, false);
      const setpt   = this._roomSetpoint(room);
      const tempStr = room.current_temp != null ? (Math.round(room.current_temp * 10) / 10) + "°C" : "–";
      const battery = room.battery_level != null ? Math.round(room.battery_level) : null;
      const battStr = battery != null ? `${battery}%` : "–";
      // 2026-09-07 audit fix (UI/UX-6): low battery was only colour-coded in
      // the Rum tab — Oversigt showed the same percentage with no warning
      // colour at all, so a critically low TRV battery was easy to miss.
      const battColor = battery == null ? "" : battery <= 15 ? "var(--red)" : battery <= 30 ? "var(--amber)" : "";
      const fillPct = state === "normal" ? "100" : state === "away" ? "20" : state === "window_open" ? "50" : state === "pre_heat" ? "75" : "40";

      // Update card styles
      card.style.background = grad;
      card.style.borderLeftColor = color;
      card.className = `room-card state-${state}` + (this._remotePulseRooms().has(room.name) ? " remote-pulse" : "");

      // v0.59.0: who holds the room manual, and until when
      const info = card.querySelector(".room-override-info");
      if (info) {
        const txt = this._overrideInfoText(room);
        info.textContent = txt;
        info.hidden = !txt;
      }

      // Update pill
      const pill = card.querySelector(".room-state-pill");
      if (pill) { pill.textContent = label; pill.style.background = `${color}22`; pill.style.color = color; }

      // Update temps
      const vals = card.querySelectorAll(".room-temp-val");
      if (vals[0]) vals[0].textContent = tempStr;
      if (vals[1]) vals[1].textContent = setpt ?? "–";
      if (vals[2]) { vals[2].textContent = battStr; vals[2].style.color = battColor; }

      // Update state bar fill
      const fill = card.querySelector(".room-state-fill");
      if (fill) { fill.style.width = fillPct + "%"; fill.style.background = color; }

      // Update valve badge
      const valve     = room.valve_position != null ? Math.round(room.valve_position) : null;
      const isHeating = valve != null && valve > 0;
      let vb = card.querySelector(".room-valve-badge");
      if (valve != null) {
        const newCls = "room-valve-badge" + (isHeating ? " room-valve-heating" : "");
        const newTxt = (isHeating ? "🔥" : "❄") + " " + valve + "%";
        if (!vb) {
          const el = document.createElement("div");
          el.className = newCls; el.textContent = newTxt;
          card.appendChild(el);
        } else { vb.className = newCls; vb.textContent = newTxt; }
      } else if (vb) { vb.remove(); }

      // Update boost badge
      const bb = card.querySelector(".room-boost-badge");
      if (room.boost_active && !bb) {
        const el = document.createElement("div");
        el.className = "room-boost-badge"; el.textContent = "⚡ Boost";
        card.querySelector(".room-card-header")?.querySelector("div:last-child")?.prepend(el);
      } else if (!room.boost_active && bb) { bb.remove(); }

      // Update blocking-sources badge (v0.9.0)
      const extraBlocking = this._roomExtraBlocking(room);
      let blk = card.querySelector(".room-blocking-badge");
      if (extraBlocking.length) {
        const title = extraBlocking.map(s => this._blockingLabel(s)).join(", ");
        const txt   = "⛔ " + this._blockingLabel(extraBlocking[0]) + (extraBlocking.length > 1 ? ` +${extraBlocking.length - 1}` : "");
        if (!blk) {
          blk = document.createElement("div");
          blk.className = "room-blocking-badge";
          card.appendChild(blk);
        }
        blk.title = title;
        blk.textContent = txt;
      } else if (blk) { blk.remove(); }

      // 2026-09-07 audit fix (5.2): "window physically open, still inside
      // the close/open delay" badge — see _roomCardHTML()'s comment.
      let wpb = card.querySelector(".room-window-pending-badge");
      if (room.windows_open && state !== "window_open") {
        if (!wpb) {
          wpb = document.createElement("div");
          wpb.className = "room-window-pending-badge";
          wpb.title = this._t("room_card.window_pending_title");
          wpb.textContent = "🪟 " + this._t("room_card.window_pending");
          card.appendChild(wpb);
        }
      } else if (wpb) { wpb.remove(); }

      // 2026-09-07 audit fix (5.2 follow-up): humidity/CO2 chip line.
      const humidityStr = room.humidity != null ? `${Math.round(room.humidity * 10) / 10}%` : null;
      const co2Str      = room.co2 != null ? `${Math.round(room.co2)} ppm` : null;
      const luxStr      = room.lux != null ? `${Math.round(room.lux)} lux` : null;
      let chips = card.querySelector(".room-extra-chips");
      if (humidityStr || co2Str || luxStr) {
        if (!chips) {
          chips = document.createElement("div");
          chips.className = "room-extra-chips";
          card.querySelector(".room-state-bar")?.insertAdjacentElement("afterend", chips);
        }
        chips.innerHTML = `${humidityStr ? `<span>💧 ${humidityStr}</span>` : ""}${co2Str ? `<span>🫧 ${co2Str}</span>` : ""}${luxStr ? `<span>☀️ ${luxStr}</span>` : ""}`;
      } else if (chips) { chips.remove(); }

      // 2026-09-07 audit fix (5.3): mold-risk badge.
      let moldBadge = card.querySelector(".room-mold-badge");
      if (room.mold_risk) {
        if (!moldBadge) {
          moldBadge = document.createElement("div");
          moldBadge.className = "room-mold-badge";
          moldBadge.title = this._t("room_card.mold_title");
          moldBadge.textContent = "⚠️ " + this._t("room_card.mold");
          card.appendChild(moldBadge);
        }
      } else if (moldBadge) { moldBadge.remove(); }

      // 2026-09-14 (punkt 4): combined per-room health score badge.
      let healthBadge = card.querySelector(".room-health-badge");
      if (room.health_score != null && room.health_score < 100) {
        const healthColor = this._healthColor(room.health_label);
        if (!healthBadge) {
          healthBadge = document.createElement("div");
          healthBadge.className = "room-health-badge";
          healthBadge.title = this._t("health.title");
          card.appendChild(healthBadge);
        }
        healthBadge.style.color = healthColor;
        healthBadge.textContent = `🩺 ${Math.round(room.health_score)}%`;
      } else if (healthBadge) { healthBadge.remove(); }

      // 2026-09-07 audit fix (5.6/5.9): sync-mode / schedule / TRV-count.
      const metaBadges = [];
      if (room.sync_mode && room.sync_mode !== "disabled") {
        metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.sync_title")}">🔄 ${this._esc(this._syncModeLabel(room.sync_mode))}</span>`);
      }
      if (room.schedule_entity) {
        metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.schedule_title")}">🗓 ${this._t("room_card.schedule")}</span>`);
      }
      if (room.trv_count > 1) {
        metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.valves_title")}">🔧 ${this._t("room_card.valves", { count: room.trv_count })}</span>`);
      }
      let metaRow = card.querySelector(".room-meta-row");
      if (metaBadges.length) {
        if (!metaRow) {
          metaRow = document.createElement("div");
          metaRow.className = "room-meta-row";
          card.appendChild(metaRow);
        }
        metaRow.innerHTML = metaBadges.join("");
      } else if (metaRow) { metaRow.remove(); }
    });
  }

  // Update person rows in-place.
  _patchPersons() {
    const root    = this.shadowRoot;
    const wrapper = root.querySelector("#persons-wrapper");
    if (!wrapper) return;
    wrapper.innerHTML = this._personsInnerHTML();
  }

  // Update the auto-off aocard values in-place.
  _patchAutoOff() {
    const root    = this.shadowRoot;
    const wrapper = root.querySelector("#autooff-wrapper");
    if (!wrapper) return;
    wrapper.innerHTML = this._autoOffInnerHTML();
  }

  // ── Additional surgical patches ──────────────────────────────────────────

  // E) Refresh button spinner
  _patchRefreshBtn() {
    const btn = this.shadowRoot.querySelector("[data-action='refresh']");
    if (!btn) return;
    if (this._refreshing) {
      btn.innerHTML = `<span class="refresh-spinner">↻</span> ${this._t("common.refresh")}`;
      btn.disabled = true;
    } else {
      // UX3: show last sync time
      if (this._lastSyncTime) {
        const hh = String(this._lastSyncTime.getHours()).padStart(2,"0");
        const mm = String(this._lastSyncTime.getMinutes()).padStart(2,"0");
        btn.textContent = `↻ ${hh}:${mm}`;
      } else {
        btn.textContent = "↻ " + this._t("common.refresh");
      }
      btn.style.animation = "";
      btn.disabled = false;
    }
  }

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
    if (ringIcon) ringIcon.textContent = this._ctrlIcon(ctrl);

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
      blockingRow.textContent = blockingSrc.length
        ? "⛔ " + blockingSrc.map(s => this._blockingLabel(s)).join(", ")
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
      boostBtn.textContent = anyBoostActive && remain != null && remain > 0
        ? "⚡ " + this._t("ctrl.boost_minutes", { minutes: remain })
        : "⚡ Boost";
    }
  }

  // Local boost countdown — ticks every 60 s without WS poll, mirrors
  // _startPauseCountdown() below. boost_remaining_minutes comes from the
  // coordinator's own backend auto-expiry (boost_expires_at) — this timer
  // only counts down the locally-cached copy for a smooth display between
  // the 60 s periodic _load() polls; the backend remains authoritative.
  _startBoostCountdown() {
    clearInterval(this._boostTimer);
    const anyBoostActive = (this._data?.rooms ?? []).some(r => r.boost_active);
    if (!anyBoostActive) return;
    this._boostTimer = setInterval(() => {
      const stillActive = (this._data?.rooms ?? []).some(r => r.boost_active);
      if (!this._data || !stillActive) {
        clearInterval(this._boostTimer);
        return;
      }
      if (this._data.boost_remaining_minutes > 0) {
        this._data.boost_remaining_minutes = Math.max(0, this._data.boost_remaining_minutes - 1);
      }
      this._patchControllerHero();
      if (this._data.boost_remaining_minutes === 0) clearInterval(this._boostTimer);
    }, 60000);
  }

  // B) Local pause countdown — ticks every 60 s without WS poll
  _startPauseCountdown() {
    clearInterval(this._pauseTimer);
    if (this._data?.controller_state !== "pause") return;
    this._pauseTimer = setInterval(() => {
      if (!this._data || this._data.controller_state !== "pause") {
        clearInterval(this._pauseTimer);
        return;
      }
      if (this._data.pause_remaining > 0) {
        this._data.pause_remaining = Math.max(0, this._data.pause_remaining - 1);
      }
      this._patchController();
      this._patchControllerHero();
      if (this._data.pause_remaining === 0) clearInterval(this._pauseTimer);
    }, 60000);
  }

  // H) History skeleton — show/clear in history tab
  _patchHistorySkeleton() {
    const root = this.shadowRoot;
    if (this._tab !== "history") return;
    const container = root.querySelector(".hist-container");
    if (!container) return;
    if (this._historyLoading) {
      container.innerHTML = `
        <div style="padding:16px;display:flex;flex-direction:column;gap:8px">
          ${Array(6).fill(0).map(() => `
            <div style="display:flex;align-items:center;gap:10px;padding:4px 0">
              <div class="skel" style="width:7px;height:7px;border-radius:50%;flex-shrink:0"></div>
              <div class="skel" style="width:44px;height:13px;border-radius:4px"></div>
              <div class="skel" style="flex:1;height:13px;border-radius:4px"></div>
              <div class="skel" style="width:60px;height:11px;border-radius:4px"></div>
            </div>`).join("")}
        </div>`;
    }
  }

  // UX2: Rooms tab detail rows — patch in-place like overview rooms
  _patchRoomsTab() {
    const root = this.shadowRoot;
    if (this._tab !== "rooms") return;
    // 2026-09-07 audit fix (4.3): don't yank the tab out from under an
    // in-progress slider drag — a poll landing mid-drag used to rebuild the
    // whole tab via innerHTML, which reset the slider's own DOM node (and
    // whatever value the user was in the middle of dragging to) on every
    // 60 s tick. Defer this rebuild; the next poll after release re-syncs.
    if (this._roomsTabDragging) return;
    // v0.66.0: same for a number field being edited — a rebuild would throw
    // away what the user is typing before they press "Gem".
    const focused = root.activeElement;
    if (focused && focused.closest?.(".rooms-detail-container")
        && focused.matches?.("input[type='number'], select")) return;
    // Find the rooms detail section — rebuild its inner content surgically
    const container = root.querySelector(".rooms-detail-container");
    if (!container) return;
    const rooms = this._data?.rooms ?? [];
    const heatingCount = rooms.filter(r => (r.valve_position ?? 0) > 0).length;
    // Update badge
    const badge = root.querySelector(".rooms-detail-badge");
    if (badge) badge.textContent = this._t("rooms.heating_badge", { heating: heatingCount, total: rooms.length });
    // Rebuild rows (they're cheap — just text + one bar per room)
    container.innerHTML = rooms.length
      ? rooms.map(r => this._roomDetailRowHTML(r)).join("")
      : `<div class="empty">${this._t("overview.no_rooms")}</div>`;
    // The innerHTML rebuild above drops any listeners the previous rows
    // had — re-wire the manual-control and B18 Fase 3 grouping controls.
    this._attachRoomDetailEvents();
  }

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
          btn.textContent = "✓ " + this._t("rooms.sent");
          setTimeout(() => { btn.textContent = this._t("rooms.set"); btn.classList.remove("sending"); }, 2000);
        } catch (e) {
          btn.textContent = this._t("rooms.error") + " ✗";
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
        btn.textContent = "↺ ...";
        try {
          await this._hass.callWS({
            type: "heat_manager/set_room_temp",
            room_name: roomName,
            temperature: null,   // null = restore schedule
            duration_min: 0,
          });
          btn.textContent = "↺ " + this._t("ctrl.ok");
        } catch (e) {
          btn.textContent = "↺ " + this._t("rooms.error");
          this._showToast(this._t("rooms.reset_failed", { room: roomName }), "error"); // v0.3.9
          console.error("[HeatManager] reset_room_temp failed:", e);
        }
        setTimeout(() => { btn.textContent = "↺ " + this._t("rooms.back_to_auto"); }, 1500);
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
        btn.textContent = "⚡ ...";
        try {
          await this._hass.callService("heat_manager", "force_room_on", {
            room_name: roomName,
          });
          btn.textContent = "⚡ " + this._t("ctrl.ok");
        } catch (e) {
          btn.textContent = "⚡ " + this._t("rooms.error");
          this._showToast(this._t("rooms.force_failed", { room: roomName }), "error");
          console.error("[HeatManager] force_room_on failed:", e);
        }
        setTimeout(() => { btn.textContent = "⚡ " + this._t("rooms.force_on"); }, 1500);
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
        globalResetBtn.textContent = "↺ ...";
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
        globalResetBtn.textContent = "↺ " + this._t("rooms.all_back_to_auto");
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
  }

  // G) History tab: patch timestamp label + re-render rows after fresh fetch
  _patchHistoryTab() {
    const root = this.shadowRoot;
    if (this._tab !== "history") return;
    const container = root.querySelector(".hist-container");
    if (!container || this._historyLoading) return;
    container.innerHTML = this._historyRowsHTML();
    const tsEl = root.querySelector("#hist-fetched-at");
    if (tsEl && this._historyFetchedAt) {
      const hh = String(this._historyFetchedAt.getHours()).padStart(2,"0");
      const mm = String(this._historyFetchedAt.getMinutes()).padStart(2,"0");
      tsEl.textContent = this._t("history.updated_at", { time: `${hh}:${mm}` });
    }
    // v0.3.9: keep filter chip active-state in sync.
    const filterRow = root.querySelector("#hist-filter-row");
    if (filterRow) filterRow.innerHTML = this._historyFilterChipsHTML();
  }

  // ── Actions ───────────────────────────────────────────────────────────────

  // v0.74.6: duration chooser shown under the controller buttons on Boost.
  _pickBoostDuration(btn) {
    const wrap = btn.closest(".ctrl-btns-wrap");
    if (!wrap) return;
    wrap.querySelector("#boost-picker")?.remove();
    const box = document.createElement("div");
    box.id = "boost-picker";
    box.className = "boost-picker";
    box.innerHTML = `
      <span class="boost-picker-label">${this._t("ctrl.boost_pick")}</span>
      <button class="ctrl-btn ctrl-btn-boost" data-boost-min="60">${this._t("ctrl.dur_1h")}</button>
      <button class="ctrl-btn ctrl-btn-boost" data-boost-min="90">${this._t("ctrl.boost_1_5h")}</button>
      <button class="ctrl-btn ctrl-btn-boost" data-boost-min="120">${this._t("ctrl.dur_2h")}</button>
      <button class="ctrl-btn" data-boost-min="cancel">${this._t("ctrl.boost_cancel")}</button>`;
    const row = btn.closest(".ctrl-btn-row") ?? wrap;
    row.insertAdjacentElement("afterend", box);
    box.addEventListener("click", async (e) => {
      const choice = e.target.closest("button[data-boost-min]");
      if (!choice) return;
      box.remove();
      if (choice.dataset.boostMin === "cancel") return;
      await this._boostCall(btn, Number(choice.dataset.boostMin));
    });
  }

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
  }

  // v0.74.6: Tænd and Sluk need two presses. The first press arms the button
  // and swaps its label; a second press within 3 s runs onConfirm. Off used to
  // do this inline; both buttons now share it.
  _armedClick(btn, confirmText, onConfirm) {
    if (btn.dataset.armed === "1") {
      clearTimeout(btn._armTimer);
      delete btn.dataset.armed;
      btn.textContent = btn.dataset.origLabel;
      onConfirm();
      return;
    }
    btn.dataset.origLabel = btn.dataset.origLabel || btn.textContent;
    btn.dataset.armed = "1";
    btn.textContent = confirmText();
    btn._armTimer = setTimeout(() => {
      delete btn.dataset.armed;
      btn.textContent = btn.dataset.origLabel;
    }, 3000);
  }

  async _setController(state) {
    try {
      await this._hass.callService("heat_manager", "set_controller_state", { state });
      if (this._data) { this._data.controller_state = state; if (state === "on") this._data.manual_away = false; }
      this._lastCtrlState = state;
      this._patchController();
      this._patchControllerHero();
      this._patchTopbarBadge();
      this._startPauseCountdown();
      // v0.74.6: pull fresh state so the box shows the new controller state
      // without a page reload.
      setTimeout(() => this._load(), 300);
    } catch (e) {
      console.error("[HeatManager]", e);
      this._showToast(this._t("toast.controller_failed"), "error");
    }
  }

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
  }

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
  }

  async _resume() {
    try {
      await this._hass.callService("heat_manager", "resume", {});
      if (this._data) { this._data.controller_state = "on"; this._data.pause_remaining = 0; }
      this._lastCtrlState = "on";
      clearInterval(this._pauseTimer);
      this._patchController();
      this._patchControllerHero();
      this._patchTopbarBadge();
    } catch (e) {
      console.error("[HeatManager]", e);
      this._showToast(this._t("toast.resume_failed"), "error");
    }
  }

  // ── Helpers ───────────────────────────────────────────────────────────────

  _esc(s) { return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }

  // State labels & colours — heat semantics
  // v0.59.0: "Normal" → "Auto" and "Override" → "Manuel", so the pill
  // itself answers "is this room automatic or manual?". withSource adds
  // who holds it manual (Rum tab); the Oversigt cards show the source on
  // their own info line instead to keep the pill short.
  _stateLabel(s, source, withSource = true) {
    if (s === "override") {
      const src = withSource ? this._overrideSourceName(source) : null;
      return src ? this._t("state.override_with_source", { source: src }) : this._t("state.override");
    }
    return ["normal", "away", "window_open", "pre_heat"].includes(s) ? this._t(`state.${s}`) : (s ?? "–");
  }
  _overrideSourceName(src) {
    return ["remote", "panel", "switch", "trv"].includes(src) ? this._t(`source.${src}`) : null;
  }
  _overrideSourceIcon(src) {
    return ({ remote:"📡", panel:"🖥", switch:"🔘", trv:"🎚" })[src] ?? "✋";
  }
  // v0.65.3: translated label for NET-TRV's netatmo_setpoint_mode, with the
  // manual setpoint's end time when Netatmo reports one. "" when the
  // attribute is missing (core netatmo) so the caller can fall back.
  _netatmoModeLabel(room) {
    const mode = room.cloud_setpoint_mode;
    if (!mode) return "";
    const code  = mode === "home" ? "schedule" : mode;
    const label = ["schedule", "manual", "max", "away", "hg", "off"].includes(code)
      ? this._t(`netatmo_mode.${code}`) : mode;
    const until = room.cloud_setpoint_end_time ? this._hhmm(room.cloud_setpoint_end_time) : "";
    return until && (mode === "manual" || mode === "max") ? this._t("netatmo_mode.until", { mode: label, time: until }) : label;
  }

  // "20:42" from an ISO timestamp, in the browser's local time.
  _hhmm(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    if (isNaN(d.getTime())) return null;
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }
  // One line under a manual room: who holds it manual and until when.
  _overrideInfoText(room) {
    if (room?.state !== "override") return "";
    const src   = room.override_source;
    const name  = this._overrideSourceName(src) ?? this._t("state.override");
    const until = this._hhmm(room.override_expires_at);
    const since = this._hhmm(room.override_since);
    const parts = [`${this._overrideSourceIcon(src)} ${name}`];
    if (room.manual_temp != null) parts.push((Math.round(room.manual_temp * 10) / 10) + "°C");
    if (since) parts.push(this._t("override_info.since", { time: since }));
    parts.push(until ? this._t("override_info.until", { time: until }) : this._t("override_info.no_expiry"));
    return parts.join(" · ");
  }
  _stateColor(s) {
    return ({ normal:"#f97316", away:"#64748b", window_open:"#ef4444", pre_heat:"#0ea5e9", override:"#a855f7" })[s] ?? "#64748b";
  }
  _stateGradient(s) {
    return ({
      normal:      "linear-gradient(135deg,rgba(249,115,22,0.18) 0%,rgba(249,115,22,0.04) 100%)",
      away:        "linear-gradient(135deg,rgba(100,116,139,0.15) 0%,rgba(100,116,139,0.04) 100%)",
      window_open: "linear-gradient(135deg,rgba(239,68,68,0.18) 0%,rgba(239,68,68,0.04) 100%)",
      pre_heat:    "linear-gradient(135deg,rgba(14,165,233,0.15) 0%,rgba(14,165,233,0.04) 100%)",
      override:    "linear-gradient(135deg,rgba(168,85,247,0.15) 0%,rgba(168,85,247,0.04) 100%)",
    })[s] ?? "linear-gradient(135deg,rgba(100,116,139,0.1) 0%,transparent 100%)";
  }

  // v0.9.0: self-reporting diagnostics — short translated tags for the neutral
  // blocking_sources codes the backend sends (coordinator.get_room_blocking_sources).
  _blockingLabel(src) {
    return ["controller_off", "controller_pause", "window", "presence"].includes(src)
      ? this._t(`blocking.${src}`) : src;
  }

  // v0.9.0: Konfiguration tab — read-only display label for a room's sync
  // mode (the config-flow wizard remains the way to actually set this).
  _syncModeLabel(mode) {
    return ["disabled", "mirror", "lock"].includes(mode) ? this._t(`sync_mode.${mode}`) : mode;
  }

  // Per-room blocking sources, minus whatever the room's own state pill
  // already communicates (window_open/away) — surfaces only the otherwise
  // invisible controller-level reasons on the room card itself.
  _roomExtraBlocking(room) {
    const src = room.blocking_sources ?? [];
    return src.filter(s => {
      if (s === "window" && room.state === "window_open") return false;
      if (s === "presence" && room.state === "away") return false;
      return true;
    });
  }

  // v0.3.9: event-type metadata for the Historik filter chips + hist-dot colour.
  // Covers every event_type written via coordinator.log_event() across the
  // engines (normal, away, window_open, override, boost, manual).
  _eventTypeInfo(type) {
    const colors = ({
      all:         "#94a3b8",
      normal:      "#f97316",
      away:        "#64748b",
      window_open: "#ef4444",
      boost:       "#c084fc",
      manual:      "#0ea5e9",
      override:    "#a855f7",
      // 2026-09-11 door feature: interior door open/close events, logged by
      // DoorEngine with event_type="door" — kept separate from window_open
      // (an interior door has no heat-suppression meaning, see
      // engine/door_engine.py) so the "Vindue" filter isn't diluted with
      // unrelated internal door traffic.
      door:        "#14b8a6",
    });
    return colors[type]
      ? { label: this._t(`event_type.${type}`), color: colors[type] }
      : { label: type ?? "–", color: "#64748b" };
  }

  // Filter chip row for the Historik tab. Active filter highlighted with its
  // own colour; click handling lives in _attachEvents().
  _historyFilterChipsHTML() {
    const types = ["all","normal","away","window_open","door","boost","manual","override"];
    return types.map(t => {
      const info   = this._eventTypeInfo(t);
      const active = this._historyFilter === t;
      const style  = active
        ? `background:${info.color}22;color:${info.color};border-color:${info.color}66`
        : "";
      return `<button class="hist-filter-chip${active ? " active" : ""}" data-filter="${t}" style="${style}">${info.label}</button>`;
    }).join("");
  }

  _ctrlIcon(s) { return ({ on:"🔥", pause:"⏸", off:"❄️" })[s] ?? "●"; }
  _ctrlTitle(s) { return ["on", "pause", "off", "away"].includes(s) ? this._t(`ctrl.title.${s}`) : s; }
  _heroState(ctrl) { return ctrl === "on" && this._awayActive() ? "away" : ctrl; }
  // v0.74.5: away is on when the user pressed Fravær or presence/alarm applied it.
  _awayActive() { return !!(this._data?.manual_away || this._data?.away_active); }

  // v0.71.0: health_label is "good"/"ok"/"poor" (older backends sent the
  // Danish "god"/"ok"/"dårlig" — still accepted).
  _healthColor(label) {
    if (label === "poor" || label === "dårlig") return "var(--red)";
    if (label === "ok") return "var(--amber)";
    return "var(--sub)";
  }

  // v0.3.9: effective_season (dormant/waking/active) → label + icon + colour.
  // Used for the controller-hero meta-chip and the auto-off "Effektiv sæson"
  // card. Distinct from calendar_season/season_mode (winter/spring/...).
  _effSeasonInfo(season) {
    const info = ({
      dormant: { icon: "😴", color: "#64748b" },
      waking:  { icon: "🌅", color: "#eab308" },
      active:  { icon: "🔥", color: "#f97316" },
    })[season];
    return info ? { ...info, label: this._t(`eff_season.${season}`) } : { label: "–", icon: "•", color: "#64748b" };
  }

  // 2026-09-11: house-level rollup of the same cloud_preset_mode/
  // cloud_selected_schedule fields _roomDetailRowHTML() already shows per
  // room (see netatmoHTML there). null when no room has Netatmo cloud data
  // at all (Zigbee-only setup); { label, title } otherwise — title is only
  // set (and non-empty) when rooms disagree, so the chip can flag "Blandet"
  // rather than silently picking one room's value and presenting it as the
  // whole house's state.
  _netatmoCloudSummary() {
    const rooms = (this._data?.rooms ?? []).filter(
      r => r.cloud_preset_mode || r.cloud_selected_schedule
    );
    if (!rooms.length) return null;
    const modes  = [...new Set(rooms.map(r => r.cloud_preset_mode).filter(Boolean))];
    const scheds = [...new Set(rooms.map(r => r.cloud_selected_schedule).filter(Boolean))];
    if (modes.length > 1 || scheds.length > 1) {
      const detail = rooms
        .map(r => `${r.name}: ${r.cloud_preset_mode ?? "–"}${r.cloud_selected_schedule ? ` (${r.cloud_selected_schedule})` : ""}`)
        .join(", ");
      return { label: this._t("ctrl.netatmo_mixed"), title: detail };
    }
    const mode  = modes[0] ?? "–";
    const sched = scheds[0];
    return { label: `${mode}${sched ? ` (${sched})` : ""}`, title: "" };
  }

  // v0.3.9 (B15): small pill showing which TRV protocol a room uses.
  // room.trv_type comes from websocket.py's get_state room payload.
  _trvBadgeHTML(trvType, netatmoBackend = null) {
    const info = ({
      netatmo: { label: "Netatmo", color: "#0ea5e9" },
      zigbee:  { label: "Zigbee",  color: "#22c55e" },
    })[trvType] ?? { label: trvType ?? "–", color: "#64748b" };
    // v0.67.7: which integration owns the Netatmo valve (detected per valve
    // from the entity registry) — "Netatmo · NET-TRV" / "Netatmo · core".
    if (trvType === "netatmo" && netatmoBackend) {
      const backend = ({ net_trv: "NET-TRV", netatmo: "core" })[netatmoBackend];
      if (backend) info.label = `Netatmo · ${backend}`;
    }
    return `<span style="font-size:9px;font-weight:700;padding:2px 6px;border-radius:4px;background:${info.color}1f;color:${info.color}">${info.label}</span>`;
  }

  _climateTemp(id) {
    const t = this._hass?.states?.[id]?.attributes?.current_temperature;
    return t != null ? (Math.round(t * 10) / 10) + "°C" : null;
  }
  _climateSetpoint(id) {
    const t = this._hass?.states?.[id]?.attributes?.temperature;
    return t != null ? (Math.round(t * 10) / 10) + "°C" : null;
  }

  // Fase 2 (2026-09-11): Heat Manager's own resolved target (comfort_temp +
  // schedule_override + room_offset + setback — coordinator.
  // get_room_target_temp()) is the authoritative "Target Temp" value. Before
  // this, "Target Temp" read the cloud climate entity's own live 'temperature'
  // attribute via _climateSetpoint() — after the B21 fix (PID no longer
  // writes comfort_temp to that entity for Netatmo rooms) that attribute no
  // longer reflects what Heat Manager is actually asking for, so leaving
  // this unchanged would have silently reintroduced exactly the confusion
  // B21 fixed, just moved into the panel. See
  // audit/heat_manager_target_temp_analysis_2026-09-11.md. Falls back to
  // the old live-cloud-read only if target_temp is unexpectedly absent
  // (e.g. an older backend payload during a rolling update).
  _roomSetpoint(room) {
    // Manual override: show the temperature the user set, not the comfort target.
    if (room?.state === "override" && room?.manual_temp != null) {
      return (Math.round(room.manual_temp * 10) / 10) + "°C";
    }
    if (room?.target_temp != null) {
      return (Math.round(room.target_temp * 10) / 10) + "°C";
    }
    return room?.climate_entity ? this._climateSetpoint(room.climate_entity) : null;
  }

  // ── CSS ───────────────────────────────────────────────────────────────────

  // ── HTML components ───────────────────────────────────────────────────────

  // NB: a client-side _cloudStatus() used to live here, re-deriving Netatmo
  // cloud/gateway health from raw hass.states for #cloud-chip/#health-chip.
  // Removed in v0.32.0 — the same algorithm now runs once, server-side, in
  // websocket_payload.py's build_active_issues(), which the new status center
  // reads via `active_issues` (see _activeIssues()/_patchStatusCenter()
  // above). A full-width _cloudBannerHTML() was already removed here
  // earlier (2026-09, superseded by the topbar chips this removes in turn).

  _topbarHTML() {
    const d      = this._data;
    const ctrl   = d?.controller_state ?? "unknown";
    const bColors = {
      on:    { bg:"rgba(249,115,22,0.2)",  color:"#fed7aa", border:"#f97316" },
      pause: { bg:"rgba(234,179,8,0.15)",  color:"#fef08a", border:"#ca8a04" },
      off:   { bg:"rgba(148,163,184,0.1)", color:"#94a3b8", border:"rgba(148,163,184,0.3)" },
    };
    const bc = bColors[ctrl] ?? bColors.off;

    return `
      <div class="header">
        <div class="header-icon"></div>
        <div class="header-text">
          <h1>Heat Manager</h1>
          <!-- v0.60.1: controller badge moved under the title (was beside
               the status field); the old outdoor/season/weather sub-line is
               gone — outdoor temp and weather now live in the smart line,
               season in the Controller section. -->
          <div id="topbar-badge" class="topbar-badge"
            style="background:${bc.bg};color:${bc.color};border-color:${bc.border}">
            <div class="badge-dot" style="background:${bc.color}"></div>
            ${this._ctrlTitle(this._heroState(ctrl))}
          </div>
        </div>
        ${this._smartLineHTML()}
        <button class="header-refresh" data-action="refresh">↻ ${this._t("common.refresh")}</button>
        <div class="app-version" title="${this._t("header.version_title")}">v${this._esc(d?.version ?? "–")}</div>
      </div>
      <div class="tabs" role="tablist">${[
        { id:"overview", label:this._t("tabs.overview") },
        { id:"rooms",    label:this._t("tabs.rooms")    },
        { id:"history",  label:this._t("tabs.history")  },
        { id:"config",   label:this._t("tabs.config")   },
      ].map(t => `<button class="tab${this._tab===t.id?" active":""}" data-tab="${t.id}" role="tab" aria-selected="${this._tab===t.id}">${t.label}</button>`).join("")}</div>`;
  }

  _controllerSectionHTML() {
    const ctrl      = this._data?.controller_state ?? "unknown";
    const season    = this._data?.season_mode ?? "auto";
    const otemp     = this._data?.outdoor_temp;
    const pauseLeft = this._data?.pause_remaining ?? 0;
    const showPause = ctrl === "pause" && pauseLeft > 0;
    const eff       = this._effSeasonInfo(this._data?.effective_season); // v0.3.9
    // 2026-09-11: Flemming asked for the same "Netatmo: manual (Vinter)"
    // info the room-detail rows already show (netatmoHTML in
    // _roomDetailRowHTML — cloud_preset_mode + cloud_selected_schedule)
    // surfaced once at house level too, not just per room. A Netatmo Home
    // has exactly one active schedule, so in the normal case every Netatmo
    // room agrees — this only disagrees mid-transition (one room's cloud
    // state hasn't polled through yet) or if a room's preset was flipped
    // individually via its own select.<room>_netatmo_preset_mode entity.
    const netatmoSummary = this._netatmoCloudSummary();

    // Ring: fully lit = ON (amber), half = PAUSE (yellow), empty = OFF (grey)
    const r          = 38;
    const circ       = 2 * Math.PI * r;
    const fill       = ctrl === "on" ? circ : ctrl === "pause" ? circ * 0.5 : 0;
    const dashOffset = circ - fill;
    const ringColor  = ctrl === "on" ? "#f97316" : ctrl === "pause" ? "#eab308" : "#475569";

    // v0.9.0: blocking-sources indicator. B18 Fase 3 removed the old
    // global group_offset here — offset/group controls are per-room now,
    // see _roomDetailRowHTML().
    const blockingSrc  = this._data?.blocking_sources ?? [];

    return `
      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("ctrl.section")}</div>
          <div class="section-box-badge ctrl-status-badge" style="background:${ringColor}22;color:${ringColor}">
            ${this._ctrlTitle(this._heroState(ctrl))}
          </div>
        </div>

        <div class="ctrl-hero">
          <div class="ctrl-ring-wrap">
            <svg class="ctrl-ring-svg" viewBox="0 0 100 100">
              <circle class="ctrl-ring-bg"   cx="50" cy="50" r="${r}" />
              <circle class="ctrl-ring-fill" cx="50" cy="50" r="${r}"
                stroke="${ringColor}"
                stroke-dasharray="${circ}"
                stroke-dashoffset="${dashOffset}" />
            </svg>
            <div class="ctrl-ring-center">
              <div class="ctrl-ring-icon">${this._ctrlIcon(ctrl)}</div>
            </div>
          </div>
          <div class="ctrl-info">
            <div class="ctrl-title" style="color:${ringColor}">${this._ctrlTitle(this._heroState(ctrl))}</div>
            <div class="ctrl-sub">${this._t("ctrl.rooms_configured", { count: (this._data?.rooms ?? []).length })}</div>
            <div class="ctrl-blocking-row" id="ctrl-blocking-row" style="display:${blockingSrc.length ? "flex" : "none"}">⛔ ${this._esc(blockingSrc.map(s => this._blockingLabel(s)).join(", "))}</div>
            <div class="ctrl-meta-row">
              <div class="ctrl-meta-chip ctrl-chip-outdoor">
                🌡️ <span>${this._t("ctrl.outdoor")}</span>
                <strong>${otemp != null ? Math.round(otemp) + "°C" : "–"}</strong>
              </div>
              <div class="ctrl-meta-chip ctrl-chip-season">
                🍂 <span>${this._t("ctrl.season")}</span>
                <select class="ctrl-season-select" data-action="change-season-mode" title="${this._t("ctrl.season_title")}">
                  ${["auto", "winter", "spring", "summer", "autumn"].map(s =>
                    `<option value="${s}" ${season === s ? "selected" : ""}>${this._t(`season.${s}`)}</option>`).join("")}
                </select>
              </div>
              <div class="ctrl-meta-chip ctrl-chip-status">
                ${eff.icon} <span>${this._t("ctrl.status")}</span>
                <strong>${eff.label}</strong>
              </div>
              ${netatmoSummary ? `
              <div class="ctrl-meta-chip ctrl-chip-netatmo" ${netatmoSummary.title ? `title="${this._esc(netatmoSummary.title)}"` : ""}>
                🛰️ <span>Netatmo</span>
                <strong>${this._esc(netatmoSummary.label)}</strong>
              </div>` : ""}
            </div>
          </div>
        </div>

        <div class="ctrl-btns-wrap">
          <div class="ctrl-btn-row">
            <button id="ctrl-btn-on"    class="ctrl-btn" data-action="on">🔥 ${this._t("ctrl.btn_on")}</button>
            <button id="ctrl-btn-pause" class="ctrl-btn" data-action="pause">⏸ ${this._t("ctrl.btn_pause")}</button>
            <button id="ctrl-btn-off"   class="ctrl-btn" data-action="off">❄️ ${this._t("ctrl.btn_off")}</button>
            <button id="ctrl-btn-away" class="ctrl-btn" data-action="away"
              title="${this._t("ctrl.away_title")}">🏠 ${this._t("ctrl.btn_away")}</button>
            <button id="ctrl-btn-boost" class="ctrl-btn ctrl-btn-boost" data-action="boost"
              title="${this._t("ctrl.boost_title")}">⚡ ${this._t("ctrl.btn_boost")}</button>
          </div>
          <div class="ctrl-pause-row">
            <span class="ctrl-pause-label">${this._t("ctrl.pause_duration")}</span>
            <select class="ctrl-pause-select" id="pause-dur">
              <option value="30">${this._t("ctrl.dur_30m")}</option>
              <option value="60">${this._t("ctrl.dur_1h")}</option>
              <option value="120" selected>${this._t("ctrl.dur_2h")}</option>
              <option value="240">${this._t("ctrl.dur_4h")}</option>
              <option value="480">${this._t("ctrl.dur_tomorrow")}</option>
            </select>
          </div>
        </div>

        <div id="pause-bar" class="pause-bar" style="display:${showPause?"flex":"none"}">
          <span id="pause-bar-text" class="pause-bar-text">⏸ ${this._t("ctrl.pause_left", { minutes: pauseLeft })}</span>
          <button class="resume-btn" data-action="resume">${this._t("ctrl.resume_now")}</button>
        </div>
      </div>`;
  }

  // ── v0.60.0: smart status line ───────────────────────────────────────────
  //
  // One line under the header replaces both the v0.32 status center and the
  // v0.59 mode bar. It always shows the single most important thing right
  // now as a plain-language sentence, with a tile (icon, or a countdown ring
  // when something will end on its own), a sub-line with context and
  // forecasts, and the actions that make sense for exactly that situation.
  // Several things at once → the line rotates every 6 s (paused on hover);
  // critical problems are pinned and never rotate away. A remote press is
  // acknowledged for 10 s with what was done and which rooms were skipped.
  // Clicking the line folds out everything: manual rooms, warnings (with
  // "hide for 1 hour"), a plain-language "why" for every room, and the
  // latest events.

  _smartLineHTML() {
    return `
      <div id="smart-line" class="sl tone-ok">
        <div class="sl-main" data-sl="toggle" role="button" tabindex="0" aria-expanded="false" aria-live="polite"></div>
        <div class="sl-detail" hidden></div>
      </div>`;
  }

  // "1 t 22 min" / "22 min" / "under 1 min"
  _durText(ms) {
    const min = Math.max(0, Math.round(ms / 60000));
    if (min < 1) return this._t("dur.under_1m");
    const h = Math.floor(min / 60), m = min % 60;
    return h ? (m ? this._t("dur.h_m", { h, m }) : this._t("dur.h", { h })) : this._t("dur.m", { m });
  }

  _fmtTemp(v) {
    return v == null || isNaN(v) ? "–" : `${(Math.round(v * 10) / 10).toString().replace(".", this._t("common.decimal_sep"))}°`;
  }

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
  }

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
  }

  _roomStateWord(state) {
    return ["window_open", "away", "pre_heat"].includes(state) ? this._t(`state_word.${state}`) : state;
  }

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
  }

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
  }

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
  }

  _slRingSVG(fraction, tone) {
    const c = 119.38;
    const off = (c * (1 - fraction)).toFixed(1);
    return `<svg class="sl-ring" viewBox="0 0 44 44" aria-hidden="true">
      <circle cx="22" cy="22" r="19" fill="none" class="sl-ring-track" stroke-width="3"/>
      <circle cx="22" cy="22" r="19" fill="none" class="sl-ring-fill tone-${tone}" stroke-width="3" stroke-linecap="round"
        stroke-dasharray="${c}" stroke-dashoffset="${off}" transform="rotate(-90 22 22)"/>
    </svg>`;
  }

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

    box.className = `sl tone-${m.tone}${this._slOpen ? " open" : ""}${ack ? " ack" : ""}`;
    const main = box.querySelector(".sl-main");
    main.setAttribute("aria-expanded", String(!!this._slOpen));
    const tile = `<div class="sl-tile">${m.ring != null ? this._slRingSVG(m.ring, m.tone) : ""}<span class="sl-icon">${this._esc(m.icon)}</span></div>`;
    const subs = m.subs?.length ? `<div class="sl-sub">${m.subs.map(s => `<span>${this._esc(s)}</span>`).join("")}</div>` : "";
    const actions = (m.actions ?? []).map(a =>
      `<button class="sl-btn act-${a.act}" data-sl-act="${a.act}"${a.id ? ` data-sl-id="${this._esc(a.id)}"` : ""}>${this._esc(a.label)}</button>`).join("");
    const dots = pool.length > 1
      ? `<div class="sl-dots">${pool.map((_, i) => `<button class="sl-dot${i === this._slIndex ? " on" : ""}" data-sl-dot="${i}" aria-label="${this._t("sl.message_n_of", { n: i + 1, total: pool.length })}"></button>`).join("")}</div>`
      : "";
    const others = this._activeIssues().filter(i => i.severity !== "info").length;
    main.innerHTML = `${tile}
      <div class="sl-body"><div class="sl-title">${this._esc(m.title)}</div>${subs}</div>
      ${actions ? `<div class="sl-actions">${actions}</div>` : ""}
      ${dots}
      <span class="sl-chev" aria-hidden="true">${others && !this._slOpen ? `<span class="sl-badge">${others}</span>` : ""}${this._slOpen ? "▴" : "▾"}</span>`;

    const detail = box.querySelector(".sl-detail");
    detail.hidden = !this._slOpen;
    if (this._slOpen) detail.innerHTML = this._smartDetailHTML();

    this._startSmartRotation(pool.length > 1 && !ack);
    if (ack) this._scheduleAckEnd();
  }

  _smartDetailHTML() {
    const d = this._data ?? {};
    const rooms = d.rooms ?? [];
    const sections = [];

    const manual = rooms.filter(r => r.state === "override");
    if (manual.length) {
      sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_control")}</div>${manual.map(r => {
        const since = this._hhmm(r.override_since), until = this._hhmm(r.override_expires_at);
        return `<div class="sl-row"><span class="sl-row-icon">${this._overrideSourceIcon(r.override_source)}</span>
          <span class="sl-row-text">${this._esc(r.name)} · ${this._esc((this._overrideSourceName(r.override_source) ?? this._t("why.manual_change")).toLowerCase())}</span>
          <span class="sl-row-meta">${since ? this._t("sl.since", { time: since }) : ""}${until ? this._t("sl.auto_at", { time: until }) : this._t("sl.no_expiry_short")}</span></div>`;
      }).join("")}</div>`);
    }

    const issues = this._activeIssues().filter(i => i.severity !== "info");
    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_warnings")}</div>${issues.length ? issues.map(i => `
      <div class="sl-row sev-${i.severity}${i.snoozed ? " snoozed" : ""}">
        <span class="sl-row-icon">${this._esc(i.icon ?? "!")}</span>
        <span class="sl-row-text">${this._esc(this._issueText(i))}</span>
        ${i.snoozed
          ? `<span class="sl-row-meta">${this._t("sl.hidden_until", { time: this._hhmm(i.snoozed_until) ?? "" })}</span><button class="sl-btn small" data-sl-act="unsnooze" data-sl-id="${this._esc(i.id)}">${this._t("sl.show")}</button>`
          : (i.severity === "warning" && i.id ? `<button class="sl-btn small" data-sl-act="snooze" data-sl-id="${this._esc(i.id)}">${this._t("sl.hide_1h")}</button>` : "")}
      </div>`).join("") : `<div class="sl-empty">${this._t("sl.no_warnings")}</div>`}</div>`);

    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_why")} <span class="sl-sec-hint">${this._t("sl.click_details")}</span></div>${rooms.map(r => {
      const why = this._roomWhy(r);
      const open = this._slWhyOpen?.has(r.name);
      return `<div class="sl-why tone-${why.tone}${open ? " open" : ""}" data-sl-why="${this._esc(r.name)}" role="button" tabindex="0" aria-expanded="${open}">
        <div class="sl-why-head"><span class="sl-why-name">${this._esc(r.name)}</span><span class="sl-why-short">${this._esc(why.short)}</span></div>
        ${open ? `<div class="sl-why-long">${this._esc(why.long)}</div>` : ""}
      </div>`;
    }).join("")}</div>`);

    const events = (this._slEvents ?? []).slice(0, 5);
    sections.push(`<div class="sl-sec"><div class="sl-sec-title">${this._t("sl.sec_latest")}</div>${events.length ? events.map(e => `
      <div class="sl-row"><span class="sl-row-meta sl-time">${this._esc(e.time ?? "")}</span><span class="sl-row-text">${this._esc(this._eventText(e))}</span></div>`).join("")
      : `<div class="sl-empty">${this._t(this._slEventsLoading ? "sl.fetching" : "sl.no_events")}</div>`}</div>`);

    return sections.join("");
  }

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
  }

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
  }

  _scheduleAckEnd() {
    if (this._slAckTimer) return;
    const remaining = 10000 - (this._remoteActionAgeMs() ?? 10000) + 200;
    this._slAckTimer = setTimeout(() => {
      this._slAckTimer = null;
      this._patchSmartLine();
    }, Math.max(remaining, 200));
  }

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
  }

  // Age of the remote's last action in ms, or null. Allows a little clock
  // skew between HA and the browser.
  _remoteActionAgeMs() {
    const ts = this._data?.remote_last_action?.timestamp;
    const t = ts ? Date.parse(ts) : NaN;
    if (isNaN(t)) return null;
    const age = Date.now() - t;
    return age > -60000 ? Math.max(age, 0) : null;
  }

  _remotePulseActive() {
    const age = this._remoteActionAgeMs();
    return age != null && age < 15000;
  }

  _remotePulseRooms() {
    if (!this._remotePulseActive()) return new Set();
    return new Set(this._data?.remote_last_action?.rooms ?? []);
  }

  // Re-patch once the pulse window has passed so the room highlight goes
  // away without waiting for the next 60 s poll.
  _schedulePulseEnd() {
    if (this._pulseTimer || !this._remotePulseActive()) return;
    const remaining = 15000 - (this._remoteActionAgeMs() ?? 15000) + 250;
    this._pulseTimer = setTimeout(() => {
      this._pulseTimer = null;
      this._patchSmartLine();
      this._patchRooms();
    }, Math.max(remaining, 250));
  }

  // set hass() runs on every HA state change; the Hub "Control mode" and
  // "Status" sensors change whenever a room enters/leaves manual, a window
  // opens, boost/pause starts or the remote acts. Re-fetch right away
  // (debounced) instead of waiting up to 60 s for the next poll.
  _checkControlModeChange() {
    const states = this._hass?.states ?? {};
    // Look the entities up once they exist; while they don't (hass not set
    // yet, or an older backend without them) retry at most every 30 s
    // rather than scanning every state on every hass update.
    if (!this._controlModeEntityId && Date.now() >= (this._controlModeRetryAt ?? 0)) {
      this._controlModeEntityId = Object.keys(states).find(id =>
        id.startsWith("sensor.") && states[id]?.attributes?.override_sources !== undefined
          && Array.isArray(states[id]?.attributes?.manual_rooms)) ?? null;
      this._houseStatusEntityId = Object.keys(states).find(id =>
        id.startsWith("sensor.") && Array.isArray(states[id]?.attributes?.window_rooms)
          && states[id]?.attributes?.boost_remaining_min !== undefined) ?? null;
      if (!this._controlModeEntityId && this._hass) this._controlModeRetryAt = Date.now() + 30000;
    }
    const st = this._controlModeEntityId ? states[this._controlModeEntityId] : null;
    if (!st) return;
    const hs = this._houseStatusEntityId ? states[this._houseStatusEntityId] : null;
    const sig = st.state + "|" + JSON.stringify(st.attributes?.manual_rooms ?? [])
      + "|" + JSON.stringify(st.attributes?.override_sources ?? {})
      + "|" + JSON.stringify(st.attributes?.override_expires_at ?? {})
      + "|" + (st.attributes?.remote_last_action_at ?? "")
      + "|" + (hs ? hs.state + JSON.stringify(hs.attributes?.window_rooms ?? []) : "");
    if (this._controlModeSig === undefined) { this._controlModeSig = sig; return; }
    if (sig === this._controlModeSig) return;
    this._controlModeSig = sig;
    clearTimeout(this._modeRefreshTimer);
    this._modeRefreshTimer = setTimeout(() => {
      this._modeRefreshTimer = null;
      this._load();
    }, 500);
  }

  async _releaseOverrides() {
    try {
      const res = await this._hass.callWS({ type: "heat_manager/release_overrides" });
      const n = res?.rooms_released?.length ?? 0;
      this._showToast(n ? this._t("toast.released", { count: n }) : this._t("toast.already_auto"), "success");
    } catch (e) {
      this._showToast(this._t("toast.release_failed"), "error");
    }
    this._load();
  }

  // Build a single room card HTML string (with data-room-id for surgical patching).
  _roomCardHTML(room) {
    const state    = room.state ?? "normal";
    const color    = this._stateColor(state);
    const grad     = this._stateGradient(state);
    const label    = this._stateLabel(state, room.override_source, false);
    const overrideInfo = this._overrideInfoText(room);
    const pulseCls = this._remotePulseRooms().has(room.name) ? " remote-pulse" : "";
    const setpt    = this._roomSetpoint(room);
    const tempStr  = room.current_temp != null ? (Math.round(room.current_temp * 10) / 10) + "°C" : "–";
    const battery  = room.battery_level != null ? Math.round(room.battery_level) : null;
    const battStr  = battery != null ? `${battery}%` : "–";
    const battColor = battery == null ? "" : battery <= 15 ? "var(--red)" : battery <= 30 ? "var(--amber)" : "";
    const fillPct  = state === "normal" ? "100" : state === "away" ? "20" : state === "window_open" ? "50" : state === "pre_heat" ? "75" : "40";
    // C) Valve badge
    const valve    = room.valve_position != null ? Math.round(room.valve_position) : null;
    const isHeating = valve != null && valve > 0;
    const valveBadge = valve != null
      ? `<div class="room-valve-badge${isHeating ? " room-valve-heating" : ""}">${isHeating ? "🔥" : "❄"} ${valve}%</div>`
      : "";
    // Boost badge
    const boostBadge = room.boost_active
      ? `<div class="room-boost-badge">⚡ ${this._t("ctrl.btn_boost")}</div>`
      : "";
    // v0.9.0: blocking-sources badge (controller_off/controller_pause only —
    // window/presence are already shown via the state pill)
    const extraBlocking = this._roomExtraBlocking(room);
    const blockingBadge = extraBlocking.length
      ? `<div class="room-blocking-badge" title="${this._esc(extraBlocking.map(s => this._blockingLabel(s)).join(", "))}">⛔ ${this._esc(this._blockingLabel(extraBlocking[0]))}${extraBlocking.length > 1 ? ` +${extraBlocking.length - 1}` : ""}</div>`
      : "";
    // 2026-09-07 audit fix (5.2): `windows_open` (the raw sensor reading)
    // was already in the payload but never shown — a window physically
    // open during the configured close/open delay looked identical to a
    // fully closed one until the state pill actually flipped to
    // "Vindue åbent". Only shown for that in-between case.
    const windowPendingBadge = room.windows_open && state !== "window_open"
      ? `<div class="room-window-pending-badge" title="${this._t("room_card.window_pending_title")}">🪟 ${this._t("room_card.window_pending")}</div>`
      : "";
    // 2026-09-07 audit fix (5.2 follow-up): humidity/CO2 were already in the
    // payload (used by the Rum-detaljer tab) but never shown on the
    // Oversigt cards — same slim chip line, just here too.
    const humidityStr = room.humidity != null ? `${Math.round(room.humidity * 10) / 10}%` : null;
    const co2Str      = room.co2 != null ? `${Math.round(room.co2)} ppm` : null;
    const luxStr      = room.lux != null ? `${Math.round(room.lux)} lux` : null;
    const extraChips  = (humidityStr || co2Str || luxStr)
      ? `<div class="room-extra-chips">${humidityStr ? `<span>💧 ${humidityStr}</span>` : ""}${co2Str ? `<span>🫧 ${co2Str}</span>` : ""}${luxStr ? `<span>☀️ ${luxStr}</span>` : ""}</div>`
      : "";
    // 2026-09-07 audit fix (5.3): mold-risk badge (see websocket.py comment
    // at the mold_risk field for the algorithm).
    const moldBadge = room.mold_risk
      ? `<div class="room-mold-badge" title="${this._t("room_card.mold_title")}">⚠️ ${this._t("room_card.mold")}</div>`
      : "";
    // 2026-09-14 (punkt 4) — combined per-room health score, only shown
    // when it's below 100 so a fully healthy room stays badge-free.
    const healthColor = this._healthColor(room.health_label);
    const healthBadge = (room.health_score != null && room.health_score < 100)
      ? `<div class="room-health-badge" style="color:${healthColor}" title="${this._t("health.title")}">🩺 ${Math.round(room.health_score)}%</div>`
      : "";
    // 2026-09-07 audit fix (5.6/5.9): sync-mode, schedule and multi-TRV were
    // already in the payload (Rum-detaljer tab, config-only fields) but
    // absent from Oversigt — grouped into one compact meta row so they
    // don't push the valve/blocking badges further down the card.
    const metaBadges = [];
    if (room.sync_mode && room.sync_mode !== "disabled") {
      metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.sync_title")}">🔄 ${this._esc(this._syncModeLabel(room.sync_mode))}</span>`);
    }
    if (room.schedule_entity) {
      metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.schedule_title")}">🗓 ${this._t("room_card.schedule")}</span>`);
    }
    if (room.trv_count > 1) {
      metaBadges.push(`<span class="room-meta-badge" title="${this._t("room_card.valves_title")}">🔧 ${this._t("room_card.valves", { count: room.trv_count })}</span>`);
    }
    const metaRow = metaBadges.length ? `<div class="room-meta-row">${metaBadges.join("")}</div>` : "";
    // 2026-09-11 (monitoring-only rooms): a room with no TRV at all (e.g.
    // "Gang" — a hallway with only a temp sensor) always showed "Target Temp –"
    // and "Trv batt –", reading as something broken/missing rather than as
    // the deliberate, expected state of a room that has no TRV to have a
    // setpoint or a battery for. Only render those two boxes when the room
    // actually has one; "Rum temp" alone still applies (that's the whole
    // point of a monitoring-only room).
    const hasTrv = !!room.climate_entity;
    const tempsRowHTML = hasTrv
      ? `<div class="room-temps">
           <div class="room-temp-box">
             <div class="room-temp-val">${tempStr}</div>
             <div class="room-temp-lbl">${this._t("room_card.in_room")}</div>
           </div>
           <div class="room-temp-box">
             <div class="room-temp-val">${setpt ?? "–"}</div>
             <div class="room-temp-lbl">${this._t("room_card.target_now")}</div>
           </div>
           <div class="room-temp-box">
             <div class="room-temp-val" style="${battColor ? `color:${battColor}` : ""}">${battStr}</div>
             <div class="room-temp-lbl">${this._t("room_card.battery")}</div>
           </div>
         </div>`
      : `<div class="room-temps" style="grid-template-columns:1fr">
           <div class="room-temp-box">
             <div class="room-temp-val">${tempStr}</div>
             <div class="room-temp-lbl">${this._t("room_card.in_room")}</div>
           </div>
         </div>`;
    return `
      <div class="room-card state-${state}${pulseCls}" data-room-id="${this._esc(room.name)}"
           style="background:${grad};border-left-color:${color}">
        <div class="room-card-header">
          <div class="room-card-name">${this._esc(room.name)}</div>
          <div style="display:flex;align-items:center;gap:5px">
            ${boostBadge}
            <div class="room-state-pill" style="background:${color}22;color:${color}">${label}</div>
          </div>
        </div>
        <div class="room-override-info"${overrideInfo ? "" : " hidden"}>${this._esc(overrideInfo)}</div>
        ${tempsRowHTML}
        <div class="room-state-bar">
          <div class="room-state-fill" style="width:${fillPct}%;background:${color}"></div>
        </div>
        ${extraChips}
        ${valveBadge}
        ${moldBadge}
        ${healthBadge}
        ${blockingBadge}
        ${windowPendingBadge}
        ${metaRow}
      </div>`;
  }

  _roomsGridHTML(rooms) {
    if (!rooms?.length) return `<div class="empty">${this._t("overview.no_rooms")}</div>`;
    return `<div class="rooms-grid">${rooms.map(r => this._roomCardHTML(r)).join("")}</div>`;
  }

  _personsInnerHTML() {
    const persons = this._data?.persons ?? [];
    if (!persons.length) return `<div class="empty">${this._t("persons.none")}</div>`;
    return persons.map(p => {
      const isHome  = p.state === "home";
      const noTrack = p.tracking === false;
      const initials = (p.name ?? "?").substring(0,2).toUpperCase();
      const avCls    = noTrack ? "av-none" : isHome ? "av-home" : "av-away";
      const stColor  = noTrack ? "var(--sub)" : isHome ? "#fed7aa" : "var(--sub)";
      const stTxt    = this._t(noTrack ? "persons.follows_house" : isHome ? "persons.home" : "persons.not_home");
      return `
        <div class="person-row">
          <div class="avatar ${avCls}">${initials}</div>
          <div>
            <div class="person-name">${this._esc(p.name ?? "")}</div>
            ${noTrack ? `<div class="person-note">${this._t("persons.no_tracking")}</div>` : ""}
          </div>
          <div class="person-right">
            <div class="person-state" style="color:${stColor}">${stTxt}</div>
            ${p.since ? `<div class="person-since">${this._t("persons.since", { time: this._esc(p.since) })}</div>` : ""}
          </div>
        </div>`;
    }).join("");
  }

  _personsHTML() {
    return `<div id="persons-wrapper">${this._personsInnerHTML()}</div>`;
  }

  _autoOffInnerHTML() {
    const d      = this._data;
    const isOff  = d?.controller_state === "off";
    // 2026-09 audit fix: auto_off_reason was computed by the backend and
    // sent in every payload, but never actually displayed anywhere — the
    // "Slukket" badge below gave no clue *why*. Label only the two reasons
    // that actually fire (see AutoOffReason in const.py); "none" needs no
    // label since isOff is already false whenever it applies.
    const reasonLabel = ["season", "temperature"].includes(d?.auto_off_reason)
      ? this._t(`auto_off.reason_${d.auto_off_reason}`) : null;
    const calLabel = ["winter", "spring", "summer", "autumn"].includes(d?.calendar_season)
      ? this._t(`season.${d.calendar_season}`) : "–";
    // v0.3.9 fix: effective_season is dormant/waking/active, not a calendar
    // season — previously looked up in calMap and always showed "–".
    const eff      = this._effSeasonInfo(d?.effective_season);
    const otemp  = d?.outdoor_temp != null ? Math.round(d.outdoor_temp) + "°C" : "–";
    // v0.70.0: why the season is (not) "Opvågning" — the indoor wake sensor
    // AND the outdoor minimum both have to be met (SeasonEngine.wake_check).
    const wc = d?.wake_check;
    const fmtC = (v) => (v == null ? "–" : String(v).replace(".", this._t("common.decimal_sep")) + " °C");
    const wakeLine = wc
      ? this._t("auto_off.wake_line", {
          indoor: fmtC(wc.indoor),
          cmp_in: wc.indoor >= wc.threshold ? "≥" : "<",
          threshold: fmtC(wc.threshold),
          outdoor: fmtC(wc.outdoor),
          cmp_out: wc.outdoor == null || wc.outdoor >= wc.min_outdoor ? "≥" : "<",
          min_outdoor: fmtC(wc.min_outdoor),
        })
      : "";
    return `
      <div class="section-box-header">
        <div class="section-box-title">${this._t("auto_off.title")}</div>
        <div class="section-box-badge" style="background:${isOff?"rgba(239,68,68,0.15)":"rgba(249,115,22,0.15)"};color:${isOff?"#ef4444":"#f97316"}">
          ${isOff ? (reasonLabel ? this._t("auto_off.off_reason", { reason: reasonLabel }) : this._t("auto_off.off")) : this._t("auto_off.active")}
        </div>
      </div>
      <div class="autooff-grid">
        <div class="aocard">
          <div class="aocard-lbl">${this._t("auto_off.calendar_season")}</div>
          <div class="aocard-val">${calLabel}</div>
        </div>
        <div class="aocard">
          <div class="aocard-lbl">${this._t("auto_off.effective_season")}</div>
          <div class="aocard-val">${eff.icon} ${eff.label}</div>
          ${wakeLine ? `<div class="aocard-lbl" style="margin-top:4px;text-transform:none;letter-spacing:0">${this._esc(wakeLine)}</div>` : ""}
        </div>
        <div class="aocard">
          <div class="aocard-lbl">${this._t("auto_off.outdoor")}</div>
          <div class="aocard-val">${this._t("auto_off.outdoor_value", { temp: otemp, threshold: d?.auto_off_threshold ?? 18 })}</div>
        </div>
        <div class="aocard">
          <div class="aocard-lbl">${this._t("auto_off.days_above")}</div>
          <div class="aocard-val">${d?.auto_off_days ?? 0} / ${d?.auto_off_days_required ?? 5}</div>
        </div>
      </div>`;
  }

  _autoOffSectionHTML() {
    return `<div id="autooff-wrapper" class="section-box">${this._autoOffInnerHTML()}</div>`;
  }

  _historyRowsHTML() {
    const all = this._history?.events ?? [];
    const events = this._historyFilter === "all"
      ? all
      : all.filter(e => (e.type ?? "normal") === this._historyFilter);
    if (!events.length) {
      return `<div class="empty">${this._t(all.length ? "history.no_events_type" : "history.no_events")}</div>`;
    }
    return events.slice(0, 25).map(e => `
      <div class="hist-row">
        <div class="hist-dot" style="background:${this._eventTypeInfo(e.type ?? "normal").color}"></div>
        <div class="hist-time">${this._esc(e.time ?? "")}</div>
        <div class="hist-desc">${this._esc(this._eventText(e))}</div>
        <div class="hist-reason">${this._esc(this._eventReason(e))}</div>
      </div>`).join("");
  }

  // ── Tab builders ──────────────────────────────────────────────────────────

  // NB: _remoteLastActionHTML()/_patchRemoteLastAction() and the Oversigt-
  // only #remote-last-action-box they drove used to live here (2026-09-07
  // audit fix 5.4). Removed in v0.32.0 — coordinator.remote_last_action is
  // now one of the entries websocket_payload.py's build_active_issues() folds into
  // `active_issues` (same 30-min freshness window), so it shows in the
  // header status center from every tab instead of only Oversigt.

  _overviewHTML() {
    const rooms  = this._data?.rooms ?? [];
    // 2026-09-11: a monitoring-only room (no TRV — v0.24.1) still gets a
    // room.state from the coordinator, but nothing is actively controlling
    // heat in it. Counting it under "Aktiv" overstated how many rooms are
    // really under active heat control, so it gets its own "Passiv" tile
    // instead. Kept mutually exclusive with the other tiles: a monitoring-
    // only room in "away"/"window_open" still counts under those (its real,
    // more specific state), "Passiv" only catches the otherwise-uneventful
    // monitoring-only rooms, so every room lands in exactly one tile.
    const active  = rooms.filter(r => r.state === "normal" && r.climate_entity).length;
    const passive = rooms.filter(r => r.state === "normal" && !r.climate_entity).length;
    const away   = rooms.filter(r => r.state === "away").length;
    const winOpen = rooms.filter(r => r.state === "window_open").length;
    // 2026-09 audit fix: window_engine.get_open_windows() reads the actual
    // window/door sensors directly (real-time truth) — winOpen above counts
    // rooms already in the WINDOW_OPEN *state*, which lags slightly behind
    // during the open/close delay windows. Surface the sensor-level list as
    // a tooltip on the card rather than a second, easily-confused counter.
    const openWindowsList = this._data?.open_windows ?? [];
    const winOpenTitle = openWindowsList.length ? openWindowsList.join(", ") : "";
    // 2026-09-11: interior doors (v0.24.0) already carry a live "is_open"
    // per door from the sensor itself — same real-time-truth pattern as
    // open_windows above, just doors instead of windows.
    const doorsList = this._data?.doors ?? [];
    const openDoors = doorsList.filter(d => d.is_open);
    const doorsOpenTitle = openDoors.map(d => `${d.room_a} ↔ ${d.room_b}`).join(", ");
    return `
      ${this._controllerSectionHTML()}

      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("overview.rooms")}</div>
        </div>
        <div class="qs-grid">
          <div class="qs-card" style="--c:var(--amber)">
            <div class="qs-card" style="position:absolute;inset:0;border-radius:12px;background:linear-gradient(135deg,rgba(249,115,22,0.08) 0%,transparent 100%);pointer-events:none"></div>
            <div class="qs-icon">🔥</div>
            <div class="qs-value" data-qs="qs-active" style="color:var(--amber)">${active}</div>
            <div class="qs-label">${this._t("overview.qs_active")}</div>
          </div>
          <div class="qs-card">
            <div class="qs-icon">🏃</div>
            <div class="qs-value" data-qs="qs-away" style="color:var(--sub)">${away}</div>
            <div class="qs-label">${this._t("overview.qs_away")}</div>
          </div>
          <div class="qs-card">
            <div class="qs-icon">🛋️</div>
            <div class="qs-value" data-qs="qs-passive" style="color:var(--sub)">${passive}</div>
            <div class="qs-label">${this._t("overview.qs_passive")}</div>
          </div>
          <div class="qs-card" ${winOpenTitle ? `title="${this._esc(winOpenTitle)}"` : ""}>
            <div class="qs-icon">🪟</div>
            <div class="qs-value" data-qs="qs-window" style="color:${winOpen > 0 ? "var(--red)" : "var(--sub)"}">${winOpen}</div>
            <div class="qs-label">${this._t("overview.qs_window")}</div>
          </div>
          <div class="qs-card" ${doorsOpenTitle ? `title="${this._esc(doorsOpenTitle)}"` : ""}>
            <div class="qs-icon">🚪</div>
            <div class="qs-value" data-qs="qs-doors" style="color:${openDoors.length > 0 ? "var(--red)" : "var(--sub)"}">${openDoors.length}</div>
            <div class="qs-label">${this._t("overview.qs_doors")}</div>
          </div>
          <div class="qs-card">
            <div class="qs-icon">❄️</div>
            <div class="qs-value" data-qs="qs-preheat" style="color:var(--teal)">${rooms.filter(r => r.state === "pre_heat").length}</div>
            <div class="qs-label">${this._t("overview.qs_preheat")}</div>
          </div>
        </div>
        <div style="padding: 0 16px 14px;">
          ${this._roomsGridHTML(rooms)}
        </div>
      </div>

      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("overview.presence")}</div>
        </div>
        ${this._personsHTML()}
      </div>

      ${this._autoOffSectionHTML()}`;
  }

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
      ? `<span style="font-size:9px;font-weight:700;padding:2px 6px;border-radius:4px;background:rgba(168,85,247,0.15);color:#c084fc;margin-left:4px">⚡ BOOST</span>`
      : "";
    const stateBadge = hasTrv
      ? `<span style="font-size:10px;font-weight:700;padding:2px 7px;border-radius:4px;background:${color}22;color:${color}">${this._stateLabel(state, room.override_source)}</span>`
      : "";
    const overrideInfo = this._overrideInfoText(room);
    const unavailableList = room.unavailable_entities ?? [];
    const unavailableHTML = unavailableList.length
      ? `<div class="rd-warn" title="${esc(unavailableList.join(", "))}">${this._t(unavailableList.length > 1 ? "rd.unavailable_many" : "rd.unavailable_one", { count: unavailableList.length, list: esc(unavailableList.join(", ")) })}</div>`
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
             <span class="rd-row-v" style="min-width:42px;text-align:right;color:${isHeat ? "#f97316" : "var(--sub)"}">${valve}%${isHeat ? " 🔥" : ""}</span>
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
             <span class="cfg-save-ok room-cfg-ok">✔</span>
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
            title="${this._t("rd.reset_title")}">↺ ${this._t("rooms.back_to_auto")}</button>
          <button class="room-manual-force" data-room="${roomName}"
            title="${this._t("rd.force_title")}">⚡ ${this._t("rooms.force_on")}</button>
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
          <span class="room-group-lbl">🔗 ${this._t("rd.valves", { count: trvCount })}</span>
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
        ? `<span><b>${fmtT(room.current_temp)}</b>&nbsp;→ ${this._t("rd.sum_target", { temp: setpt })}</span>`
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
              <span class="rd-chevron" aria-hidden="true">›</span>
              <span style="font-size:14px;font-weight:600">${roomName}</span>
              ${trvBadge}
              ${boostBadge}
            </div>
            ${stateBadge}
          </div>
          <div class="rd-summary">${summaryParts.join('<span class="rd-dot">·</span>')}</div>
          ${overrideInfo ? `<div class="room-override-info">${esc(overrideInfo)}</div>` : ""}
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
  }

  _loadExpandedRooms() {
    try {
      const raw = sessionStorage.getItem("heat_manager_expanded_rooms");
      const list = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(list) ? list : []);
    } catch (_e) {
      return new Set();
    }
  }

  _saveExpandedRooms() {
    try {
      sessionStorage.setItem("heat_manager_expanded_rooms", JSON.stringify([...this._expandedRooms]));
    } catch (_e) { /* storage unavailable — state just isn't remembered */ }
  }

  // v0.67.1: expand/collapse without rebuilding — flip the class on the row.
  _setRoomExpanded(row, expanded) {
    const name = row?.dataset.room;
    if (!name) return;
    row.classList.toggle("expanded", expanded);
    const head = row.querySelector(".rd-head");
    head?.setAttribute("aria-expanded", String(expanded));
    head?.setAttribute("title", this._t(expanded ? "rd.collapse" : "rd.show_details"));
    if (expanded) this._expandedRooms.add(name); else this._expandedRooms.delete(name);
  }

  _updateFoldAllButton() {
    const btn = this.shadowRoot.querySelector("#rooms-fold-all");
    if (!btn) return;
    const rows = [...this.shadowRoot.querySelectorAll(".room-detail-row")];
    const allOpen = rows.length > 0 && rows.every(r => r.classList.contains("expanded"));
    btn.textContent = this._t(allOpen ? "rd.collapse_all" : "rd.expand_all");
    btn.dataset.mode = allOpen ? "collapse" : "expand";
  }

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
        html += `<div class="rd-note">${this._t(key, { cloud, ref: refVal })}</div>`;
      }
    }
    return html;
  }

  // 2026-09-11: global counterpart to the per-room manual-override slider
  // (room-manual-*, _roomDetailRowHTML()). Reuses the exact same
  // heat_manager/set_room_temp WS command in a loop — no backend changes —
  // one call per controllable room, awaited sequentially (not Promise.all)
  // so this can never burst-call Netatmo's cloud API across every room at
  // once (see coordinator.py's asyncio.sleep(0.6)-between-rooms rationale
  // for the same concern on the PID tick side). Skips monitoring-only rooms
  // (no climate_entity) — there is nothing there to set a temperature on.
  // Only rendered when "Manuel TRV-kontrol" is on, same gate as the
  // per-room sliders it sits above.
  _globalManualHTML() {
    if (!this._manualControlEnabled) return "";
    const controllable = (this._data?.rooms ?? []).filter(r => r.climate_entity).length;
    return `
      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("rd.all_rooms_temporary")}</div>
        </div>
        <div class="room-manual" style="padding:12px 16px">
          <div class="room-manual-row">
            <span class="room-manual-lbl">${this._t("rd.temperature")}</span>
            <input class="room-manual-slider global-manual-slider" type="range" min="10" max="28" step="0.5" value="20">
            <span class="room-manual-val global-manual-val">20°C</span>
          </div>
          <div class="room-manual-row" style="margin-top:6px">
            <span class="room-manual-lbl">${this._t("rd.duration")}</span>
            <select class="room-manual-dur global-manual-dur">
              <option value="30">${this._t("ctrl.dur_30m")}</option>
              <option value="60" selected>${this._t("ctrl.dur_1h")}</option>
              <option value="120">${this._t("ctrl.dur_2h")}</option>
              <option value="0">${this._t("rd.until_further")}</option>
            </select>
            <button class="room-manual-send global-manual-send" id="global-manual-send">${this._t("rooms.set_all")}</button>
            <button class="room-manual-reset global-manual-reset" id="global-manual-reset">↺ ${this._t("rooms.all_back_to_auto")}</button>
          </div>
          <div style="font-size:10px;color:var(--sub);margin-top:6px">
            ${this._t("rd.global_note", { count: controllable })}
          </div>
        </div>
      </div>`;
  }

  _roomsTabHTML() {
    const rooms = this._data?.rooms ?? [];
    const heatingCount = rooms.filter(r => (r.valve_position ?? 0) > 0).length;
    return `
      ${this._globalManualHTML()}
      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("rd.title")}</div>
          <div style="display:flex;align-items:center;gap:8px">
            <button class="rd-fold-all" id="rooms-fold-all" type="button">${this._t("rd.expand_all")}</button>
            <div class="section-box-badge rooms-detail-badge" style="background:rgba(249,115,22,0.15);color:var(--amber)">
              ${this._t("rooms.heating_badge", { heating: heatingCount, total: rooms.length })}
            </div>
          </div>
        </div>
        <div class="rooms-detail-container">
          ${rooms.length
            ? rooms.map(r => this._roomDetailRowHTML(r)).join("")
            : `<div class="empty">${this._t("overview.no_rooms")}</div>`}
        </div>
      </div>`;
  }

  _historyTabHTML() {
    const tsText = this._historyFetchedAt
      ? this._t("history.updated_at", { time: `${String(this._historyFetchedAt.getHours()).padStart(2,"0")}:${String(this._historyFetchedAt.getMinutes()).padStart(2,"0")}` })
      : "";
    return `
      <div class="section-box">
        <div class="section-box-header">
          <div class="section-box-title">${this._t("history.title")}</div>
          <span id="hist-fetched-at" style="font-size:10px;color:var(--sub);margin-left:auto;margin-right:8px">${tsText}</span>
          <button class="section-box-badge" data-action="refresh-history"
            style="background:rgba(14,165,233,0.12);color:var(--teal);border:none;cursor:pointer;padding:2px 7px;border-radius:4px;font-size:9px;font-weight:700;letter-spacing:0.5px;text-transform:uppercase">
            ↻ ${this._t("history.days_7")}
          </button>
        </div>
        <div id="hist-filter-row" class="hist-filter-row">${this._historyFilterChipsHTML()}</div>
        <div class="hist-container">
          ${this._historyLoading
            ? `<div style="padding:16px;display:flex;flex-direction:column;gap:8px">
                ${Array(6).fill(0).map(() => `
                  <div style="display:flex;align-items:center;gap:10px;padding:4px 0">
                    <div class="skel" style="width:7px;height:7px;border-radius:50%;flex-shrink:0"></div>
                    <div class="skel" style="width:44px;height:13px;border-radius:4px"></div>
                    <div class="skel" style="flex:1;height:13px;border-radius:4px"></div>
                    <div class="skel" style="width:60px;height:11px;border-radius:4px"></div>
                  </div>`).join("")}
               </div>`
            : this._historyRowsHTML()}
        </div>
      </div>`;
  }

  // v0.67.7: which alarm states put the house in away. Toggle chips; each
  // click saves the whole list (heat_manager/update_config alarm_away_states).
  static get ALARM_STATES() {
    return ["armed_away", "armed_vacation", "armed_night", "armed_home", "armed_custom_bypass"];
  }

  // ── Main render ───────────────────────────────────────────────────────────

  _render() {
    const content = ({
      overview: () => this._overviewHTML(),
      rooms:    () => this._roomsTabHTML(),
      history:  () => this._historyTabHTML(),
      config:   () => this._configTabHTML(),
    })[this._tab]?.() ?? "";

    const root = this.shadowRoot;
    this._appendStyles(root);

    const html = `
      <div class="panel">
        <div class="panel-topbar">${this._topbarHTML()}</div>
        <div class="panel-scroll"><div>${content}</div></div>
        <div id="toast-container" class="toast-container" role="status" aria-live="polite"></div>
      </div>`;

    const existing = root.querySelector(".panel");
    if (existing) {
      const tmp = document.createElement("div");
      tmp.innerHTML = html;
      existing.replaceWith(tmp.firstElementChild);
    } else {
      this._srAppendHTML(html);
    }

    this._patchController();
    this._patchControllerHero();
    // v0.32.0: status center replaces cloud-chip/health-chip/ws-error-chip/
    // remote-last-action-box — one patch call instead of four, and (per the
    // 2026-09-11 statustjek lesson this comment used to document) it's
    // called from BOTH the full-render path here and _patchAll(), so a fresh
    // page load never sits stuck on stale/hidden status for up to a 60s poll.
    this._patchStatusCenter();
    this._schedulePulseEnd(); // v0.59.0
    this._startPauseCountdown();
    this._startBoostCountdown();
    this._attachEvents();
  }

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
  }
}

if (!customElements.get("heat-manager-panel")) {
  Object.assign(HeatManagerPanel.prototype, configTabMethods);

customElements.define("heat-manager-panel", HeatManagerPanel);
}
