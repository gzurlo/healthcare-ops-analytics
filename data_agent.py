"""
data_agent.py — Load, filter, and prepare CMS Hospital Compare data.

Source priority (checked in order at runtime):
  1. data/processed/*.parquet  — NY-filtered cache from a previous run
  2. data/raw/*.parquet        — Full US CMS data; filtered here to NY
  3. Synthetic fallback        — 200 realistic hospitals generated in-memory

All four output DataFrames use CMS column names and long format for measure
tables (one row per measure per facility).  analytics/pipeline.py (Day 2)
transforms these into wide, analysis-ready tables.

Usage (standalone):
    python data_agent.py

Returns via DataAgent.run():
    {
        "hospitals":    DataFrame  — 1 row per NY facility (wide, ~191 rows)
        "ed_measures":  DataFrame  — 1 row per measure per ED facility (long)
        "readmissions": DataFrame  — 1 row per readmission measure per facility (long)
        "satisfaction": DataFrame  — 1 row per HCAHPS measure per facility (long)
        "source":       str        — "processed" | "raw" | "synthetic"
        "n_hospitals":  int
        "duration_s":   float
    }
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd

from config import (
    TARGET_STATE,
    SYNTHETIC_N_HOSPITALS,
    SYNTHETIC_SEED,
    ED_MEASURE_IDS,
    READMISSION_MEASURE_IDS,
    HCAHPS_MEASURE_IDS,
    PROCESSED_HOSPITALS,
    PROCESSED_ED_MEASURES,
    PROCESSED_READMISSIONS,
    PROCESSED_SATISFACTION,
    RAW_HOSPITAL_GENERAL,
    RAW_TIMELY_CARE,
    RAW_READMISSIONS,
    RAW_HCAHPS,
    COMPARE_BETTER,
    COMPARE_SAME,
    COMPARE_WORSE,
    COMPARE_NA,
)

# ---------------------------------------------------------------------------
# Column subsets kept after loading from raw
# ---------------------------------------------------------------------------

_HOSPITAL_COLS: list[str] = [
    "facility_id", "facility_name", "citytown", "state", "zip_code",
    "hospital_type", "hospital_ownership", "emergency_services",
    "hospital_overall_rating",
    "count_of_readm_measures_better",
    "count_of_readm_measures_no_different",
    "count_of_readm_measures_worse",
    "count_of_mort_measures_better",
    "count_of_mort_measures_worse",
    "count_of_safety_measures_better",
    "count_of_safety_measures_worse",
]

_ED_COLS: list[str] = [
    "facility_id", "facility_name", "state",
    "_condition", "measure_id", "measure_name",
    "score", "start_date", "end_date",
]

_READM_COLS: list[str] = [
    "facility_id", "facility_name", "state",
    "measure_id", "measure_name",
    "compared_to_national", "denominator",
    "score", "lower_estimate", "higher_estimate",
    "start_date", "end_date",
]

_HCAHPS_COLS: list[str] = [
    "facility_id", "facility_name", "state",
    "hcahps_measure_id", "hcahps_question",
    "patient_survey_star_rating",
    "hcahps_linear_mean_value",
    "number_of_completed_surveys",
    "survey_response_rate_percent",
    "start_date", "end_date",
]


class DataAgent:
    """Loads and prepares CMS Hospital Compare data for analytics.

    Parameters
    ----------
    force_refresh:
        Rebuild processed files even if they already exist in data/processed/.
    """

    def __init__(self, force_refresh: bool = False) -> None:
        self.force_refresh = force_refresh

    def run(self) -> dict:
        """Load data from the best available source and return four DataFrames.

        Returns
        -------
        dict with keys: hospitals, ed_measures, readmissions, satisfaction,
        source, n_hospitals, duration_s.
        """
        t0 = time.perf_counter()

        if not self.force_refresh and self._processed_exist():
            print("  [DataAgent] Source: processed  (data/processed/ — loading NY cache)")
            tables = self._load_processed()
            source = "processed"

        elif self._raw_exist():
            print("  [DataAgent] Source: raw  (data/raw/ — filtering to NY…)")
            tables = self._load_from_raw()
            self._save_processed(tables)
            source = "raw"

        else:
            print(
                "  [DataAgent] Source: synthetic  "
                "(run setup_data.py to use real CMS data)"
            )
            tables = self._synthetic_fallback()
            self._save_processed(tables)
            source = "synthetic"

        return {
            **tables,
            "source":     source,
            "n_hospitals": len(tables["hospitals"]),
            "duration_s":  round(time.perf_counter() - t0, 3),
        }

    # ------------------------------------------------------------------
    # Source availability checks
    # ------------------------------------------------------------------

    def _processed_exist(self) -> bool:
        return all(p.exists() for p in (
            PROCESSED_HOSPITALS,
            PROCESSED_ED_MEASURES,
            PROCESSED_READMISSIONS,
            PROCESSED_SATISFACTION,
        ))

    def _raw_exist(self) -> bool:
        return all(p.exists() for p in (
            RAW_HOSPITAL_GENERAL,
            RAW_TIMELY_CARE,
            RAW_READMISSIONS,
            RAW_HCAHPS,
        ))

    # ------------------------------------------------------------------
    # Load: processed
    # ------------------------------------------------------------------

    def _load_processed(self) -> dict:
        return {
            "hospitals":    pd.read_parquet(PROCESSED_HOSPITALS),
            "ed_measures":  pd.read_parquet(PROCESSED_ED_MEASURES),
            "readmissions": pd.read_parquet(PROCESSED_READMISSIONS),
            "satisfaction": pd.read_parquet(PROCESSED_SATISFACTION),
        }

    # ------------------------------------------------------------------
    # Load: raw → NY filter → basic column select
    # ------------------------------------------------------------------

    def _load_from_raw(self) -> dict:
        """Read raw US-wide parquets, filter to NY, select key columns.

        Output DataFrames are in the same format as the CMS source:
          - hospitals:    wide (one row per facility — CMS general info is already wide)
          - ed_measures:  long (one row per measure per facility)
          - readmissions: long (one row per measure per facility)
          - satisfaction: long (one row per measure per facility)

        analytics/pipeline.py (Day 2) pivots the long tables to wide.
        """

        # --- Hospital General Information ---
        raw_h = pd.read_parquet(RAW_HOSPITAL_GENERAL)
        hospitals = (
            raw_h[raw_h["state"] == TARGET_STATE]
            [_safe_cols(raw_h, _HOSPITAL_COLS)]
            .copy()
            .reset_index(drop=True)
        )
        hospitals["emergency_services"] = (
            hospitals["emergency_services"].astype(str).str.upper() == "YES"
        )
        hospitals["hospital_overall_rating"] = pd.to_numeric(
            hospitals["hospital_overall_rating"], errors="coerce"
        )

        # --- Timely & Effective Care — ED measures ---
        raw_tc = pd.read_parquet(RAW_TIMELY_CARE)
        ed_mask = (
            (raw_tc["state"] == TARGET_STATE)
            & (raw_tc["measure_id"].isin(ED_MEASURE_IDS))
        )
        ed_measures = (
            raw_tc[ed_mask]
            [_safe_cols(raw_tc, _ED_COLS)]
            .copy()
            .reset_index(drop=True)
        )

        # --- Unplanned Hospital Visits / Readmissions ---
        raw_rm = pd.read_parquet(RAW_READMISSIONS)
        rm_mask = (
            (raw_rm["state"] == TARGET_STATE)
            & (raw_rm["measure_id"].isin(READMISSION_MEASURE_IDS))
        )
        readmissions = (
            raw_rm[rm_mask]
            [_safe_cols(raw_rm, _READM_COLS)]
            .copy()
            .reset_index(drop=True)
        )

        # --- HCAHPS Patient Experience ---
        raw_hc = pd.read_parquet(RAW_HCAHPS)
        hc_mask = (
            (raw_hc["state"] == TARGET_STATE)
            & (raw_hc["hcahps_measure_id"].isin(HCAHPS_MEASURE_IDS))
        )
        satisfaction = (
            raw_hc[hc_mask]
            [_safe_cols(raw_hc, _HCAHPS_COLS)]
            .copy()
            .reset_index(drop=True)
        )

        return {
            "hospitals":    hospitals,
            "ed_measures":  ed_measures,
            "readmissions": readmissions,
            "satisfaction": satisfaction,
        }

    # ------------------------------------------------------------------
    # Persist processed tables
    # ------------------------------------------------------------------

    def _save_processed(self, tables: dict) -> None:
        """Save all four DataFrames to data/processed/ as parquet."""
        PROCESSED_HOSPITALS.parent.mkdir(parents=True, exist_ok=True)
        tables["hospitals"].to_parquet(PROCESSED_HOSPITALS,    index=False)
        tables["ed_measures"].to_parquet(PROCESSED_ED_MEASURES, index=False)
        tables["readmissions"].to_parquet(PROCESSED_READMISSIONS, index=False)
        tables["satisfaction"].to_parquet(PROCESSED_SATISFACTION, index=False)

    # ------------------------------------------------------------------
    # Synthetic fallback — generates realistic NY-like data in long format
    # ------------------------------------------------------------------

    def _synthetic_fallback(self) -> dict:
        """Generate 200 synthetic NY hospitals with realistic distributions.

        Produces the same four DataFrames in the same format as the raw path
        so all downstream code (analytics/pipeline.py, SQL queries, tests)
        works identically regardless of source.
        """
        rng = np.random.default_rng(SYNTHETIC_SEED)
        n   = SYNTHETIC_N_HOSPITALS
        fids = [f"SYN_{i:03d}" for i in range(1, n + 1)]

        # ── Hospitals (wide) ──────────────────────────────────────────
        h_types = rng.choice(
            ["Acute Care Hospitals", "Psychiatric",
             "Critical Access Hospitals", "Other"],
            size=n, p=[0.67, 0.15, 0.11, 0.07],
        )
        h_owners = rng.choice(
            [
                "Voluntary non-profit - Private",
                "Government - State",
                "Voluntary non-profit - Other",
                "Government - Local",
                "Proprietary",
            ],
            size=n, p=[0.64, 0.14, 0.10, 0.07, 0.05],
        )
        cities = rng.choice(
            ["New York", "Brooklyn", "Queens", "Bronx", "Staten Island",
             "Albany", "Buffalo", "Rochester", "Syracuse", "Yonkers"],
            size=n,
        )
        has_ed = rng.random(n) < 0.78   # ~78% have emergency services

        # CMS ratings: 29% Not Available in NY data
        is_rated   = rng.random(n) > 0.29
        rating_vals = rng.choice([1, 2, 3, 4, 5], size=n,
                                  p=[0.155, 0.338, 0.254, 0.113, 0.140])
        ratings = [float(v) if r else np.nan
                   for v, r in zip(rating_vals, is_rated)]

        hospitals = pd.DataFrame({
            "facility_id":        fids,
            "facility_name":      [
                f"Synthetic {c} Hospital {i:03d}"
                for i, c in enumerate(cities, 1)
            ],
            "citytown":           list(cities),
            "state":              TARGET_STATE,
            "zip_code":           [
                f"{int(rng.integers(10001, 14976)):05d}" for _ in range(n)
            ],
            "hospital_type":      list(h_types),
            "hospital_ownership": list(h_owners),
            "emergency_services": list(has_ed),
            "hospital_overall_rating": ratings,
            "count_of_readm_measures_better":      rng.integers(0, 4, n).tolist(),
            "count_of_readm_measures_no_different": rng.integers(0, 5, n).tolist(),
            "count_of_readm_measures_worse":       rng.integers(0, 3, n).tolist(),
            "count_of_mort_measures_better":       rng.integers(0, 4, n).tolist(),
            "count_of_mort_measures_worse":        rng.integers(0, 2, n).tolist(),
            "count_of_safety_measures_better":     rng.integers(0, 3, n).tolist(),
            "count_of_safety_measures_worse":      rng.integers(0, 2, n).tolist(),
        })

        # ── ED measures (long) ────────────────────────────────────────
        ed_fids = [fid for fid, has in zip(fids, has_ed) if has]
        ed_rows: list[dict] = []

        for fid in ed_fids:
            # OP_18b: median wait time in minutes (15% missing)
            if rng.random() < 0.15:
                score_18b = "Not Available"
            else:
                score_18b = str(int(np.clip(rng.normal(175.0, 55.0), 60, 400)))

            # OP_22: left without being seen % (20% missing)
            if rng.random() < 0.20:
                score_22 = "Not Available"
            else:
                score_22 = str(round(float(np.clip(rng.normal(2.5, 1.5), 0.1, 12.0)), 1))

            # EDV: volume category (always reported)
            score_edv = str(rng.choice(
                ["low", "medium", "high", "very high"],
                p=[0.15, 0.30, 0.35, 0.20],
            ))

            for mid, mname, score in [
                ("OP_18b", "Median time ED arrival to departure (discharged)", score_18b),
                ("OP_22",  "Left before being seen",                           score_22),
                ("EDV",    "Emergency department volume",                       score_edv),
            ]:
                ed_rows.append({
                    "facility_id":  fid,
                    "facility_name": f"Hospital {fid}",
                    "state":        TARGET_STATE,
                    "_condition":   "Emergency Department",
                    "measure_id":   mid,
                    "measure_name": mname,
                    "score":        score,
                    "start_date":   "01/01/2024",
                    "end_date":     "12/31/2024",
                })

        ed_measures = pd.DataFrame(ed_rows)

        # ── Readmissions (long) ───────────────────────────────────────
        _readm_defs: list[tuple[str, str, float, float]] = [
            ("READM_30_AMI",      "AMI 30-Day Readmission Rate",        15.0, 2.0),
            ("READM_30_HF",       "HF 30-Day Readmission Rate",         22.5, 2.8),
            ("READM_30_PN",       "Pneumonia 30-Day Readmission Rate",  17.0, 1.8),
            ("READM_30_COPD",     "COPD 30-Day Readmission Rate",       20.0, 2.5),
            ("Hybrid_HWR",        "Hospital-Wide All-Cause Readmission",15.5, 1.2),
            ("READM_30_HIP_KNEE", "Hip/Knee 30-Day Readmission Rate",    4.5, 0.8),
        ]
        _cmp_opts  = [COMPARE_BETTER, COMPARE_SAME, COMPARE_WORSE]
        _cmp_probs = [0.30, 0.55, 0.15]

        readm_rows: list[dict] = []
        for fid in fids:
            for mid, mname, mu, sigma in _readm_defs:
                if rng.random() < 0.25:   # 25% missing per condition
                    readm_rows.append({
                        "facility_id": fid, "facility_name": f"Hospital {fid}",
                        "state": TARGET_STATE,
                        "measure_id": mid, "measure_name": mname,
                        "compared_to_national": COMPARE_NA,
                        "denominator": "", "score": "Not Available",
                        "lower_estimate": "", "higher_estimate": "",
                        "start_date": "07/01/2021", "end_date": "06/30/2024",
                    })
                else:
                    val = float(np.clip(rng.normal(mu, sigma),
                                        mu - 3 * sigma, mu + 3 * sigma))
                    readm_rows.append({
                        "facility_id": fid, "facility_name": f"Hospital {fid}",
                        "state": TARGET_STATE,
                        "measure_id": mid, "measure_name": mname,
                        "compared_to_national": str(rng.choice(_cmp_opts, p=_cmp_probs)),
                        "denominator": str(int(rng.integers(50, 500))),
                        "score": str(round(val, 1)),
                        "lower_estimate": "", "higher_estimate": "",
                        "start_date": "07/01/2021", "end_date": "06/30/2024",
                    })

        readmissions = pd.DataFrame(readm_rows)

        # ── Satisfaction / HCAHPS (long) ──────────────────────────────
        _linear_defs: list[tuple[str, str, float, float]] = [
            ("H_COMP_1_LINEAR_SCORE",     "Nurse communication",          78.0, 8.0),
            ("H_COMP_2_LINEAR_SCORE",     "Doctor communication",         81.0, 7.0),
            ("H_COMP_5_LINEAR_SCORE",     "Medication communication",     67.0, 9.0),
            ("H_CLEAN_LINEAR_SCORE",      "Cleanliness",                  73.0, 9.0),
            ("H_QUIET_LINEAR_SCORE",      "Quietness at night",           62.0, 10.0),
            ("H_HSP_RATING_LINEAR_SCORE", "Overall hospital rating",      72.0, 10.0),
            ("H_RECMND_LINEAR_SCORE",     "Would recommend",              72.0, 10.0),
        ]

        sat_rows: list[dict] = []
        for fid in fids:
            if rng.random() < 0.10:   # 10% of hospitals: no satisfaction data
                continue

            n_surveys   = int(np.clip(rng.normal(300, 200), 100, 1500))
            resp_rate   = round(float(np.clip(rng.normal(25, 8), 10, 50)), 1)

            # H_STAR_RATING row (29% not available, matching real NY distribution)
            has_star = rng.random() > 0.29
            star_val = (
                str(int(rng.choice([1, 2, 3, 4, 5], p=[0.155, 0.338, 0.254, 0.113, 0.140])))
                if has_star else "Not Available"
            )
            sat_rows.append({
                "facility_id": fid, "facility_name": f"Hospital {fid}",
                "state": TARGET_STATE,
                "hcahps_measure_id":       "H_STAR_RATING",
                "hcahps_question":         "Summary star rating",
                "patient_survey_star_rating": star_val,
                "hcahps_linear_mean_value":   "Not Applicable",
                "number_of_completed_surveys": str(n_surveys),
                "survey_response_rate_percent": str(resp_rate),
                "start_date": "07/01/2024", "end_date": "06/30/2025",
            })

            # Linear score rows — one per HCAHPS dimension
            for mid, question, mu, sigma in _linear_defs:
                if rng.random() < 0.12:   # 12% missing per dimension
                    lval = "Not Available"
                else:
                    lval = str(round(float(np.clip(rng.normal(mu, sigma), 40.0, 100.0)), 1))
                sat_rows.append({
                    "facility_id": fid, "facility_name": f"Hospital {fid}",
                    "state": TARGET_STATE,
                    "hcahps_measure_id":       mid,
                    "hcahps_question":         question,
                    "patient_survey_star_rating": "Not Applicable",
                    "hcahps_linear_mean_value":   lval,
                    "number_of_completed_surveys": str(n_surveys),
                    "survey_response_rate_percent": str(resp_rate),
                    "start_date": "07/01/2024", "end_date": "06/30/2025",
                })

        satisfaction = pd.DataFrame(sat_rows)

        return {
            "hospitals":    hospitals,
            "ed_measures":  ed_measures,
            "readmissions": readmissions,
            "satisfaction": satisfaction,
        }


# ---------------------------------------------------------------------------
# Module-level helper
# ---------------------------------------------------------------------------

def _safe_cols(df: pd.DataFrame, cols: list[str]) -> list[str]:
    """Return only columns from ``cols`` that exist in ``df``."""
    return [c for c in cols if c in df.columns]


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _print_summary(result: dict) -> None:
    """Print a formatted summary of the loaded tables."""
    h   = result["hospitals"]
    ed  = result["ed_measures"]
    rm  = result["readmissions"]
    sat = result["satisfaction"]

    try:
        from rich.table import Table
        from rich.console import Console

        console = Console()
        tbl = Table(
            title=f"DataAgent — {result['source'].upper()}  "
                  f"({result['n_hospitals']} NY facilities  |  {result['duration_s']:.3f}s)",
            title_style="bold cyan",
        )
        tbl.add_column("Table",       style="cyan",  min_width=14)
        tbl.add_column("Rows",        justify="right")
        tbl.add_column("Facilities",  justify="right")
        tbl.add_column("Key info",    style="dim")

        tbl.add_row(
            "hospitals",
            f"{len(h):,}",
            f"{h['facility_id'].nunique():,}",
            f"{h['hospital_type'].nunique()} types · "
            f"{h['hospital_ownership'].nunique()} ownership categories",
        )
        tbl.add_row(
            "ed_measures",
            f"{len(ed):,}",
            f"{ed['facility_id'].nunique():,}",
            f"{ed['measure_id'].nunique()} measures "
            f"({', '.join(sorted(ed['measure_id'].unique()))})",
        )
        tbl.add_row(
            "readmissions",
            f"{len(rm):,}",
            f"{rm['facility_id'].nunique():,}",
            f"{rm['measure_id'].nunique()} condition measures",
        )
        tbl.add_row(
            "satisfaction",
            f"{len(sat):,}",
            f"{sat['facility_id'].nunique():,}",
            f"{sat['hcahps_measure_id'].nunique()} HCAHPS measures",
        )
        console.print()
        console.print(tbl)
        console.print()

    except ImportError:
        # Plain-text fallback when rich is not installed
        print(f"\n  Source: {result['source']}  |  {result['n_hospitals']} hospitals")
        print(f"  hospitals:    {len(h):,} rows")
        print(f"  ed_measures:  {len(ed):,} rows")
        print(f"  readmissions: {len(rm):,} rows")
        print(f"  satisfaction: {len(sat):,} rows\n")


def main() -> None:
    agent  = DataAgent()
    result = agent.run()
    _print_summary(result)


if __name__ == "__main__":
    main()
