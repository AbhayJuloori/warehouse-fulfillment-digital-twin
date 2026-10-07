"""Search a learned simulator surrogate and confirm finalists in SimPy."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Literal

import numpy as np
import optuna

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.profile import DemandProfile, load_profile
from warehouse_twin.simulator import simulate
from warehouse_twin.surrogate import predict_scenario

PICKER_DOLLARS_PER_HOUR = 25.0  # illustrative cost inputs, not observed wages
PACKER_DOLLARS_PER_HOUR = 22.0
SHIFT_HOURS = 8
# Far above every training (2026 + 100000·config + rep) and verification seed.
CONFIRMATION_SEED = 1_000_000_000


def staffing_cost(scenario: Scenario, makespan_minutes: float = 480.0) -> float:
    hours = max(SHIFT_HOURS, makespan_minutes / 60)
    return hours * (
        scenario.picker_count * PICKER_DOLLARS_PER_HOUR
        + scenario.packer_count * PACKER_DOLLARS_PER_HOUR
    )


def _replay_summary(
    scenario: Scenario, profile: DemandProfile, seeds: list[int], bootstrap_seed: int
) -> dict[str, float]:
    results = [simulate(scenario.model_copy(update={"seed": s}), profile) for s in seeds]
    breaches = [result.sla_breach_rate for result in results]
    return {
        "simulated_mean_cost_dollars": float(
            np.mean([staffing_cost(scenario, r.makespan_minutes) for r in results])
        ),
        "simulated_mean_makespan_minutes": float(np.mean([r.makespan_minutes for r in results])),
        "simulated_mean_breach_rate": float(np.mean(breaches)),
        "simulated_breach_upper_95": _upper_bootstrap(breaches, bootstrap_seed),
        "simulated_mean_p95_minutes": float(np.mean([r.p95_cycle_minutes for r in results])),
    }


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
    evaluator: Literal["surrogate", "simulator"] = "simulator",
    search_reps: int = 3,
    output_name: str | None = "optimization.json",
    max_rounds: int = 4,
) -> dict:
    profile = profile or load_profile()
    if baseline.order_count != 320 or baseline.sla_minutes != 120:
        raise ValueError("optimization currently requires 320 base orders and a 120-minute SLA")
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=seed))
    search_simulations = 0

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
        nonlocal search_simulations
        if evaluator == "surrogate":
            prediction = predict_scenario(scenario, artifact_dir, profile)
        else:
            # Direct search: average a few simulator seeds per trial instead of the surrogate.
            runs = [
                simulate(scenario.model_copy(update={"seed": seed + 300000 + rep}), profile)
                for rep in range(search_reps)
            ]
            search_simulations += search_reps
            prediction = {
                "sla_breach_rate": float(np.mean([r.sla_breach_rate for r in runs])),
                "makespan_minutes": float(np.mean([r.makespan_minutes for r in runs])),
            }
        trial.set_user_attr("predicted_breach_rate", prediction["sla_breach_rate"])
        estimated_cost = staffing_cost(scenario, prediction["makespan_minutes"])
        trial.set_user_attr("predicted_cost_dollars", estimated_cost)
        # A strong constraint penalty makes cheaper predicted-infeasible plans unattractive.
        return estimated_cost + 100000 * max(0.0, prediction["sla_breach_rate"] - 0.05)

    search_start = time.perf_counter()
    study.optimize(objective, n_trials=trials, show_progress_bar=False)
    search_seconds = time.perf_counter() - search_start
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
    ranked = sorted(unique.values(), key=lambda item: (item[0], item[2]))
    verification_seeds = [seed + 500000 + rep for rep in range(verification_reps)]
    # Picking the cheapest finalist on the same seeds that scored it overstates its margin
    # (winner's curse), so each pick must pass again on seeds never used for selection.
    confirmation_seeds = [CONFIRMATION_SEED + rep for rep in range(verification_reps)]
    verified: list[dict] = []
    selected = None
    rejected_at_confirmation = 0
    # Verify shortlists in predicted-cost order; when every finalist in a round sits on the
    # noisy side of the limit, move on to the next round rather than report nothing.
    for start in range(0, min(len(ranked), finalist_count * max_rounds), finalist_count):
        round_items = []
        for rank, (predicted_cost, scenario, predicted_breach) in enumerate(
            ranked[start : start + finalist_count], start
        ):
            summary = _replay_summary(scenario, profile, verification_seeds, seed + rank)
            round_items.append(
                {
                    "scenario": scenario.model_dump(mode="json"),
                    "predicted_cost_dollars": predicted_cost,
                    "search_breach_rate": predicted_breach,
                    **summary,
                    "verification_reps": verification_reps,
                    "meets_95pct_sla_with_upper_bound": summary["simulated_breach_upper_95"] <= 0.05,
                }
            )
        verified.extend(round_items)
        for item in sorted(
            (item for item in round_items if item["meets_95pct_sla_with_upper_bound"]),
            key=lambda item: item["simulated_mean_cost_dollars"],
        ):
            scenario = Scenario.model_validate(item["scenario"])
            confirmation = _replay_summary(scenario, profile, confirmation_seeds, seed + 777)
            item["confirmation"] = confirmation
            if confirmation["simulated_breach_upper_95"] <= 0.05:
                selected = item
                break
            rejected_at_confirmation += 1
        if selected:
            break
    baseline_summary = {
        "scenario": baseline.model_dump(mode="json"),
        **_replay_summary(baseline, profile, verification_seeds, seed + 999),
        "verification_reps": verification_reps,
        "confirmation": _replay_summary(baseline, profile, confirmation_seeds, seed + 777),
    }
    report = {
        "data_source": profile.source,
        "evaluator": evaluator,
        "trials": trials,
        "search_seconds": search_seconds,
        "search_simulations": search_simulations,
        "verification_simulations": verification_reps * (len(verified) + 1),
        "predicted_feasible_unique": len(unique),
        "finalists_verified": len(verified),
        "rejected_at_confirmation": rejected_at_confirmation,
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
            * (
                selected["confirmation"]["simulated_mean_cost_dollars"]
                / baseline_summary["confirmation"]["simulated_mean_cost_dollars"]
                - 1
            )
            if selected
            else None
        ),
        "candidates": verified,
    }
    if output_name:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        (artifact_dir / output_name).write_text(json.dumps(report, indent=2) + "\n")
    return report
