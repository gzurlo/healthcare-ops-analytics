"""
analytics/sql_queries.py — Analytical SQL queries for NY Hospital Compare data.

Six query functions covering ED throughput, readmission performance, patient
satisfaction, composite hospital scoring, data completeness, and
high-priority improvement flags.

Each function accepts a ``sqlite3.Connection`` created by
``create_connection()`` and returns a pandas DataFrame.

Public API
----------
create_connection(tables)         → sqlite3.Connection (in-memory, 4 tables)
ed_throughput(conn)               → wait-time ranking with peer-group rank
readmission_summary(conn)         → HWR quartiles + condition burden labels
satisfaction_by_ownership(conn)   → HCAHPS scores grouped by ownership type
hospital_scorecard(conn, n=20)    → composite-ranked top-n hospitals
data_completeness(conn)           → per-facility table presence audit
dual_failure_flag(conn)           → hospitals failing readmissions AND sat.

Usage
-----
    python -m analytics.sql_queries          # smoke test on synthetic data

    from data_agent import DataAgent
    from analytics.sql_queries import create_connection, ed_throughput
    conn = create_connection(DataAgent().run())
    df   = ed_throughput(conn)
    conn.close()
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pandas as pd


# ---------------------------------------------------------------------------
# Connection factory
# ---------------------------------------------------------------------------

def create_connection(tables: dict) -> sqlite3.Connection:
    """Create an in-memory SQLite connection with four hospital data tables.

    Loads the four wide-format DataFrames returned by ``DataAgent.run()``
    into an in-memory SQLite database.  The database exists only for the
    lifetime of the connection object; no files are written to disk.

    Parameters
    ----------
    tables : dict
        Dict containing at minimum the keys ``'hospitals'``,
        ``'ed_measures'``, ``'readmissions'``, and ``'satisfaction'``.
        Typically the dict returned by ``DataAgent().run()``.

    Returns
    -------
    sqlite3.Connection
        In-memory connection with four tables populated and ready to query.
        Caller is responsible for calling ``conn.close()`` when done.

    Example
    -------
    >>> from data_agent import DataAgent
    >>> from analytics.sql_queries import create_connection, ed_throughput
    >>> conn = create_connection(DataAgent().run())
    >>> df = ed_throughput(conn)
    >>> conn.close()
    """
    conn = sqlite3.connect(":memory:")
    for name in ("hospitals", "ed_measures", "readmissions", "satisfaction"):
        tables[name].to_sql(name, conn, if_exists="replace", index=False)
    return conn


# ---------------------------------------------------------------------------
# Query 1 — ED Throughput
# ---------------------------------------------------------------------------

_ED_THROUGHPUT_SQL = """
WITH ed_ranked AS (
    SELECT
        h.facility_id,
        h.facility_name,
        h.hospital_type,
        h.hospital_ownership,
        h.citytown,
        e.edv_category,
        e.op_18b_score,
        e.op_22_score,
        -- Statewide quartile: Q4 = slowest 25 % of EDs
        NTILE(4) OVER (ORDER BY e.op_18b_score)              AS wait_quartile,
        -- Peer-group rank: rank within each volume category
        RANK()   OVER (
            PARTITION BY e.edv_category
            ORDER BY e.op_18b_score DESC
        )                                                      AS rank_in_vol_group
    FROM hospitals   h
    JOIN ed_measures e ON h.facility_id = e.facility_id
    WHERE e.op_18b_score IS NOT NULL
)
SELECT
    facility_name,
    hospital_type,
    hospital_ownership,
    citytown,
    edv_category,
    ROUND(op_18b_score, 1)  AS op_18b_score,
    ROUND(op_22_score,  1)  AS op_22_score,
    wait_quartile,
    rank_in_vol_group,
    CASE
        WHEN op_18b_score <  150 THEN 'fast'
        WHEN op_18b_score <= 250 THEN 'average'
        ELSE                          'slow'
    END                         AS wait_time_band
