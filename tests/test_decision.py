from __future__ import annotations

from pathlib import Path

from warehouse_twin.config import BASELINE
from warehouse_twin.figures import render_all
from warehouse_twin.insights import lever_sweeps, replay, staffing_curves, summarize
from warehouse_twin.optimizer import CONFIRMATION_SEED, optimize
from warehouse_twin.profile import synthetic_profile


def test_simulator_search_confirms_selection_on_unused_seeds(tmp_path: Path) -> None:
    report = optimize(
        BASELINE,
        tmp_path,
        synthetic_profile(),
        trials=8,
        finalist_count=3,
        verification_reps=3,
        evaluator="simulator",
        search_reps=1,
        output_name=None,
    )
    assert report["search_simulations"] == 8
    assert not (tmp_path / "optimization.json").exists()
    assert CONFIRMATION_SEED > 2026 + 100000 * 999 + 4  # above every training seed
    selected = report["selected"]
    if selected is not None:
        assert selected["meets_95pct_sla_with_upper_bound"]
        assert selected["confirmation"]["simulated_breach_upper_95"] <= 0.05
    assert "confirmation" in report["baseline"]


def test_replay_summary_and_figures_render(tmp_path: Path) -> None:
    profile = synthetic_profile()
    recommended = BASELINE.model_copy(update={"picker_count": 6, "batch_size": 6})
    baseline = {"picker_count": 8, "packer_count": 4, "batch_size": 4, "wave_interval_min": 15,
                "slotting_policy": "random", **replay(BASELINE, profile, reps=2)}
    rec = {"picker_count": 6, "packer_count": 4, "batch_size": 6, "wave_interval_min": 15,
           "slotting_policy": "random", **replay(recommended, profile, reps=2)}
    plan = {k: rec[k] for k in ("picker_count", "packer_count", "batch_size", "wave_interval_min", "slotting_policy")}
    insights = {
        "sla_minutes": 120.0,
        "max_breach_rate": 0.05,
        "baseline": baseline,
        "recommended": rec,
        "staffing_curves": staffing_curves(BASELINE, recommended, profile, reps=1),
        "lever_sweeps": lever_sweeps(recommended, profile, reps=1),
        "slotting_by_batch": [
            {"batch_size": b, "slotting_policy": p, "picker_minutes_per_order": 10.0 / b}
            for b in (1, 4) for p in ("random", "abc", "affinity")
        ],
        "capacity_plan": [
            {"orders_per_shift": n, "plan": plan, "plan_cost": 2000.0 + n, "current_plan_cost": 2500.0,
             "current_plan_upper_breach": 0.0 if n < 400 else 0.2}
            for n in (256, 320, 480)
        ],
        "surrogate_holdout": [
            {"target": t, "actual": float(i), "predicted": float(i) + 0.1}
            for t in ("p95_cycle_minutes", "sla_breach_rate", "picker_utilization", "makespan_minutes")
            for i in range(5)
        ],
    }
    summary = summarize(insights)
    assert "surrogate_holdout" not in summary
    assert summary["headline"]["headcount_change"] == -2
    assert summary["surrogate_holdout_accuracy"]["p95_cycle_minutes"]["r2"] > 0.99
    paths = render_all(insights, tmp_path)
    assert all(path.stat().st_size > 10_000 for path in paths)
