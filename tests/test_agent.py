from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from warehouse_twin import agent, surrogate
from warehouse_twin.agent import WhatIfRequest, analyze_what_if, parse_question
from warehouse_twin.api import app
from warehouse_twin.config import BASELINE, Scenario

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CASES = [
    ("volume rises 10% and we cut 2 pickers", {"volume_multiplier": 1.1, "picker_count": 6}),
    ("demand drops by 20% and add 1 packer", {"volume_multiplier": 0.8, "packer_count": 5}),
    ("15% more orders and set pickers to 10", {"volume_multiplier": 1.15, "picker_count": 10}),
    ("volume +25% with batch size to 6", {"volume_multiplier": 1.25, "batch_size": 6}),
    (
        "use abc slotting and waves every 20 minutes",
        {"slotting_policy": "abc", "wave_interval_min": 20},
    ),
    (
        "reduce packers by 1 and wave interval to 12 minutes",
        {"packer_count": 3, "wave_interval_min": 12},
    ),
    ("volume at 1.2x and batch to 8", {"volume_multiplier": 1.2, "batch_size": 8}),
    ("add 3 pickers and set sla to 90 minutes", {"picker_count": 11, "sla_minutes": 90}),
]


@pytest.mark.parametrize(
    ("question", "expected", "day"),
    [(f"What if {day} {fragment}?", values, day) for day in DAYS for fragment, values in CASES],
)
def test_scripted_rule_parse_accuracy(question: str, expected: dict, day: str) -> None:
    """56 scripted questions cover percent, staffing, batch, wave, slotting and SLA edits."""
    scenario = parse_question(question)
    for field, value in expected.items():
        assert (
            getattr(scenario, field) == pytest.approx(value)
            if isinstance(value, float)
            else getattr(scenario, field) == value
        )
    assert scenario.day_label == f"synthetic {day}"


def test_rule_parser_rejects_unrecognized_or_invalid_requests() -> None:
    with pytest.raises(ValueError, match="Unsupported what-if clause"):
        parse_question("What if the warehouse is busy?")
    with pytest.raises(ValidationError):
        parse_question("What if we cut 20 pickers?")
    with pytest.raises(ValueError, match="Unsupported what-if clause"):
        parse_question("What if volume rises 20% and packers go on strike?")


def test_keep_constraint_is_enforced_for_model_scenarios() -> None:
    question = "What if we cut 2 pickers while keeping packers at 4?"
    parsed = parse_question(question)
    assert parsed.picker_count == 6
    assert parsed.packer_count == 4
    with pytest.raises(ValueError, match="disagrees with explicit request for packer_count"):
        agent._validate_requested_fields(
            question,
            BASELINE,
            Scenario(picker_count=6, packer_count=2),
        )


def test_llm_tool_call_rejects_unrequested_field_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test-model")
    altered = BASELINE.model_copy(update={"picker_count": 6, "packer_count": 5})

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"tool_calls": [{"function": {
                        "name": "submit_scenario",
                        "arguments": json.dumps({"scenario": altered.model_dump(mode="json")}),
                    }}]}}
                ]
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ValueError, match="unrequested fields"),
    ):
        analyze_what_if(WhatIfRequest(question="Cut 2 pickers", parsing="llm"), client=client)


def test_tool_call_must_validate_scenario(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test-model")

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["tool_choice"]["function"]["name"] == "submit_scenario"
        invalid = {**BASELINE.model_dump(mode="json"), "picker_count": -1}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "submit_scenario",
                                        "arguments": json.dumps({"scenario": invalid}),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ValidationError),
    ):
        analyze_what_if(WhatIfRequest(question="Cut 2 pickers", parsing="llm"), client=client)


def test_answer_is_grounded_and_mode_labeled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "test-model")
    scenario = Scenario(picker_count=6, volume_multiplier=1.3)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "This saves $9 million per year.",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "submit_scenario",
                                        "arguments": json.dumps(
                                            {"scenario": scenario.model_dump(mode="json")}
                                        ),
                                    }
                                }
                            ],
                        }
                    }
                ]
            },
        )

    class FakeResult:
        def __init__(self, picker_count: int):
            self.picker_count = picker_count

        def as_dict(self) -> dict[str, float]:
            return {
                "p95_cycle_minutes": float(100 + self.picker_count),
                "sla_breach_rate": 0.02,
                "picker_utilization": 0.4,
            }

    monkeypatch.setattr(agent, "simulate", lambda scenario, profile: FakeResult(scenario.picker_count))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = analyze_what_if(
            WhatIfRequest(
                question="What if Monday volume rises 30% and we cut 2 pickers?",
                parsing="llm",
                evaluation="simulator",
            ),
            client=client,
        )
    assert result.parsing_mode == "openrouter_tool_call"
    assert result.evaluation_source == "simulator"
    assert result.scenario == scenario
    assert "106.0 minutes p95" in result.answer
    assert "108.0 minutes p95" in result.answer
    assert "$9 million" not in result.answer


def test_rule_mode_has_no_llm_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)

    class FakeResult:
        def as_dict(self) -> dict[str, float]:
            return {"p95_cycle_minutes": 90.0, "sla_breach_rate": 0.05, "picker_utilization": 0.5}

    monkeypatch.setattr(agent, "simulate", lambda _scenario, _profile: FakeResult())
    result = analyze_what_if(WhatIfRequest(question="Cut 2 pickers", evaluation="simulator"))
    assert result.parsing_mode == "rule_parser"
    assert result.scenario.picker_count == 6


def test_auto_evaluation_falls_back_outside_surrogate_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reject_out_of_domain(*_args, **_kwargs):
        raise ValueError("outside trained range")

    class FakeResult:
        def as_dict(self) -> dict[str, float]:
            return {"p95_cycle_minutes": 90.0, "sla_breach_rate": 0.05, "picker_utilization": 0.5}

    monkeypatch.setattr(surrogate, "predict_scenario", reject_out_of_domain)
    monkeypatch.setattr(agent, "simulate", lambda _scenario, _profile: FakeResult())
    response = analyze_what_if(WhatIfRequest(question="Cut 2 pickers", parsing="rules"))
    assert response.evaluation_source == "simulator"
    with pytest.raises(ValueError, match="outside trained range"):
        analyze_what_if(
            WhatIfRequest(question="Cut 2 pickers", parsing="rules", evaluation="surrogate")
        )


def test_api_rejects_invalid_question() -> None:
    response = TestClient(app).post(
        "/what-if", json={"question": "What if the moon is blue?", "parsing": "rules"}
    )
    assert response.status_code == 422