FROM ed_ranked
ORDER BY op_18b_score DESC
"""


def ed_throughput(conn: sqlite3.Connection) -> pd.DataFrame:
    """Rank ED facilities by wait time, with peer-group rank by volume category.

    Business question
    -----------------
    Which NY emergency departments have the longest median wait times, and
    how does each hospital rank within its volume peer group (low / medium /
    high / very high)?  High-volume EDs are expected to be slower — ranking
    within peer groups exposes performance that volume alone doesn't explain.

    SQL techniques
    --------------
    - INNER JOIN hospitals ↔ ed_measures (only facilities with ED data)
    - NTILE(4) OVER (ORDER BY op_18b_score) — statewide wait-time quartile
    - RANK() OVER (PARTITION BY edv_category ORDER BY op_18b_score DESC)
      — rank within volume peer group, 1 = slowest in that category
    - CASE WHEN threshold bands: fast (<150 min) / average / slow (>250 min)

    Returns
    -------
    DataFrame sorted by op_18b_score DESC (slowest hospitals first).
    Columns: facility_name, hospital_type, hospital_ownership, citytown,
             edv_category, op_18b_score, op_22_score, wait_quartile,
             rank_in_vol_group, wait_time_band
    """
    return pd.read_sql_query(_ED_THROUGHPUT_SQL, conn)


# ---------------------------------------------------------------------------
# Query 2 — Readmission Summary
# ---------------------------------------------------------------------------

_READMISSION_SUMMARY_SQL = """
WITH readm_ranked AS (
    SELECT
        h.facility_id,
        h.facility_name,
        h.hospital_type,
        h.hospital_ownership,
        h.citytown,
        r.hybrid_hwr,
        r.readm_30_hf,
        r.readm_30_ami,
        r.readm_30_pn,
        r.readm_30_copd,
        r.readm_30_hip_knee,
        r.n_conditions_worse,
        r.n_conditions_better,
        -- Q4 = highest (worst) 25 % of hospital-wide readmission rates
        NTILE(4) OVER (ORDER BY r.hybrid_hwr ASC NULLS LAST) AS hwr_quartile
    FROM hospitals   h
    JOIN readmissions r ON h.facility_id = r.facility_id
    WHERE r.hybrid_hwr IS NOT NULL
)
SELECT
    facility_name,
    hospital_type,
    hospital_ownership,
    citytown,
    ROUND(hybrid_hwr,       2) AS hybrid_hwr,
    ROUND(readm_30_hf,      2) AS readm_30_hf,
    ROUND(readm_30_ami,     2) AS readm_30_ami,
    ROUND(readm_30_pn,      2) AS readm_30_pn,
    ROUND(readm_30_copd,    2) AS readm_30_copd,
    ROUND(readm_30_hip_knee,2) AS readm_30_hip_knee,
    n_conditions_worse,
    n_conditions_better,
    hwr_quartile,
    CASE
        WHEN n_conditions_worse >= 3 THEN 'high_burden'
        WHEN n_conditions_worse >= 1 THEN 'moderate_burden'
        ELSE                               'low_burden'
    END AS readmission_burden
FROM readm_ranked
ORDER BY hybrid_hwr DESC
"""


def readmission_summary(conn: sqlite3.Connection) -> pd.DataFrame:
    """Summarise hospital-wide readmission rates and condition-level burden.

    Business question
    -----------------
    Which NY hospitals carry the heaviest 30-day readmission burden across
    the six tracked conditions (HF, AMI, pneumonia, COPD, hip/knee, HWR)?
    Quartile 4 = highest 25 % of hospital-wide readmission rates — worst
    performers for state regulators to prioritise.

    SQL techniques
    --------------
    - INNER JOIN hospitals ↔ readmissions
    - NTILE(4) OVER (ORDER BY hybrid_hwr ASC) — quartile 4 = worst
    - CASE WHEN on n_conditions_worse (pipeline-derived column):
        ≥ 3 → high_burden, ≥ 1 → moderate_burden, 0 → low_burden

    Returns
    -------
    DataFrame sorted by hybrid_hwr DESC (highest readmission rate first).
    Columns: facility_name, hospital_type, hospital_ownership, citytown,
             hybrid_hwr, readm_30_hf, readm_30_ami, readm_30_pn,
             readm_30_copd, readm_30_hip_knee, n_conditions_worse,
             n_conditions_better, hwr_quartile, readmission_burden
    """
    return pd.read_sql_query(_READMISSION_SUMMARY_SQL, conn)


# ---------------------------------------------------------------------------
# Query 3 — Satisfaction by Ownership
# ---------------------------------------------------------------------------

_SATISFACTION_BY_OWNERSHIP_SQL = """
SELECT
    h.hospital_ownership,
    COUNT(*)                               AS n_hospitals,
    ROUND(AVG(s.h_star_rating),         2) AS avg_star_rating,
    ROUND(AVG(s.nurse_comm_score),      1) AS avg_nurse_comm,
    ROUND(AVG(s.doctor_comm_score),     1) AS avg_doctor_comm,
    ROUND(AVG(s.med_comm_score),        1) AS avg_med_comm,
    ROUND(AVG(s.cleanliness_score),     1) AS avg_cleanliness,
    ROUND(AVG(s.quietness_score),       1) AS avg_quietness,
    ROUND(AVG(s.overall_rating_score),  1) AS avg_overall_rating,
    ROUND(AVG(s.recommend_score),       1) AS avg_recommend,
    ROUND(AVG(s.n_completed_surveys),   0) AS avg_n_surveys,
    ROUND(AVG(s.survey_response_rate),  1) AS avg_response_rate
