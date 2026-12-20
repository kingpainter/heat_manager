"""Heat Manager — rate limit for cloud setpoint writes (v0.74.0, P3).

Pure decision function, so it can be unit-tested without a coordinator. The
PID tick calls it only for writes that go through the cloud (needs_delay);
local HomeKit and Zigbee writes are never gated.

A write is allowed when any of these holds:
  - nothing has been written to this TRV yet,
  - the new setpoint differs from the last written one by at least
    bypass_delta (big changes and target jumps are never delayed),
  - the last write is older than min_interval_sec and the change does not
    flip the TRV between heating and released within min_state_sec.

Heating means the setpoint is above the room temperature, released means it
is at or below it. A write skipped by the gate is not recorded, so the next
tick decides again with the same inputs.

The readback case (the TRV still reports the old value a few seconds after
a write) needs no separate rule: the minimum interval already blocks the
re-send until the interval has passed.
"""

from __future__ import annotations

from datetime import datetime


def should_write_setpoint(
    *,
    now: datetime,
    last_write_at: datetime | None,
    last_written: float | None,
    new_setpoint: float,
    current_temp: float,
    min_interval_sec: float,
    min_state_sec: float,
    bypass_delta: float,
) -> bool:
    """Return True when the cloud write should go out now."""
    if last_write_at is None or last_written is None:
        return True
    if abs(new_setpoint - last_written) >= bypass_delta:
        return True
    elapsed = (now - last_write_at).total_seconds()
    if elapsed < min_interval_sec:
        return False
    was_heating = last_written > current_temp
    will_heat = new_setpoint > current_temp
    if was_heating != will_heat and elapsed < min_state_sec:
        return False
    return True
