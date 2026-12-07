import importlib.util

import pytest

from warehouse_twin.milp import InfeasiblePlan, WorkModel, solve


def tiny() -> WorkModel:
    # 30 orders in the peak hour. Plan A: 10 picker-min per order, no-queue p95 of 40 min.
    # Plan B: 6 picker-min per order but a 90-min no-queue p95 (long waves). Pack: 4 min per order.
    return WorkModel(
        peak_orders_per_hour=30.0,
        pick_minutes={(1, 5, "random"): 10.0, (6, 30, "abc"): 6.0},
        pack_minutes=4.0,
        lead_minutes={(1, 5, "random"): 40.0, (6, 30, "abc"): 90.0},
    )


def test_known_optimum():
    # B needs ceil(30*6/60) = 3 pickers and ceil(30*4/60) = 2 packers: 8 h x (3x25 + 2x22) = $952.
    plan = solve(tiny(), utilization_cap=1.0)
    assert (plan["picker_count"], plan["packer_count"], plan["batch_size"]) == (3, 2, 6)
    assert plan["straight_time_cost_dollars"] == 952.0


def test_lead_budget_and_cap_change_the_optimum():
    # Budget rules out B; A at a 0.8 cap needs ceil(300/48) = 7 pickers and ceil(120/48) = 3 packers.
    plan = solve(tiny(), utilization_cap=0.8, lead_budget=60.0)
    assert (plan["picker_count"], plan["packer_count"], plan["batch_size"]) == (7, 3, 1)


def test_infeasible_headcount_bounds():
    with pytest.raises(InfeasiblePlan):
        solve(tiny(), utilization_cap=1.0, pickers=(2, 2))


def test_no_plan_within_lead_budget():
    with pytest.raises(InfeasiblePlan):
        solve(tiny(), utilization_cap=1.0, lead_budget=10.0)


@pytest.mark.parametrize("kwargs", [{"utilization_cap": 0.0}, {"utilization_cap": 1.0, "pickers": (5, 3)}])
def test_bad_inputs(kwargs):
    with pytest.raises(ValueError):
        solve(tiny(), **kwargs)


@pytest.mark.skipif(importlib.util.find_spec("docplex") is None or importlib.util.find_spec("cplex") is None,
                    reason="CPLEX not installed (optional: uv sync --extra cplex)")
def test_cplex_matches_cbc():
    for kwargs in ({"utilization_cap": 1.0}, {"utilization_cap": 0.8, "lead_budget": 60.0}):
        a, b = solve(tiny(), solver="cbc", **kwargs), solve(tiny(), solver="cplex", **kwargs)
        assert a["straight_time_cost_dollars"] == b["straight_time_cost_dollars"]