FROM hospitals   h
JOIN satisfaction s ON h.facility_id = s.facility_id
WHERE s.h_star_rating IS NOT NULL
GROUP BY h.hospital_ownership
ORDER BY avg_star_rating DESC
"""


def satisfaction_by_ownership(conn: sqlite3.Connection) -> pd.DataFrame:
    """Aggregate patient satisfaction scores by hospital ownership type.

    Business question
    -----------------
    Do voluntary non-profit, government, and proprietary hospitals deliver
    systematically different patient experiences?  Which ownership model
    leads on nurse/doctor communication, cleanliness, and likelihood to
    recommend — and by how much?

    SQL techniques
    --------------
    - INNER JOIN hospitals ↔ satisfaction (excludes facilities missing star rating)
    - GROUP BY hospital_ownership with AVG across all seven HCAHPS linear
      scores plus star rating and survey metadata
    - ORDER BY avg_star_rating DESC to surface top-performing ownership types

    Returns
    -------
    DataFrame sorted by avg_star_rating DESC (best-rated ownership first).
    Columns: hospital_ownership, n_hospitals, avg_star_rating,
             avg_nurse_comm, avg_doctor_comm, avg_med_comm, avg_cleanliness,
             avg_quietness, avg_overall_rating, avg_recommend,
             avg_n_surveys, avg_response_rate
    """
    return pd.read_sql_query(_SATISFACTION_BY_OWNERSHIP_SQL, conn)


# ---------------------------------------------------------------------------
# Query 4 — Hospital Scorecard  (parameterized LIMIT)
# ---------------------------------------------------------------------------

_HOSPITAL_SCORECARD_SQL = """
WITH base AS (
    SELECT
        h.facility_id,
        h.facility_name,
        h.hospital_type,
        h.hospital_ownership,
        h.citytown,
        h.hospital_overall_rating,
        -- Satisfaction component: star rating scaled to 0–100 (5 stars = 100)
        s.h_star_rating * 20.0                           AS sat_component,
        -- Readmission component: start at 100, deduct 10 per worse-than-avg
        -- condition; floor at 0 so poor performers don't go negative
        CASE
            WHEN r.n_conditions_worse IS NULL THEN NULL
            ELSE MAX(0.0, 100.0 - r.n_conditions_worse * 10.0)
        END                                               AS readm_component,
        -- ED efficiency component: inverted wait-time band (NULL if no ED)
        CASE
            WHEN e.op_18b_score IS NULL THEN NULL
            WHEN e.op_18b_score <= 120  THEN 100.0
            WHEN e.op_18b_score <= 200  THEN  75.0
            WHEN e.op_18b_score <= 280  THEN  50.0
            ELSE                               25.0
        END                                               AS ed_component
    FROM hospitals    h
    LEFT JOIN satisfaction  s ON h.facility_id = s.facility_id
    LEFT JOIN readmissions  r ON h.facility_id = r.facility_id
    LEFT JOIN ed_measures   e ON h.facility_id = e.facility_id
    WHERE s.h_star_rating    IS NOT NULL
      AND r.n_conditions_worse IS NOT NULL
),
scored AS (
    SELECT
        facility_id,
        facility_name,
        hospital_type,
        hospital_ownership,
        citytown,
        hospital_overall_rating,
        sat_component,
        readm_component,
        ed_component,
        -- Weighted composite: sat 40 %, readm 40 %, ed 20 % when available;
        -- ED weight redistributed equally to sat/readm when no ED data.
        ROUND(
            CASE
                WHEN ed_component IS NOT NULL
                THEN sat_component   * 0.40
                   + readm_component * 0.40
                   + ed_component    * 0.20
                ELSE sat_component   * 0.50
                   + readm_component * 0.50
            END,
        1) AS composite_score,
        RANK() OVER (
            ORDER BY
                CASE
                    WHEN ed_component IS NOT NULL
                    THEN sat_component   * 0.40
                       + readm_component * 0.40
                       + ed_component    * 0.20
                    ELSE sat_component   * 0.50
                       + readm_component * 0.50
                END DESC
        ) AS overall_rank
    FROM base
)
SELECT
    overall_rank,
    facility_name,
    hospital_type,
    hospital_ownership,
    citytown,
    composite_score,
    ROUND(sat_component,   1) AS sat_component,
    ROUND(readm_component, 1) AS readm_component,
    ed_component,
    hospital_overall_rating
