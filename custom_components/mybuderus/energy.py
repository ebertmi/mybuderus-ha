"""Energy monitoring for myBuderus: monotonic kWh counters from daily recordings."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import ENERGY_PATHS, get_recording
from .const import DOMAIN, ENERGY_SCAN_INTERVAL, ENERGY_TOTAL_KEY

if TYPE_CHECKING:
    from .coordinator import MyBuderusCoordinator

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
MAX_CATCH_UP_DAYS = 7
COMPRESSOR_PATH = "/heatSources/emon/total/compressor"
EHEATER_PATH = "/heatSources/emon/total/eheater"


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
        # Last day covered by a successful poll (ISO); used to catch up after outages.
        self.last_day: str | None = None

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
            "last_day": self.last_day,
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
        acc.last_day = data.get("last_day")
        return acc


class MyBuderusEnergyCoordinator(DataUpdateCoordinator[dict[str, float | None]]):
    """Polls the energy recordings and keeps persisted kWh counters."""

    def __init__(
        self,
        hass: HomeAssistant,
        session: aiohttp.ClientSession,
        entry: ConfigEntry,
        main: MyBuderusCoordinator,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_energy",
            update_interval=timedelta(seconds=ENERGY_SCAN_INTERVAL),
        )
        self._session = session
        self._main = main
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.energy.{entry.entry_id}"
        )
        self._acc = EnergyAccumulator()

    @property
    def gateway_id(self) -> str:
        """Return the gateway device ID."""
        return self._main.gateway_id

    async def async_load(self) -> None:
        """Restore counters from storage."""
        stored = await self._store.async_load()
        self._acc = EnergyAccumulator.from_dict(stored) if stored else EnergyAccumulator()

    def _snapshot(self) -> dict[str, float | None]:
        data: dict[str, float | None] = {
            path: self._acc.totals.get(path) for path in ENERGY_PATHS
        }
        compressor = data[COMPRESSOR_PATH]
        data[ENERGY_TOTAL_KEY] = (
            None if compressor is None else compressor + (data[EHEATER_PATH] or 0.0)
        )
        return data

    async def _async_update_data(self) -> dict[str, float | None]:
        """Fetch today's and yesterday's sums and advance the counters."""
        try:
            token = await self._main.async_get_access_token()
        except (ConfigEntryAuthFailed, UpdateFailed) as err:
            raise UpdateFailed(f"No valid access token for energy data: {err}") from err

        today = dt_util.now().date()
        yesterday = today - timedelta(days=1)
        # After an outage, also fetch the days since the last successful poll.
        start = yesterday
        if self._acc.last_day is not None:
            start = min(start, date.fromisoformat(self._acc.last_day))
        start = max(start, today - timedelta(days=MAX_CATCH_UP_DAYS))
        days = [start + timedelta(days=i) for i in range((today - start).days + 1)]

        fetched: list[tuple[str, date, float]] = []
        try:
            for path in ENERGY_PATHS:
                for day in days:
                    day_sum = await get_recording(
                        self._session, token, self._main.gateway_id, path, day
                    )
                    if day_sum is not None:
                        fetched.append((path, day, day_sum))
        except aiohttp.ClientError as err:
            raise UpdateFailed(f"Energy data could not be fetched: {err}") from err

        first_run = not self._acc.initialized
        for path, day, day_sum in fetched:
            self._acc.apply(path, day, day_sum, count=not (first_run and day != today))
        self._acc.prune({today, yesterday})
        self._acc.initialized = True
        self._acc.last_day = today.isoformat()
        await self._store.async_save(self._acc.to_dict())

        _LOGGER.debug("Energy data retrieved (%d day sums)", len(fetched))
        return self._snapshot()
