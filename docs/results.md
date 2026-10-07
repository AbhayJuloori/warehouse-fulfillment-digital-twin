# Measured results

All figures below are from a **simulated** warehouse shaped by local Instacart customer-order data. There is no real warehouse performance or savings claim. Source profile: 3,421,083 order rows, 32,434,489 prior-order lines, 1,000 modeled SKUs, and 30,000 replay baskets from an order sample disjoint from the affinity sample.

## Surrogate: 5,000 runs

The model trained on 800 complete configurations and was tested on 200 different configurations, with five simulator seeds per configuration. Scores compare configuration-mean targets.

| Target | Held-out R² | Held-out MAE |
| --- | ---: | ---: |
| p95 cycle time | 0.9679 | 17.11 minutes |
| SLA breach rate | 0.9390 | 0.0438 (4.38 percentage points) |
| Picker utilization | 0.9790 | 0.0212 (2.12 percentage points) |
| Makespan | 0.9678 | 18.59 minutes |

The breach MAE is substantial relative to the 5% constraint; surrogate feasibility alone is insufficient. Every shortlisted optimizer candidate was checked in SimPy. [Experiment E2a](experiment-log.md) records an earlier, invalidated run whose basket generator favored affinity slotting; its scores were not promoted.

## Per-evaluation speed

Thirty warmed evaluations on this machine took **1.150 ms** each for the four-output surrogate and **8.141 ms** each for SimPy: **7.08× speedup**. This is below the proposed 100× target, and at 8 ms per run, simulator-scored search is affordable (see below). The benchmark uses the same baseline scenario and demand profile for both paths; it excludes model training and profile import.

## Queue control

The independent M/M/2 control completed 24,415 post-warmup customers. Mean system time was **3.944 minutes** versus **3.922** from Erlang-C. Time-averaged work in process was **2.754**, versus **2.745** theoretical and **2.751** from observed throughput × mean time (Little's law). These close checks support the queue resource accounting only.

## Staffing search: verify, then confirm

Optuna ran 400 trials, each scored by the mean of three SimPy seeds (1,200 runs, 9.8 s). It found 124 distinct plans that looked feasible. The 12 cheapest were replayed on 24 verification seeds. The cheapest plan that passed was then replayed on 24 **confirmation** seeds never used before, and it passed again.

| Plan | Pickers | Packers | Batch | Wave | Slotting | Mean p95 | Mean breach | Bootstrap upper breach | Mean labor cost |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Baseline (confirmation seeds) | 8 | 4 | 4 | 15 min | random | 68.4 min | 0.00% | 0.00% | $2,563.61 |
| Selected (confirmation seeds) | 6 | 3 | 6 | 8 min | ABC | 89.5 min | 0.04% | 0.09% | $1,977.27 |

On the confirmation seeds, the selected plan's labor cost is **22.87% lower**. On the third, independent reporting seed set used by `report`, it costs $1,985.38 against $2,551.59 (**−22.19%**). That is the figure quoted in the README.

### Surrogate-scored versus simulator-scored search

The trial budget, finalist count, and two-stage check were the same for both evaluators.

| Evaluator | Search time | Search sims | Rejected at confirmation | Selected plan | Confirmed cost | Confirmed upper breach |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| Surrogate | 1.5 s | 0 | 1 | 5 / 4 / batch 9 / 14 min / random | $2,010.87 | 4.96% |
| Simulator | 9.8 s | 1,200 | 0 | 6 / 3 / batch 6 / 8 min / ABC | $1,977.27 | 0.09% |

The simulator-scored search found a cheaper plan with far more margin. The surrogate's ±4.4 pp breach error is too coarse near a 5% limit: 11 of 95 held-out configurations with zero late orders were predicted above 5%.

## Decision analyses (`warehouse-twin report`)

Every value below comes from 24 seeds per point on the independent reporting seed set. Full tables are in [`results/summary.json`](results/summary.json).

- **Staffing curves.** Under today's process, 6 pickers would hold the SLA at $2,254 (−11.7%; upper breach 0.73%), and 5 would not (48%). Under the recommended process, 6 is the floor; at 5, the upper bound on late orders rises to 26%.
- **Batch size.** Late orders are 78% at batch 1, 24% at batch 3, 0.7% at batch 4, and 0.1% at batch 5–6. Cost bottoms out at batch 6. Larger batches slowly raise p95.
- **Wave interval.** Plans from 5 to 17 minutes are within 1% on cost. At 3 minutes, waves are released before batches can fill, and late orders reach 32%.
- **Packers.** With 3 packers, utilization is 81%. With 2, late orders reach 64%. With 4, labor costs 9% more and no orders are late.
- **Slotting.** At batch 6, cost ranges from $1,985 to $1,991 across the three policies. With ample staff, ABC cuts picker minutes per order by 9% at batch 1, and the gap shrinks below 1% by batch 6.
- **Capacity plan.** The cheapest confirmed crew is 5+3 at 256–288 orders, 6+3 at 320, 6+4 at 352, 7+4 at 384–416, and 8+4 at 448–480. Today's 8+4 crew under today's process holds up to 448 orders (upper breach 2.6%) and fails at 480 (22.8%).

## What-if parsing

The local **rules parser** matched 68 of 68 scripted cases exactly: 60 supported questions from 20 phrasings across three day labels and eight expected rejections. This is an in-sample style, author-written evaluation, not evidence of broad natural-language understanding. Mocked OpenRouter tool calls passed validation and grounded-answer tests. **Live LLM accuracy was not measured** because no OpenRouter credential was available in the build environment.

## Reproduce

Run the import, training, benchmark, queue check, optimizer, and agent evaluation commands in [README.md](../README.md). Full per-run records, the fitted model, and local source profile are intentionally excluded from Git. Results above reflect the code and profile fingerprint in `docs/experiment-log.md`; rerunning with a different source mirror or dependency version may yield different numbers.
