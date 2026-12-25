"""
Heat Manager — Panel and Lovelace card registration.

FIX: CARDS_FILE corrected to "heat-manager-card.js" (no 's').
FIX: async_register_static_paths raises RuntimeError if same URL is
     registered twice — session-level flag prevents this on reload.
FIX: _register_lovelace_resource now cleans up ALL existing heat_manager
     card resources before adding the canonical one, preventing duplicates.
FIX: Static HTTP paths moved to async_register_static_paths() called from
     async_setup (module level) so URLs are always available at HA startup,
     even when ConfigEntryNotReady is raised during async_setup_entry.
"""

from __future__ import annotations

import json
import logging
import os

from homeassistant.components import panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# 2026-09 audit fix: this module used to import VERSION from const.py, which
# had drifted from manifest.json's version before (const.py stuck at
# "0.17.0" for several releases while manifest.json kept advancing) — every
# release during that drift silently relied on the file-mtime half of the
# cache-busting query string alone. manifest.json is Home Assistant's own
# source of truth for the integration's version, so read it directly here
# instead of trusting a second, independently-maintained copy of the number.
_MANIFEST_FILE = "manifest.json"


def _get_version(hass: HomeAssistant) -> str:
    """Return the integration version from manifest.json, or "0.0.0" if
    it can't be read (never blocks panel/static-path registration)."""
    manifest_path = os.path.join(
        hass.config.path("custom_components"), DOMAIN, _MANIFEST_FILE
    )
    try:
        with open(manifest_path, encoding="utf-8") as f:
            return str(json.load(f).get("version", "0.0.0"))
    except (OSError, ValueError) as err:
        _LOGGER.debug("Could not read version from %s: %s", manifest_path, err)
        return "0.0.0"


PANEL_URL = f"/api/{DOMAIN}-panel"
CARDS_URL = f"/api/{DOMAIN}-cards"
LOGO_URL = f"/api/{DOMAIN}-logo"
PANEL_NAME = "heat-manager-panel"
PANEL_TITLE = "Heat Manager"
PANEL_ICON = "mdi:radiator"
PANEL_FILE = "heat-manager-panel.js"
CARDS_FILE = "heat-manager-card.js"
LOGO_FILE = "heat_manager_logo1.png"
PANEL_CSS_URL = f"/api/{DOMAIN}-panel-css"
PANEL_CSS_FILE = "heat-manager-panel.css"
PANEL_CONFIG_URL = f"/api/{DOMAIN}-panel-config.js"
PANEL_CONFIG_FILE = "heat-manager-panel-config.js"
PANEL_ROOMS_URL = f"/api/{DOMAIN}-panel-rooms.js"
PANEL_ROOMS_FILE = "heat-manager-panel-rooms.js"
PANEL_CONTROLLER_URL = f"/api/{DOMAIN}-panel-controller.js"
PANEL_CONTROLLER_FILE = "heat-manager-panel-controller.js"
PANEL_SMART_URL = f"/api/{DOMAIN}-panel-smart.js"
PANEL_SMART_FILE = "heat-manager-panel-smart.js"
PANEL_EVENTS_URL = f"/api/{DOMAIN}-panel-events.js"
PANEL_EVENTS_FILE = "heat-manager-panel-events.js"
PANEL_ICONS_URL = f"/api/{DOMAIN}-icons.js"
PANEL_ICONS_FILE = "heat-manager-icons.js"
FRONTEND_DIR = "frontend"

_STATIC_SESSION_KEY = f"{DOMAIN}_static_paths_registered"
_PANEL_SESSION_KEY = f"{DOMAIN}_panel_registered"

# All URL prefixes that could belong to a previous registration of this card
_CARD_URL_PREFIXES = (
    f"/api/{DOMAIN}-cards",
    f"/{DOMAIN}/heat-manager-card",
    f"/{DOMAIN}/heat-manager-cards",
)


def _get_frontend_dir(hass: HomeAssistant) -> str:
    """Return the absolute path to the frontend directory."""
    return os.path.join(hass.config.path("custom_components"), DOMAIN, FRONTEND_DIR)


