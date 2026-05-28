"""
tests/test_healthcare.py — pytest test suite for healthcare-ops-analytics.

26 tests across four classes:
    TestDataAgent      (7)  — DataAgent contract, dtypes, synthetic source
    TestETLPipeline    (7)  — wide-format schema, type coercion, derived cols
    TestSQLQueries     (6)  — column presence, window functions, LIMIT param
    TestBusinessRules  (6)  — business-logic bounds, completeness categories

All tests run offline using synthetic data only.  Two patches are applied at
session scope so disk state is never modified during the test run:
    DataAgent._raw_exist   → always False  (forces synthetic fallback)
    DataAgent._save_processed → no-op      (prevents overwriting processed/)
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

# Ensure project root is on sys.path regardless of working directory
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from analytics.pipeline import run_pipeline
from analytics.sql_queries import (
    create_connection,
    data_completeness,
    dual_failure_flag,
    ed_throughput,
    hospital_scorecard,
    readmission_summary,
    satisfaction_by_ownership,
)
from data_agent import DataAgent


# ---------------------------------------------------------------------------
# dtype helper — handles both classic object and pandas 2+ StringDtype
# ---------------------------------------------------------------------------

def _is_string_dtype(series: pd.Series) -> bool:
    """Return True if *series* holds string values.

    Accepts both ``dtype=object`` (pandas < 2 default for strings) and
    ``pd.StringDtype`` (default in pandas 2+ / Python 3.14+) so the tests
    pass across the full supported version range.
    """
    if series.dtype == object:
        return True
    try:
        return isinstance(series.dtype, pd.StringDtype)
    except AttributeError:
        return False


# ---------------------------------------------------------------------------
# Session-scoped fixtures — built once, shared across all tests
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def agent_result():
    """DataAgent result forced through the synthetic path.

    Two patches applied so tests are fully offline and write nothing to disk:
      - _raw_exist returns False  → skips raw parquet loading
      - _save_processed is a no-op → prevents overwriting data/processed/
    """
    with (
        patch.object(DataAgent, "_raw_exist", return_value=False),
        patch.object(DataAgent, "_save_processed"),
    ):
        return DataAgent(force_refresh=True).run()


@pytest.fixture(scope="session")
def hospitals(agent_result: dict) -> pd.DataFrame:
    return agent_result["hospitals"]


@pytest.fixture(scope="session")
def ed_measures(agent_result: dict) -> pd.DataFrame:
    return agent_result["ed_measures"]


@pytest.fixture(scope="session")
def readmissions(agent_result: dict) -> pd.DataFrame:
    return agent_result["readmissions"]


@pytest.fixture(scope="session")
def satisfaction(agent_result: dict) -> pd.DataFrame:
    return agent_result["satisfaction"]


@pytest.fixture(scope="session")
def conn(agent_result: dict):
    """In-memory SQLite connection loaded from synthetic tables."""
    connection = create_connection(agent_result)
    yield connection
    connection.close()


# ---------------------------------------------------------------------------
# 1. TestDataAgent — DataAgent contract and source routing
# ---------------------------------------------------------------------------

class TestDataAgent:
    """Verify that DataAgent.run() returns the correct structure and metadata."""

    def test_result_has_required_keys(self, agent_result: dict) -> None:
        """run() must return a dict containing all seven expected top-level keys."""
        required = {
            "hospitals", "ed_measures", "readmissions", "satisfaction",
            "source", "n_hospitals", "duration_s",
        }
        assert required.issubset(agent_result.keys())

    def test_source_is_synthetic(self, agent_result: dict) -> None:
        """With _raw_exist patched False and force_refresh=True, source must be 'synthetic'."""
        assert agent_result["source"] == "synthetic"

    def test_n_hospitals_at_least_50(self, agent_result: dict) -> None:
        """Synthetic fallback must generate at least 50 hospitals."""
        assert agent_result["n_hospitals"] >= 50

    def test_facility_id_is_string_hospitals(self, hospitals: pd.DataFrame) -> None:
        """facility_id must be a string-typed column in hospitals."""
        assert _is_string_dtype(hospitals["facility_id"]), (
            f"Expected string dtype, got {hospitals['facility_id'].dtype}"
        )

    def test_facility_id_is_string_ed_measures(self, ed_measures: pd.DataFrame) -> None:
        """facility_id must be a string-typed column in ed_measures."""
        assert _is_string_dtype(ed_measures["facility_id"]), (
            f"Expected string dtype, got {ed_measures['facility_id'].dtype}"
        )

    def test_facility_id_is_string_readmissions(self, readmissions: pd.DataFrame) -> None:
        """facility_id must be a string-typed column in readmissions."""
        assert _is_string_dtype(readmissions["facility_id"]), (
            f"Expected string dtype, got {readmissions['facility_id'].dtype}"
        )

    def test_facility_id_is_string_satisfaction(self, satisfaction: pd.DataFrame) -> None:
        """facility_id must be a string-typed column in satisfaction."""
        assert _is_string_dtype(satisfaction["facility_id"]), (
            f"Expected string dtype, got {satisfaction['facility_id'].dtype}"
        )


# ---------------------------------------------------------------------------
# 2. TestETLPipeline — wide-format schema, dtypes, and derived columns
# ---------------------------------------------------------------------------

class TestETLPipeline:
    """Verify that pipeline.run_pipeline() produces correctly structured wide tables."""

    def test_hospitals_required_columns(self, hospitals: pd.DataFrame) -> None:
        """Wide hospitals DataFrame must contain all expected CMS columns."""
        required = {
            "facility_id", "facility_name", "hospital_type",
            "hospital_ownership", "emergency_services",
            "hospital_overall_rating",
        }
        missing = required - set(hospitals.columns)
        assert not missing, f"hospitals is missing columns: {missing}"

    def test_emergency_services_is_boolean(self, hospitals: pd.DataFrame) -> None:
        """transform_hospitals() must coerce emergency_services 'Yes'/'No' → bool."""
        assert hospitals["emergency_services"].dtype == bool, (
            f"Expected bool, got {hospitals['emergency_services'].dtype}"
        )

    def test_ed_measures_is_wide(self, ed_measures: pd.DataFrame) -> None:
        """After pivot, ed_measures must be in wide format with sentinel column op_18b_score."""
        assert "op_18b_score" in ed_measures.columns, (
            "ed_measures is missing 'op_18b_score' — may still be long format"
        )
        assert "edv_category" in ed_measures.columns

    def test_ed_measures_one_row_per_facility(self, ed_measures: pd.DataFrame) -> None:
        """Wide ed_measures must have exactly one row per facility (no duplicates)."""
        n_rows = len(ed_measures)
        n_unique = ed_measures["facility_id"].nunique()
        assert n_rows == n_unique, (
            f"ed_measures has {n_rows} rows but only {n_unique} unique facility_ids"
        )

    def test_readmission_flag_values_valid(self, readmissions: pd.DataFrame) -> None:
        """All *_flag columns must contain only 'better', 'same', 'worse', or 'na'."""
        valid = {"better", "same", "worse", "na"}
        flag_cols = [c for c in readmissions.columns if c.endswith("_flag")]
        assert flag_cols, "No *_flag columns found in readmissions table"
        for col in flag_cols:
            actual = set(readmissions[col].dropna().unique())
            bad = actual - valid
            assert not bad, f"Column '{col}' contains invalid flag values: {bad}"

    def test_n_conditions_nonnegative(self, readmissions: pd.DataFrame) -> None:
        """Pipeline-derived condition counts must never be negative."""
        assert (readmissions["n_conditions_worse"]  >= 0).all(), \
            "n_conditions_worse contains negative values"
        assert (readmissions["n_conditions_better"] >= 0).all(), \
            "n_conditions_better contains negative values"

    def test_star_rating_valid_range(self, satisfaction: pd.DataFrame) -> None:
        """Non-null h_star_rating values must lie within [1, 5]."""
        non_null = satisfaction["h_star_rating"].dropna()
        assert not non_null.empty, "All h_star_rating values are null"
        assert (non_null >= 1).all() and (non_null <= 5).all(), (
            f"h_star_rating out of [1,5] range: "
            f"min={non_null.min()}, max={non_null.max()}"
        )


# ---------------------------------------------------------------------------
# 3. TestSQLQueries — column contracts, window functions, parameterized LIMIT
# ---------------------------------------------------------------------------

class TestSQLQueries:
    """Verify that all six SQL query functions run correctly and return DataFrames."""

    def test_all_query_functions_return_dataframe(self, conn) -> None:
        """Every query function must return a pandas DataFrame without raising."""
        results = [
            ed_throughput(conn),
            readmission_summary(conn),
            satisfaction_by_ownership(conn),
            hospital_scorecard(conn, n=10),
            data_completeness(conn),
            dual_failure_flag(conn),
        ]
        for df in results:
            assert isinstance(df, pd.DataFrame), \
                f"Expected DataFrame, got {type(df)}"

    def test_ed_throughput_expected_columns(self, conn) -> None:
        """ed_throughput must return columns required for ED analysis."""
        df = ed_throughput(conn)
        required = {
            "facility_name", "edv_category", "op_18b_score",
            "wait_quartile", "rank_in_vol_group", "wait_time_band",
        }
        missing = required - set(df.columns)
        assert not missing, f"ed_throughput missing columns: {missing}"

    def test_ed_throughput_quartiles_in_valid_range(self, conn) -> None:
        """NTILE(4) must produce only quartile values 1, 2, 3, or 4."""
        df = ed_throughput(conn)
        assert not df.empty, "ed_throughput returned 0 rows"
        actual = set(df["wait_quartile"].unique())
        invalid = actual - {1, 2, 3, 4}
        assert not invalid, f"Unexpected wait_quartile values: {invalid}"

    def test_hospital_scorecard_respects_n(self, conn) -> None:
        """hospital_scorecard(n) must return at most n rows for any value of n."""
        for n in (5, 10, 20):
            df = hospital_scorecard(conn, n=n)
            assert len(df) <= n, \
                f"hospital_scorecard(n={n}) returned {len(df)} rows"

    def test_hospital_scorecard_ranks_monotonic(self, conn) -> None:
        """overall_rank must be non-decreasing (ties share the same rank value)."""
        df = hospital_scorecard(conn, n=50)
        assert not df.empty, "hospital_scorecard returned 0 rows"
        ranks = df["overall_rank"].tolist()
        assert ranks == sorted(ranks), \
            "overall_rank is not sorted in ascending order"

    def test_composite_score_bounded(self, conn) -> None:
        """composite_score must be in [0, 100] for all scored hospitals."""
        df = hospital_scorecard(conn, n=500)
        assert not df.empty, "hospital_scorecard returned 0 rows"
        assert (df["composite_score"] >= 0).all(), \
            f"composite_score below 0: min={df['composite_score'].min()}"
        assert (df["composite_score"] <= 100).all(), \
            f"composite_score above 100: max={df['composite_score'].max()}"


# ---------------------------------------------------------------------------
# 4. TestBusinessRules — business-logic correctness and categorical validity
# ---------------------------------------------------------------------------

class TestBusinessRules:
    """Verify business rules: category values, row counts, flag semantics."""

    def test_readmission_summary_nonempty(self, conn) -> None:
        """readmission_summary must return at least one hospital row."""
        df = readmission_summary(conn)
        assert len(df) > 0, "readmission_summary returned 0 rows"

    def test_satisfaction_by_ownership_nonempty(self, conn) -> None:
        """satisfaction_by_ownership must return at least one ownership group."""
        df = satisfaction_by_ownership(conn)
        assert len(df) > 0, "satisfaction_by_ownership returned 0 rows"

    def test_data_completeness_categories_valid(self, conn) -> None:
        """completeness_band must only contain 'complete', 'partial', or 'minimal'."""
        df = data_completeness(conn)
        valid = {"complete", "partial", "minimal"}
        actual = set(df["completeness_band"].unique())
        bad = actual - valid
        assert not bad, f"Unexpected completeness_band values: {bad}"

    def test_data_completeness_all_hospitals_present(
        self, conn, hospitals: pd.DataFrame
    ) -> None:
        """data_completeness must include every hospital from the hospitals table."""
        dc = data_completeness(conn)
        assert len(dc) == len(hospitals), (
            f"data_completeness has {len(dc)} rows "
            f"but hospitals table has {len(hospitals)} rows"
        )

    def test_dual_failure_flag_is_subset(self, conn, hospitals: pd.DataFrame) -> None:
        """dual_failure_flag rows must not exceed the total hospital count."""
        df = dual_failure_flag(conn)
        assert len(df) <= len(hospitals), (
            f"dual_failure_flag ({len(df)}) exceeds hospital count ({len(hospitals)})"
        )

    def test_dual_failure_performance_flag_values(self, conn) -> None:
        """performance_flag must only contain the four defined category labels."""
        df = dual_failure_flag(conn)
        valid = {
            "dual_failure", "readmission_concern",
            "satisfaction_concern", "within_benchmark",
        }
        actual = set(df["performance_flag"].unique())
        bad = actual - valid
        assert not bad, f"Unexpected performance_flag values: {bad}"
