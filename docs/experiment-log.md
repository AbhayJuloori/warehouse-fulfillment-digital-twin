# Experiment log

All service times, floor distances, hourly labor costs, and warehouse order arrivals are synthetic.

## E1: Selection gate

- **Hypothesis:** the design space produces nonconstant cycle time and breach targets that a surrogate can learn.
- **Smallest set:** 80 Latin hypercube configurations × 2 seeds with the local Instacart-shaped profile.
- **Falsification condition:** all/near-all breach rates zero, or negligible target variation.
- **Observed:** p95 configuration means ranged 41.50–810.57 minutes; breach means 0–0.911; 50% of configurations had at least one breach.
- **Scale gate:** passed; proceed to E2.

## E2a: Invalidated first full run

- **Command:** `uv run --no-editable warehouse-twin train --configs 1000 --replications 5`
- **Outcome:** 5,000 runs completed; held-out R² was 0.962 for p95, 0.935 for breach, 0.979 for utilization.
- **Validity:** rejected before promotion. The original basket generator used the same affinity zones as the `affinity` slotting policy, creating circular advantage. Its raw output and model remain in ignored `artifacts/invalid_e2_*` files, and these scores must not be quoted as project performance.

## E2b: Independent basket replay and overtime-aware surrogate

- **Change:** choose co-purchase training orders by `order_id % 100 == 0`, choose disjoint basket templates by `order_id % 100 == 1`, and generate basket contents without consulting slotting zones. Keep the random layout fixed across replications. Include order makespan as a fourth surrogate target so optimizer cost can price overtime.
- **Command:** `uv run --no-editable warehouse-twin import-data --raw-dir data/raw --output data/profile.json`, then `uv run --no-editable warehouse-twin train --configs 1000 --replications 5`.
- **Expected artifacts:** `artifacts/training_runs.csv`, `artifacts/surrogate.joblib`, `artifacts/surrogate_metrics.json`.
- **Success:** 5,000 completed simulator runs, 1,000 unique configurations, 200 held-out complete configurations, finite test metrics.
- **Selection check:** 80 configurations × 2 seeds on the independent-basket profile produced p95 means 49.99–820.43 minutes; breach means 0–0.910; 53.7% of configs had nonzero breaches. Profile contains 30,000 replay templates with 5.43 retained top-SKU items per basket on average.
- **Observed:** 5,000 runs completed; 1,000 configs with 200 whole-config holdouts. Held-out R²: p95 0.96794, breach 0.93901, picker utilization 0.97897, makespan 0.96780. Final model bound to profile SHA-256 `f6bfcdc468987f26770ca3f5c5edae1491194d5eb8d3c02ad0aeabf2e05e9d88`.
- **Status:** complete.

## E3: Prediction speed and constrained search

- **Hypothesis:** the model evaluates faster than SimPy, and at least one surrogate-shortlisted low-cost plan meets a 5% breach threshold on fresh simulator seeds.
- **Commands:** `uv run --no-editable warehouse-twin benchmark`; `uv run --no-editable warehouse-twin optimize --trials 400 --verification-reps 24`.
- **Expected artifacts:** `artifacts/benchmark.json`, `artifacts/optimization.json`.
- **Falsification:** no verified feasible candidate, or speedup below 1×. Report actual speedup even if below the drafted 100× aspiration.
- **Observed:** 6.6246× per-evaluation speedup (30 warmed calls); 97 distinct predicted-feasible configs; 12 finalists replayed with 24 seeds; selected plan had mean breach 2.1875% and one-sided bootstrap upper mean breach 3.0729%, with mean simulated cost $2,002.38 versus baseline $2,545.04.
- **Status:** complete. The 100× aspiration was not reached.

## E4: Grounded what-if checks

- **Command:** `uv run --no-editable warehouse-twin evaluate-agent`.
- **Observed:** rule parser exactly matched 68/68 authored cases (60 supported, eight rejection cases). Unit tests use mocked OpenRouter tool responses to check schema validation and numeric grounding. Live OpenRouter accuracy remains unmeasured because no API key was available.
- **Status:** complete for the local parser and mocked tool path; live-model claim explicitly withheld.
