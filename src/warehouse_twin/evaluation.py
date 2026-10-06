"""Exact-scenario evaluation for the rule parser or a configured live tool-call model."""

from __future__ import annotations

import json
from pathlib import Path

from warehouse_twin.agent import _openrouter_scenario, parse_question
from warehouse_twin.config import BASELINE, Scenario


def evaluate_agent_cases(path: Path, parsing: str = "rules") -> dict:
    if parsing not in {"rules", "llm"}:
        raise ValueError("parsing must be rules or llm")
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if not cases:
        raise ValueError("evaluation file is empty")
    successes = 0
    negative_cases = 0
    failures = []
    for index, case in enumerate(cases):
        expected_error = bool(case.get("expect_error"))
        negative_cases += int(expected_error)
        expected = (
            None
            if expected_error
            else Scenario.model_validate({**BASELINE.model_dump(), **case["changes"]})
        )
        try:
            actual = (
                parse_question(case["question"], BASELINE)
                if parsing == "rules"
                else _openrouter_scenario(case["question"], BASELINE)
            )
            passed = not expected_error and actual == expected
            detail = actual.model_dump(mode="json") if not passed else None
        except (ValueError, RuntimeError) as exc:
            passed = expected_error
            detail = str(exc) if not passed else None
        successes += int(passed)
        if not passed:
            failures.append({"case": index + 1, "question": case["question"], "observed": detail})
    return {
        "parser": "rule_parser" if parsing == "rules" else "openrouter_tool_call",
        "cases": len(cases),
        "positive_cases": len(cases) - negative_cases,
        "negative_cases": negative_cases,
        "exact_scenario_or_rejection_matches": successes,
        "accuracy": successes / len(cases),
        "failures": failures,
    }
