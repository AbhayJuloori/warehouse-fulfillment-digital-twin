from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SlottingPolicy(str, Enum):
    RANDOM = "random"
    ABC = "abc"
    AFFINITY = "affinity"


class Scenario(BaseModel):
    """One simulated 8-hour shift. All timings and layout parameters are synthetic."""

    model_config = ConfigDict(extra="forbid")

    picker_count: int = Field(default=8, ge=2, le=24)
    packer_count: int = Field(default=4, ge=1, le=16)
    batch_size: int = Field(default=4, ge=1, le=12)
    wave_interval_min: int = Field(default=15, ge=1, le=60)
    slotting_policy: SlottingPolicy = SlottingPolicy.RANDOM
    order_count: int = Field(default=320, ge=40, le=1200)
    volume_multiplier: float = Field(default=1.0, ge=0.5, le=2.0)
    sla_minutes: float = Field(default=120.0, ge=30, le=480)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    day_label: str = Field(default="synthetic Monday", max_length=40)

    @model_validator(mode="after")
    def check_volume(self) -> Scenario:
        if round(self.order_count * self.volume_multiplier) > 1800:
            raise ValueError("effective order count must not exceed 1,800")
        return self

    @property
    def effective_order_count(self) -> int:
        return round(self.order_count * self.volume_multiplier)

    def configuration(self) -> dict[str, int | float | str]:
        return self.model_dump(exclude={"seed", "day_label"}, mode="json")


BASELINE = Scenario()
