# Warehouse Fulfillment Digital Twin

[![CI](https://github.com/AbhayJuloori/warehouse-fulfillment-digital-twin/actions/workflows/ci.yml/badge.svg)](https://github.com/AbhayJuloori/warehouse-fulfillment-digital-twin/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20|%203.12%20|%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**[▶ Interactive project page](https://abhayjuloori.github.io/warehouse-fulfillment-digital-twin/)**: the whole story in 3 minutes, with a plain-English/technical toggle.

A discrete-event simulation of a grocery fulfillment shift, used to find the cheapest staffing and process plan that still meets a delivery promise, and to check how that plan holds up when demand rises.

> **The business question.** A fulfillment center ships about 320 orders per 8-hour shift with 8 pickers and 4 packers. It promises that 95% of orders leave within 2 hours. **Can it keep that promise with less labor? How many people does it need when volume spikes? Which process changes are worth making?**

![Cost vs. service for each picker headcount](docs/figures/staffing_tradeoff.png)

## Findings

All figures are simulated. Each one is averaged over 24 seeds that were never used to choose the plan.

| # | Finding | Evidence |
|---|---|---|
| 1 | **The same SLA can run on 22% less labor:** 6 pickers and 3 packers, 6-order pick batches, and waves every 8 minutes. Cost drops from $2,552 to $1,985 per shift. p95 cycle time rises from 69 to 91 minutes, still under the 120-minute SLA, and late orders stay at 0.09%. | [hero chart](docs/figures/staffing_tradeoff.png) |
| 2 | **Process matters more than headcount.** Even under today's process, 6 pickers would meet the SLA for 12% less labor. Batching is the biggest lever: single-order picking costs 2.35× more picker time per order than 6-order batches, and late orders pass 24% when batches drop below 4. | [lever sweeps](docs/figures/lever_sweeps.png) |
| 3 | **Packing becomes the next bottleneck.** In the recommended plan, packers run at 81% utilization. Losing one packer pushes late orders to 64%. Cross-train a picker for packing before cutting further. | [lever sweeps](docs/figures/lever_sweeps.png) |
| 4 | **Re-slotting isn't worth funding while you batch-pick.** At batch size 6, ABC and affinity slotting land within 0.3% of random slotting on cost. Slotting only matters for single-order picks (−9% walk time), because a multi-order batch visits most zones anyway. | [slotting × batch](docs/figures/slotting_by_batch.png) |
| 5 | **Today's crew absorbs +40% volume but fails at +50%** (upper bound on late orders: 23%). With retuned batches and waves, the same 12 people meet the SLA at +50%. Below 300 orders, 5 pickers and 3 packers are enough. | [capacity plan](docs/figures/capacity_plan.png) |
| 6 | **The ML surrogate was the wrong tool for the final decision.** Held-out R² reached 0.94–0.98, but breach error is ±4.4 pp around a 5% limit. A surrogate-led search chose a knife-edge plan (4.96% bound, one candidate rejected on fresh seeds) that cost more than a plain simulator search found in 9.8 s. The surrogate stays in the project for instant what-if answers. | [surrogate holdout](docs/figures/surrogate_holdout.png) |

<table>
<tr>
<td><img src="docs/figures/lever_sweeps.png" alt="One-lever-at-a-time sweeps"></td>
</tr>
<tr>
<td><img src="docs/figures/capacity_plan.png" alt="Capacity plan by demand level"></td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
    A[Instacart orders<br/>3.4M orders, 32M lines] -->|hour-of-day shape,<br/>basket templates| B[SimPy shift model<br/>wave → batch pick → pack → ship]
    B --> C[Optuna search<br/>400 trials × 3 seeds]
    C --> D[Verify finalists<br/>24 seeds, bootstrap bound]
    D --> E[Confirm pick<br/>24 never-used seeds]
    E --> F[Recommendation +<br/>capacity plan]
    B --> G[5,000-run LHS design] --> H[LightGBM surrogate] --> I[Instant what-if UI<br/>rules or LLM tool call]
```

- **Demand.** Public Instacart orders supply the hour-of-day arrival shape, basket sizes, item popularity, and aisle co-purchase groups. Two disjoint hash samples keep the data that defines affinity slotting separate from the data that generates baskets.
- **Operations.** A 12-zone floor with nearest-neighbor pick routes, picker and packer resources, wave release, and batching. Overtime is charged until the last order ships.
- **Decision search.** Optuna (TPE) over pickers, packers, batch size, wave interval, and slotting. A plan is accepted only if the one-sided 95% bootstrap bound on late orders is at most 5%, first on verification seeds and then again on seeds never used for selection.
- **What-if interface.** Streamlit and FastAPI. Questions such as *"What if Monday volume rises 30% and we cut 2 pickers?"* become a Pydantic-validated scenario, through a rules parser or an OpenRouter tool call. Every number in the answer comes from the model output, never from LLM text.

## Why trust the numbers

- **Three independent seed sets** are used for search and verification, confirmation, and reported results. Without the confirmation stage, a plan selected at a 3.1% bound replayed at 6.4% and would have missed the SLA. See [E5 in the experiment log](docs/experiment-log.md).
- **Grouped holdout for the surrogate.** All five replications of a configuration land on the same side of the split.
- **Invalidated work is kept on the record.** An early basket generator gave affinity slotting a circular advantage. That run was discarded, not quietly fixed, as documented in [E2a](docs/experiment-log.md).
- **Queue mechanics are validated.** An M/M/2 control matches Erlang-C (3.944 vs 3.922 min) and Little's law.
- **Tests and CI.** 71 tests cover simulator reproducibility, monotonicity, optimizer confirmation, parser grounding, and figure rendering.

## Run it

```bash
uv sync --python 3.12 --extra dev --no-editable
uv run --no-editable streamlit run app.py   # opens on committed results; what-ifs run live
```

Full pipeline (a few minutes on a laptop, excluding the optional data import):

```bash
uv run --no-editable warehouse-twin import-data --raw-dir data/raw  # optional: Instacart shapes
uv run --no-editable warehouse-twin validate-queue
uv run --no-editable warehouse-twin train --configs 1000 --replications 5
uv run --no-editable warehouse-twin optimize          # add --evaluator surrogate to compare
uv run --no-editable warehouse-twin report            # analyses → docs/figures, docs/results
uv run --no-editable warehouse-twin evaluate-agent
```

Without `import-data`, every command uses a clearly labeled synthetic demand profile. To use Instacart shapes, download the [Kaggle mirror](https://www.kaggle.com/datasets/psparks/instacart-market-basket-analysis) into `data/raw/` after reading [Instacart's noncommercial terms](https://gist.github.com/jeremystan/582eba13d6ee27ed465c43dc78934700). Raw data, the derived profile, and model binaries stay out of Git. Only aggregate results are committed.

API: `uv run uvicorn warehouse_twin.api:app` exposes `/simulate`, `/what-if`, and `/health`. For LLM parsing, set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`.

## Repository map

| Path | Purpose |
|---|---|
| `src/warehouse_twin/simulator.py` | SimPy shift model |
| `src/warehouse_twin/optimizer.py` | Search → verify → confirm |
| `src/warehouse_twin/insights.py` | Staffing curves, lever sweeps, capacity plan, search comparison |
| `src/warehouse_twin/figures.py` | Report figures |
| `src/warehouse_twin/surrogate.py` | LHS design, LightGBM, grouped holdout, speed benchmark |
| `src/warehouse_twin/agent.py` | Grounded what-if parsing (rules / LLM tool call) |
| `docs/results/summary.json` | Every number quoted above |
| `site/` | Static project page (GitHub Pages, D3), fed by the same summary |
| `docs/` | [Methodology](docs/methodology.md), [results](docs/results.md), [experiment log](docs/experiment-log.md) |

## Limitations

- **Instacart contributes customer behavior only.** Floor layout, walk, pick, and pack times, wages ($25/h pickers, $22/h packers), and the SLA are assumptions. The results show how the levers interact under those assumptions. They are not a savings estimate for a real site, and calibrating against real warehouse event logs would be the next step.
- **The 1,000-SKU, 12-zone floor is coarse.** Finding 4 partly reflects that coarseness. A larger floor would give slotting more room to matter.
- **The search is a verified shortlist,** not a proof of a global optimum. Bootstrap bounds cover seed noise only, not model misspecification.
- **Live LLM parsing accuracy is unmeasured** because no API key was available. The rules parser matches 68 of 68 author-written cases, which is in-sample.

## License

MIT. Instacart data is not redistributed.