async def async_register_static_paths(hass: HomeAssistant) -> None:
    """Register static HTTP paths AND sidebar panel.

    Called from async_setup (module level) so both are available
    immediately at HA startup — before any config entry is loaded.
    panel_custom.async_register_panel cannot be called twice for the
    same webcomponent_name in a single HA process, so it must live
    here rather than in async_setup_entry.
    """
    if hass.data.get(_STATIC_SESSION_KEY, False):
        return

    frontend_dir = _get_frontend_dir(hass)
    panel_file = os.path.join(frontend_dir, PANEL_FILE)
    cards_file = os.path.join(frontend_dir, CARDS_FILE)
    logo_file = os.path.join(frontend_dir, LOGO_FILE)

    _LOGGER.debug(
        "Static path check — panel=%s cards=%s logo=%s",
        os.path.exists(panel_file),
        os.path.exists(cards_file),
        os.path.exists(logo_file),
    )

    # 4.2 fix: both URLs are always requested with a ?v=<VERSION>&m=<mtime>
    # cache-busting query string (see module_url/canonical_url below), so a
    # long-lived browser cache is safe — an update bumps VERSION and/or the
    # file's mtime, producing a brand-new URL that can't hit the old cache.
    static_paths: list[StaticPathConfig] = []
    if os.path.exists(panel_file):
        static_paths.append(StaticPathConfig(PANEL_URL, panel_file, cache_headers=True))
    if os.path.exists(cards_file):
        static_paths.append(StaticPathConfig(CARDS_URL, cards_file, cache_headers=True))
    if os.path.exists(logo_file):
        static_paths.append(StaticPathConfig(LOGO_URL, logo_file, cache_headers=True))
    panel_config_file = os.path.join(frontend_dir, PANEL_CONFIG_FILE)
    if os.path.exists(panel_config_file):
        # No cache headers: the panel imports this file by a fixed URL, so the
        # browser must be able to revalidate it after an update.
        static_paths.append(
            StaticPathConfig(PANEL_CONFIG_URL, panel_config_file, cache_headers=False)
        )
    panel_rooms_file = os.path.join(frontend_dir, PANEL_ROOMS_FILE)
    if os.path.exists(panel_rooms_file):
        # Same as the config tab: fixed URL, so no cache headers.
        static_paths.append(
            StaticPathConfig(PANEL_ROOMS_URL, panel_rooms_file, cache_headers=False)
        )
    panel_controller_file = os.path.join(frontend_dir, PANEL_CONTROLLER_FILE)
    if os.path.exists(panel_controller_file):
        static_paths.append(
            StaticPathConfig(
                PANEL_CONTROLLER_URL, panel_controller_file, cache_headers=False
            )
        )
    panel_smart_file = os.path.join(frontend_dir, PANEL_SMART_FILE)
    if os.path.exists(panel_smart_file):
        static_paths.append(
            StaticPathConfig(PANEL_SMART_URL, panel_smart_file, cache_headers=False)
        )
    panel_events_file = os.path.join(frontend_dir, PANEL_EVENTS_FILE)
    if os.path.exists(panel_events_file):
        static_paths.append(
            StaticPathConfig(PANEL_EVENTS_URL, panel_events_file, cache_headers=False)
        )
    panel_icons_file = os.path.join(frontend_dir, PANEL_ICONS_FILE)
    if os.path.exists(panel_icons_file):
        static_paths.append(
            StaticPathConfig(PANEL_ICONS_URL, panel_icons_file, cache_headers=False)
        )
    panel_css_file = os.path.join(frontend_dir, PANEL_CSS_FILE)
    if os.path.exists(panel_css_file):
        static_paths.append(
            StaticPathConfig(PANEL_CSS_URL, panel_css_file, cache_headers=True)
        )

    if static_paths:
        try:
            await hass.http.async_register_static_paths(static_paths)
            _LOGGER.info(
                "Registered static paths: %s",
                [p.url_path for p in static_paths],
            )
        except RuntimeError as err:
            _LOGGER.debug("Static paths already registered: %s", err)

    # ── Sidebar panel — once per HA process ──────────────────────────────────
    if not hass.data.get(_PANEL_SESSION_KEY, False):
        panel_file = os.path.join(frontend_dir, PANEL_FILE)
        if os.path.exists(panel_file):
            try:
                panel_mtime = int(os.path.getmtime(panel_file))
            except OSError:
                panel_mtime = 0
            # 2026-09-10 fix (regression from this file's own 0.18.0 change):
            # _get_version() does a blocking open()/json.load() — calling it
            # directly here ran that blocking I/O straight on the event loop.
            # HA's loop-blocking detector caught it in production. Offload to
            # the executor like any other synchronous file read.
            version = await hass.async_add_executor_job(_get_version, hass)
            try:
                await panel_custom.async_register_panel(
                    hass,
                    webcomponent_name=PANEL_NAME,
                    frontend_url_path=DOMAIN,
                    module_url=f"{PANEL_URL}?v={version}&m={panel_mtime}",
                    sidebar_title=PANEL_TITLE,
                    sidebar_icon=PANEL_ICON,
                    require_admin=True,
                    config={},
                )
                _LOGGER.info("Sidebar panel registered at /%s", DOMAIN)
            # broad-except-rationale: panel registration is best-effort; setup must succeed without it
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not register sidebar panel: %s", err)
        hass.data[_PANEL_SESSION_KEY] = True

    hass.data[_STATIC_SESSION_KEY] = True


