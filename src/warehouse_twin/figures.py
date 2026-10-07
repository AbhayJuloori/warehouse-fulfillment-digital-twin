"""Static report figures rendered from `insights.json`."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
GRID = "#e6e5e1"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]  # validated categorical order: blue, orange, aqua
CURRENT, RECOMMENDED = SERIES[1], SERIES[0]

plt.rcParams.update(
    {
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK_2,
        "axes.titlecolor": INK,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.labelsize": 9.5,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": INK_2,
        "ytick.color": INK_2,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.frameon": False,
        "legend.fontsize": 9,
        "lines.linewidth": 2,
        "lines.markersize": 6,
        "font.size": 9.5,
    }
)


def _sla_line(ax, sla: float, label: bool = True) -> None:
    ax.axhline(sla, color=INK_2, linestyle=(0, (4, 3)), linewidth=1.2, zorder=1)
    if label:
        ax.annotate(
            f"{sla:.0f}-min SLA",
            xy=(1, sla),
            xycoords=("axes fraction", "data"),
            xytext=(-4, 4),
            textcoords="offset points",
            ha="right",
            va="bottom",
            fontsize=8.5,
            color=INK_2,
        )


def _suptitle(fig, title: str, subtitle: str) -> None:
    fig.text(0.012, 0.985, title, ha="left", va="top", fontsize=13.5, fontweight="bold", color=INK)
    fig.text(0.012, 0.935, subtitle, ha="left", va="top", fontsize=9.5, color=INK_2)


def _crew(plan: dict) -> str:
    return f"{plan['picker_count']} pickers, {plan['packer_count']} packers"


def staffing_tradeoff(data: dict, path: Path) -> None:
    """Hero chart: p95 cycle time against labor cost for each picker headcount."""
    sla = data["sla_minutes"]
    fig, ax = plt.subplots(figsize=(9.5, 5.4))
    for process, color in (("current process", CURRENT), ("recommended process", RECOMMENDED)):
        rows = [r for r in data["staffing_curves"] if r["process"] == process]
        x = [r["mean_cost"] for r in rows]
        y = [r["mean_p95_minutes"] for r in rows]
        ax.plot(x, y, color=color, marker="o", zorder=3, label=process.capitalize())
        for r in rows:
            ax.annotate(
                f"{r['picker_count']}",
                (r["mean_cost"], r["mean_p95_minutes"]),
                xytext=(0, 7),
                textcoords="offset points",
                ha="center",
                fontsize=7.5,
                color=INK_2,
            )
    _sla_line(ax, sla)
    base, rec = data["baseline"], data["recommended"]
    for summary, color, text, offset in (
        (base, CURRENT, f"Today: {_crew(base)}", (base["mean_cost"] + 50, 14)),
        (rec, RECOMMENDED, f"Recommended: {_crew(rec)}", (rec["mean_cost"] + 15, 14)),
    ):
        ax.scatter(summary["mean_cost"], summary["mean_p95_minutes"], s=140, facecolor="none",
                   edgecolor=color, linewidth=2, zorder=4)
        ax.annotate(text, (summary["mean_cost"], summary["mean_p95_minutes"]), xytext=offset,
                    textcoords="data", fontsize=9, color=INK,
                    arrowprops={"arrowstyle": "-", "color": INK_2, "linewidth": 0.8})
    saving = 100 * (1 - rec["mean_cost"] / base["mean_cost"])
    ax.annotate(
        "",
        xy=(rec["mean_cost"], rec["mean_p95_minutes"] - 6),
        xytext=(base["mean_cost"], base["mean_p95_minutes"] - 6),
        arrowprops={"arrowstyle": "->", "color": INK, "linewidth": 1.4},
    )
    ax.text(
        (rec["mean_cost"] + base["mean_cost"]) / 2,
        min(rec["mean_p95_minutes"], base["mean_p95_minutes"]) - 12,
        f"−{saving:.0f}% labor cost/shift",
        ha="center",
        va="top",
        fontsize=10,
        fontweight="bold",
        color=INK,
    )
    ax.set_xlabel("Simulated labor cost per shift (USD, overtime included)")
    ax.set_ylabel("p95 order cycle time (minutes)")
    ax.xaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("${x:,.0f}"))
    ax.set_ylim(0, max(r["mean_p95_minutes"] for r in data["staffing_curves"]) * 1.12)
    ax.legend(loc="upper right", bbox_to_anchor=(1, 0.93))
    _suptitle(
        fig,
        "Bigger batches and faster waves let the same SLA run with fewer people",
        "Each point is one picker headcount (labelled), averaged over 24 independent simulator seeds. "
        "Lower-left is better.",
    )
    fig.subplots_adjust(top=0.84, left=0.08, right=0.98, bottom=0.11)
    fig.savefig(path, dpi=170)
    plt.close(fig)


LEVER_LABELS = {
    "batch_size": "Orders per pick batch",
    "wave_interval_min": "Wave release interval (min)",
    "packer_count": "Packers",
    "slotting_policy": "Slotting policy",
}


def lever_sweeps(data: dict, path: Path) -> None:
    sla = data["sla_minutes"]
    rec = data["recommended"]
    fig, axes = plt.subplots(2, 4, figsize=(12, 5.6), sharey="row")
    for col, lever in enumerate(LEVER_LABELS):
        rows = [r for r in data["lever_sweeps"] if r["lever"] == lever]
        categorical = lever == "slotting_policy"
        x = np.arange(len(rows)) if categorical else [r["value"] for r in rows]
        for row, metric in enumerate(("mean_p95_minutes", "mean_cost")):
            ax = axes[row, col]
            y = [r[metric] for r in rows]
            if categorical:
                ax.bar(x, y, width=0.55, color=RECOMMENDED, zorder=2)
                ax.set_xticks(x, [r["value"] for r in rows])
            else:
                ax.plot(x, y, color=RECOMMENDED, marker="o", zorder=3)
            chosen = rec[lever]
            for xi, r in zip(x, rows, strict=True):
                if r["value"] == chosen:
                    ax.scatter(xi, r[metric], s=110, facecolor="none", edgecolor=INK, linewidth=1.6, zorder=4)
            if row == 0:
                _sla_line(ax, sla, label=col == 0)
                ax.set_title(LEVER_LABELS[lever], fontsize=10)
                ax.set_ylim(0, 300)
            else:
                ax.set_xlabel(LEVER_LABELS[lever])
                ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("${x:,.0f}"))
    axes[0, 0].set_ylabel("p95 cycle time (min)")
    axes[1, 0].set_ylabel("Labor cost / shift")
    _suptitle(
        fig,
        "Batch size and wave timing move the needle; slotting barely does",
        "One lever changed at a time from the recommended plan (circled). p95 above 300 min is clipped. "
        "24 simulator seeds per point.",
    )
    fig.subplots_adjust(top=0.84, left=0.07, right=0.99, bottom=0.1, hspace=0.32, wspace=0.12)
    fig.savefig(path, dpi=170)
    plt.close(fig)


def capacity_plan(data: dict, path: Path) -> None:
    rows = data["capacity_plan"]
    orders = [r["orders_per_shift"] for r in rows]
    fig, (left, right) = plt.subplots(1, 2, figsize=(11.5, 4.8))
    for key, color, label in (("picker_count", SERIES[0], "Pickers"), ("packer_count", SERIES[1], "Packers")):
        left.step(orders, [r["plan"][key] for r in rows], where="mid", color=color, label=label, zorder=3)
        left.scatter(orders, [r["plan"][key] for r in rows], color=color, s=28, zorder=4)
    for key, color, noun in (("picker_count", SERIES[0], "pickers"), ("packer_count", SERIES[1], "packers")):
        today = data["baseline"][key]
        left.axhline(today, color=color, linestyle=(0, (4, 3)), linewidth=1, alpha=0.7)
        left.text(orders[0], today + 0.15, f"today's {today} {noun}", fontsize=8, color=INK_2, va="bottom")
    left.set_ylim(0, 11)
    left.set_xlabel("Orders per 8-hour shift")
    left.set_ylabel("Headcount in cheapest verified plan")
    left.legend(loc="upper left")
    left.set_title("Headcount needed")

    right.plot(orders, [r["current_plan_cost"] for r in rows], color=CURRENT, marker="o", label="Today's plan")
    right.plot(orders, [r["plan_cost"] for r in rows], color=RECOMMENDED, marker="o", label="Cheapest plan meeting SLA")
    broken = [r for r in rows if r["current_plan_upper_breach"] > data["max_breach_rate"]]
    for r in broken:
        right.scatter(r["orders_per_shift"], r["current_plan_cost"], marker="X", s=90, color=INK, zorder=5)
    if broken:
        first = broken[0]
        right.annotate(
            f"today's plan misses SLA\n(upper breach {first['current_plan_upper_breach']:.0%})",
            (first["orders_per_shift"], first["current_plan_cost"]),
            xytext=(-150, -10),
            ha="right",
            textcoords="offset points",
            fontsize=8.5,
            color=INK,
            arrowprops={"arrowstyle": "-", "color": INK_2, "linewidth": 0.8},
        )
    right.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("${x:,.0f}"))
    right.set_xlabel("Orders per 8-hour shift")
    right.set_ylabel("Labor cost / shift")
    right.legend(loc="lower right")
    right.set_title("Labor cost")
    _suptitle(
        fig,
        "Capacity plan: what each demand level needs",
        "Cheapest plan per volume found by simulator search, then confirmed on 24 fresh seeds "
        "(bootstrap upper breach ≤ 5%).",
    )
    fig.subplots_adjust(top=0.8, left=0.07, right=0.99, bottom=0.12, wspace=0.22)
    fig.savefig(path, dpi=170)
    plt.close(fig)


def slotting_by_batch(data: dict, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.6))
    for policy, color in zip(("random", "abc", "affinity"), SERIES, strict=True):
        rows = [r for r in data["slotting_by_batch"] if r["slotting_policy"] == policy]
        ax.plot([r["batch_size"] for r in rows], [r["picker_minutes_per_order"] for r in rows],
                color=color, marker="o", label=policy.upper() if policy == "abc" else policy.capitalize())
    ax.set_xlabel("Orders per pick batch")
    ax.set_ylabel("Picker minutes per order")
    ax.set_ylim(0, None)
    ax.legend(loc="upper right")
    _suptitle(
        fig,
        "Batching makes slotting nearly irrelevant on this floor",
        "Picker walk-and-pick time with ample staff (no queueing). Policies differ only at small batches.",
    )
    fig.subplots_adjust(top=0.82, left=0.09, right=0.98, bottom=0.12)
    fig.savefig(path, dpi=170)
    plt.close(fig)


TARGET_LABELS = {
    "p95_cycle_minutes": ("p95 cycle time (min)", 1),
    "sla_breach_rate": ("SLA breach rate (%)", 100),
    "picker_utilization": ("Picker utilization (%)", 100),
    "makespan_minutes": ("Makespan (min)", 1),
}


def _zero_breach_misses(data: dict) -> str:
    zero = [r["predicted"] for r in data["surrogate_holdout"]
            if r["target"] == "sla_breach_rate" and r["actual"] == 0]
    return f"{sum(p > data['max_breach_rate'] for p in zero)} of {len(zero)}"


def surrogate_holdout(data: dict, path: Path) -> None:
    fig, axes = plt.subplots(1, 4, figsize=(12, 3.6))
    for ax, (target, (label, scale)) in zip(axes, TARGET_LABELS.items(), strict=True):
        rows = [r for r in data["surrogate_holdout"] if r["target"] == target]
        actual = np.array([r["actual"] for r in rows]) * scale
        predicted = np.array([r["predicted"] for r in rows]) * scale
        lo, hi = min(actual.min(), predicted.min()), max(actual.max(), predicted.max())
        ax.plot([lo, hi], [lo, hi], color=INK_2, linewidth=1, linestyle=(0, (4, 3)))
        ax.scatter(actual, predicted, s=14, color=RECOMMENDED, alpha=0.7, edgecolor=SURFACE, linewidth=0.5)
        r2 = 1 - np.sum((actual - predicted) ** 2) / np.sum((actual - actual.mean()) ** 2)
        ax.set_title(f"{label}\nR² {r2:.3f}", fontsize=9.5)
        ax.set_xlabel("Simulated (held-out config)")
    axes[0].set_ylabel("Surrogate prediction")
    _suptitle(fig, "Surrogate accuracy on 200 held-out configurations",
              "LightGBM trained on 800 other configurations × 5 seeds. Dashed line = perfect. "
              f"Breach panel: {_zero_breach_misses(data)} held-out configs with zero late orders are "
              "predicted above the 5% limit.")
    fig.subplots_adjust(top=0.72, left=0.06, right=0.99, bottom=0.15, wspace=0.28)
    fig.savefig(path, dpi=170)
    plt.close(fig)


def render_all(data: dict, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    charts = {
        "staffing_tradeoff.png": staffing_tradeoff,
        "lever_sweeps.png": lever_sweeps,
        "capacity_plan.png": capacity_plan,
        "slotting_by_batch.png": slotting_by_batch,
        "surrogate_holdout.png": surrogate_holdout,
    }
    paths = []
    for name, render in charts.items():
        render(data, out_dir / name)
        paths.append(out_dir / name)
    return paths