FROM scored
ORDER BY overall_rank
LIMIT ?
"""


def hospital_scorecard(conn: sqlite3.Connection, n: int = 20) -> pd.DataFrame:
    """Rank hospitals by a composite score across satisfaction, readmissions, and ED.

    Business question
    -----------------
    Which NY hospitals perform best across all three operational dimensions?
    The composite score (0–100) rewards low readmission rates, high patient
    satisfaction, and fast ED throughput, making it a single-number proxy
    for overall operational excellence.

    Score components
    ----------------
    - sat_component   : h_star_rating × 20          (5 stars = 100 pts)
    - readm_component : 100 − (n_conditions_worse × 10), floor at 0
    - ed_component    : 100 / 75 / 50 / 25 pts for ≤120 / ≤200 / ≤280 / >280 min
    Weights: sat 40 %, readm 40 %, ed 20 % (ed weight split to sat/readm if absent)

    SQL techniques
    --------------
    - LEFT JOIN across all four tables — hospitals always included
    - Two-level CTE: ``base`` computes raw components, ``scored`` applies
      weighted formula and RANK() window function
    - RANK() OVER (ORDER BY composite DESC) — ties receive equal rank
    - Parameterized LIMIT via ``params=(int(n),)`` — no f-strings

    Parameters
    ----------
    conn : sqlite3.Connection
    n    : int, default 20 — number of top-ranked hospitals to return

    Returns
    -------
    DataFrame of the top-n hospitals sorted by overall_rank ASC.
    Columns: overall_rank, facility_name, hospital_type, hospital_ownership,
             citytown, composite_score, sat_component, readm_component,
             ed_component, hospital_overall_rating
    """
    return pd.read_sql_query(_HOSPITAL_SCORECARD_SQL, conn, params=(int(n),))


# ---------------------------------------------------------------------------
# Query 5 — Data Completeness
# ---------------------------------------------------------------------------

_DATA_COMPLETENESS_SQL = """
WITH presence AS (
    SELECT
        h.facility_id,
        h.facility_name,
        h.hospital_type,
        h.hospital_ownership,
        h.emergency_services,
        -- Table-level presence flags (1/0)
        CASE WHEN e.facility_id   IS NOT NULL THEN 1 ELSE 0 END AS has_ed,
        CASE WHEN r.facility_id   IS NOT NULL THEN 1 ELSE 0 END AS has_readmissions,
        CASE WHEN s.facility_id   IS NOT NULL THEN 1 ELSE 0 END AS has_satisfaction,
        -- Key-metric presence flags (1/0) — finer-grained than table presence
        CASE WHEN e.op_18b_score  IS NOT NULL THEN 1 ELSE 0 END AS has_ed_wait_time,
        CASE WHEN r.hybrid_hwr    IS NOT NULL THEN 1 ELSE 0 END AS has_hwr,
        CASE WHEN s.h_star_rating IS NOT NULL THEN 1 ELSE 0 END AS has_star_rating
    FROM hospitals    h
    LEFT JOIN ed_measures  e ON h.facility_id = e.facility_id
    LEFT JOIN readmissions r ON h.facility_id = r.facility_id
    LEFT JOIN satisfaction s ON h.facility_id = s.facility_id
)
SELECT
    facility_name,
    hospital_type,
    hospital_ownership,
    emergency_services,
    has_ed,
    has_readmissions,
    has_satisfaction,
    has_ed_wait_time,
    has_hwr,
    has_star_rating,
    (has_ed + has_readmissions + has_satisfaction)   AS tables_present,
    CASE
        WHEN (has_ed + has_readmissions + has_satisfaction) = 3 THEN 'complete'
        WHEN (has_ed + has_readmissions + has_satisfaction) = 2 THEN 'partial'
        ELSE                                                          'minimal'
    END AS completeness_band
