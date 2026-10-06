from __future__ import annotations

import csv
import hashlib
import json
import os
from collections import Counter
from dataclasses import asdict, dataclass
from functools import cached_property, lru_cache
from itertools import combinations
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class DemandProfile:
    source: str
    hourly_weights: list[float]
    sku_ids: list[int]
    sku_weights: list[float]
    sku_aisles: list[int]
    sku_affinity_zones: list[int]
    basket_sizes: list[int]
    basket_weights: list[float]
    basket_templates: list[list[int]]
    source_order_count: int
    source_line_count: int

    @cached_property
    def fingerprint(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2) + "\n")

    @classmethod
    def load(cls, path: Path) -> DemandProfile:
        return cls(**json.loads(path.read_text()))


def synthetic_profile(seed: int = 2026, sku_count: int = 500) -> DemandProfile:
    rng = np.random.default_rng(seed)
    rank = np.arange(1, sku_count + 1)
    weights = rank ** -0.86
    weights /= weights.sum()
    # This shape is illustrative; use import_instacart for data-shaped demand.
    hours = np.array([0.07, 0.09, 0.13, 0.16, 0.17, 0.15, 0.13, 0.10])
    sizes = np.arange(1, 31)
    size_weights = np.exp(-((sizes - 9) ** 2) / (2 * 6**2))
    size_weights /= size_weights.sum()
    aisles = rng.integers(1, 41, size=sku_count)
    return DemandProfile(
        source="synthetic",
        hourly_weights=hours.tolist(),
        sku_ids=rank.tolist(),
        sku_weights=weights.tolist(),
        sku_aisles=aisles.tolist(),
        sku_affinity_zones=(aisles % 12).tolist(),
        basket_sizes=sizes.tolist(),
        basket_weights=size_weights.tolist(),
        basket_templates=[],
        source_order_count=0,
        source_line_count=0,
    )


def import_instacart(raw_dir: Path, output: Path, max_skus: int = 1000) -> DemandProfile:
    """Reduce locally held Instacart CSVs to a small nonredistributable-derived profile.

    The source records customer placement times, not warehouse arrival times.
    We use its hour-of-day distribution and basket sizes as shapes for synthetic shifts.
    """
    required = ["orders.csv", "products.csv", "order_products__prior.csv"]
    missing = [name for name in required if not (raw_dir / name).exists()]
    if missing:
        raise FileNotFoundError(f"missing Instacart files: {', '.join(missing)}")

    hours: Counter[int] = Counter()
    source_orders = 0
    with (raw_dir / "orders.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            hour = int(row["order_hour_of_day"])
            if 0 <= hour < 24:
                hours[hour] += 1
                source_orders += 1

    aisles: dict[int, int] = {}
    with (raw_dir / "products.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            aisles[int(row["product_id"])] = int(row["aisle_id"])

    sku_counts: Counter[int] = Counter()
    basket_counts: Counter[int] = Counter()
    aisle_pairs: Counter[tuple[int, int]] = Counter()
    aisle_frequency: Counter[int] = Counter()
    current_order = None
    basket_size = 0
    basket_aisles: set[int] = set()
    basket_products: list[int] = []
    sampled_baskets = 0
    held_out_baskets: list[list[int]] = []
    source_lines = 0
    with (raw_dir / "order_products__prior.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            order_id = int(row["order_id"])
            if current_order is not None and order_id != current_order:
                basket_counts[min(basket_size, 60)] += 1
                if current_order % 100 == 0 and sampled_baskets < 30000:
                    aisle_frequency.update(basket_aisles)
                    aisle_pairs.update(combinations(sorted(basket_aisles), 2))
                    sampled_baskets += 1
                elif current_order % 100 == 1 and len(held_out_baskets) < 30000:
                    held_out_baskets.append([basket_size, *basket_products])
                basket_size = 0
                basket_aisles = set()
                basket_products = []
            current_order = order_id
            basket_size += 1
            product_id = int(row["product_id"])
            sku_counts[product_id] += 1
            if order_id % 100 == 0 and sampled_baskets < 30000 and product_id in aisles:
                basket_aisles.add(aisles[product_id])
            elif order_id % 100 == 1 and len(held_out_baskets) < 30000:
                basket_products.append(product_id)
            source_lines += 1
    if basket_size:
        basket_counts[min(basket_size, 60)] += 1
        if current_order % 100 == 0 and sampled_baskets < 30000:
            aisle_frequency.update(basket_aisles)
            aisle_pairs.update(combinations(sorted(basket_aisles), 2))
        elif current_order % 100 == 1 and len(held_out_baskets) < 30000:
            held_out_baskets.append([basket_size, *basket_products])
    if not sku_counts or not hours:
        raise ValueError("source CSVs contain no usable order data")

    top = sku_counts.most_common(max_skus)
    top_index = {item: index for index, (item, _) in enumerate(top)}
    basket_templates = [
        [min(60, basket[0]), *[top_index[item] for item in basket[1:] if item in top_index]]
        for basket in held_out_baskets
    ]
    # The model covers one illustrative 8-hour shift (09:00–17:00).
    day_hours = [hours[h] for h in range(9, 17)]
    if sum(day_hours) == 0:
        raise ValueError("no orders found in 09:00–17:00 source hours")
    sizes = sorted(basket_counts)
    # Greedy balanced communities: repeatedly place an aisle with the zone with
    # strongest sampled co-purchase weight, penalizing overfull zones.
    zones: dict[int, int] = {}
    zone_load = [0] * 12
    for aisle in sorted(aisle_frequency, key=lambda a: (-aisle_frequency[a], a)):
        if len(zones) < 12:
            zone = len(zones)
        else:
            scores = []
            for zone_id in range(12):
                affinity = sum(
                    aisle_pairs[tuple(sorted((aisle, other)))]
                    for other, other_zone in zones.items()
                    if other_zone == zone_id
                )
                scores.append(affinity / (1 + 0.15 * zone_load[zone_id]))
            zone = int(np.argmax(scores))
        zones[aisle] = zone
        zone_load[zone] += aisle_frequency[aisle]
    profile = DemandProfile(
        source="instacart_2017_customer_orders",
        hourly_weights=(np.array(day_hours) / sum(day_hours)).tolist(),
        sku_ids=[item for item, _ in top],
        sku_weights=(np.array([count for _, count in top]) / sum(count for _, count in top)).tolist(),
        sku_aisles=[aisles[item] for item, _ in top],
        sku_affinity_zones=[zones.get(aisles[item], aisles[item] % 12) for item, _ in top],
        basket_sizes=sizes,
        basket_weights=(np.array([basket_counts[n] for n in sizes]) / sum(basket_counts.values())).tolist(),
        basket_templates=basket_templates,
        source_order_count=source_orders,
        source_line_count=source_lines,
    )
    profile.save(output)
    return profile


def load_profile(path: Path | None = None) -> DemandProfile:
    path = path or Path(os.getenv("WAREHOUSE_PROFILE", "data/profile.json"))
    return _cached_load(str(path.resolve()), path.stat().st_mtime_ns) if path.exists() else synthetic_profile()


@lru_cache(maxsize=4)
def _cached_load(path: str, _mtime_ns: int) -> DemandProfile:
    return DemandProfile.load(Path(path))
