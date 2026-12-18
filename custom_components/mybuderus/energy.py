"""Energy monitoring for myBuderus: monotonic kWh counters from daily recordings."""
from __future__ import annotations

from datetime import date
from typing import Any


class EnergyAccumulator:
    """Turns per-day kWh sums into ever-increasing counters.

    The API reports, per path and day, the kWh of the hours recorded so far.
    Each time a day's sum grows, only the growth is added to the counter, so
    hours that arrive late (e.g. the last hour of yesterday after midnight)
    are counted exactly once and nothing is counted twice after a restart.
    """

    def __init__(self) -> None:
        self.totals: dict[str, float] = {}
        self.day_sums: dict[str, dict[str, float]] = {}
        self.initialized: bool = False

    def apply(self, path: str, day: date, day_sum: float, count: bool = True) -> None:
        """Record the latest sum for a day; add any growth to the counter if count."""
        days = self.day_sums.setdefault(path, {})
        key = day.isoformat()
        prev = days.get(key, 0.0)
        if day_sum > prev:
            if count:
                self.totals[path] = self.totals.get(path, 0.0) + (day_sum - prev)
            days[key] = day_sum
        self.totals.setdefault(path, 0.0)

    def prune(self, keep: set[date]) -> None:
        """Forget day sums for all days not in keep."""
        keep_keys = {d.isoformat() for d in keep}
        for days in self.day_sums.values():
            for key in [k for k in days if k not in keep_keys]:
                del days[key]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "totals": dict(self.totals),
            "day_sums": {p: dict(d) for p, d in self.day_sums.items()},
            "initialized": self.initialized,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EnergyAccumulator:
        """Restore from a dict produced by to_dict."""
        acc = cls()
        acc.totals = {p: float(v) for p, v in data.get("totals", {}).items()}
        acc.day_sums = {
            p: {k: float(v) for k, v in d.items()}
            for p, d in data.get("day_sums", {}).items()
        }
        acc.initialized = bool(data.get("initialized", False))
        return acc