FROM presence
ORDER BY tables_present DESC, facility_name
"""


def data_completeness(conn: sqlite3.Connection) -> pd.DataFrame:
    """Audit data availability across all four tables for every hospital.

    Business question
    -----------------
    How complete is CMS reporting coverage across NY hospitals?  Which
    facilities appear in all three measure tables (complete), which are
    missing one source (partial), and which have only the general info
    record (minimal)?  Completeness affects which analyses each hospital
    can participate in.

    SQL techniques
    --------------
    - LEFT JOIN hospitals against all three measure tables — all facilities
      in the general info table are preserved regardless of measure coverage
    - CASE WHEN IS NOT NULL for binary table-presence and metric-presence flags
    - Arithmetic sum (has_ed + has_readmissions + has_satisfaction) for
      tables_present count without a subquery
    - Derived completeness_band: complete (3) / partial (2) / minimal (0–1)

    Returns
    -------
    DataFrame sorted by tables_present DESC then facility_name ASC.
    Columns: facility_name, hospital_type, hospital_ownership,
             emergency_services, has_ed, has_readmissions, has_satisfaction,
             has_ed_wait_time, has_hwr, has_star_rating,
             tables_present, completeness_band
    """
    return pd.read_sql_query(_DATA_COMPLETENESS_SQL, conn)


# ---------------------------------------------------------------------------
# Query 6 — Dual Failure Flag
# ---------------------------------------------------------------------------

_DUAL_FAILURE_SQL = """
WITH benchmarks AS (
    -- Compute state-average thresholds for readmission rate and star rating.
    -- Only facilities present in both tables contribute to the averages.
    SELECT
        AVG(r.hybrid_hwr)    AS mean_hwr,
        AVG(s.h_star_rating) AS mean_star
    FROM readmissions r
    JOIN satisfaction s ON r.facility_id = s.facility_id
    WHERE r.hybrid_hwr    IS NOT NULL
      AND s.h_star_rating IS NOT NULL
),
flagged AS (
    SELECT
        h.facility_id,
        h.facility_name,
        h.hospital_type,
        h.hospital_ownership,
        h.citytown,
        r.hybrid_hwr,
        r.n_conditions_worse,
        s.h_star_rating,
        s.overall_rating_score,
        s.nurse_comm_score,
        e.op_18b_score,
        b.mean_hwr,
        b.mean_star,
        -- Binary failure flags vs state averages
        CASE WHEN r.hybrid_hwr    > b.mean_hwr  THEN 1 ELSE 0 END AS above_avg_readm,
        CASE WHEN s.h_star_rating < b.mean_star  THEN 1 ELSE 0 END AS below_avg_sat
    FROM hospitals    h
    JOIN readmissions r ON h.facility_id = r.facility_id
    JOIN satisfaction s ON h.facility_id = s.facility_id
    LEFT JOIN ed_measures e ON h.facility_id = e.facility_id
    CROSS JOIN benchmarks b
    WHERE r.hybrid_hwr    IS NOT NULL
      AND s.h_star_rating IS NOT NULL
)
SELECT
    facility_name,
    hospital_type,
    hospital_ownership,
    citytown,
    ROUND(hybrid_hwr,          2) AS hybrid_hwr,
    ROUND(mean_hwr,            2) AS state_avg_hwr,
    n_conditions_worse,
    ROUND(h_star_rating,       2) AS h_star_rating,
    ROUND(mean_star,           2) AS state_avg_star,
    ROUND(overall_rating_score,1) AS overall_rating_score,
    ROUND(nurse_comm_score,    1) AS nurse_comm_score,
    op_18b_score,
    above_avg_readm,
    below_avg_sat,
    CASE
        WHEN above_avg_readm = 1 AND below_avg_sat = 1 THEN 'dual_failure'
        WHEN above_avg_readm = 1                        THEN 'readmission_concern'
        WHEN                       below_avg_sat = 1   THEN 'satisfaction_concern'
        ELSE                                                 'within_benchmark'
    END AS performance_flag
