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

Thirty warmed evaluations on this machine took **1.242 ms** each for the four-output surrogate and **8.229 ms** each for SimPy: **6.62× speedup**. This is below the proposed 100× target. The benchmark uses the same baseline scenario and demand profile for both paths; it excludes model training and profile import.

## Queue control

The independent M/M/2 control completed 24,415 post-warmup customers. Mean system time was **3.944 minutes** versus **3.922** from Erlang-C. Time-averaged work in process was **2.754**, versus **2.745** theoretical and **2.751** from observed throughput × mean time (Little's law). These close checks support the queue resource accounting only.

## Staffing search and fresh replay

Optuna ran 400 surrogate trials and found 97 distinct predicted-feasible plans. Twelve low predicted-cost plans were replayed on 24 new, common SimPy seeds. The selected candidate was the lowest mean simulated-cost plan among the finalists whose bootstrap upper breach bound was at most 5%.

| Plan | Pickers | Packers | Batch | Wave | Slotting | Mean p95 | Mean breach | Bootstrap upper breach | Mean simulated labor cost |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Baseline | 8 | 4 | 4 | 15 min | random | 67.63 min | 0.00% | 0.00% | $2,545.04/shift |
| Selected | 5 | 4 | 9 | 17 min | ABC | 110.84 min | 2.19% | 3.07% | $2,002.38/shift |

The selected plan's **simulated labor cost was 21.32% lower** than the baseline under assumed hourly rates and overtime rules. It trades cycle-time slack for lower staffing. This percentage is not a real-world savings estimate or a global optimum guarantee.

## What-if parsing

The local **rules parser** matched 68 of 68 scripted cases exactly: 60 supported questions from 20 phrasings across three day labels and eight expected rejections. This is an in-sample style, author-written evaluation, not evidence of broad natural-language understanding. Mocked OpenRouter tool calls passed validation and grounded-answer tests. **Live LLM accuracy was not measured** because no OpenRouter credential was available in the build environment.

## Reproduce

Run the import, training, benchmark, queue check, optimizer, and agent evaluation commands in [README.md](../README.md). Full per-run records, the fitted model, and local source profile are intentionally excluded from Git. Results above reflect the code and profile fingerprint in `docs/experiment-log.md`; rerunning with a different source mirror or dependency version may yield different numbers.
