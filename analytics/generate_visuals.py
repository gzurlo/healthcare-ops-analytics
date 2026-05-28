"""
analytics/generate_visuals.py — Generate static portfolio PNG charts.

Produces six publication-ready charts saved to images/ using data loaded
by DataAgent (processed cache, raw CMS, or synthetic fallback — whichever
is available).  No internet access or CMS download required.

Charts produced
---------------
1. images/ed_wait_distribution.png     — OP_18b histogram with band shading
2. images/readmission_by_ownership.png — HWR by ownership type (barh ± SD)
3. images/satisfaction_dimensions.png  — 7 HCAHPS scores + benchmark line
4. images/scorecard_scatter.png        — Sat vs Readm component scatter
5. images/data_quality_heatmap.png     — % measure coverage by hospital type
6. images/star_rating_distribution.png — Star rating counts + % by ownership

Usage
-----
    python analytics/generate_visuals.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Non-interactive backend — must be set before any pyplot import
import matplotlib
matplotlib.use("Agg")

import matplotlib.lines as mlines
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import seaborn as sns
import numpy as np
import pandas as pd

from config import IMAGES
from data_agent import DataAgent
from analytics.sql_queries import (
    create_connection,
    hospital_scorecard,
)

# ---------------------------------------------------------------------------
# Palette and global style
# ---------------------------------------------------------------------------

BLUE   = "#2E86AB"
RED    = "#E84855"
GREEN  = "#3BB273"
ORANGE = "#F4A261"
GRAY   = "#8C8C8C"
TEAL   = "#70C1B3"
PURPLE = "#7B4B8E"

_STAR_COLORS = {1: RED, 2: ORANGE, 3: GRAY, 4: TEAL, 5: GREEN}

plt.rcParams.update(
    {
        "figure.dpi":        150,
        "savefig.dpi":       150,
        "axes.spines.top":   False,
        "axes.spines.right": False,
        "font.size":         11,
        "axes.titlesize":    13,
        "axes.titleweight":  "bold",
        "axes.labelsize":    11,
        "legend.fontsize":   9,
    }
)
sns.set_theme(style="whitegrid", palette="tab10")


# ---------------------------------------------------------------------------
# Shared helper
# ---------------------------------------------------------------------------

def _save(fig: plt.Figure, name: str) -> None:
    """Save *fig* to ``images/<name>`` and close it."""
    path = IMAGES / name
    fig.savefig(path, bbox_inches="tight", dpi=150)
    plt.close(fig)
    print(f"  ✓  {path}")


# ---------------------------------------------------------------------------
# Chart 1 — ED Wait Time Distribution
# ---------------------------------------------------------------------------

def chart_ed_wait_distribution(ed: pd.DataFrame) -> None:
    """Histogram of OP_18b with fast / average / slow band shading.

    Business question: How are NY ED wait times distributed, and what share
    of hospitals fall into each performance band?
    """
    op18 = ed["op_18b_score"].dropna()

    fig, ax = plt.subplots(figsize=(11, 6))

    # Coloured performance-band backgrounds
    ax.axvspan(0,   150, alpha=0.10, color=GREEN,  zorder=0)
    ax.axvspan(150, 250, alpha=0.10, color=ORANGE, zorder=0)
    ax.axvspan(250, op18.max() + 30, alpha=0.10, color=RED, zorder=0)

    # Histogram
    ax.hist(op18, bins=25, color=BLUE, edgecolor="white",
            linewidth=0.5, alpha=0.87, zorder=2)

    # Reference lines
    ax.axvline(op18.mean(),   color=RED,   linestyle="--", linewidth=2.0, zorder=3,
               label=f"Mean   {op18.mean():.0f} min")
    ax.axvline(op18.median(), color=GREEN, linestyle=":",  linewidth=2.5, zorder=3,
               label=f"Median {op18.median():.0f} min")

    ax.set_xlabel("Median ED Arrival → Departure Time (minutes, discharged patients)")
    ax.set_ylabel("Number of NY Hospitals")
    ax.set_title(
        "Emergency Department Wait Time Distribution — New York Hospitals\n"
        "CMS Measure OP_18b"
    )

    # Band legend patches
    band_patches = [
        mpatches.Patch(color=GREEN,  alpha=0.55, label="Fast  (<150 min)"),
        mpatches.Patch(color=ORANGE, alpha=0.55, label="Average  (150–250 min)"),
        mpatches.Patch(color=RED,    alpha=0.55, label="Slow  (>250 min)"),
    ]
    first_legend = ax.legend(handles=band_patches, loc="upper left", fontsize=9)
    ax.add_artist(first_legend)
    ax.legend(loc="upper right", fontsize=9)

    # Stats box
    n_fast = (op18 < 150).sum()
    n_avg  = ((op18 >= 150) & (op18 <= 250)).sum()
    n_slow = (op18 > 250).sum()
    ax.text(
        0.98, 0.97,
        f"n = {len(op18):,} hospitals\n"
        f"Fast (<150):   {n_fast} ({100*n_fast/len(op18):.0f}%)\n"
        f"Average:       {n_avg} ({100*n_avg/len(op18):.0f}%)\n"
        f"Slow (>250):   {n_slow} ({100*n_slow/len(op18):.0f}%)",
        transform=ax.transAxes, fontsize=9, va="top", ha="right",
        bbox=dict(boxstyle="round,pad=0.45", fc="white", ec=GRAY, alpha=0.85),
    )

    plt.tight_layout()
    _save(fig, "ed_wait_distribution.png")


# ---------------------------------------------------------------------------
# Chart 2 — Readmission Rate by Ownership Type
# ---------------------------------------------------------------------------

def chart_readmission_by_ownership(
    hosp: pd.DataFrame, readm: pd.DataFrame
) -> None:
    """Horizontal bar chart: mean hybrid HWR ± 1 SD by ownership type.

    Business question: Does hospital ownership structure correlate with
    30-day readmission performance?
    """
    merged = hosp[["facility_id", "hospital_ownership"]].merge(
        readm[["facility_id", "hybrid_hwr"]].dropna(), on="facility_id"
    )

    stats = (
        merged.groupby("hospital_ownership")["hybrid_hwr"]
        .agg(mean="mean", std="std", n="count")
        .reset_index()
        .sort_values("mean", ascending=True)   # ascending → lowest bar at top
    )

    overall_mean = readm["hybrid_hwr"].dropna().mean()
    bar_colors   = [RED if m > overall_mean else GREEN for m in stats["mean"]]

    fig, ax = plt.subplots(figsize=(12, 6))

    ax.barh(
        stats["hospital_ownership"],
        stats["mean"],
        xerr=stats["std"].fillna(0),
        color=bar_colors,
        edgecolor="white",
        error_kw={"elinewidth": 1.5, "capsize": 4, "ecolor": GRAY, "zorder": 4},
        zorder=3,
    )

    ax.axvline(
        overall_mean, color=GRAY, linestyle="--", linewidth=1.8, zorder=2,
        label=f"State avg: {overall_mean:.2f}%",
    )

    ax.set_xlabel("Mean Hospital-Wide 30-Day Readmission Rate (%)")
    ax.set_title(
        "Hospital-Wide Readmission Rate by Ownership Type\n"
        "CMS Measure Hybrid HWR  |  Mean ± 1 SD"
    )

    # Value annotations
    for _, row in stats.iterrows():
        ax.text(
            row["mean"] + (stats["std"].max() or 1) * 0.05,
            row["hospital_ownership"],
            f" {row['mean']:.2f}%  (n={int(row['n'])})",
            va="center", fontsize=9,
        )

    legend_handles = [
        mpatches.Patch(color=RED,   label="Above state average"),
        mpatches.Patch(color=GREEN, label="At or below state average"),
        mlines.Line2D([], [], color=GRAY, linestyle="--", linewidth=1.8,
                      label=f"State avg: {overall_mean:.2f}%"),
    ]
    ax.legend(handles=legend_handles, loc="lower right")

    plt.tight_layout()
    _save(fig, "readmission_by_ownership.png")


# ---------------------------------------------------------------------------
# Chart 3 — HCAHPS Satisfaction Dimensions
# ---------------------------------------------------------------------------

def chart_satisfaction_dimensions(sat: pd.DataFrame) -> None:
    """Horizontal bar chart of all 7 HCAHPS linear scores ± 1 SD.

    Business question: Which care dimensions are NY hospitals strongest and
    weakest on, and how do they compare against a benchmark of 70/100?
    """
    dim_map = {
        "nurse_comm_score":     "Nurse Communication",
        "doctor_comm_score":    "Doctor Communication",
        "med_comm_score":       "Medication Communication",
        "cleanliness_score":    "Cleanliness",
        "quietness_score":      "Quietness at Night",
        "overall_rating_score": "Overall Hospital Rating",
        "recommend_score":      "Likelihood to Recommend",
    }

    rows = []
    for col, label in dim_map.items():
        if col in sat.columns:
            s = sat[col].dropna()
            rows.append({"dim": label, "mean": s.mean(),
                         "sd": s.std(), "n": len(s)})
    df = pd.DataFrame(rows).sort_values("mean")

    def _color(v: float) -> str:
        return GREEN if v >= 75 else (ORANGE if v >= 65 else RED)

    colors = [_color(v) for v in df["mean"]]

    fig, ax = plt.subplots(figsize=(12, 6))

    ax.barh(
        df["dim"], df["mean"],
        xerr=df["sd"], color=colors, edgecolor="white",
        error_kw={"elinewidth": 1.5, "capsize": 4, "ecolor": GRAY},
        alpha=0.88, zorder=3,
    )

    ax.axvline(70, color=GRAY, linestyle="--", linewidth=1.8, zorder=2)
    ax.text(70.5, -0.6, "Benchmark = 70", fontsize=8.5, color=GRAY)

    ax.set_xlim(30, 105)
    ax.set_xlabel("Mean HCAHPS Linear Score (0–100) ± 1 SD")
    ax.set_title(
        "Patient Experience Dimension Scores — New York State Average\n"
        "HCAHPS Linear Mean Scores"
    )

    # Value labels
    for _, row in df.iterrows():
        ax.text(
            row["mean"] + 0.5,
            row["dim"],
            f" {row['mean']:.1f}",
            va="center", fontsize=9.5,
        )

    legend_handles = [
        mpatches.Patch(color=GREEN,  label="≥ 75  (strong)"),
        mpatches.Patch(color=ORANGE, label="65–74 (moderate)"),
        mpatches.Patch(color=RED,    label="< 65  (needs improvement)"),
    ]
    ax.legend(handles=legend_handles, loc="lower right")

    plt.tight_layout()
    _save(fig, "satisfaction_dimensions.png")


# ---------------------------------------------------------------------------
# Chart 4 — Scorecard Scatter (Sat component vs Readm component)
# ---------------------------------------------------------------------------

def chart_scorecard_scatter(conn) -> None:
    """Scatter of sat_component vs readm_component, coloured by composite score.

    Business question: Where do hospitals cluster when scored simultaneously
    on satisfaction and readmission performance?  Which quadrant contains
    the highest-priority improvement targets?
    """
    sc = hospital_scorecard(conn, n=500)

    if sc.empty:
        print("  [WARN] No scorecard data — skipping scorecard_scatter.png")
        return

    fig, ax = plt.subplots(figsize=(10, 8))

    scatter = ax.scatter(
        sc["sat_component"],
        sc["readm_component"],
        c=sc["composite_score"],
        cmap="RdYlGn",
        alpha=0.78,
        s=72,
        edgecolors="white",
        linewidths=0.6,
        vmin=0,
        vmax=100,
        zorder=3,
    )

    cbar = plt.colorbar(scatter, ax=ax, pad=0.01, shrink=0.85)
    cbar.set_label("Composite Score (0–100)", fontsize=10)

    # Quadrant reference lines
    ax.axvline(50, color=GRAY, linestyle="--", linewidth=1.2, alpha=0.65, zorder=2)
    ax.axhline(50, color=GRAY, linestyle="--", linewidth=1.2, alpha=0.65, zorder=2)

    # Quadrant labels
    quad_style = dict(ha="center", va="center", fontsize=8.5,
                      color=GRAY, alpha=0.70, style="italic")
    ax.text(75, 88, "Best\nPerformers",           **quad_style)
    ax.text(25, 88, "Readmission\nStrength",       **quad_style)
    ax.text(75, 12, "Satisfaction\nStrength",       **quad_style)
    ax.text(25, 12, "Priority\nTargets",            **{**quad_style, "color": RED,
                                                        "alpha": 0.80})

    ax.set_xlim(-5, 108)
    ax.set_ylim(-5, 108)
    ax.set_xlabel("Satisfaction Component   (HCAHPS Stars × 20,  0–100)")
    ax.set_ylabel("Readmission Component   (100 − Burden × 10,  0–100)")
    ax.set_title(
        "Hospital Scorecard — Satisfaction vs Readmission Performance\n"
        "Color = Composite Score  |  Sat 40% + Readm 40% + ED 20%"
    )

    ax.text(
        0.02, 0.02,
        f"n = {len(sc):,} scored hospitals",
        transform=ax.transAxes, fontsize=9,
        bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=GRAY, alpha=0.85),
    )

    plt.tight_layout()
    _save(fig, "scorecard_scatter.png")


# ---------------------------------------------------------------------------
# Chart 5 — Data Quality Heatmap
# ---------------------------------------------------------------------------

def chart_data_quality_heatmap(
    hosp: pd.DataFrame,
    ed: pd.DataFrame,
    readm: pd.DataFrame,
    sat: pd.DataFrame,
) -> None:
    """Seaborn heatmap: % of hospitals reporting each key measure, by hospital type.

    Business question: Do certain hospital types systematically under-report
    particular measures, creating blind spots in CMS quality monitoring?
    """
    key_measures: list[tuple[str, pd.DataFrame, str]] = [
        ("OP_18b Wait Time",       ed,    "op_18b_score"),
        ("OP_22 Left w/o Seen",    ed,    "op_22_score"),
        ("ED Volume Category",     ed,    "edv_category"),
        ("HF Readmission Rate",    readm, "readm_30_hf"),
        ("Hospital-Wide HWR",      readm, "hybrid_hwr"),
        ("AMI Readmission Rate",   readm, "readm_30_ami"),
        ("HCAHPS Star Rating",     sat,   "h_star_rating"),
        ("Nurse Comm Score",       sat,   "nurse_comm_score"),
        ("Overall Rating Score",   sat,   "overall_rating_score"),
    ]

    types = hosp["hospital_type"].dropna().unique()

    rows: dict[str, pd.Series] = {}
    for label, df_m, col in key_measures:
        if col not in df_m.columns:
            continue
        merged = hosp[["facility_id", "hospital_type"]].merge(
            df_m[["facility_id", col]], on="facility_id", how="left"
        )
        pct = (
            merged.groupby("hospital_type")[col]
            .apply(lambda s: 100.0 * s.notna().mean())
            .reindex(types)
            .fillna(0.0)
        )
        rows[label] = pct

    heat_df = pd.DataFrame(rows).T          # rows = measures, cols = hospital types
    heat_df = heat_df.loc[:, heat_df.max() > 0]   # drop all-zero columns

    fig_w = max(10, heat_df.shape[1] * 2.2)
    fig, ax = plt.subplots(figsize=(fig_w, 7))

    sns.heatmap(
        heat_df,
        annot=True,
        fmt=".0f",
        cmap="YlGn",
        vmin=0,
        vmax=100,
        linewidths=0.6,
        linecolor="white",
        ax=ax,
        cbar_kws={"label": "% Hospitals Reporting Measure", "shrink": 0.75},
        annot_kws={"size": 10},
    )

    ax.set_title(
        "Data Coverage by Hospital Type — Key Analytical Measures\n"
        "Values = % of hospitals in each type with non-null data"
    )
    ax.set_xlabel("Hospital Type")
    ax.set_ylabel("")
    ax.set_xticklabels(ax.get_xticklabels(), rotation=22, ha="right", fontsize=9)
    ax.set_yticklabels(ax.get_yticklabels(), rotation=0, fontsize=9)

    plt.tight_layout()
    _save(fig, "data_quality_heatmap.png")


# ---------------------------------------------------------------------------
# Chart 6 — Star Rating Distribution by Ownership
# ---------------------------------------------------------------------------

def chart_star_rating_distribution(
    hosp: pd.DataFrame, sat: pd.DataFrame
) -> None:
    """Side-by-side stacked bars: absolute counts and normalised % by ownership.

    Business question: Do certain ownership types systematically achieve
    higher star ratings, and are the distributions meaningfully different?
    """
    merged = (
        sat[["facility_id", "h_star_rating"]]
        .dropna()
        .merge(hosp[["facility_id", "hospital_ownership"]], on="facility_id")
    )
    merged["star"] = merged["h_star_rating"].astype(int)

    pivot = (
        merged.groupby(["hospital_ownership", "star"])
        .size()
        .unstack(fill_value=0)
    )

    # Ensure all star columns 1–5 exist
    for s in range(1, 6):
        if s not in pivot.columns:
            pivot[s] = 0
    pivot = pivot[[1, 2, 3, 4, 5]]

    # Shorten long ownership labels for readability
    short_index = (
        pivot.index
        .str.replace("Voluntary non-profit - ", "Non-profit\n", regex=False)
        .str.replace("Government - ", "Gov - ", regex=False)
    )
    pivot.index = short_index

    pivot_pct = pivot.div(pivot.sum(axis=1), axis=0) * 100

    bar_colors = [_STAR_COLORS[s] for s in [1, 2, 3, 4, 5]]
    star_labels = ["1 Star (Poor)", "2 Stars", "3 Stars (Avg)", "4 Stars", "5 Stars (Best)"]

    fig, axes = plt.subplots(1, 2, figsize=(15, 6), sharey=True)

    # Left: absolute counts
    pivot.plot(
        kind="bar", stacked=True, ax=axes[0],
        color=bar_colors, edgecolor="white", width=0.65,
    )
    axes[0].set_xlabel("")
    axes[0].set_ylabel("Number of Hospitals")
    axes[0].set_title("Star Rating by Ownership\n(Absolute counts)")
    axes[0].set_xticklabels(axes[0].get_xticklabels(),
                             rotation=20, ha="right", fontsize=9)
    axes[0].legend(labels=star_labels, title="Rating", fontsize=8,
                   loc="upper right", ncol=1)

    # Right: percentage normalised
    pivot_pct.plot(
        kind="bar", stacked=True, ax=axes[1],
        color=bar_colors, edgecolor="white", width=0.65,
    )
    axes[1].set_xlabel("")
    axes[1].set_ylabel("% of Hospitals")
    axes[1].set_title("Star Rating by Ownership\n(Normalised %)")
    axes[1].set_xticklabels(axes[1].get_xticklabels(),
                             rotation=20, ha="right", fontsize=9)
    axes[1].set_ylim(0, 115)
    axes[1].legend(labels=star_labels, title="Rating", fontsize=8,
                   loc="upper right", ncol=1)

    # Annotate top-2 star share per ownership on the % chart
    for i, (own, row) in enumerate(pivot_pct.iterrows()):
        top2_pct = row[4] + row[5]
        axes[1].text(i, 101, f"4-5 star: {top2_pct:.0f}%",
                     ha="center", va="bottom", fontsize=8, color=GRAY)

    plt.suptitle(
        "HCAHPS Patient Experience Star Rating Distribution — NY Hospitals",
        fontsize=13, fontweight="bold", y=1.02,
    )
    plt.tight_layout()
    _save(fig, "star_rating_distribution.png")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main() -> None:
    print("Loading data…")
    result = DataAgent().run()
    hosp   = result["hospitals"]
    ed     = result["ed_measures"]
    readm  = result["readmissions"]
    sat    = result["satisfaction"]
    conn   = create_connection(result)
    source = result["source"]

    print(f"Source: {source.upper()}  |  {result['n_hospitals']} NY hospitals\n")
    print(f"Saving charts to {IMAGES}/\n")

    chart_ed_wait_distribution(ed)
    chart_readmission_by_ownership(hosp, readm)
    chart_satisfaction_dimensions(sat)
    chart_scorecard_scatter(conn)
    chart_data_quality_heatmap(hosp, ed, readm, sat)
    chart_star_rating_distribution(hosp, sat)

    conn.close()
    print(f"\nDone — 6 charts written.")


if __name__ == "__main__":
    main()
