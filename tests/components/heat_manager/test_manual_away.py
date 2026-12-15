"""Tests for manual away mode in engine/controller.py (v0.73.0).

Away is a flag on top of ON / PAUSE / OFF. Presence actions only run while
the controller is ON, and On releases the flag.
"""

from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.heat_manager.const import (
    AutoOffReason,
    ControllerState,
    EffectiveSeason,
)
from custom_components.heat_manager.engine.clock import utcnow
from custom_components.heat_manager.engine.controller import ControllerEngine


def _make_coordinator(options=None):
    coordinator = MagicMock()
    coordinator.entry.options = options or {}
    coordinator.config = {}
    coordinator.hass.config_entries.async_update_entry = MagicMock()
    coordinator.async_house_voice_say = AsyncMock()
    coordinator.presence_engine = MagicMock()
    coordinator.presence_engine.async_apply_manual_away = AsyncMock()
    coordinator.presence_engine.async_release_manual_away = AsyncMock()
    return coordinator


def _controller(state=ControllerState.ON, manual_away=False):
    controller = ControllerEngine(_make_coordinator())
    controller._state = state
    controller._manual_away = manual_away
    return controller


@pytest.mark.asyncio
async def test_manual_away_applies_presence_away_when_on():
    controller = _controller(ControllerState.ON)

    await controller.set_manual_away(True)

    assert controller.manual_away is True
    presence = controller.coordinator.presence_engine
    presence.async_apply_manual_away.assert_awaited_once()
    presence.async_release_manual_away.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("state", [ControllerState.OFF, ControllerState.PAUSE])
async def test_manual_away_only_sets_flag_when_not_on(state):
    controller = _controller(state)

    await controller.set_manual_away(True)

    assert controller.manual_away is True
    assert controller.state == state
    controller.coordinator.presence_engine.async_apply_manual_away.assert_not_called()


@pytest.mark.asyncio
async def test_on_releases_manual_away_and_stays_on():
    controller = _controller(ControllerState.ON, manual_away=True)

    await controller.set_state(ControllerState.ON)

    assert controller.manual_away is False
    assert controller.state == ControllerState.ON
    presence = controller.coordinator.presence_engine
    presence.async_release_manual_away.assert_awaited_once()


@pytest.mark.asyncio
async def test_on_from_off_clears_manual_away_and_turns_on():
    controller = _controller(ControllerState.OFF, manual_away=True)

    await controller.set_state(ControllerState.ON)

    assert controller.state == ControllerState.ON
    assert controller.manual_away is False
    controller.coordinator.presence_engine.async_release_manual_away.assert_not_called()


@pytest.mark.asyncio
async def test_pause_keeps_manual_away():
    controller = _controller(ControllerState.ON, manual_away=True)

    await controller.set_state(ControllerState.PAUSE)

    assert controller.state == ControllerState.PAUSE
    assert controller.manual_away is True


@pytest.mark.asyncio
async def test_manual_away_is_persisted_in_snapshot():
    controller = _controller(ControllerState.OFF)

    await controller.set_manual_away(True)

    update = controller.coordinator.hass.config_entries.async_update_entry
    options = update.call_args.kwargs["options"]
    assert json.loads(options["_controller_snap"])["manual_away"] is True


def test_manual_away_is_restored_after_restart():
    snap = {
        "state": "on",
        "pause_until": None,
        "auto_off_reason": "none",
        "manual_away": True,
    }
    coordinator = _make_coordinator({"_controller_snap": json.dumps(snap)})

    controller = ControllerEngine(coordinator)

    assert controller.manual_away is True
    assert controller.state == ControllerState.ON


@pytest.mark.asyncio
async def test_resume_from_pause_reapplies_manual_away():
    controller = _controller(ControllerState.PAUSE, manual_away=True)

    await controller.resume()

    assert controller.state == ControllerState.ON
    controller.coordinator.presence_engine.async_apply_manual_away.assert_awaited_once()


@pytest.mark.asyncio
async def test_pause_expiry_reapplies_manual_away():
    controller = _controller(ControllerState.PAUSE, manual_away=True)
    controller._pause_until = utcnow() - timedelta(minutes=1)

    await controller._check_pause_expiry()

    assert controller.state == ControllerState.ON
    controller.coordinator.presence_engine.async_apply_manual_away.assert_awaited_once()


@pytest.mark.asyncio
async def test_auto_resume_reapplies_manual_away():
    controller = _controller(ControllerState.OFF, manual_away=True)
    controller._auto_off_reason = AutoOffReason.SEASON
    controller.coordinator.effective_season = EffectiveSeason.ACTIVE

    await controller._check_auto_resume()

    assert controller.state == ControllerState.ON
    controller.coordinator.presence_engine.async_apply_manual_away.assert_awaited_once()
