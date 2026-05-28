"""
analytics/pipeline.py — ETL pipeline for CMS Hospital Compare data.

Transforms long-format CMS DataFrames (one row per measure per facility)
into wide, analysis-ready tables (one row per facility).

Public API
----------
transform_hospitals(df)    → standardized wide hospitals DataFrame
transform_ed_measures(df)  → wide ED measures DataFrame (op_18b_score, etc.)
transform_readmissions(df) → wide readmissions DataFrame with score + flag cols
transform_satisfaction(df) → wide satisfaction DataFrame with HCAHPS scores
run_pipeline(hospitals, ed_measures, readmissions, satisfaction) → dict
main()                     → standalone smoke test on synthetic data

Called by DataAgent.run() after loading raw or synthetic tables.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd

from config import (
    COMPARE_BETTER,
    COMPARE_SAME,
    COMPARE_WORSE,
    COMPARE_NA,
)

# ---------------------------------------------------------------------------
# Measure-ID → output column name maps
# ---------------------------------------------------------------------------

_ED_SCORE_COLS: dict[str, str] = {
    "OP_18b": "op_18b_score",   # numeric (minutes)
    "OP_22":  "op_22_score",    # numeric (%)
    "EDV":    "edv_category",   # categorical string
}

_READM_SCORE_COLS: dict[str, str] = {
    "READM_30_AMI":      "readm_30_ami",
    "READM_30_HF":       "readm_30_hf",
    "READM_30_PN":       "readm_30_pn",
    "READM_30_COPD":     "readm_30_copd",
    "Hybrid_HWR":        "hybrid_hwr",
    "READM_30_HIP_KNEE": "readm_30_hip_knee",
}

_HCAHPS_LINEAR_COLS: dict[str, str] = {
    "H_COMP_1_LINEAR_SCORE":     "nurse_comm_score",
    "H_COMP_2_LINEAR_SCORE":     "doctor_comm_score",
    "H_COMP_5_LINEAR_SCORE":     "med_comm_score",
    "H_CLEAN_LINEAR_SCORE":      "cleanliness_score",
    "H_QUIET_LINEAR_SCORE":      "quietness_score",
    "H_HSP_RATING_LINEAR_SCORE": "overall_rating_score",
    "H_RECMND_LINEAR_SCORE":     "recommend_score",
}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _coerce_numeric(series: pd.Series) -> pd.Series:
    """Convert CMS string scores to float, mapping non-numeric values to NaN.

    Handles: "Not Available", "Not Applicable", empty strings, and
    actual numeric strings like "22.5" or "185".  Native float/int values
    pass through unchanged.
    """
    return pd.to_numeric(series, errors="coerce")


def _normalize_flag(series: pd.Series) -> pd.Series:
    """Map CMS national comparison strings to short codes.

    Mapping
    -------
    "Better than the National Average"       → "better"
    "No Different Than the National Average" → "same"
    "Worse than the National Average"        → "worse"
    anything else (including NaN, "Not Available")  → "na"
    """
    mapping: dict[str, str] = {
        COMPARE_BETTER: "better",
        COMPARE_SAME:   "same",
        COMPARE_WORSE:  "worse",
        COMPARE_NA:     "na",
    }
    return series.map(mapping).fillna("na")


def _validate_columns(
    df: pd.DataFrame,
    required: list[str],
    context: str = "",
) -> None:
    """Raise ValueError if any required column is absent from *df*.

    Parameters
    ----------
    df:       DataFrame to inspect.
    required: Column names that must be present.
    context:  Label shown in the error (e.g. "transform_hospitals").
    """
    missing = [c for c in required if c not in df.columns]
    if missing:
        label = f"[{context}] " if context else ""
        raise ValueError(
            f"{label}Missing required column(s): {missing}. "
            f"Available: {sorted(df.columns.tolist())}"
        )


# ---------------------------------------------------------------------------
# Transform 1 — Hospital General Information  (already wide in CMS source)
# ---------------------------------------------------------------------------

def transform_hospitals(df: pd.DataFrame) -> pd.DataFrame:
    """Standardize CMS Hospital General Information DataFrame.

    The CMS general info table is already wide (one row per facility).
    This function normalises column types so downstream code can rely on
    consistent dtypes regardless of whether data came from raw CMS strings
    or the synthetic fallback.

    Type conversions applied
    ------------------------
    - emergency_services:      "Yes"/"No" strings OR bool → Python bool
    - hospital_overall_rating: "1"–"5" / "Not Available" / float → float
                                (NaN when not available)
    - count_of_* columns:      string or numeric → int  (NaN filled with 0)

    Parameters
    ----------
    df : CMS-format hospitals DataFrame (wide, one row per facility).

    Returns
    -------
    Cleaned hospitals DataFrame with standardised dtypes.
    """
    _validate_columns(
        df,
        ["facility_id", "emergency_services", "hospital_overall_rating"],
        "transform_hospitals",
    )

    out = df.copy()

    # emergency_services: handle "Yes"/"No" strings or native bool
    col = out["emergency_services"]
    if col.dtype == object:
        out["emergency_services"] = (
            col.astype(str).str.strip().str.upper() == "YES"
        )
    else:
        out["emergency_services"] = col.astype(bool)

    # hospital_overall_rating: coerce "3" / "Not Available" / float → float
    out["hospital_overall_rating"] = _coerce_numeric(
        out["hospital_overall_rating"].astype(str)
    )

    # count_of_* columns: coerce to int, fill missing with 0
    count_cols = [c for c in out.columns if c.startswith("count_of_")]
    for c in count_cols:
        out[c] = _coerce_numeric(out[c]).fillna(0).astype(int)

    return out.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Transform 2 — ED Measures  (long → wide)
# ---------------------------------------------------------------------------

def transform_ed_measures(df: pd.DataFrame) -> pd.DataFrame:
    """Pivot long-format ED measures to one wide row per facility.

    Input long-format columns (CMS Timely & Effective Care, ED condition):
        facility_id, measure_id, score, start_date, end_date

    Output wide-format columns:
        facility_id
        op_18b_score  (float  — median ED arrival→departure, minutes)
        op_22_score   (float  — % left without being seen)
        edv_category  (str    — "low"/"medium"/"high"/"very high"/None)
        ed_data_start (str    — first reporting start date for facility)
        ed_data_end   (str    — last  reporting end   date for facility)

    Parameters
    ----------
    df : Long-format ED measures DataFrame.

    Returns
    -------
    Wide-format ED measures DataFrame (one row per facility).
    """
    if df.empty:
        return pd.DataFrame(
            columns=["facility_id", "op_18b_score", "op_22_score",
                     "edv_category", "ed_data_start", "ed_data_end"]
        )

    _validate_columns(df, ["facility_id", "measure_id", "score"], "transform_ed_measures")

    # Pivot score by measure_id
    wide = (
        df.pivot_table(
            index="facility_id",
            columns="measure_id",
            values="score",
            aggfunc="first",
        )
        .reset_index()
    )
    wide.columns.name = None

    # Rename measure columns to friendly names (only present cols)
    rename_map = {k: v for k, v in _ED_SCORE_COLS.items() if k in wide.columns}
    wide = wide.rename(columns=rename_map)

    # Coerce numeric scores
    for col in ("op_18b_score", "op_22_score"):
        if col in wide.columns:
            wide[col] = _coerce_numeric(wide[col])

    # edv_category: lowercase string; "not available"/"nan" → None
    if "edv_category" in wide.columns:
        wide["edv_category"] = (
            wide["edv_category"]
            .astype(str)
            .str.strip()
            .str.lower()
            .replace({"not available": None, "nan": None, "none": None, "": None})
        )

    # Date range: take first start / end per facility
    if "start_date" in df.columns and "end_date" in df.columns:
        dates = df.groupby("facility_id", as_index=False).agg(
            ed_data_start=("start_date", "first"),
            ed_data_end=("end_date", "first"),
        )
        wide = wide.merge(dates, on="facility_id", how="left")

    # Ensure all expected output columns exist
    for col in ("op_18b_score", "op_22_score"):
        if col not in wide.columns:
            wide[col] = np.nan
    for col in ("edv_category", "ed_data_start", "ed_data_end"):
        if col not in wide.columns:
            wide[col] = None

    out_cols = ["facility_id", "op_18b_score", "op_22_score",
                "edv_category", "ed_data_start", "ed_data_end"]
    return wide[[c for c in out_cols if c in wide.columns]].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Transform 3 — Readmissions  (long → wide)
# ---------------------------------------------------------------------------

def transform_readmissions(df: pd.DataFrame) -> pd.DataFrame:
    """Pivot long-format readmission data to one wide row per facility.

    Input long-format columns (CMS Unplanned Hospital Visits):
        facility_id, measure_id, score, compared_to_national

    Output wide-format columns:
        facility_id
        readm_30_ami, readm_30_hf, readm_30_pn, readm_30_copd,
        hybrid_hwr, readm_30_hip_knee              (float, NaN if unavailable)
        readm_30_ami_flag, readm_30_hf_flag, …    ("better"/"same"/"worse"/"na")
        n_conditions_worse   (int — # conditions worse than national avg)
        n_conditions_better  (int — # conditions better than national avg)

    Parameters
    ----------
    df : Long-format readmissions DataFrame.

    Returns
    -------
    Wide-format readmissions DataFrame (one row per facility).
    """
    _all_cols = (
        ["facility_id"]
        + list(_READM_SCORE_COLS.values())
        + [f"{v}_flag" for v in _READM_SCORE_COLS.values()]
        + ["n_conditions_worse", "n_conditions_better"]
    )
    if df.empty:
        return pd.DataFrame(columns=_all_cols)

    _validate_columns(
        df,
        ["facility_id", "measure_id", "score", "compared_to_national"],
        "transform_readmissions",
    )

    # Pivot scores
    scores = (
        df.pivot_table(
            index="facility_id",
            columns="measure_id",
            values="score",
            aggfunc="first",
        )
        .reset_index()
    )
    scores.columns.name = None
    scores = scores.rename(
        columns={k: v for k, v in _READM_SCORE_COLS.items() if k in scores.columns}
    )
    for col in _READM_SCORE_COLS.values():
        if col in scores.columns:
            scores[col] = _coerce_numeric(scores[col])

    # Pivot comparison flags
    flags = (
        df.pivot_table(
            index="facility_id",
            columns="measure_id",
            values="compared_to_national",
            aggfunc="first",
        )
        .reset_index()
    )
    flags.columns.name = None
    flags = flags.rename(
        columns={k: f"{v}_flag" for k, v in _READM_SCORE_COLS.items()
                 if k in flags.columns}
    )
    for col in [f"{v}_flag" for v in _READM_SCORE_COLS.values()]:
        if col in flags.columns:
            flags[col] = _normalize_flag(flags[col])

    # Merge scores + flags
    wide = scores.merge(flags, on="facility_id", how="outer")

    # Derived condition counts
    flag_cols = [f"{v}_flag" for v in _READM_SCORE_COLS.values()
                 if f"{v}_flag" in wide.columns]
    wide["n_conditions_worse"]  = wide[flag_cols].eq("worse").sum(axis=1).astype(int)
    wide["n_conditions_better"] = wide[flag_cols].eq("better").sum(axis=1).astype(int)

    # Ordered output
    score_cols = [v for v in _READM_SCORE_COLS.values() if v in wide.columns]
    flag_cols_ord = [f"{v}_flag" for v in _READM_SCORE_COLS.values()
                     if f"{v}_flag" in wide.columns]
    out_cols = (["facility_id"] + score_cols + flag_cols_ord +
                ["n_conditions_worse", "n_conditions_better"])
    return wide[[c for c in out_cols if c in wide.columns]].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Transform 4 — Satisfaction / HCAHPS  (long → wide)
# ---------------------------------------------------------------------------

def transform_satisfaction(df: pd.DataFrame) -> pd.DataFrame:
    """Pivot long-format HCAHPS data to one wide row per facility.

    Input long-format columns (CMS HCAHPS Patient Experience):
        facility_id, hcahps_measure_id, patient_survey_star_rating,
        hcahps_linear_mean_value, number_of_completed_surveys,
        survey_response_rate_percent

    Output wide-format columns:
        facility_id
        h_star_rating         (float  1–5, NaN if unavailable)
        nurse_comm_score      (float  0–100)
        doctor_comm_score     (float  0–100)
        med_comm_score        (float  0–100)
        cleanliness_score     (float  0–100)
        quietness_score       (float  0–100)
        overall_rating_score  (float  0–100)
        recommend_score       (float  0–100)
        n_completed_surveys   (int)
        survey_response_rate  (float  %)

    Parameters
    ----------
    df : Long-format HCAHPS DataFrame.

    Returns
    -------
    Wide-format satisfaction DataFrame (one row per facility).
    """
    _all_cols = (
        ["facility_id", "h_star_rating"]
        + list(_HCAHPS_LINEAR_COLS.values())
        + ["n_completed_surveys", "survey_response_rate"]
    )
    if df.empty:
        return pd.DataFrame(columns=_all_cols)

    _validate_columns(
        df,
        ["facility_id", "hcahps_measure_id",
         "patient_survey_star_rating", "hcahps_linear_mean_value"],
        "transform_satisfaction",
    )

    # ── Star rating  (H_STAR_RATING rows → patient_survey_star_rating) ──
    star_rows = df[df["hcahps_measure_id"] == "H_STAR_RATING"]
    if not star_rows.empty:
        star = (
            star_rows.groupby("facility_id", as_index=False)
            ["patient_survey_star_rating"].first()
            .rename(columns={"patient_survey_star_rating": "h_star_rating"})
        )
        star["h_star_rating"] = _coerce_numeric(star["h_star_rating"])
    else:
        star = pd.DataFrame(columns=["facility_id", "h_star_rating"])

    # ── Linear scores ─────────────────────────────────────────────────────
    linear_rows = df[df["hcahps_measure_id"].isin(_HCAHPS_LINEAR_COLS)]
    if not linear_rows.empty:
        linear_wide = (
            linear_rows.pivot_table(
                index="facility_id",
                columns="hcahps_measure_id",
                values="hcahps_linear_mean_value",
                aggfunc="first",
            )
            .reset_index()
        )
        linear_wide.columns.name = None
        linear_wide = linear_wide.rename(
            columns={k: v for k, v in _HCAHPS_LINEAR_COLS.items()
                     if k in linear_wide.columns}
        )
        for col in _HCAHPS_LINEAR_COLS.values():
            if col in linear_wide.columns:
                linear_wide[col] = _coerce_numeric(linear_wide[col])
    else:
        linear_wide = pd.DataFrame(
            columns=["facility_id"] + list(_HCAHPS_LINEAR_COLS.values())
        )

    # ── Survey metadata ───────────────────────────────────────────────────
    meta_src_cols = {
        "number_of_completed_surveys": "n_completed_surveys",
        "survey_response_rate_percent": "survey_response_rate",
    }
    present_meta = {k: v for k, v in meta_src_cols.items() if k in df.columns}
    if present_meta:
        agg_kwargs = {dst: (src, "first") for src, dst in present_meta.items()}
        meta = df.groupby("facility_id", as_index=False).agg(**agg_kwargs)
        if "n_completed_surveys" in meta.columns:
            meta["n_completed_surveys"] = (
                _coerce_numeric(meta["n_completed_surveys"]).fillna(0).astype(int)
            )
        if "survey_response_rate" in meta.columns:
            meta["survey_response_rate"] = _coerce_numeric(meta["survey_response_rate"])
    else:
        meta = pd.DataFrame(
            columns=["facility_id", "n_completed_surveys", "survey_response_rate"]
        )

    # ── Merge all parts ───────────────────────────────────────────────────
    wide = star.merge(linear_wide, on="facility_id", how="outer")
    wide = wide.merge(meta, on="facility_id", how="left")

    # Ordered output
    linear_cols = [v for v in _HCAHPS_LINEAR_COLS.values() if v in wide.columns]
    out_cols = (
        ["facility_id", "h_star_rating"]
        + linear_cols
        + ["n_completed_surveys", "survey_response_rate"]
    )
    return wide[[c for c in out_cols if c in wide.columns]].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------

def run_pipeline(
    hospitals: pd.DataFrame,
    ed_measures: pd.DataFrame,
    readmissions: pd.DataFrame,
    satisfaction: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    """Run all four ETL transforms and return wide-format tables.

    Parameters
    ----------
    hospitals:    CMS Hospital General Information (wide, one row per facility)
    ed_measures:  CMS Timely & Effective Care (long, ED measures subset)
    readmissions: CMS Unplanned Hospital Visits (long, readmission measures subset)
    satisfaction: CMS HCAHPS Patient Experience (long, HCAHPS measures subset)

    Returns
    -------
    dict with keys: hospitals, ed_measures, readmissions, satisfaction
    All DataFrames are in wide format — one row per facility.
    """
    return {
        "hospitals":    transform_hospitals(hospitals),
        "ed_measures":  transform_ed_measures(ed_measures),
        "readmissions": transform_readmissions(readmissions),
        "satisfaction": transform_satisfaction(satisfaction),
    }


# ---------------------------------------------------------------------------
# Standalone smoke test
# ---------------------------------------------------------------------------

def main() -> None:
    """Run the full pipeline on synthetic data and print column summaries."""
    import importlib
    import sys
    from pathlib import Path

    _root = Path(__file__).resolve().parent.parent
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

    # Import DataAgent after ensuring path is set
    da_mod = importlib.import_module("data_agent")
    DataAgent = da_mod.DataAgent

    print("Pipeline smoke test — synthetic data\n")
    result = DataAgent().run()

    for name in ("hospitals", "ed_measures", "readmissions", "satisfaction"):
        df = result[name]
        cols_preview = ", ".join(df.columns[:8].tolist())
        suffix = "…" if df.shape[1] > 8 else ""
        print(f"  {name}: {len(df):,} rows × {df.shape[1]} cols")
        print(f"    {cols_preview}{suffix}")

    print(
        f"\n  Source: {result['source']}  |  "
        f"{result['n_hospitals']} hospitals  |  "
        f"{result['duration_s']:.3f}s"
    )


if __name__ == "__main__":
    main()
