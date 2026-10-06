# Warehouse Fulfillment Digital Twin

A reproducible portfolio experiment that connects discrete-event simulation, a learned surrogate, constrained staffing search, and a grounded what-if interface. The warehouse, travel times, processing times, staffing costs, and service-level threshold are **synthetic**. Public Instacart data can shape customer order hours, basket sizes, product frequency, and aisle-based co-purchase affinity; it contains no warehouse operations observations.

## Run locally

```bash
uv sync --python 3.12 --extra dev --no-editable
uv run --no-editable warehouse-twin simulate
uv run --no-editable warehouse-twin validate-queue
uv run --no-editable warehouse-twin train --configs 1000 --replications 5
uv run --no-editable warehouse-twin benchmark
uv run --no-editable warehouse-twin optimize --trials 400
uv run --no-editable warehouse-twin evaluate-agent
uv run --no-editable streamlit run app.py
```

The first run works with a clearly labeled synthetic demand profile. To make a local Instacart-shaped profile, download the [public Kaggle mirror](https://www.kaggle.com/datasets/psparks/instacart-market-basket-analysis) after reviewing [Instacart's original noncommercial and no-redistribution terms](https://gist.github.com/jeremystan/582eba13d6ee27ed465c43dc78934700), then:

```bash
kaggle datasets download psparks/instacart-market-basket-analysis -p data/raw --unzip
uv run --no-editable warehouse-twin import-data --raw-dir data/raw --output data/profile.json
```

`data/raw/`, the derived local profile, model binaries, and per-run results are ignored by Git. The published repository includes code, source links, and a summary of measured results, without republishing source records.

The FastAPI interface is available with `uv run --no-editable uvicorn warehouse_twin.api:app --reload` (`/simulate`, `/what-if`, `/health`). For live LLM tool calling, set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL=openrouter/free` before starting either interface. OpenRouter's [free router](https://openrouter.ai/openrouter/free) selects a free model that supports requested features such as tools; availability can change. Without those variables, the UI labels and uses the limited rules parser. The repository contains no API key.

## Model boundary

- An eight-hour synthetic shift receives orders whose hourly placement probabilities may be shaped by Instacart's 09:00–17:00 customer-order timestamps. Numeric `order_dow` values are **not** mapped to named weekdays because the [author's data dictionary](https://gist.github.com/jeremystan/c3b39d947d9b88b3ccff3147dbcf6c6b) gives no mapping. “Monday” in the interface means the synthetic scenario label.
- With source CSVs, each order bootstraps a basket from a separate hash-selected set of prior orders, preserving its known top-SKU co-purchases and filling other lines from measured item frequency. A disjoint hash-selected sample of up to 30,000 orders estimates aisle co-purchase groups for `affinity` slotting. The synthetic floor has 12 zones and a nearest-neighbor walking path. `random`, `abc`, and `affinity` slotting assign products to zones using a fixed random mapping, item frequency, or those sampled aisle co-purchase groups.
- SimPy resources represent picker and packer capacity. Orders wait for wave release, get batched for picking, then queue for packing and shipping handoff. A fixed 120-minute cycle-time SLA is the default.
- Latin hypercube designs cover complete configurations. Replicated runs are averaged per configuration; the train/test split holds out whole configurations. Reported R², MAE, and timing results come only from executed experiments.
- Optuna searches the surrogate for low synthetic hourly labor cost under a predicted 5% breach ceiling, charging both staffing groups until the last simulated order completes; shortlisted plans are replayed with independent simulator seeds and a bootstrap upper bound. The optimizer cannot imply real warehouse savings.
- The what-if interface validates every scenario with Pydantic. If an OpenRouter key and a tool-capable model are configured, an LLM fills the scenario tool arguments. Without credentials, a labeled local parser handles supported questions. Numeric answers are assembled from tool results, not invented by the model.

## References and limitations

Instacart described the release as [3 million open-sourced orders](https://tech.instacart.com/3-million-instacart-orders-open-sourced-d40d29ead6f2); its [data dictionary](https://gist.github.com/jeremystan/c3b39d947d9b88b3ccff3147dbcf6c6b) documents roughly 3.4 million orders and 50,000 products. These are customer baskets from multiple retailers, not a warehouse event log. There is no observed picker count, travel time, pack duration, queue, or SLA outcome. The simulator's queue control checks its generic SimPy resource behavior against M/M/c theory and Little's law; that does **not** validate its warehouse assumptions against reality.

See [methodology](docs/methodology.md), [measured results](docs/results.md), and the [experiment log](docs/experiment-log.md) for exact experiments, invalidated work, and measured outcomes.
