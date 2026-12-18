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
