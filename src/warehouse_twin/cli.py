from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from warehouse_twin.config import BASELINE, Scenario
from warehouse_twin.evaluation import evaluate_agent_cases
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
    bench = sub.add_parser("benchmark", help="Compare per-evaluation runtimes")
    bench.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    agent_eval = sub.add_parser("evaluate-agent", help="Score exact scenario parsing cases")
    agent_eval.add_argument("--cases", type=Path, default=Path("eval/what_if_cases.jsonl"))
    agent_eval.add_argument("--parsing", choices=["rules", "llm"], default="rules")
    agent_eval.add_argument("--artifact-dir", type=Path, default=Path("artifacts"))
    sub.add_parser("validate-queue", help="M/M/c and Little's law control")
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
        report = optimize(BASELINE, args.artifact_dir, load_profile(), args.trials, verification_reps=args.verification_reps)
        print(
            json.dumps(
                {
                    key: report[key]
                    for key in (
                        "trials",
                        "predicted_feasible_unique",
                        "finalists_verified",
                        "baseline",
                        "selected",
                        "selected_cost_change_vs_baseline_pct",
                    )
                },
                indent=2,
            )
        )
    elif args.command == "benchmark":
        result = benchmark_speed(BASELINE, args.artifact_dir, load_profile())
        (args.artifact_dir / "benchmark.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    elif args.command == "validate-queue":
        result = validate_mm_c().as_dict()
        Path("artifacts").mkdir(exist_ok=True)
        Path("artifacts/queue_check.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    elif args.command == "evaluate-agent":
        result = evaluate_agent_cases(args.cases, args.parsing)
        args.artifact_dir.mkdir(exist_ok=True)
        output = args.artifact_dir / f"agent_eval_{args.parsing}.json"
        output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
