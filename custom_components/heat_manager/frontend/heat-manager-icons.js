// Heat Manager — icon map: emoji used in the panel and card → MDI icons.
//
// iconHTML(glyph) returns <ha-icon> markup for a mapped glyph, and the glyph
// itself (escaped) for anything not in the map (e.g. "!" or a plain word).
// Variation selectors (U+FE0F) are ignored, so "☁️" and "☁" both match.
// Arrows and check marks (→ ✓ ↺ ✕) are text separators and are not mapped.

export const ICON_MAP = {
  "🔥": "mdi:fire",
  "❄": "mdi:snowflake",
  "⚡": "mdi:lightning-bolt",
  "⏸": "mdi:pause-circle",
  "⏹": "mdi:stop-circle",
  "⏻": "mdi:power",
  "⚠": "mdi:alert",
  "⛔": "mdi:cancel",
  "✋": "mdi:hand-back-right",
  "☁": "mdi:cloud-alert",
  "📡": "mdi:access-point-network",
  "🔌": "mdi:lan-disconnect",
  "✅": "mdi:check-circle",
  "🪟": "mdi:window-open-variant",
  "🚪": "mdi:door",
  "🌡": "mdi:thermometer",
  "💧": "mdi:water-percent",
  "🩺": "mdi:stethoscope",
  "🔧": "mdi:wrench",
  "🏠": "mdi:home",
  "🛋": "mdi:sofa",
  "🖥": "mdi:monitor",
  "🔘": "mdi:gesture-tap-button",
  "🎚": "mdi:tune-vertical",
  "🔄": "mdi:sync",
  "↻": "mdi:refresh",
  "✓": "mdi:check",
  "✔": "mdi:check-bold",
  "✗": "mdi:close",
  "✕": "mdi:close",
  "↺": "mdi:undo-variant",
  "↔": "mdi:swap-horizontal",
  "→": "mdi:arrow-right",
  "›": "mdi:chevron-right",
  "▾": "mdi:chevron-down",
  "▴": "mdi:chevron-up",
  "ⓘ": "mdi:information-outline",
  "●": "mdi:circle",
  "🗓": "mdi:calendar",
  "🕒": "mdi:clock-outline",
  "🌙": "mdi:weather-night",
  "🌅": "mdi:weather-sunset-up",
  "☀": "mdi:white-balance-sunny",
  "🌧": "mdi:weather-rainy",
  "💨": "mdi:weather-windy",
  "🍂": "mdi:leaf",
  "🛰": "mdi:satellite-variant",
  "🔕": "mdi:bell-off",
  "🔊": "mdi:volume-high",
  "📱": "mdi:cellphone",
  "🔗": "mdi:link",
  "😴": "mdi:sleep",
  "🏃": "mdi:run",
  "🫧": "mdi:water-alert",
  "🪫": "mdi:battery-alert",
  "🐌": "mdi:snail",
  "🎉": "mdi:party-popper",
};

const _escape = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Replace every mapped glyph inside already-escaped text (e.g. a sub line
// "🌧️ regn · 💨 vind"). Escape first, then call this.
const _GLYPH_RE = new RegExp(
  "(?:" + Object.keys(ICON_MAP).map((g) => g.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")\\uFE0F?",
  "gu"
);

export function iconifyText(escaped) {
  return String(escaped ?? "").replace(_GLYPH_RE, (g) => iconHTML(g));
}

export function iconHTML(glyph) {
  const key = String(glyph ?? "").replace(/\uFE0F/g, "");
  const mdi = ICON_MAP[key];
  return mdi ? `<ha-icon icon="${mdi}"></ha-icon>` : _escape(glyph);
}