async def async_register_panel(hass: HomeAssistant) -> None:
    """Register Lovelace card resource.

    Called from async_setup_entry. Static paths and sidebar panel are
    already registered from async_setup — this only handles the
    Lovelace resource entry so the card appears in the card picker.
    """
    frontend_dir = _get_frontend_dir(hass)
    cards_file = os.path.join(frontend_dir, CARDS_FILE)
    if os.path.exists(cards_file):
        try:
            cards_mtime = int(os.path.getmtime(cards_file))
        except OSError:
            cards_mtime = 0
        # 2026-09-10 fix: see the matching comment in
        # async_register_static_paths() — _get_version() must run off the
        # event loop.
        version = await hass.async_add_executor_job(_get_version, hass)
        await _register_lovelace_resource(
            hass,
            canonical_url=f"{CARDS_URL}?v={version}&m={cards_mtime}",
        )
    else:
        _LOGGER.warning("Card JS not found at %s", cards_file)


async def _register_lovelace_resource(
    hass: HomeAssistant,
    canonical_url: str,
) -> None:
    """
    Ensure exactly one Lovelace resource entry for the heat_manager card.

    Removes ALL existing entries whose URL starts with any known prefix
    for this card, then adds the single canonical URL. This prevents the
    duplicate-resource problem visible in Settings → Dashboards → Resources.
    """
    import asyncio

    try:
        resources = hass.data.get("lovelace_resources")
        if resources is None:
            lovelace = hass.data.get("lovelace")
            if lovelace is None:
                _LOGGER.warning(
                    "Lovelace not available — add '%s' manually as a JS module resource",
                    canonical_url,
                )
                return
            resources = getattr(lovelace, "resources", None)

        if resources is None:
            _LOGGER.warning("Cannot find Lovelace resource store")
            return

        # Wait for resource store to load
        for _ in range(10):
            if getattr(resources, "loaded", True):
                break
            await asyncio.sleep(1)

        # Remove ALL existing entries for this card (any known prefix)
        existing = [
            r
            for r in resources.async_items()
            if any(r["url"].startswith(prefix) for prefix in _CARD_URL_PREFIXES)
        ]

        for resource in existing:
            if resource["url"] == canonical_url and len(existing) == 1:
                # Already correct and no duplicates — nothing to do
                _LOGGER.debug("Lovelace resource already up to date: %s", canonical_url)
                return
            await resources.async_delete_item(resource["id"])
            _LOGGER.info("Removed stale Lovelace resource: %s", resource["url"])

        # Add the single canonical entry
        await resources.async_create_item({"res_type": "module", "url": canonical_url})
        _LOGGER.info(
            "Registered Lovelace card resource: %s — "
            "heat-manager-card is now available in the card picker",
            canonical_url,
        )

    # broad-except-rationale: panel registration is best-effort; setup must succeed without it
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Failed to register Lovelace resource")


def async_unregister_panel(hass: HomeAssistant) -> None:
    """No-op: sidebar panel and static paths are process-level registrations.

    panel_custom.async_register_panel cannot be re-registered in the same
    HA process after removal, so we intentionally leave both the panel and
    the static HTTP paths intact across config entry reloads. They are
    cleaned up automatically when HA restarts.
    """
    _LOGGER.debug("async_unregister_panel: panel is process-level, skipping removal")
