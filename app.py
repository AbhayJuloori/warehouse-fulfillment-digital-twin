"""Run with: streamlit run app.py"""

import httpx
import streamlit as st
from pydantic import ValidationError

from warehouse_twin.agent import WhatIfRequest, analyze_what_if
from warehouse_twin.config import BASELINE, Scenario, SlottingPolicy

st.set_page_config(page_title="Warehouse Digital Twin", layout="wide")
st.title("Warehouse Fulfillment Digital Twin")
st.caption("Synthetic warehouse layout and process times. All reported outcomes are simulated.")

with st.sidebar:
    st.header("Baseline shift")
    picker_count = st.number_input(
        "Pickers", min_value=2, max_value=24, value=BASELINE.picker_count
    )
    packer_count = st.number_input(
        "Packers", min_value=1, max_value=16, value=BASELINE.packer_count
    )
    batch_size = st.number_input("Batch size", min_value=1, max_value=12, value=BASELINE.batch_size)
    wave_interval_min = st.number_input(
        "Wave interval (minutes)", min_value=1, max_value=60, value=BASELINE.wave_interval_min
    )
    order_count = st.number_input(
        "Orders per shift", min_value=40, max_value=1200, value=BASELINE.order_count
    )
    sla_minutes = st.number_input(
        "SLA (minutes)", min_value=30, max_value=480, value=int(BASELINE.sla_minutes)
    )
    slotting_policy = st.selectbox("Slotting", [policy.value for policy in SlottingPolicy])

baseline = Scenario(
    picker_count=picker_count,
    packer_count=packer_count,
    batch_size=batch_size,
    wave_interval_min=wave_interval_min,
    slotting_policy=slotting_policy,
    order_count=order_count,
    sla_minutes=sla_minutes,
)

question = st.text_input(
    "Ask a what-if question",
    value="What if Monday volume rises 30% and we cut 2 pickers?",
)
left, right = st.columns(2)
with left:
    parsing = st.selectbox("Question parser", ["auto", "rules", "llm"])
with right:
    evaluation = st.selectbox("Evaluator", ["auto", "simulator", "surrogate"])

if st.button("Run scenario", type="primary"):
    try:
        response = analyze_what_if(
            WhatIfRequest(
                question=question, baseline=baseline, parsing=parsing, evaluation=evaluation
            )
        )
    except (ValueError, ValidationError, RuntimeError, httpx.HTTPError, KeyError, OSError) as exc:
        st.error(str(exc))
    else:
        st.info(
            f"Parsed with {response.parsing_mode.replace('_', ' ')}; "
            f"evaluated with {response.evaluation_source}."
        )
        metric_columns = st.columns(3)
        with metric_columns[0]:
            st.metric(
                "p95 cycle time",
                f"{response.scenario_metrics['p95_cycle_minutes']:.1f} min",
                f"{response.scenario_metrics['p95_cycle_minutes'] - response.baseline_metrics['p95_cycle_minutes']:+.1f} min vs baseline",
                delta_color="inverse",
            )
        with metric_columns[1]:
            st.metric(
                "SLA breach rate",
                f"{response.scenario_metrics['sla_breach_rate']:.1%}",
                f"{response.scenario_metrics['sla_breach_rate'] - response.baseline_metrics['sla_breach_rate']:+.1%} vs baseline",
                delta_color="inverse",
            )
        with metric_columns[2]:
            st.metric(
                "Picker utilization",
                f"{response.scenario_metrics['picker_utilization']:.1%}",
                f"{response.scenario_metrics['picker_utilization'] - response.baseline_metrics['picker_utilization']:+.1%} vs baseline",
                delta_color="off",
            )
        st.write(response.answer)
        st.subheader("Model outputs")
        st.dataframe(
            {
                "Metric": ["p95 cycle (min)", "SLA breaches", "Picker utilization"],
                "Baseline": [
                    f"{response.baseline_metrics['p95_cycle_minutes']:.1f}",
                    f"{response.baseline_metrics['sla_breach_rate']:.1%}",
                    f"{response.baseline_metrics['picker_utilization']:.1%}",
                ],
                "What if": [
                    f"{response.scenario_metrics['p95_cycle_minutes']:.1f}",
                    f"{response.scenario_metrics['sla_breach_rate']:.1%}",
                    f"{response.scenario_metrics['picker_utilization']:.1%}",
                ],
            },
            hide_index=True,
        )
        with st.expander("Validated scenario and raw outputs"):
            st.json(response.scenario.model_dump(mode="json"))
            st.json(response.scenario_metrics)
