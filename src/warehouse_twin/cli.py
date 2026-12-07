from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from warehouse_twin.config import BASELINE, Scenario
from warehouse_twin.evaluation import evaluate_agent_cases
from warehouse_twin.figures import render_all
from warehouse_twin.insights import build_insights, summarize
from warehouse_twin.optimizer import optimize
from warehouse_twin.profile import import_instacart, load_profile
from warehouse_twin.queueing import validate_mm_c
from warehouse_twin.simulator import simulate
from warehouse_twin.surrogate import benchmark_speed, generate_runs, train_surrogate


def main() -> None:
    parser = argparse.ArgumentParser(description="Warehouse digital twin experiments")
    sub = parser.add_subparsers(dest="command", required=True)
    importer = sub.add_parser("import-data", help="Reduce local Instacart CSVs")
    importer.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    importer.add_argument("--output", type=Path, default=Path("data/profile.json"))
    sim = sub.add_parser("simulate", help="Run one scenario")
    sim.add_argument("--scenario", type=Path, help="JSON scenario file")
    train = sub.add_parser("train", help="Generate runs and train a grouped-config surrogate")
    train.add_argument("--configs", type=int, default=1000)
    train.add_argument("--replications", type=int, default=5)
    train.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    retrain = sub.add_parser("train-model", help="Train from existing simulation runs")
    retrain.add_argument("--runs", type=Path, default=Path("artifacts/training_runs.csv"))
    retrain.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    opt = sub.add_parser("optimize", help="Surrogate search with simulator verification")
    opt.add_argument("--trials", type=int, default=400)
    opt.add_argument("--verification-reps", type=int, default=24)
    opt.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    opt.add_argument(
        "--evaluator",
        choices=["simulator", "surrogate"],
        default="simulator",
        help="score search trials with SimPy replications or the trained surrogate",
    )
    report = sub.add_parser("report", help="Decision analyses, summary JSON, and figures")
    report.add_argument("--reps", type=int, default=24)
    report.add_argument("--trials", type=int, default=400)
    report.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    report.add_argument("--docs-dir", type=Path, default=Path("docs"))
    report.add_argument("--site-dir", type=Path, default=Path("site"))
    report.add_argument(
        "--figures-only", action="store_true", help="re-render from an existing insights.json"
    )
    bench = sub.add_parser("benchmark", help="Compare per-evaluation runtimes")
    bench.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    agent_eval = sub.add_parser("evaluate-agent", help="Score exact scenario parsing cases")
    agent_eval.add_argument("--cases", type=Path, default=Path("eval/what_if_cases.jsonl"))
    agent_eval.add_argument("--parsing", choices=["rules", "llm"], default="rules")
    agent_eval.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    sub.add_parser("validate-queue", help="M/M/c and Little's law control")
    milp_cmd = sub.add_parser("milp", help="MILP staffing plans validated in the twin")
    milp_cmd.add_argument("--solver", choices=["cbc", "cplex"], default="cbc")
    milp_cmd.add_argument("--output", type=Path, default=Path("docs/results/milp.json"))
    args = parser.parse_args()

    if args.command == "import-data":
        profile = import_instacart(args.raw_dir, args.output)
        print(json.dumps({"source": profile.source, "orders": profile.source_order_count, "lines": profile.source_line_count, "skus": len(profile.sku_ids)}, indent=2))
    elif args.command == "simulate":
        scenario = Scenario.model_validate_json(args.scenario.read_text()) if args.scenario else BASELINE
        print(json.dumps(simulate(scenario, load_profile()).as_dict(), indent=2))
    elif args.command == "train":
        runs_path = args.artifact_dir / "training_runs.csv"
        profile = load_profile()
        runs = generate_runs(args.configs, args.replications, profile=profile, output=runs_path)
        print(json.dumps(train_surrogate(runs, args.artifact_dir, profile=profile), indent=2))
    elif args.command == "train-model":
        print(json.dumps(train_surrogate(pd.read_csv(args.runs), args.artifact_dir), indent=2))
    elif args.command == "optimize":
        report = optimize(
            BASELINE,
            args.artifact_dir,
            load_profile(),
            args.trials,
            verification_reps=args.verification_reps,
            evaluator=args.evaluator,
        )
        print(
            json.dumps(
                {
                    key: report[key]
                    for key in (
                        "evaluator",
                        "trials",
                        "search_seconds",
                        "predicted_feasible_unique",
                        "finalists_verified",
                        "rejected_at_confirmation",
                        "baseline",
                        "selected",
                        "selected_cost_change_vs_baseline_pct",
                    )
                },
                indent=2,
            )
        )
    elif args.command == "report":
        insights_path = args.artifact_dir / "insights.json"
        if args.figures_only:
            insights = json.loads(insights_path.read_text())
        else:
            insights = build_insights(args.artifact_dir, load_profile(), args.reps, args.trials)
            insights_path.write_text(json.dumps(insights, indent=2) + "\n")
        summary_text = json.dumps(summarize(insights), indent=2) + "\n"
        summary_path = args.docs_dir / "results" / "summary.json"
        site_path = args.site_dir / "data" / "summary.json"
        for path in (summary_path, site_path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(summary_text)
        for path in render_all(insights, args.docs_dir / "figures"):
            print(path)
        print(summary_path)
        print(site_path)
    elif args.command == "benchmark":
        result = benchmark_speed(BASELINE, args.artifact_dir, load_profile())
        (args.artifact_dir / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    elif args.command == "validate-queue":
        result = validate_mm_c().as_dict()
        Path("artifacts").mkdir(exist_ok=True)
        Path("artifacts/queue_check.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    elif args.command == "milp":
        from warehouse_twin.milp import run_study

        result = run_study(load_profile(), solver=args.solver)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        for row in result["milp_plans"]:
            plan = row["plan"]
            if plan is None:
                print(f"volume {row['volume']} target {row['target']}: no plan met the target")
                continue
            c = row["confirmation"]
            print(f"volume {row['volume']} target {row['target']}: {plan['picker_count']}P "
                  f"{plan['packer_count']}K batch {plan['batch_size']} wave {plan['wave_interval_min']} "
                  f"{plan['slotting_policy']} cost ${c['simulated_mean_cost_dollars']:,.0f} "
                  f"late {c['simulated_mean_breach_rate']:.2%} (bound {c['simulated_breach_upper_95']:.2%})")
    elif args.command == "evaluate-agent":
        result = evaluate_agent_cases(args.cases, args.parsing)
        args.artifact_dir.mkdir(exist_ok=True)
        output = args.artifact_dir / f"agent_eval_{args.parsing}.json"
        output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
