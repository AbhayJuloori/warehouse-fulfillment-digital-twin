"""Run with: streamlit run app.py"""

import json
from pathlib import Path

import altair as alt
import httpx
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from warehouse_twin.agent import WhatIfRequest, analyze_what_if
from warehouse_twin.config import BASELINE, Scenario, SlottingPolicy

SUMMARY_PATH = Path(__file__).parent / "docs" / "results" / "summary.json"
CURRENT, RECOMMENDED, THIRD = "#eb6834", "#2a78d6", "#1baf7a"

st.set_page_config(page_title="Warehouse Digital Twin", layout="wide")
st.title("Warehouse Fulfillment Digital Twin")
st.caption(
    "How few people can run a shift while 95% of orders still ship within 2 hours? "
    "Synthetic warehouse, Instacart-shaped demand. Every number is simulated."
)


@st.cache_data
def load_summary() -> dict | None:
    return json.loads(SUMMARY_PATH.read_text()) if SUMMARY_PATH.exists() else None


def crew(plan: dict) -> str:
    return (
        f"{plan['picker_count']} pickers · {plan['packer_count']} packers · "
        f"batch {plan['batch_size']} · {plan['wave_interval_min']}-min waves · "
        f"{plan['slotting_policy']} slotting"
    )


summary = load_summary()
tab_plan, tab_capacity, tab_levers, tab_whatif, tab_method = st.tabs(
    ["Recommendation", "Capacity planner", "What drives cost", "Ask a what-if", "How it works"]
)

with tab_plan:
    if summary is None:
        st.warning("No results yet. Run `warehouse-twin optimize` then `warehouse-twin report`.")
    else:
        base, rec, head = summary["baseline"], summary["recommended"], summary["headline"]
        cols = st.columns(4)
        cols[0].metric(
            "Labor cost / shift",
            f"${rec['mean_cost']:,.0f}",
            f"{head['labor_cost_change_pct']:+.1f}% vs today",
            delta_color="inverse",
        )
        cols[1].metric("Headcount", rec["picker_count"] + rec["packer_count"], head["headcount_change"], delta_color="inverse")
        cols[2].metric(
            "p95 cycle time",
            f"{rec['mean_p95_minutes']:.0f} min",
            f"{rec['mean_p95_minutes'] - base['mean_p95_minutes']:+.0f} min (SLA {summary['sla_minutes']:.0f})",
            delta_color="off",
        )
        cols[3].metric("Orders late (>2 h)", f"{rec['mean_breach']:.2%}", f"limit {summary['max_breach_rate']:.0%}", delta_color="off")
        st.markdown(f"**Today:** {crew(base)}  \n**Recommended:** {crew(rec)}")
        curves = pd.DataFrame(summary["staffing_curves"])
        curves["process"] = curves["process"].str.capitalize()
        chart = (
            alt.Chart(curves)
            .mark_line(point=alt.OverlayMarkDef(size=70), strokeWidth=2)
            .encode(
                x=alt.X("mean_cost:Q", title="Labor cost per shift (USD)", scale=alt.Scale(zero=False), axis=alt.Axis(format="$,.0f")),
                y=alt.Y("mean_p95_minutes:Q", title="p95 cycle time (min)"),
                order="picker_count:Q",
                color=alt.Color(
                    "process:N",
                    scale=alt.Scale(domain=["Current process", "Recommended process"], range=[CURRENT, RECOMMENDED]),
                    legend=alt.Legend(title=None, orient="top-right"),
                ),
                tooltip=[
                    alt.Tooltip("process:N", title="Process"),
                    alt.Tooltip("picker_count:Q", title="Pickers"),
                    alt.Tooltip("mean_cost:Q", title="Cost", format="$,.0f"),
                    alt.Tooltip("mean_p95_minutes:Q", title="p95 min", format=".0f"),
                    alt.Tooltip("mean_breach:Q", title="Late orders", format=".1%"),
                ],
            )
        )
        sla = alt.Chart(pd.DataFrame({"y": [summary["sla_minutes"]]})).mark_rule(strokeDash=[4, 3], color="#52514e").encode(y="y:Q")
        st.subheader("Cost vs. service for each picker headcount")
        st.altair_chart((chart + sla).properties(height=380), use_container_width=True)
        st.caption("Dashed line: 120-minute SLA. Hover a point for details. 24 independent simulator seeds per point.")

with tab_capacity:
    if summary is not None:
        plan = pd.DataFrame(summary["capacity_plan"])
        orders = st.select_slider("Orders per shift", options=plan["orders_per_shift"].tolist(), value=320)
        row = plan.set_index("orders_per_shift").loc[orders]
        left, right = st.columns(2)
        with left:
            st.markdown(f"**Cheapest plan meeting SLA**  \n{crew(row['plan'])}")
            st.metric("Labor cost", f"${row['plan_cost']:,.0f}", f"{row['plan_cost'] - row['current_plan_cost']:+,.0f} vs today's crew", delta_color="inverse")
        with right:
            ok = row["current_plan_upper_breach"] <= summary["max_breach_rate"]
            st.markdown("**Today's crew at this volume**")
            st.metric("Late orders (upper 95% bound)", f"{row['current_plan_upper_breach']:.1%}", "meets SLA" if ok else "misses SLA", delta_color="normal" if ok else "inverse")
        table = pd.DataFrame(
            {
                "Orders/shift": plan["orders_per_shift"],
                "Pickers": [p["picker_count"] for p in plan["plan"]],
                "Packers": [p["packer_count"] for p in plan["plan"]],
                "Batch": [p["batch_size"] for p in plan["plan"]],
                "Wave (min)": [p["wave_interval_min"] for p in plan["plan"]],
                "Plan cost": plan["plan_cost"].map("${:,.0f}".format),
                "Today's cost": plan["current_plan_cost"].map("${:,.0f}".format),
                "Today's late-order bound": plan["current_plan_upper_breach"].map("{:.1%}".format),
            }
        )
        st.dataframe(table, hide_index=True, use_container_width=True)

