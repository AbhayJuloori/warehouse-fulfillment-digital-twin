"""Grounded what-if interface for the warehouse model.

OpenRouter is used only to select a validated scenario through a tool call. Numeric
answers are composed locally from the evaluation tool's return values.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from warehouse_twin.config import BASELINE, Scenario, SlottingPolicy
from warehouse_twin.profile import load_profile
from warehouse_twin.simulator import simulate

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MetricValues = dict[str, float | int | str]


class WhatIfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=1000)
    baseline: Scenario = Field(default_factory=lambda: BASELINE.model_copy(deep=True))
    parsing: Literal["auto", "llm", "rules"] = "auto"
    evaluation: Literal["auto", "surrogate", "simulator"] = "auto"


class WhatIfResponse(BaseModel):
    question: str
    parsing_mode: Literal["openrouter_tool_call", "rule_parser"]
    evaluation_source: Literal["surrogate", "simulator"]
    baseline: Scenario
    scenario: Scenario
    baseline_metrics: MetricValues
    scenario_metrics: MetricValues
    answer: str


def _integer_change(text: str, noun: str, current: int) -> int | None:
    word = rf"{noun}s?"
    if re.search(
        rf"\b(?:keep|keeping|leave|leaving|hold|holding)\s+(?:the\s+)?{word}\s+"
        r"(?:unchanged|constant|the\s+same)\b",
        text,
    ) or re.search(rf"\b(?:without\s+changing|don't\s+change|do\s+not\s+change)\s+{word}\b", text):
        return current
    patterns = [
        (rf"\b(?:keep|keeping|leave|leaving|hold|holding)\s+(?:the\s+)?{word}\s+(?:at|to)\s*(\d+)\b", "set"),
        (rf"\b(?:set|use|staff|have|with)\s+(?:the\s+)?{word}\s+(?:to|at|=)\s*(\d+)\b", "set"),
        (rf"\b(?:cut|remove|lose|drop|reduce|decrease)\s+(\d+)\s+{word}\b", "subtract"),
        (rf"\b(?:add|hire|gain|increase)\s+(\d+)\s+{word}\b", "add"),
        (rf"\b{word}\s*(?:\-|minus)\s*(\d+)\b", "subtract"),
        (rf"\b{word}\s*(?:\+|plus)\s*(\d+)\b", "add"),
        (rf"\b{word}\s+(?:by\s+)?(\d+)\s+(?:fewer|less)\b", "subtract"),
        (rf"\b(\d+)\s+(?:fewer|less)\s+{word}\b", "subtract"),
        (rf"\b(\d+)\s+(?:more|extra|additional)\s+{word}\b", "add"),
        (rf"\b(?:reduce|decrease|cut|drop)\s+{word}\s+by\s+(\d+)\b", "subtract"),
        (rf"\b(?:increase|raise|add)\s+{word}\s+by\s+(\d+)\b", "add"),
        (rf"\b(\d+)\s+{word}\b", "set"),
    ]
    for pattern, operation in patterns:
        match = re.search(pattern, text)
        if match:
            amount = int(match.group(1))
            return (
                amount
                if operation == "set"
                else current + amount * (1 if operation == "add" else -1)
            )
    return None


def _volume_change(text: str, baseline: float) -> float | None:
    subject = r"(?:order\s+)?(?:volume|orders|demand)"
    up = r"(?:rise|rises|increase|increases|grow|grows|jump|jumps|up|higher)"
    down = r"(?:fall|falls|decrease|decreases|drop|drops|decline|declines|down|lower)"
    for pattern, sign in [
        (rf"\b{subject}\s+(?:\w+\s+){{0,2}}?{up}\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%", 1),
        (rf"\b{subject}\s+(?:\w+\s+){{0,2}}?{down}\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%", -1),
        (rf"\b(\d+(?:\.\d+)?)\s*%\s+(?:more|higher|extra)\s+{subject}\b", 1),
        (rf"\b(\d+(?:\.\d+)?)\s*%\s+(?:less|lower|fewer)\s+{subject}\b", -1),
        (rf"\b{subject}\s*([+-])\s*(\d+(?:\.\d+)?)\s*%", 0),
    ]:
        match = re.search(pattern, text)
        if match:
            if sign == 0:
                sign = 1 if match.group(1) == "+" else -1
                pct = float(match.group(2))
            else:
                pct = float(match.group(1))
            return baseline * (1 + sign * pct / 100)
    match = re.search(rf"\b{subject}\s+(?:at|to|=)\s*(\d+(?:\.\d+)?)\s*x\b", text)
    if match:
        return baseline * float(match.group(1))
    return None


def parse_question(
    question: str, baseline: Scenario = BASELINE, *, _check_clauses: bool = True
) -> Scenario:
    """A transparent, intentionally limited parser for common scripted questions.

    It rejects unrecognized requests instead of pretending to understand them.
    """
    text = question.lower().strip()
    if _check_clauses:
        for clause in re.split(r"\b(?:and|while|but|also|then)\b", text):
            clause = clause.strip(" ,?!.:")
            if not clause:
                continue
            try:
                parse_question(clause, baseline, _check_clauses=False)
            except ValidationError:
                raise
            except ValueError as exc:
                if not re.search(
                    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", clause
                ):
                    raise ValueError(f"Unsupported what-if clause: {clause}") from exc
    changes: dict[str, int | float | str] = {}
    for noun, field in (("picker", "picker_count"), ("packer", "packer_count")):
        value = _integer_change(text, noun, getattr(baseline, field))
        if value is not None:
            changes[field] = value

    volume = _volume_change(text, baseline.volume_multiplier)
    if volume is not None:
        changes["volume_multiplier"] = volume

    direct_patterns = {
        "batch_size": r"\b(?:batch\s+size|batch)\s+(?:to|at|of|=)\s*(\d+)\b",
        "wave_interval_min": r"\b(?:wave\s+(?:release\s+)?interval|release\s+every|waves\s+every)\s+(?:to|at|of|=)?\s*(\d+)\s*(?:min(?:ute)?s?)?\b",
        "sla_minutes": r"\b(?:sla|sla\s+target)\s+(?:to|at|of|=)\s*(\d+(?:\.\d+)?)\s*(?:min(?:ute)?s?)?\b",
        "order_count": r"\b(?:order\s+count|base\s+orders)\s+(?:to|at|of|=)\s*(\d+)\b",
    }
    for field, pattern in direct_patterns.items():
        match = re.search(pattern, text)
        if match:
            changes[field] = (
                float(match.group(1)) if field == "sla_minutes" else int(match.group(1))
            )

    slot_match = re.search(
        r"\b(?:slotting|slot|layout)\s+(?:policy\s+)?(?:to|as|=|with)\s*(random|abc|affinity)\b",
        text,
    )
    if slot_match:
        changes["slotting_policy"] = slot_match.group(1)
    else:
        for policy in SlottingPolicy:
            if re.search(rf"\b{policy.value}\s+slotting\b", text):
                changes["slotting_policy"] = policy.value
                break

    day_match = re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text)
    if day_match:
        changes["day_label"] = f"synthetic {day_match.group(1).title()}"

    if not changes or set(changes) == {"day_label"}:
        raise ValueError("No supported warehouse lever or volume change found in question")
    scenario = Scenario.model_validate({**baseline.model_dump(), **changes})
    if _check_clauses and not any(
        getattr(scenario, field) != getattr(baseline, field)
        for field in Scenario.model_fields
        if field != "day_label"
    ):
        raise ValueError("No warehouse lever or volume change found in question")
    return scenario


def _validate_requested_fields(question: str, baseline: Scenario, scenario: Scenario) -> None:
    text = question.lower()
    allowed: set[str] = set()
    patterns = {
        "picker_count": r"\bpickers?\b",
        "packer_count": r"\bpackers?\b",
        "batch_size": r"\bbatch(?:\s+size)?\b",
        "wave_interval_min": r"\b(?:wave|release)\b",
        "slotting_policy": r"\b(?:slotting|slot|layout|abc|affinity|random)\b",
        "volume_multiplier": r"\b(?:volume|demand|orders?)\b",
        "order_count": r"\b(?:order\s+count|base\s+orders)\b",
        "sla_minutes": r"\bsla\b",
        "day_label": r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    }
    for field, pattern in patterns.items():
        if re.search(pattern, text):
            allowed.add(field)
    changed = {
        field for field in Scenario.model_fields
        if getattr(scenario, field) != getattr(baseline, field)
    }
    unrequested = changed - allowed
    if unrequested:
        raise ValueError(f"LLM changed unrequested fields: {', '.join(sorted(unrequested))}")
    if not changed - {"day_label"}:
        raise ValueError("LLM returned no warehouse lever or volume change")
    try:
        expected = parse_question(question, baseline)
    except ValueError:
        return  # broader language can be interpreted by the model, within allowed fields
    for field in changed | {
        name for name in Scenario.model_fields
        if getattr(expected, name) != getattr(baseline, name)
    }:
        if getattr(expected, field) != getattr(scenario, field):
            raise ValueError(f"LLM scenario disagrees with explicit request for {field}")


def _openrouter_scenario(
    question: str, baseline: Scenario, client: httpx.Client | None = None
) -> Scenario:
    key = os.getenv("OPENROUTER_API_KEY")
    model = os.getenv("OPENROUTER_MODEL")
    if not key or not model:
        raise RuntimeError("OPENROUTER_API_KEY and OPENROUTER_MODEL are required for LLM parsing")

    scenario_schema = Scenario.model_json_schema()
    scenario_schema["properties"]["slotting_policy"] = {
        "type": "string",
        "enum": [policy.value for policy in SlottingPolicy],
    }
    scenario_schema.pop("$defs", None)
    scenario_schema["required"] = list(Scenario.model_fields)
    tool = {
        "type": "function",
        "function": {
            "name": "submit_scenario",
            "description": "Submit one complete, validated warehouse scenario for numerical evaluation.",
            "parameters": {
                "type": "object",
                "properties": {"scenario": scenario_schema},
                "required": ["scenario"],
                "additionalProperties": False,
            },
        },
    }
    payload = {
        "model": model,
        "temperature": 0,
        "tool_choice": {"type": "function", "function": {"name": "submit_scenario"}},
        "tools": [tool],
        "messages": [
            {
                "role": "system",
                "content": (
                    "Translate the user's what-if request into a complete warehouse scenario. "
                    "Start from the provided baseline; change only requested fields. "
                    "A percentage volume rise or fall changes volume_multiplier relative to the baseline. "
                    "Never answer directly. Call submit_scenario exactly once."
                ),
            },
            {
                "role": "user",
                "content": f"Baseline: {baseline.model_dump_json()}\nQuestion: {question}",
            },
        ],
    }
    owns_client = client is None
    client = client or httpx.Client(timeout=30.0)
    try:
        response = client.post(
            OPENROUTER_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
        calls = message.get("tool_calls", [])
        if len(calls) != 1 or calls[0].get("function", {}).get("name") != "submit_scenario":
            raise ValueError("LLM did not return exactly one submit_scenario tool call")
        arguments = json.loads(calls[0]["function"]["arguments"])
        if set(arguments) != {"scenario"}:
            raise ValueError("Tool call must contain only a complete scenario")
        if not isinstance(arguments["scenario"], dict) or set(arguments["scenario"]) != set(
            Scenario.model_fields
        ):
            raise ValueError("Tool call scenario must contain every scenario field")
        scenario = Scenario.model_validate(arguments["scenario"])
        _validate_requested_fields(question, baseline, scenario)
        return scenario
    finally:
        if owns_client:
            client.close()


def _evaluate(scenario: Scenario, evaluation: str, artifact_dir: Path) -> tuple[MetricValues, str]:
    if evaluation != "simulator":
        try:
            from warehouse_twin.surrogate import predict_scenario

            return predict_scenario(scenario, artifact_dir=artifact_dir), "surrogate"
        except (FileNotFoundError, ModuleNotFoundError, OSError, ValueError):
            if evaluation == "surrogate":
                raise
    return simulate(scenario, load_profile()).as_dict(), "simulator"


def _answer(
    baseline: Scenario, scenario: Scenario, base: MetricValues, result: MetricValues, source: str
) -> str:
    def number(metrics: MetricValues, key: str) -> float:
        return float(metrics[key])

    return (
        f"For {scenario.day_label} with {scenario.effective_order_count} simulated orders, "
        f"{scenario.picker_count} pickers, {scenario.packer_count} packers, batch size "
        f"{scenario.batch_size}, {scenario.wave_interval_min}-minute waves, and "
        f"{scenario.slotting_policy.value} slotting: {number(result, 'p95_cycle_minutes'):.1f} "
        f"minutes p95 cycle time, {number(result, 'sla_breach_rate'):.1%} SLA breaches, "
        f"and {number(result, 'picker_utilization'):.1%} picker utilization. "
        f"The baseline ({baseline.effective_order_count} simulated orders) is "
        f"{number(base, 'p95_cycle_minutes'):.1f} minutes p95, "
        f"{number(base, 'sla_breach_rate'):.1%} breaches, and "
        f"{number(base, 'picker_utilization'):.1%} picker utilization. "
        f"Source: {source}; results describe a synthetic warehouse."
    )


def analyze_what_if(
    request: WhatIfRequest,
    *,
    artifact_dir: Path = Path("artifacts"),
    client: httpx.Client | None = None,
) -> WhatIfResponse:
    use_llm = request.parsing == "llm" or (
        request.parsing == "auto"
        and bool(os.getenv("OPENROUTER_API_KEY") and os.getenv("OPENROUTER_MODEL"))
    )
    if use_llm:
        scenario = _openrouter_scenario(request.question, request.baseline, client)
        parsing_mode = "openrouter_tool_call"
    else:
        scenario = parse_question(request.question, request.baseline)
        parsing_mode = "rule_parser"

    base_metrics, base_source = _evaluate(request.baseline, request.evaluation, artifact_dir)
    scenario_metrics, scenario_source = _evaluate(scenario, request.evaluation, artifact_dir)
    if base_source != scenario_source:
        # A consistent comparison matters more than a partial surrogate result.
        profile = load_profile()
        base_metrics = simulate(request.baseline, profile).as_dict()
        scenario_metrics = simulate(scenario, profile).as_dict()
        scenario_source = "simulator"
    return WhatIfResponse(
        question=request.question,
        parsing_mode=parsing_mode,
        evaluation_source=scenario_source,
        baseline=request.baseline,
        scenario=scenario,
        baseline_metrics=base_metrics,
        scenario_metrics=scenario_metrics,
        answer=_answer(request.baseline, scenario, base_metrics, scenario_metrics, scenario_source),
    )
