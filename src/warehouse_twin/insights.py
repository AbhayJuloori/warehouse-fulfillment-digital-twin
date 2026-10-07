"""Decision analyses answered with fresh simulator replays.

Every number here comes from SimPy runs on common random seeds, not from surrogate
predictions. The surrogate is used only to shortlist plans inside `optimize`.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

from warehouse_twin.config import BASELINE, Scenario, SlottingPolicy
from warehouse_twin.optimizer import _upper_bootstrap, optimize, staffing_cost
from warehouse_twin.profile import DemandProfile, load_profile
from warehouse_twin.simulator import simulate
from warehouse_twin.surrogate import FEATURES, TARGETS, _load_bundle

REPLAY_SEED = 2_000_000_000  # disjoint from training, verification, and confirmation seeds
MAX_BREACH = 0.05


def replay(scenario: Scenario, profile: DemandProfile, reps: int = 24) -> dict[str, float]:
    """Summarize one plan over `reps` common simulator seeds."""
    results = [
        simulate(scenario.model_copy(update={"seed": REPLAY_SEED + rep}), profile)
        for rep in range(reps)
    ]
    breaches = [r.sla_breach_rate for r in results]
    return {
        "mean_breach": float(np.mean(breaches)),
        "upper_breach": _upper_bootstrap(breaches),
        "mean_p95_minutes": float(np.mean([r.p95_cycle_minutes for r in results])),
        "mean_cost": float(np.mean([staffing_cost(scenario, r.makespan_minutes) for r in results])),
        "picker_utilization": float(np.mean([r.picker_utilization for r in results])),
        "packer_utilization": float(np.mean([r.packer_utilization for r in results])),
        "picker_minutes_per_order": float(
            np.mean([r.picker_busy_minutes / r.completed_orders for r in results])
        ),
        "mean_makespan_minutes": float(np.mean([r.makespan_minutes for r in results])),
    }


def _plan_fields(scenario: Scenario) -> dict:
    return {
        "picker_count": scenario.picker_count,
        "packer_count": scenario.packer_count,
        "batch_size": scenario.batch_size,
        "wave_interval_min": scenario.wave_interval_min,
        "slotting_policy": scenario.slotting_policy.value,
    }


def load_recommended(artifact_dir: Path) -> Scenario:
    report = json.loads((artifact_dir / "optimization.json").read_text())
    if not report.get("selected"):
        raise ValueError("optimization.json has no verified plan; run `warehouse-twin optimize`")
    return Scenario.model_validate(report["selected"]["scenario"])


def staffing_curves(
    baseline: Scenario, recommended: Scenario, profile: DemandProfile, reps: int
) -> list[dict]:
    """Cost and service for each picker headcount under today's and the recommended process."""
    rows = []
    for label, plan in (("current process", baseline), ("recommended process", recommended)):
        for pickers in range(4, 11):
            scenario = plan.model_copy(update={"picker_count": pickers})
            rows.append({"process": label, **_plan_fields(scenario), **replay(scenario, profile, reps)})
    return rows


def lever_sweeps(recommended: Scenario, profile: DemandProfile, reps: int) -> list[dict]:
    """Move one lever at a time away from the recommended plan."""
    grid: dict[str, list] = {
        "batch_size": list(range(1, 11)),
        "wave_interval_min": [3, 5, 8, 12, 17, 22, 26, 30],
        "packer_count": [2, 3, 4, 5, 6],
        "slotting_policy": [policy.value for policy in SlottingPolicy],
    }
    rows = []
    for lever, values in grid.items():
        for value in values:
            scenario = recommended.model_copy(
                update={lever: SlottingPolicy(value) if lever == "slotting_policy" else value}
            )
            rows.append(
                {"lever": lever, "value": value, **_plan_fields(scenario), **replay(scenario, profile, reps)}
            )
    return rows


def slotting_by_batch(profile: DemandProfile, reps: int) -> list[dict]:
    """Picker walk-and-pick minutes per order, with ample staff so queues do not interfere."""
    rows = []
    for batch in (1, 2, 3, 4, 6, 8, 10):
        for policy in SlottingPolicy:
            scenario = BASELINE.model_copy(
                update={
                    "picker_count": 16,
                    "packer_count": 9,
                    "batch_size": batch,
                    "slotting_policy": policy,
                }
            )
            rows.append({"batch_size": batch, "slotting_policy": policy.value, **replay(scenario, profile, reps)})
    return rows


def capacity_plan(
    baseline: Scenario,
    profile: DemandProfile,
    artifact_dir: Path,
    volumes: tuple[float, ...],
    trials: int,
    reps: int,
) -> list[dict]:
    """Cheapest verified plan per demand level, and whether today's plan still holds."""
    rows = []
    for volume in volumes:
        demand = baseline.model_copy(update={"volume_multiplier": volume})
        report = optimize(
            demand,
            artifact_dir,
            profile,
            trials=trials,
            finalist_count=8,
            verification_reps=reps,
            output_name=None,
        )
        current = replay(demand, profile, reps)
        selected = report["selected"]
        confirmed = selected["confirmation"] if selected else {}
        rows.append(
            {
                "volume_multiplier": volume,
                "orders_per_shift": demand.effective_order_count,
                "current_plan_mean_breach": current["mean_breach"],
                "current_plan_upper_breach": current["upper_breach"],
                "current_plan_cost": current["mean_cost"],
                "plan": _plan_fields(Scenario.model_validate(selected["scenario"])) if selected else None,
                "plan_cost": confirmed["simulated_mean_cost_dollars"] if selected else None,
                "plan_mean_breach": confirmed["simulated_mean_breach_rate"] if selected else None,
                "plan_upper_breach": confirmed["simulated_breach_upper_95"] if selected else None,
            }
        )
    return rows


