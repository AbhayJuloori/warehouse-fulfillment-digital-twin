"""An independently checkable M/M/c control for the SimPy resource machinery."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import simpy


@dataclass(frozen=True)
class QueueCheck:
    theoretical_mean_system_minutes: float
    observed_mean_system_minutes: float
    theoretical_mean_wip: float
    observed_mean_wip: float
    little_law_wip: float
    completed_after_warmup: int

    def as_dict(self) -> dict[str, float | int]:
        return self.__dict__.copy()


def mmc_theory(arrival_rate: float, service_rate: float, servers: int) -> tuple[float, float]:
    """Return mean time in system and mean WIP for stable M/M/c."""
    if min(arrival_rate, service_rate, servers) <= 0 or arrival_rate >= servers * service_rate:
        raise ValueError("rates must be positive and the queue stable")
    a = arrival_rate / service_rate
    rho = a / servers
    p0 = 1 / (
        sum(a**k / math.factorial(k) for k in range(servers))
        + a**servers / (math.factorial(servers) * (1 - rho))
    )
    p_wait = a**servers / (math.factorial(servers) * (1 - rho)) * p0
    mean_system = 1 / service_rate + p_wait / (servers * service_rate - arrival_rate)
    return mean_system, arrival_rate * mean_system


def validate_mm_c(
    arrival_rate: float = 0.7,
    service_rate: float = 0.5,
    servers: int = 2,
    horizon: float = 40000,
    warmup: float = 5000,
    seed: int = 41,
) -> QueueCheck:
    theory_w, theory_l = mmc_theory(arrival_rate, service_rate, servers)
    rng = np.random.default_rng(seed)
    env = simpy.Environment()
    station = simpy.Resource(env, capacity=servers)
    wip = 0
    last_event = 0.0
    area = 0.0
    completed_times: list[float] = []

    def change_wip(delta: int) -> None:
        nonlocal wip, last_event, area
        area += wip * max(0.0, env.now - max(last_event, warmup))
        last_event = env.now
        wip += delta

    def customer(arrived: float):
        change_wip(1)
        with station.request() as request:
            yield request
            yield env.timeout(rng.exponential(1 / service_rate))
        change_wip(-1)
        if warmup <= arrived and env.now <= horizon:
            completed_times.append(env.now - arrived)

    def arrivals():
        while True:
            yield env.timeout(rng.exponential(1 / arrival_rate))
            env.process(customer(env.now))

    env.process(arrivals())
    env.run(until=horizon)
    area += wip * max(0.0, horizon - max(last_event, warmup))
    mean_w = float(np.mean(completed_times))
    throughput = len(completed_times) / (horizon - warmup)
    return QueueCheck(
        theoretical_mean_system_minutes=theory_w,
        observed_mean_system_minutes=mean_w,
        theoretical_mean_wip=theory_l,
        observed_mean_wip=area / (horizon - warmup),
        little_law_wip=throughput * mean_w,
        completed_after_warmup=len(completed_times),
    )
