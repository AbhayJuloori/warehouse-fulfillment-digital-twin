from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import simpy

from warehouse_twin.config import Scenario, SlottingPolicy
from warehouse_twin.profile import DemandProfile, synthetic_profile

SHIFT_MINUTES = 480
ZONE_COUNT = 12


@dataclass(frozen=True)
class SimulationResult:
    p95_cycle_minutes: float
    mean_cycle_minutes: float
    sla_breach_rate: float
    picker_utilization: float
    packer_utilization: float
    completed_orders: int
    makespan_minutes: float
    picker_busy_minutes: float
    packer_busy_minutes: float
    profile_source: str

    def as_dict(self) -> dict[str, float | int | str]:
        return self.__dict__.copy()


@dataclass
class _Order:
    id: int
    arrival: float
    sku_indices: np.ndarray


def _locations(profile: DemandProfile, policy: SlottingPolicy, seed: int) -> np.ndarray:
    n = len(profile.sku_ids)
    if policy == SlottingPolicy.RANDOM:
        return np.random.default_rng(901).integers(0, ZONE_COUNT, size=n)
    if policy == SlottingPolicy.ABC:
        # High-frequency SKUs occupy nearby zones; lower ranks progressively spread out.
        ranks = np.argsort(np.argsort(-np.asarray(profile.sku_weights)))
        return np.minimum((ranks / max(n, 1) * ZONE_COUNT).astype(int), ZONE_COUNT - 1)
    return np.asarray(profile.sku_affinity_zones, dtype=int)


def _route_minutes(items: np.ndarray, zones: np.ndarray, rng: np.random.Generator) -> float:
    visits = np.unique(zones[items])
    # Two-sided synthetic floor: six columns per side, depot at (0,0).
    positions = [(int(z % 6) + 1, int(z // 6)) for z in visits]
    current = (0, 0)
    distance = 0
    while positions:
        nearest = min(positions, key=lambda p: abs(p[0] - current[0]) + abs(p[1] - current[1]))
        distance += abs(nearest[0] - current[0]) + abs(nearest[1] - current[1])
        current = nearest
        positions.remove(nearest)
    distance += abs(current[0]) + abs(current[1])
    return max(1.0, 2.0 + 0.75 * distance + 0.52 * len(items) + rng.gamma(2.0, 0.8))


def simulate(scenario: Scenario, profile: DemandProfile | None = None) -> SimulationResult:
    profile = profile or synthetic_profile()
    if len(profile.hourly_weights) != 8:
        raise ValueError("profile must contain eight shift-hour weights")
    rng = np.random.default_rng(scenario.seed)
    n = scenario.effective_order_count
    hour = rng.choice(8, size=n, p=np.asarray(profile.hourly_weights))
    arrivals = np.sort(hour * 60 + rng.uniform(0, 60, n))
    sizes = rng.choice(profile.basket_sizes, size=n, p=np.asarray(profile.basket_weights))
    sku_weights = np.asarray(profile.sku_weights)
    orders = []
    for i in range(n):
        if profile.basket_templates:
            template = profile.basket_templates[int(rng.integers(len(profile.basket_templates)))]
            desired_size = template[0]
            observed_items = np.asarray(template[1:], dtype=int)
            missing_count = max(0, desired_size - len(observed_items))
            missing_items = rng.choice(len(profile.sku_ids), size=missing_count, p=sku_weights)
            items = np.concatenate((observed_items, missing_items))
        else:
            items = rng.choice(len(profile.sku_ids), size=int(sizes[i]), p=sku_weights)
        orders.append(_Order(i, float(arrivals[i]), items))
    zones = _locations(profile, scenario.slotting_policy, scenario.seed)
    env = simpy.Environment()
    pickers = simpy.Resource(env, capacity=scenario.picker_count)
    packers = simpy.Resource(env, capacity=scenario.packer_count)
    pending: list[_Order] = []
    cycle_times: list[float] = []
    picker_busy = 0.0
    packer_busy = 0.0
    all_done = env.event()

    def arrive(order: _Order):
        yield env.timeout(order.arrival)
        pending.append(order)

    def pack(order: _Order):
        nonlocal packer_busy
        with packers.request() as request:
            yield request
            # Per-order pack and label time, synthetic and independent of pick route.
            duration = max(0.5, float(rng.gamma(3.0, 1.0) + 0.12 * len(order.sku_indices)))
            yield env.timeout(duration)
            packer_busy += duration
        yield env.timeout(1.5)  # shipping handoff
        cycle_times.append(env.now - order.arrival)
        if len(cycle_times) == n:
            all_done.succeed()

    def pick(batch: list[_Order]):
        nonlocal picker_busy
        with pickers.request() as request:
            yield request
            items = np.concatenate([order.sku_indices for order in batch])
            duration = _route_minutes(items, zones, rng)
            yield env.timeout(duration)
            picker_busy += duration
        for order in batch:
            env.process(pack(order))

    def release_waves():
        while env.now <= SHIFT_MINUTES + scenario.wave_interval_min:
            if pending:
                batch_orders = pending[:]
                pending.clear()
                for offset in range(0, len(batch_orders), scenario.batch_size):
                    env.process(pick(batch_orders[offset : offset + scenario.batch_size]))
            yield env.timeout(scenario.wave_interval_min)

    for order in orders:
        env.process(arrive(order))
    env.process(release_waves())
    env.run(until=all_done)
    cycles = np.asarray(cycle_times)
    makespan = max(float(env.now), SHIFT_MINUTES)
    return SimulationResult(
        p95_cycle_minutes=float(np.quantile(cycles, 0.95)),
        mean_cycle_minutes=float(np.mean(cycles)),
        sla_breach_rate=float(np.mean(cycles > scenario.sla_minutes)),
        picker_utilization=picker_busy / (scenario.picker_count * makespan),
        packer_utilization=packer_busy / (scenario.packer_count * makespan),
        completed_orders=n,
        makespan_minutes=makespan,
        picker_busy_minutes=picker_busy,
        packer_busy_minutes=packer_busy,
        profile_source=profile.source,
    )