def search_comparison(
    baseline: Scenario, profile: DemandProfile, artifact_dir: Path, trials: int, reps: int
) -> list[dict]:
    """Same Optuna budget, surrogate-scored versus simulator-scored trials."""
    rows = []
    for evaluator in ("surrogate", "simulator"):
        report = optimize(
            baseline,
            artifact_dir,
            profile,
            trials=trials,
            verification_reps=reps,
            evaluator=evaluator,
            output_name=None,
        )
        selected = report["selected"]
        confirmed = selected["confirmation"] if selected else {}
        rows.append(
            {
                "evaluator": evaluator,
                "search_seconds": report["search_seconds"],
                "search_simulations": report["search_simulations"],
                "verified_feasible": sum(c["meets_95pct_sla_with_upper_bound"] for c in report["candidates"]),
                "finalists": report["finalists_verified"],
                "plan": _plan_fields(Scenario.model_validate(selected["scenario"])) if selected else None,
                "rejected_at_confirmation": report["rejected_at_confirmation"],
                "plan_cost": confirmed["simulated_mean_cost_dollars"] if selected else None,
                "plan_upper_breach": confirmed["simulated_breach_upper_95"] if selected else None,
            }
        )
    return rows


def surrogate_holdout(runs_path: Path, artifact_dir: Path, seed: int = 2026) -> list[dict]:
    """Rebuild the exact grouped holdout used in training and score the saved models."""
    runs = pd.read_csv(runs_path)
    grouped = runs.groupby("config_id", as_index=False).agg(
        {**{name: "first" for name in FEATURES}, **{name: "mean" for name in TARGETS}}
    )
    split = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed)
    _, test_idx = next(split.split(grouped, groups=grouped["config_id"]))
    test = grouped.iloc[test_idx]
    bundle = _load_bundle(artifact_dir)
    rows = []
    for target in TARGETS:
        predicted = bundle.models[target].predict(test[FEATURES])
        rows.extend(
            {"target": target, "actual": float(a), "predicted": float(p)}
            for a, p in zip(test[target], predicted, strict=True)
        )
    return rows


def build_insights(
    artifact_dir: Path = Path("artifacts"),
    profile: DemandProfile | None = None,
    reps: int = 24,
    trials: int = 400,
    volumes: tuple[float, ...] = (0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5),
) -> dict:
    profile = profile or load_profile()
    recommended = load_recommended(artifact_dir)
    baseline_summary = replay(BASELINE, profile, reps)
    recommended_summary = replay(recommended, profile, reps)
    return {
        "data_source": profile.source,
        "replications": reps,
        "max_breach_rate": MAX_BREACH,
        "sla_minutes": BASELINE.sla_minutes,
        "baseline": {**_plan_fields(BASELINE), **baseline_summary},
        "recommended": {**_plan_fields(recommended), **recommended_summary},
        "staffing_curves": staffing_curves(BASELINE, recommended, profile, reps),
        "lever_sweeps": lever_sweeps(recommended, profile, reps),
        "slotting_by_batch": slotting_by_batch(profile, reps),
        "capacity_plan": capacity_plan(BASELINE, profile, artifact_dir, volumes, trials, reps),
        "search_comparison": search_comparison(BASELINE, profile, artifact_dir, trials, reps),
        "surrogate_holdout": surrogate_holdout(artifact_dir / "training_runs.csv", artifact_dir),
    }


def _rounded(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_rounded(item) for item in value]
    return value


def summarize(insights: dict) -> dict:
    """Small, commit-safe aggregate (no source records, no per-config holdout rows)."""
    holdout = pd.DataFrame(insights["surrogate_holdout"])
    accuracy = {
        target: {
            "r2": float(
                1
                - ((group.actual - group.predicted) ** 2).sum()
                / ((group.actual - group.actual.mean()) ** 2).sum()
            ),
            "mae": float((group.actual - group.predicted).abs().mean()),
        }
        for target, group in holdout.groupby("target")
    }
    base, rec = insights["baseline"], insights["recommended"]
    return _rounded(
        {
            **{key: value for key, value in insights.items() if key != "surrogate_holdout"},
            "headline": {
                "labor_cost_change_pct": 100 * (rec["mean_cost"] / base["mean_cost"] - 1),
                "labor_saving_per_shift": base["mean_cost"] - rec["mean_cost"],
                "headcount_change": (rec["picker_count"] + rec["packer_count"])
                - (base["picker_count"] + base["packer_count"]),
            },
            "surrogate_holdout_accuracy": accuracy,
        }
    )
