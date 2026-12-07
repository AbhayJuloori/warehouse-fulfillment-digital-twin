"""Mixed-integer staffing model, validated by replaying its plan in the SimPy twin.

The MILP picks pickers, packers and one (batch size, wave interval, slotting) process plan to
minimize straight-time labor cost, subject to peak-hour capacity at a utilization cap, a lead-time
budget and headcount bounds. Per-order work and the no-queue p95 cycle time of each process plan are
measured in the twin with ample staff, so the MILP and the twin share one work model. A capacity
model cannot see queueing delay, so the utilization cap and lead-time budget are service knobs: the
MILP is solved over a grid of both, each distinct plan is replayed on verification seeds, the
cheapest that meets the late-order target is kept, and it is reported on confirmation seeds never
used to choose it.

The twin holds one headcount for the whole shift, so the model staffs the shift, not hourly blocks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.optimizer import (
    CONFIRMATION_SEED,
    PACKER_DOLLARS_PER_HOUR,
    PICKER_DOLLARS_PER_HOUR,
    SHIFT_HOURS,
    _replay_summary,
)
from warehouse_twin.profile import DemandProfile
from warehouse_twin.simulator import simulate

BATCH_SIZES = tuple(range(1, 11))
WAVE_INTERVALS = (3, 5, 8, 10, 15, 20, 30)
UTILIZATION_CAPS = (1.0, 0.975, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70, 0.65, 0.60)
LEAD_BUDGETS = (50.0, 60.0, 70.0, 80.0, 90.0, 100.0, 120.0)  # minutes of no-queue p95 cycle
WORK_SEED = 2026 + 700_000  # separate from search (300000), verification (500000), confirmation
VERIFICATION_SEED = 2026 + 500_000


class InfeasiblePlan(ValueError):
    """No staffing within the headcount bounds covers peak-hour work at the utilization cap."""


@dataclass(frozen=True)
class WorkModel:
    peak_orders_per_hour: float
    pick_minutes: dict[tuple[int, int, str], float]  # per order, by (batch, wave, slotting)
    pack_minutes: float  # per order
    lead_minutes: dict[tuple[int, int, str], float]  # p95 cycle with ample staff (no queueing)


def measure_work(
    profile: DemandProfile, volume: float = 1.0, reps: int = 3, order_count: int = 320
) -> WorkModel:
    """Per-order work and no-queue p95 cycle for every process plan, from the twin with ample staff."""
    pick, pack, lead = {}, [], {}
    for slotting in SlottingPolicy:
        for batch in BATCH_SIZES:
            for wave in WAVE_INTERVALS:
                runs = [
                    simulate(
                        Scenario(picker_count=24, packer_count=16, batch_size=batch,
                                 wave_interval_min=wave, slotting_policy=slotting,
                                 order_count=order_count, volume_multiplier=volume,
                                 seed=WORK_SEED + rep),
                        profile,
                    )
                    for rep in range(reps)
                ]
                pick[(batch, wave, slotting.value)] = float(
                    np.mean([r.picker_busy_minutes / r.completed_orders for r in runs]))
                lead[(batch, wave, slotting.value)] = float(np.mean([r.p95_cycle_minutes for r in runs]))
                pack.extend(r.packer_busy_minutes / r.completed_orders for r in runs)
    n = round(order_count * volume)
    return WorkModel(n * max(profile.hourly_weights), pick, float(np.mean(pack)), lead)


def solve(
    work: WorkModel,
    utilization_cap: float,
    lead_budget: float = float("inf"),
    pickers: tuple[int, int] = (2, 24),
    packers: tuple[int, int] = (1, 16),
    solver: str = "cbc",
) -> dict:
    """Cheapest straight-time staffing and process plan. solver: cbc (PuLP) or cplex (docplex)."""
    if not 0 < utilization_cap <= 1:
        raise ValueError("utilization_cap must be in (0, 1]")
    if pickers[0] > pickers[1] or packers[0] > packers[1]:
        raise ValueError("headcount bounds must be (low, high) with low <= high")
    plans = sorted(plan for plan in work.pick_minutes if work.lead_minutes[plan] <= lead_budget)
    if not plans:
        raise InfeasiblePlan(f"no process plan has a no-queue p95 cycle within {lead_budget} min")
    # The tie-break weight on pick minutes is far below one dollar of labor, so among plans that
    # need the same headcount the model keeps the one with the least picker work.
    tie = 1e-6
    started = time.perf_counter()
    if solver == "cbc":
        p, k, plan, objective = _solve_pulp(work, utilization_cap, pickers, packers, plans, tie)
    elif solver == "cplex":
        p, k, plan, objective = _solve_docplex(work, utilization_cap, pickers, packers, plans, tie)
    else:
        raise ValueError(f"unknown solver {solver!r}")
    batch, wave, slotting = plan
    return {
        "solver": solver,
        "utilization_cap": utilization_cap,
        "lead_budget_minutes": lead_budget,
        "picker_count": p,
        "packer_count": k,
        "batch_size": batch,
        "wave_interval_min": wave,
        "slotting_policy": slotting,
        "straight_time_cost_dollars": SHIFT_HOURS * (
            p * PICKER_DOLLARS_PER_HOUR + k * PACKER_DOLLARS_PER_HOUR),
        "objective": objective,
        "pick_minutes_per_order": work.pick_minutes[plan],
        "pack_minutes_per_order": work.pack_minutes,
        "lead_minutes": work.lead_minutes[plan],
        "variables": 2 + len(plans),
        "constraints": 3,
        "solve_seconds": time.perf_counter() - started,
    }


def _solve_pulp(work, cap, pickers, packers, plans, tie):
    import pulp

    prob = pulp.LpProblem("staffing", pulp.LpMinimize)
    p = pulp.LpVariable("pickers", pickers[0], pickers[1], cat="Integer")
    k = pulp.LpVariable("packers", packers[0], packers[1], cat="Integer")
    x = {plan: pulp.LpVariable(f"plan_{plan[0]}_{plan[1]}_{plan[2]}", cat="Binary") for plan in plans}
    pick_work = pulp.lpSum(work.pick_minutes[plan] * x[plan] for plan in plans)
    prob += SHIFT_HOURS * (PICKER_DOLLARS_PER_HOUR * p + PACKER_DOLLARS_PER_HOUR * k) + tie * pick_work
    prob += pulp.lpSum(x.values()) == 1, "one_process_plan"
    prob += 60 * cap * p >= work.peak_orders_per_hour * pick_work, "peak_pick_capacity"
    prob += 60 * cap * k >= work.peak_orders_per_hour * work.pack_minutes, "peak_pack_capacity"
    prob.solve(pulp.PULP_CBC_CMD(msg=False))
    if pulp.LpStatus[prob.status] != "Optimal":
        raise InfeasiblePlan(f"CBC status {pulp.LpStatus[prob.status]}")
    chosen = max(plans, key=lambda plan: x[plan].value())
    return round(p.value()), round(k.value()), chosen, float(pulp.value(prob.objective))


def _solve_docplex(work, cap, pickers, packers, plans, tie):
    from docplex.mp.model import Model  # CPLEX Community Edition: up to 1,000 variables/constraints

    m = Model("staffing")
    p = m.integer_var(pickers[0], pickers[1], "pickers")
    k = m.integer_var(packers[0], packers[1], "packers")
    x = {plan: m.binary_var(f"plan_{plan[0]}_{plan[1]}_{plan[2]}") for plan in plans}
    pick_work = m.sum(work.pick_minutes[plan] * x[plan] for plan in plans)
    m.minimize(SHIFT_HOURS * (PICKER_DOLLARS_PER_HOUR * p + PACKER_DOLLARS_PER_HOUR * k) + tie * pick_work)
    m.add_constraint(m.sum(x.values()) == 1)
    m.add_constraint(60 * cap * p >= work.peak_orders_per_hour * pick_work)
    m.add_constraint(60 * cap * k >= work.peak_orders_per_hour * work.pack_minutes)
    sol = m.solve()
    if sol is None:
        raise InfeasiblePlan(f"CPLEX status {m.solve_details.status}")
    chosen = max(plans, key=lambda plan: sol.get_value(x[plan]))
    return round(sol.get_value(p)), round(sol.get_value(k)), chosen, float(sol.objective_value)


def scenario_for(plan: dict, volume: float = 1.0) -> Scenario:
    return Scenario(
        picker_count=plan["picker_count"], packer_count=plan["packer_count"],
        batch_size=plan["batch_size"], wave_interval_min=plan["wave_interval_min"],
        slotting_policy=SlottingPolicy(plan["slotting_policy"]), volume_multiplier=volume,
    )


def plan_for_target(
    work: WorkModel, profile: DemandProfile, target: float, volume: float = 1.0,
    reps: int = 24, solver: str = "cbc",
) -> dict:
    """Solve the MILP over the knob grid, keep the cheapest plan that meets the target when replayed
    on verification seeds, then replay it once on confirmation seeds."""
    verification = [VERIFICATION_SEED + rep for rep in range(reps)]
    confirmation = [CONFIRMATION_SEED + rep for rep in range(reps)]
    candidates: dict[tuple, dict] = {}
    for cap in UTILIZATION_CAPS:
        for budget in LEAD_BUDGETS:
            try:
                plan = solve(work, cap, budget, solver=solver)
            except InfeasiblePlan:
                continue
            key = tuple(plan[f] for f in ("picker_count", "packer_count", "batch_size",
                                          "wave_interval_min", "slotting_policy"))
            if key not in candidates:
                summary = _replay_summary(scenario_for(plan, volume), profile, verification, 2026)
                candidates[key] = {"plan": plan, "verification": summary}
    feasible = [c for c in candidates.values() if c["verification"]["simulated_breach_upper_95"] <= target]
    out = {"target": target, "volume": volume, "milp_solves": len(UTILIZATION_CAPS) * len(LEAD_BUDGETS),
           "distinct_plans_replayed": len(candidates), "plan": None}
    if not feasible:
        return out
    best = min(feasible, key=lambda c: c["verification"]["simulated_mean_cost_dollars"])
    confirmed = _replay_summary(scenario_for(best["plan"], volume), profile, confirmation, 2026 + 777)
    return {**out, **best, "confirmation": confirmed,
            "meets_target_on_confirmation": confirmed["simulated_breach_upper_95"] <= target}


# The Optuna plan recommended in docs/results/summary.json, replayed on the same seeds for comparison.
OPTUNA_PLAN = {"picker_count": 6, "packer_count": 3, "batch_size": 6, "wave_interval_min": 8,
               "slotting_policy": "abc"}


def run_study(
    profile: DemandProfile,
    volumes: tuple[float, ...] = (0.8, 1.0, 1.2),
    targets: tuple[float, ...] = (0.05, 0.02, 0.01, 0.005),
    solver: str = "cbc",
    reps: int = 24,
) -> dict:
    """MILP plans across demand levels and late-order targets, next to the Optuna plan."""
    confirmation = [CONFIRMATION_SEED + rep for rep in range(reps)]
    rows, optuna_rows = [], []
    started = time.perf_counter()
    for volume in volumes:
        work = measure_work(profile, volume)
        optuna_rows.append({"volume": volume, **_replay_summary(
            scenario_for(OPTUNA_PLAN, volume), profile, confirmation, 2026 + 777)})
        rows.extend(plan_for_target(work, profile, target, volume, reps, solver) for target in targets)
    return {
        "data_source": profile.source,
        "solver": solver,
        "objective": "straight-time labor cost (8 h x wage x headcount); reported cost adds overtime",
        "constraints": ["exactly one (batch, wave, slotting) process plan",
                        "peak-hour picker minutes <= 60 x utilization cap x pickers",
                        "peak-hour packer minutes <= 60 x utilization cap x packers",
                        "no-queue p95 cycle of the plan <= lead-time budget",
                        "pickers in [2, 24], packers in [1, 16]"],
        "utilization_caps": list(UTILIZATION_CAPS),
        "lead_budgets_minutes": list(LEAD_BUDGETS),
        "verification_reps": reps,
        "seeds": {"work_model": WORK_SEED, "verification": VERIFICATION_SEED,
                  "confirmation": CONFIRMATION_SEED},
        "optuna_plan": OPTUNA_PLAN,
        "optuna_plan_on_confirmation": optuna_rows,
        "milp_plans": rows,
        "seconds": time.perf_counter() - started,
    }
