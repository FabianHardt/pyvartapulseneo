"""Plausibility filter for the energy counters of the battery."""

from __future__ import annotations

MAX_POWER_W = 10_000
MAX_HOUSE_POWER_W = 100_000
CONFIRM_READINGS = 10


class CounterGuard:
    """Ignores counter readings that go backwards or jump implausibly.

    The battery briefly reports its counters as 0 while its EMS restarts. Passed on as is,
    such a reading looks like a meter reset to consumers that sum up energy. A reading is
    accepted if it rises by at most what `max_power` could deliver since the last accepted one;
    after 10 plausible readings in a row the guard accepts a new baseline, so a real reset
    or a replaced device is picked up.
    """

    def __init__(self, max_power: float = MAX_POWER_W) -> None:
        self._max_power = max_power
        self.value: float | None = None
        self._time = 0.0
        self._pending: float | None = None
        self._pending_time = 0.0
        self._pending_count = 0

    def _plausible(self, old: float, old_time: float, new: float, now: float) -> bool:
        elapsed = max(now - old_time, 1.0)
        return 0 <= new - old <= self._max_power * elapsed / 3600

    def update(self, reading: float | None, now: float) -> float | None:
        """Return the value to report for a reading in Wh taken at monotonic time `now`."""
        if reading is None:
            return self.value
        if self.value is None or self._plausible(self.value, self._time, reading, now):
            self._accept(reading, now)
        elif self._pending is not None and self._plausible(
            self._pending, self._pending_time, reading, now
        ):
            self._pending, self._pending_time = reading, now
            self._pending_count += 1
            if self._pending_count >= CONFIRM_READINGS:
                self._accept(reading, now)
        else:
            self._pending, self._pending_time, self._pending_count = reading, now, 1
        return self.value

    def _accept(self, reading: float, now: float) -> None:
        self.value, self._time = reading, now
        self._pending = None
        self._pending_count = 0