FROM flagged
ORDER BY
    (above_avg_readm + below_avg_sat) DESC,
    hybrid_hwr DESC
"""


def dual_failure_flag(conn: sqlite3.Connection) -> pd.DataFrame:
    """Identify hospitals simultaneously failing on readmissions and satisfaction.

    Business question
    -----------------
    Which NY hospitals exceed the state-average 30-day readmission rate AND
    fall below the state-average patient star rating?  Dual-failure hospitals
    underperform on both clinical outcomes and patient experience — making
    them the highest-priority quality-improvement targets for regulators and
    payers.

    SQL techniques
    --------------
    - CTE ``benchmarks``: aggregate state-level AVG thresholds from the
      joined readmissions × satisfaction population
    - CTE ``flagged``: CROSS JOIN every hospital row against the single-row
      benchmarks CTE, then apply CASE WHEN to produce binary flags
    - LEFT JOIN ed_measures so hospitals without ED data still appear
    - Four-category performance_flag:
        dual_failure / readmission_concern / satisfaction_concern / within_benchmark
    - ORDER BY severity sum DESC then hybrid_hwr DESC — worst cases first

    Returns
    -------
    DataFrame sorted by severity DESC then hybrid_hwr DESC.
    Dual-failure hospitals appear at the top.
    Columns: facility_name, hospital_type, hospital_ownership, citytown,
             hybrid_hwr, state_avg_hwr, n_conditions_worse, h_star_rating,
             state_avg_star, overall_rating_score, nurse_comm_score,
             op_18b_score, above_avg_readm, below_avg_sat, performance_flag
    """
    return pd.read_sql_query(_DUAL_FAILURE_SQL, conn)


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

def _run_smoke_test() -> None:
    """Run all six queries on synthetic data and print shape + preview."""
    from data_agent import DataAgent

    try:
        from rich.console import Console
        from rich.table import Table as RichTable
        console = Console()
        use_rich = True
    except ImportError:
        use_rich = False

    print("\nLoading data…")
    result = DataAgent().run()
    conn   = create_connection(result)

    queries = [
        ("ed_throughput",           lambda: ed_throughput(conn)),
        ("readmission_summary",     lambda: readmission_summary(conn)),
        ("satisfaction_by_ownership", lambda: satisfaction_by_ownership(conn)),
        ("hospital_scorecard(n=10)", lambda: hospital_scorecard(conn, n=10)),
        ("data_completeness",       lambda: data_completeness(conn)),
        ("dual_failure_flag",       lambda: dual_failure_flag(conn)),
    ]

    print(f"\nSource: {result['source']}  |  {result['n_hospitals']} hospitals\n")
    print("=" * 70)

    for name, fn in queries:
        df = fn()
        print(f"\n▶  {name}   ({len(df):,} rows × {df.shape[1]} cols)")
        print("-" * 60)
        if use_rich:
            tbl = RichTable(show_header=True, header_style="bold cyan", box=None)
            for col in df.columns:
                tbl.add_column(col, no_wrap=False, max_width=18)
            for _, row in df.head(3).iterrows():
                tbl.add_row(*[str(v) if v is not None else "—" for v in row])
            console.print(tbl)
        else:
            print(df.head(3).to_string(index=False))

    conn.close()
    print("\n" + "=" * 70)
    print("Smoke test complete.\n")


if __name__ == "__main__":
    _run_smoke_test()
