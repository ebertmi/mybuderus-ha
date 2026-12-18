"""Tests for energy.py."""
import json
from datetime import date

from custom_components.mybuderus.energy import EnergyAccumulator

P = "/heatSources/emon/total/compressor"
D17 = date(2026, 12, 17)
D18 = date(2026, 12, 18)


# --- EnergyAccumulator ---

def test_counts_only_increase():
    acc = EnergyAccumulator()
    acc.apply(P, D18, 5.0)
    acc.apply(P, D18, 7.0)
    acc.apply(P, D18, 7.0)
    assert acc.totals[P] == 7.0


def test_late_yesterday_hour_counted_once():
    acc = EnergyAccumulator()
    acc.apply(P, D17, 17.0)
    acc.apply(P, D17, 18.0)
    acc.apply(P, D18, 0.0)
    acc.apply(P, D17, 18.0)
    assert acc.totals[P] == 18.0


def test_first_run_does_not_count_yesterday():
    acc = EnergyAccumulator()
    acc.apply(P, D17, 18.0, count=False)
    acc.apply(P, D18, 10.0)
    assert acc.totals[P] == 10.0
    acc.apply(P, D17, 18.0)
    assert acc.totals[P] == 10.0


def test_decreasing_day_sum_never_decreases_total():
    acc = EnergyAccumulator()
    acc.apply(P, D18, 10.0)
    acc.apply(P, D18, 8.0)
    acc.apply(P, D18, 10.0)
    assert acc.totals[P] == 10.0


def test_zero_day_sum_creates_zero_total():
    acc = EnergyAccumulator()
    acc.apply(P, D18, 0.0)
    assert acc.totals[P] == 0.0


def test_prune_keeps_only_given_days():
    acc = EnergyAccumulator()
    acc.apply(P, D17, 18.0)
    acc.apply(P, D18, 10.0)
    acc.prune({D18})
    assert acc.day_sums[P] == {"2026-12-18": 10.0}
    assert acc.totals[P] == 28.0


def test_roundtrip_preserves_state():
    acc = EnergyAccumulator()
    acc.apply(P, D18, 10.0)
    acc.initialized = True
    acc2 = EnergyAccumulator.from_dict(json.loads(json.dumps(acc.to_dict())))
    acc2.apply(P, D18, 10.0)
    assert acc2.totals[P] == 10.0
    assert acc2.initialized


# --- MyBuderusEnergyCoordinator ---

import aiohttp  # noqa: E402
import pytest  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from unittest.mock import AsyncMock, MagicMock, patch  # noqa: E402

from homeassistant.exceptions import ConfigEntryAuthFailed  # noqa: E402
from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: E402

from custom_components.mybuderus.const import ENERGY_TOTAL_KEY  # noqa: E402
from custom_components.mybuderus.energy import MyBuderusEnergyCoordinator  # noqa: E402

EHEATER = "/heatSources/emon/total/eheater"
CH = "/heatSources/emon/ch/compressor"
NOW = datetime(2026, 12, 18, 13, 30, tzinfo=timezone.utc)


def _fake_recordings(values: dict):
    """values: {(path, date): float|None|Exception}; unknown keys → 0.0."""

    async def _get(session, token, gateway_id, path, day):
        val = values.get((path, day), 0.0)
        if isinstance(val, Exception):
            raise val
        return val

    return _get


def _make(hass, entry_id="test_entry"):
    entry = MagicMock()
    entry.entry_id = entry_id
    main = MagicMock()
    main.gateway_id = "gw"
    main.async_get_access_token = AsyncMock(return_value="tok")
    return MyBuderusEnergyCoordinator(hass, MagicMock(), entry, main), main


async def _run(coord, values, now=NOW):
    with patch(
        "custom_components.mybuderus.energy.get_recording",
        side_effect=_fake_recordings(values),
    ), patch("custom_components.mybuderus.energy.dt_util.now", return_value=now):
        return await coord._async_update_data()


@pytest.mark.asyncio
async def test_first_update_counts_today_only(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    data = await _run(coord, {(P, D17): 18.0, (P, D18): 10.0})
    assert data[P] == 10.0


@pytest.mark.asyncio
async def test_total_key_sums_compressor_and_eheater(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    data = await _run(coord, {(P, D18): 10.0, (EHEATER, D18): 2.0})
    assert data[ENERGY_TOTAL_KEY] == 12.0


@pytest.mark.asyncio
async def test_missing_path_is_none(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    data = await _run(coord, {(CH, D17): None, (CH, D18): None, (P, D18): 10.0})
    assert data[CH] is None
    assert data[P] == 10.0


@pytest.mark.asyncio
async def test_network_error_raises_update_failed_and_keeps_state(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    await _run(coord, {(P, D18): 10.0})
    with pytest.raises(UpdateFailed):
        await _run(coord, {(P, D18): 12.0, (CH, D18): aiohttp.ClientError("boom")})
    data = await _run(coord, {(P, D18): 10.0})
    assert data[P] == 10.0


@pytest.mark.asyncio
async def test_auth_failure_becomes_update_failed(hass):
    coord, main = _make(hass)
    await coord.async_load()
    main.async_get_access_token = AsyncMock(side_effect=ConfigEntryAuthFailed("x"))
    with pytest.raises(UpdateFailed):
        await _run(coord, {(P, D18): 10.0})


@pytest.mark.asyncio
async def test_state_restored_from_store(hass, hass_storage):
    coord, _ = _make(hass)
    await coord.async_load()
    await _run(coord, {(P, D18): 10.0})
    await hass.async_block_till_done()

    # Restart on the next day: the late hour of the 18th and the 19th so far
    # must be added to the restored counter (a fresh start would give 2.0).
    coord2, _ = _make(hass)
    await coord2.async_load()
    data = await _run(
        coord2,
        {(P, D18): 11.0, (P, date(2026, 12, 19)): 2.0},
        now=datetime(2026, 12, 19, 0, 30, tzinfo=timezone.utc),
    )
    assert data[P] == 13.0


@pytest.mark.asyncio
async def test_outage_longer_than_a_day_catches_up_missed_days(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    await _run(coord, {(P, D18): 10.0})
    # No successful poll until the 21st: the rest of the 18th, the whole
    # 19th and 20th, and the 21st so far must all be counted.
    data = await _run(
        coord,
        {
            (P, D18): 12.0,
            (P, date(2026, 12, 19)): 20.0,
            (P, date(2026, 12, 20)): 15.0,
            (P, date(2026, 12, 21)): 3.0,
        },
        now=datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc),
    )
    assert data[P] == 50.0


@pytest.mark.asyncio
async def test_catch_up_is_capped_at_seven_days(hass):
    coord, _ = _make(hass)
    await coord.async_load()
    await _run(coord, {(P, D18): 10.0})
    days = []

    async def _get(session, token, gateway_id, path, day):
        days.append(day)
        return 0.0

    with patch("custom_components.mybuderus.energy.get_recording", side_effect=_get), patch(
        "custom_components.mybuderus.energy.dt_util.now",
        return_value=datetime(2027, 1, 18, 9, 0, tzinfo=timezone.utc),
    ):
        await coord._async_update_data()

    assert min(days) == date(2027, 1, 11)
