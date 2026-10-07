# Methodology

## Scope and data

This is a **synthetic warehouse experiment**, not a reconstruction of Instacart operations. Instacart's [2017 release](https://tech.instacart.com/3-million-instacart-orders-open-sourced-d40d29ead6f2) and [author dictionary](https://gist.github.com/jeremystan/c3b39d947d9b88b3ccff3147dbcf6c6b) supply customer placement hour, product frequency, aisle tags, and basket lines. They do not supply warehouse receipts, travel, staffing, pick/pack/ship durations, or an SLA. Numeric day-of-week codes have no documented named-weekday mapping; the UI's “Monday” is a synthetic label.

The optional local import reads 3,421,083 order rows and 32,434,489 prior-order item rows. It uses source hours 09:00–17:00 as an **hourly probability shape**, then generates an independent eight-hour warehouse shift of 320 baseline orders. It keeps only the 1,000 most frequent products for the floor model. For each replay basket, top-product lines are retained and other lines are filled from measured top-product frequency. This approximation compresses the original 50,000-product catalog and is a material limitation.

Two disjoint deterministic hash samples from the prior orders serve separate purposes: `order_id % 100 == 0` estimates up to 30,000 aisle co-purchase baskets, while `order_id % 100 == 1` supplies up to 30,000 replay templates. The hash samples spread across source order IDs. They are not a randomized trial. The raw data, replay templates, and derived profile remain local and ignored by Git under [Instacart's original terms](https://gist.github.com/jeremystan/582eba13d6ee27ed465c43dc78934700).

## Discrete-event system

```mermaid
flowchart LR
    A[Customer-order hour shape] --> B[Synthetic warehouse arrivals]
    B --> C[Wave release and batch formation]
    C --> D[Picker resource and synthetic floor path]
    D --> E[Packer resource]
    E --> F[Shipping handoff]
    F --> G[Cycle time, SLA breach, utilization, makespan]
```

The floor has 12 zones in two rows. A picker starts at a depot, walks a nearest-neighbor path through the zones needed by a batch, and returns. Pick duration is `2 + 0.75 × Manhattan path distance + 0.52 × item lines + Gamma(2, 0.8)` minutes, floored at one minute. Packing uses `Gamma(3, 1) + 0.12 × item lines` minutes, floored at 0.5 minutes; shipping handoff adds 1.5 minutes. These parameters are **assumptions**, not estimates from Instacart.

Wave release occurs at the configured interval. Orders wait for release, are grouped up to batch size, seize a SimPy picker, then each order seizes a packer and completes after handoff. All orders arriving within the eight-hour shift are drained, even when work continues past shift end. Picker and packer utilization divide busy minutes by their respective headcount times simulated makespan. The synthetic default SLA is completion within 120 minutes of warehouse arrival.

`random` assigns each product to a zone with one fixed seed across all runs. `abc` places frequent products nearer the depot. `affinity` groups aisles using co-purchase counts from the separate hash sample. Basket generation does not read slotting locations, preventing the policy from defining its own demand advantage.

## Surrogate and holdout

Latin hypercube sampling selects 1,000 unique complete configurations: 4–16 pickers, 2–9 packers, batches of 1–10, 3–30-minute waves, volume multipliers 0.7–1.55, and three slotting policies. Five independent seeds per configuration yield 5,000 SimPy runs. Target values are configuration means for p95 cycle time, breach rate, picker utilization, and makespan. A `GroupShuffleSplit` reserves 200 complete configurations as test data; all five replications of a given configuration remain on one side of the split. Four LightGBM regressors learn from the remaining 800 means. Inference rejects a different profile fingerprint, an altered SLA or base order count, and inputs outside the design range.

Holding out configurations tests interpolation across lever combinations. It does not test different warehouses, future demand, or real operational transfer. P95 and breach are computed per run before being averaged across seeds; the target is a mean of those per-run metrics.

## Search, verification, and confirmation

Optuna (TPE) runs 400 trials over pickers 4–16, packers 2–9, batch 1–10, wave 3–30 minutes, and slotting policy. The objective is staffing cost plus a large penalty for breach above 5%. Cost uses illustrative rates of $25 per picker-hour and $22 per packer-hour, and **both staff groups are charged through the last completed order**, so overtime counts.

Each trial is scored by one of two evaluators:

- `simulator` (default): mean of three SimPy seeds per trial.
- `surrogate`: the LightGBM prediction.

Distinct plans that look feasible are then checked in two stages, in predicted-cost order:

1. **Verification.** Each finalist is replayed on 24 common seeds. A plan passes when the one-sided 95th percentile of 3,000 bootstrap means of its 24 breach rates is at most 5%.
2. **Confirmation.** Choosing the cheapest passing plan on the same seeds that scored it overstates its margin (winner's curse). The cheapest verified plan is therefore replayed on 24 seeds never used for search or verification (base seed 10⁹) and must pass the same bound again. If it fails, the next-cheapest verified plan is tried. If a round of finalists yields nothing, the next round is verified, up to four rounds.

This is a shortlist search, not a proof of a global minimum. The bootstrap covers seed variation under this demand model; it does not cover model misspecification.

## Decision analyses

`warehouse-twin report` replays plans on a third independent seed set (base 2·10⁹, 24 seeds each) and writes `docs/results/summary.json` plus the figures in `docs/figures/`:

- **Staffing curves.** Picker headcount 4–10 under today's process and under the recommended batch/wave/packer settings.
- **Lever sweeps.** One lever at a time from the recommended plan.
- **Slotting × batch.** Picker minutes per order with ample staff, so queueing does not mask walking time.
- **Capacity plan.** The full search-verify-confirm loop at 0.8×–1.5× volume, plus today's crew replayed at each level.
- **Search comparison.** Same budget, surrogate-scored versus simulator-scored trials.
- **Surrogate holdout.** The saved models rescored on the exact grouped holdout used in training.

## Agent and checks

The interface offers a labeled rules parser without credentials and an OpenRouter tool-call parser when `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` are set. The model must submit one complete Pydantic-valid scenario. The service checks unrequested field changes against the baseline and uses a deterministic formatter for all numbers. Surrogate evaluation falls back to SimPy when the model is missing or the scenario is out of domain. The scripted parser evaluation contains 60 supported questions from 20 distinct phrasings across three synthetic day labels plus eight rejection cases. Mocked tool-call tests check validation and grounding. **Live OpenRouter parse accuracy is not measured** without credentials.

The queueing control is a separate M/M/2 SimPy resource case compared with Erlang-C mean system time and Little's law. It checks resource bookkeeping, not the synthetic warehouse assumptions.
