"""Grouped-config design, LightGBM surrogate, and measured evaluation."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from scipy.stats import qmc
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import GroupShuffleSplit

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.profile import DemandProfile, load_profile
from warehouse_twin.simulator import simulate

FEATURES = [
    "picker_count",
    "packer_count",
    "batch_size",
    "wave_interval_min",
    "volume_multiplier",
    "slotting_random",
    "slotting_abc",
    "slotting_affinity",
]
TARGETS = ["p95_cycle_minutes", "sla_breach_rate", "picker_utilization", "makespan_minutes"]
POLICIES = list(SlottingPolicy)


def feature_row(scenario: Scenario) -> dict[str, float | int]:
    return {
        "picker_count": scenario.picker_count,
        "packer_count": scenario.packer_count,
        "batch_size": scenario.batch_size,
        "wave_interval_min": scenario.wave_interval_min,
        "volume_multiplier": scenario.volume_multiplier,
        **{f"slotting_{policy.value}": int(scenario.slotting_policy == policy) for policy in POLICIES},
    }


def latin_hypercube_configs(count: int, seed: int) -> list[Scenario]:
    sampler = qmc.LatinHypercube(d=6, seed=seed)
    configurations: list[Scenario] = []
    seen: set[tuple] = set()
    while len(configurations) < count:
        draw = sampler.random(max(64, count - len(configurations)))
        for values in draw:
            config = Scenario(
                picker_count=4 + int(values[0] * 13),
                packer_count=2 + int(values[1] * 8),
                batch_size=1 + int(values[2] * 10),
                wave_interval_min=3 + int(values[3] * 28),
                volume_multiplier=round(0.7 + values[4] * 0.85, 3),
                slotting_policy=POLICIES[min(int(values[5] * 3), 2)],
            )
            key = tuple(config.configuration().items())
            if key not in seen:
                seen.add(key)
                configurations.append(config)
            if len(configurations) == count:
                break
    return configurations


def generate_runs(
    configurations: int = 1000,
    replications: int = 5,
    seed: int = 2026,
    profile: DemandProfile | None = None,
    output: Path | None = None,
) -> pd.DataFrame:
    profile = profile or load_profile()
    records: list[dict] = []
    for config_id, config in enumerate(latin_hypercube_configs(configurations, seed)):
        for replicate in range(replications):
            run = config.model_copy(update={"seed": seed + 100000 * config_id + replicate})
            result = simulate(run, profile)
            records.append(
                {
                    "config_id": config_id,
                    "replicate": replicate,
                    "profile_source": profile.source,
                    **run.configuration(),
                    **feature_row(run),
                    **result.as_dict(),
                }
            )
    frame = pd.DataFrame(records)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(output, index=False)
    return frame


@dataclass
class SurrogateBundle:
    models: dict[str, LGBMRegressor]
    profile_source: str
    profile_fingerprint: str
    training_config_count: int
    training_run_count: int
    metrics: dict


def train_surrogate(
    runs: pd.DataFrame,
    artifact_dir: Path,
    seed: int = 2026,
    profile: DemandProfile | None = None,
) -> dict:
    profile = profile or load_profile()
    if set(runs["profile_source"]) != {profile.source}:
        raise ValueError("training runs and demand profile do not match")
    if runs["replicate"].nunique() < 2:
        raise ValueError("at least two replications are needed to estimate config means")
    grouped = runs.groupby("config_id", as_index=False).agg(
        {**{name: "first" for name in FEATURES}, **{name: "mean" for name in TARGETS}}
    )
    split = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed)
    train_idx, test_idx = next(split.split(grouped, groups=grouped["config_id"]))
    train = grouped.iloc[train_idx]
    test = grouped.iloc[test_idx]
    models: dict[str, LGBMRegressor] = {}
    metrics: dict = {
        "source": str(runs["profile_source"].iloc[0]),
        "profile_fingerprint": profile.fingerprint,
        "simulation_runs": len(runs),
        "unique_configs": len(grouped),
        "train_configs": len(train),
        "held_out_configs": len(test),
        "replications_per_config": int(runs["replicate"].nunique()),
        "target_unit": "mean across replications for each complete configuration",
        "metrics": {},
    }
    for target in TARGETS:
        model = LGBMRegressor(
            n_estimators=300,
            learning_rate=0.045,
            num_leaves=20,
            min_child_samples=12,
            max_depth=7,
            verbosity=-1,
            random_state=seed,
        )
        model.fit(train[FEATURES], train[target])
        prediction = model.predict(test[FEATURES])
        metrics["metrics"][target] = {
            "r2": float(r2_score(test[target], prediction)),
            "mae": float(mean_absolute_error(test[target], prediction)),
        }
        models[target] = model
    bundle = SurrogateBundle(
        models=models,
        profile_source=metrics["source"],
        profile_fingerprint=profile.fingerprint,
        training_config_count=len(train),
        training_run_count=len(runs),
        metrics=metrics,
    )
    artifact_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, artifact_dir / "surrogate.joblib")
    (artifact_dir / "surrogate_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    return metrics


@lru_cache(maxsize=4)
def _load_bundle(artifact_dir: Path) -> SurrogateBundle:
    return joblib.load(artifact_dir / "surrogate.joblib")


def predict_scenario(
    scenario: Scenario,
    artifact_dir: Path = Path("artifacts"),
    profile: DemandProfile | None = None,
) -> dict[str, float]:
    bundle = _load_bundle(artifact_dir)
    profile = profile or load_profile()
    if profile.source != bundle.profile_source:
        raise ValueError("surrogate profile differs from scenario demand profile")
    if profile.fingerprint != bundle.profile_fingerprint:
        raise ValueError("surrogate was trained on a different demand profile version")
    if scenario.order_count != 320 or scenario.sla_minutes != 120:
        raise ValueError("surrogate supports only 320 base orders and a 120-minute SLA")
    if not 0.7 <= scenario.volume_multiplier <= 1.55:
        raise ValueError("volume multiplier outside trained range")
    if not 4 <= scenario.picker_count <= 16 or not 2 <= scenario.packer_count <= 9:
        raise ValueError("staffing outside trained range")
    if not 3 <= scenario.wave_interval_min <= 30 or not 1 <= scenario.batch_size <= 10:
        raise ValueError("batch or wave setting outside trained range")
    features = pd.DataFrame([feature_row(scenario)])[FEATURES]
    output = {target: float(bundle.models[target].predict(features)[0]) for target in TARGETS}
    output["sla_breach_rate"] = float(np.clip(output["sla_breach_rate"], 0, 1))
    output["picker_utilization"] = float(np.clip(output["picker_utilization"], 0, 1))
    output["p95_cycle_minutes"] = max(0.0, output["p95_cycle_minutes"])
    output["makespan_minutes"] = max(480.0, output["makespan_minutes"])
    return output


def benchmark_speed(
    scenario: Scenario,
    artifact_dir: Path,
    profile: DemandProfile | None = None,
    repetitions: int = 30,
) -> dict[str, float]:
    profile = profile or load_profile()
    predict_scenario(scenario, artifact_dir, profile)  # warm model cache and imports
    start = time.perf_counter()
    for _ in range(repetitions):
        predict_scenario(scenario, artifact_dir, profile)
    surrogate_seconds = (time.perf_counter() - start) / repetitions
    start = time.perf_counter()
    for replicate in range(repetitions):
        simulate(scenario.model_copy(update={"seed": 70000 + replicate}), profile)
    simulator_seconds = (time.perf_counter() - start) / repetitions
    return {
        "repetitions": repetitions,
        "surrogate_seconds_per_evaluation": surrogate_seconds,
        "simulator_seconds_per_evaluation": simulator_seconds,
        "speedup": simulator_seconds / surrogate_seconds,
    }
