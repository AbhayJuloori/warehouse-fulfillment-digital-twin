from __future__ import annotations

import csv
from pathlib import Path

import pytest

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.profile import import_instacart, synthetic_profile
from warehouse_twin.queueing import validate_mm_c
from warehouse_twin.simulator import simulate


def test_simulation_is_reproducible_and_drains_all_orders() -> None:
    scenario = Scenario(order_count=300, seed=123)
    first = simulate(scenario)
    second = simulate(scenario)
    assert first == second
    assert first.completed_orders == 300
    assert first.makespan_minutes >= 480
    assert 0 <= first.picker_utilization <= 1
    assert 0 <= first.packer_utilization <= 1


def test_added_staff_improves_high_volume_shift() -> None:
    constrained = Scenario(
        picker_count=3,
        packer_count=2,
        batch_size=4,
        wave_interval_min=15,
        order_count=700,
        seed=123,
    )
    staffed = constrained.model_copy(update={"picker_count": 12, "packer_count": 8})
    a = simulate(constrained)
    b = simulate(staffed)
    assert b.p95_cycle_minutes < a.p95_cycle_minutes
    assert b.sla_breach_rate < a.sla_breach_rate


def test_slotting_policy_changes_pick_path() -> None:
    profile = synthetic_profile()
    scenario = Scenario(order_count=400, seed=72)
    random_result = simulate(scenario, profile)
    affinity_result = simulate(
        scenario.model_copy(update={"slotting_policy": SlottingPolicy.AFFINITY}), profile
    )
    assert random_result.picker_busy_minutes != pytest.approx(affinity_result.picker_busy_minutes)


def test_queue_control_matches_mmc_and_littles_law() -> None:
    check = validate_mm_c()
    assert check.completed_after_warmup > 10000
    assert check.observed_mean_system_minutes == pytest.approx(
        check.theoretical_mean_system_minutes, rel=0.06
    )
    assert check.observed_mean_wip == pytest.approx(check.theoretical_mean_wip, rel=0.06)
    assert check.observed_mean_wip == pytest.approx(check.little_law_wip, rel=0.04)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_instacart_import_uses_order_hours_baskets_and_co_purchase(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "orders.csv",
        ["order_id", "order_hour_of_day"],
        [
            {"order_id": 100, "order_hour_of_day": 9},
            {"order_id": 101, "order_hour_of_day": 10},
            {"order_id": 102, "order_hour_of_day": 10},
        ],
    )
    _write_csv(
        tmp_path / "products.csv",
        ["product_id", "aisle_id"],
        [
            {"product_id": 11, "aisle_id": 1},
            {"product_id": 12, "aisle_id": 2},
            {"product_id": 13, "aisle_id": 3},
        ],
    )
    _write_csv(
        tmp_path / "order_products__prior.csv",
        ["order_id", "product_id"],
        [
            {"order_id": 100, "product_id": 11},
            {"order_id": 100, "product_id": 12},
            {"order_id": 101, "product_id": 11},
            {"order_id": 102, "product_id": 13},
        ],
    )
    profile = import_instacart(tmp_path, tmp_path / "profile.json")
    assert profile.source_order_count == 3
    assert profile.source_line_count == 4
    assert profile.hourly_weights[:2] == pytest.approx([1 / 3, 2 / 3])
    assert profile.basket_sizes == [1, 2]
    assert profile.sku_ids[0] == 11
    assert len(profile.sku_affinity_zones) == 3
    assert profile.basket_templates == [[1, 0]]
