"""Search a learned simulator surrogate and confirm finalists in SimPy."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import optuna

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.profile import DemandProfile, load_profile
from warehouse_twin.simulator import simulate
from warehouse_twin.surrogate import predict_scenario

PICKER_DOLLARS_PER_HOUR = 25.0  # illustrative cost inputs, not observed wages
PACKER_DOLLARS_PER_HOUR = 22.0
SHIFT_HOURS = 8


def staffing_cost(scenario: Scenario, makespan_minutes: float = 480.0) -> float:
    hours = max(SHIFT_HOURS, makespan_minutes / 60)
    return hours * (
        scenario.picker_count * PICKER_DOLLARS_PER_HOUR
        + scenario.packer_count * PACKER_DOLLARS_PER_HOUR
    )


def _upper_bootstrap(values: list[float], seed: int = 2026, draws: int = 3000) -> float:
    rng = np.random.default_rng(seed)
    matrix = rng.choice(values, size=(draws, len(values)), replace=True)
    return float(np.quantile(matrix.mean(axis=1), 0.95))


def optimize(
    baseline: Scenario,
    artifact_dir: Path = Path("artifacts"),
    profile: DemandProfile | None = None,
    trials: int = 400,
    finalist_count: int = 12,
    verification_reps: int = 24,
    seed: int = 2026,
) -> dict:
    profile = profile or load_profile()
    if baseline.order_count != 320 or baseline.sla_minutes != 120:
        raise ValueError("optimization currently requires 320 base orders and a 120-minute SLA")
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=seed))

    def objective(trial: optuna.Trial) -> float:
        scenario = baseline.model_copy(
            update={
                "picker_count": trial.suggest_int("picker_count", 4, 16),
                "packer_count": trial.suggest_int("packer_count", 2, 9),
                "batch_size": trial.suggest_int("batch_size", 1, 10),
                "wave_interval_min": trial.suggest_int("wave_interval_min", 3, 30),
                "slotting_policy": SlottingPolicy(
                    trial.suggest_categorical("slotting_policy", [policy.value for policy in SlottingPolicy])
                ),
            }
        )
        prediction = predict_scenario(scenario, artifact_dir, profile)
        trial.set_user_attr("predicted_breach_rate", prediction["sla_breach_rate"])
        estimated_cost = staffing_cost(scenario, prediction["makespan_minutes"])
        trial.set_user_attr("predicted_cost_dollars", estimated_cost)
        # A strong constraint penalty makes cheaper predicted-infeasible plans unattractive.
        return estimated_cost + 100000 * max(0.0, prediction["sla_breach_rate"] - 0.05)

    study.optimize(objective, n_trials=trials, show_progress_bar=False)
    unique: dict[tuple, tuple[float, Scenario, float]] = {}
    for trial in study.trials:
        if trial.value is None or trial.user_attrs.get("predicted_breach_rate", 1) > 0.05:
            continue
        scenario = baseline.model_copy(
            update={
                **trial.params,
                "slotting_policy": SlottingPolicy(trial.params["slotting_policy"]),
            }
        )
        key = (
            scenario.picker_count,
            scenario.packer_count,
            scenario.batch_size,
            scenario.wave_interval_min,
            scenario.slotting_policy.value,
        )
        unique[key] = (
            trial.user_attrs["predicted_cost_dollars"],
            scenario,
            trial.user_attrs["predicted_breach_rate"],
        )
    finalists = sorted(unique.values(), key=lambda item: (item[0], item[2]))[:finalist_count]
    verified = []
    for rank, (predicted_cost, scenario, predicted_breach) in enumerate(finalists):
        results = [
            simulate(scenario.model_copy(update={"seed": seed + 500000 + rep}), profile)
            for rep in range(verification_reps)
        ]
        breaches = [result.sla_breach_rate for result in results]
        p95 = [result.p95_cycle_minutes for result in results]
        costs = [staffing_cost(scenario, result.makespan_minutes) for result in results]
        upper = _upper_bootstrap(breaches, seed + rank)
        verified.append(
            {
                "scenario": scenario.model_dump(mode="json"),
                "predicted_cost_dollars": predicted_cost,
                "simulated_mean_cost_dollars": float(np.mean(costs)),
                "simulated_mean_makespan_minutes": float(np.mean([r.makespan_minutes for r in results])),
                "surrogate_breach_rate": predicted_breach,
                "simulated_mean_breach_rate": float(np.mean(breaches)),
                "simulated_breach_upper_95": upper,
                "simulated_mean_p95_minutes": float(np.mean(p95)),
                "verification_reps": verification_reps,
                "meets_95pct_sla_with_upper_bound": upper <= 0.05,
            }
        )
    feasible = [item for item in verified if item["meets_95pct_sla_with_upper_bound"]]
    selected = min(feasible, key=lambda item: item["simulated_mean_cost_dollars"], default=None)
    baseline_results = [
        simulate(baseline.model_copy(update={"seed": seed + 500000 + rep}), profile)
        for rep in range(verification_reps)
    ]
    baseline_summary = {
        "scenario": baseline.model_dump(mode="json"),
        "simulated_mean_cost_dollars": float(
            np.mean([staffing_cost(baseline, r.makespan_minutes) for r in baseline_results])
        ),
        "simulated_mean_breach_rate": float(
            np.mean([r.sla_breach_rate for r in baseline_results])
        ),
        "simulated_breach_upper_95": _upper_bootstrap(
            [r.sla_breach_rate for r in baseline_results], seed + 999
        ),
        "simulated_mean_p95_minutes": float(
            np.mean([r.p95_cycle_minutes for r in baseline_results])
        ),
        "verification_reps": verification_reps,
    }
    report = {
        "data_source": profile.source,
        "trials": trials,
        "predicted_feasible_unique": len(unique),
        "finalists_verified": len(verified),
        "sla_minutes": baseline.sla_minutes,
        "max_breach_rate": 0.05,
        "labor_cost_assumption": {
            "picker_dollars_per_hour": PICKER_DOLLARS_PER_HOUR,
            "packer_dollars_per_hour": PACKER_DOLLARS_PER_HOUR,
            "shift_hours": SHIFT_HOURS,
            "overtime": "All picker and packer staffing charged through simulated last completion.",
        },
        "selected": selected,
        "baseline": baseline_summary,
        "selected_cost_change_vs_baseline_pct": (
            100
            * (selected["simulated_mean_cost_dollars"] / baseline_summary["simulated_mean_cost_dollars"] - 1)
            if selected
            else None
        ),
        "candidates": verified,
    }
    artifact_dir.mkdir(parents=True, exist_ok=True)
    (artifact_dir / "optimization.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