with tab_levers:
    if summary is not None:
        sweeps = pd.DataFrame(summary["lever_sweeps"])
        lever = st.radio(
            "Lever",
            ["batch_size", "wave_interval_min", "packer_count", "slotting_policy"],
            format_func=lambda key: key.replace("_", " ").replace("min", "(min)").capitalize(),
            horizontal=True,
        )
        data = sweeps[sweeps["lever"] == lever].assign(value=lambda d: d["value"].astype(str))
        base_chart = alt.Chart(data).encode(x=alt.X("value:N", sort=None, title=lever.replace("_", " ")))
        st.altair_chart(
            alt.hconcat(
                base_chart.mark_line(point=True, color=RECOMMENDED).encode(
                    y=alt.Y("mean_p95_minutes:Q", title="p95 cycle time (min)"),
                    tooltip=["value", alt.Tooltip("mean_p95_minutes:Q", format=".0f"), alt.Tooltip("mean_breach:Q", format=".1%")],
                ).properties(width=380, height=280),
                base_chart.mark_line(point=True, color=RECOMMENDED).encode(
                    y=alt.Y("mean_cost:Q", title="Labor cost / shift", scale=alt.Scale(zero=False), axis=alt.Axis(format="$,.0f")),
                    tooltip=["value", alt.Tooltip("mean_cost:Q", format="$,.0f")],
                ).properties(width=380, height=280),
            ),
        )
        st.caption("Other levers held at the recommended plan.")

with tab_whatif:
    with st.expander("Starting shift", expanded=False):
        c = st.columns(4)
        picker_count = c[0].number_input("Pickers", 2, 24, BASELINE.picker_count)
        packer_count = c[1].number_input("Packers", 1, 16, BASELINE.packer_count)
        batch_size = c[2].number_input("Batch size", 1, 12, BASELINE.batch_size)
        wave_interval_min = c[3].number_input("Wave interval (min)", 1, 60, BASELINE.wave_interval_min)
        c = st.columns(3)
        order_count = c[0].number_input("Orders per shift", 40, 1200, BASELINE.order_count)
        sla_minutes = c[1].number_input("SLA (minutes)", 30, 480, int(BASELINE.sla_minutes))
        slotting_policy = c[2].selectbox("Slotting", [policy.value for policy in SlottingPolicy])
    question = st.text_input("Question", value="What if Monday volume rises 30% and we cut 2 pickers?")
    left, right = st.columns(2)
    parsing = left.selectbox("Question parser", ["auto", "rules", "llm"])
    evaluation = right.selectbox("Evaluator", ["auto", "simulator", "surrogate"])
    if st.button("Run scenario", type="primary"):
        baseline = Scenario(
            picker_count=picker_count,
            packer_count=packer_count,
            batch_size=batch_size,
            wave_interval_min=wave_interval_min,
            slotting_policy=slotting_policy,
            order_count=order_count,
            sla_minutes=sla_minutes,
        )
        try:
            response = analyze_what_if(
                WhatIfRequest(question=question, baseline=baseline, parsing=parsing, evaluation=evaluation)
            )
        except (ValueError, ValidationError, RuntimeError, httpx.HTTPError, KeyError, OSError) as exc:
            st.error(str(exc))
        else:
            st.info(f"Parsed with {response.parsing_mode.replace('_', ' ')}; evaluated with {response.evaluation_source}.")
            before, after = response.baseline_metrics, response.scenario_metrics
            cols = st.columns(3)
            cols[0].metric("p95 cycle time", f"{after['p95_cycle_minutes']:.1f} min",
                           f"{after['p95_cycle_minutes'] - before['p95_cycle_minutes']:+.1f} min", delta_color="inverse")
            cols[1].metric("Late orders", f"{after['sla_breach_rate']:.1%}",
                           f"{after['sla_breach_rate'] - before['sla_breach_rate']:+.1%}", delta_color="inverse")
            cols[2].metric("Picker utilization", f"{after['picker_utilization']:.1%}",
                           f"{after['picker_utilization'] - before['picker_utilization']:+.1%}", delta_color="off")
            st.write(response.answer)
            with st.expander("Validated scenario and raw outputs"):
                st.json(response.scenario.model_dump(mode="json"))
                st.json(after)

with tab_method:
    st.markdown(
        """
**Pipeline.** Instacart order-hour and basket shapes → SimPy discrete-event shift (wave release →
batch picking on a 12-zone floor → packing → handoff) → Optuna search over pickers, packers, batch
size, wave interval, and slotting → every shortlisted plan replayed on 24 seeds, then the pick
re-confirmed on 24 *never-used* seeds (bootstrap upper bound on late orders ≤ 5%).

**Surrogate.** A LightGBM model trained on 5,000 simulator runs predicts results in ~1 ms. It powers
instant what-ifs, but its ±4 pp late-order error is too coarse near the 5% limit, so the
recommendation comes from simulator-scored search.

**Boundaries.** Floor layout, walk/pick/pack times, wages, and SLA are assumptions, not observed
warehouse data. Instacart supplies customer behavior only. Results show how levers interact under
those assumptions; they are not a savings estimate for a real site.
"""
    )
    if summary is not None:
        st.dataframe(pd.DataFrame(summary["search_comparison"]).drop(columns=["plan"]), hide_index=True)
