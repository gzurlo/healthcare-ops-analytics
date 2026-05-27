"""
config.py — Central configuration for healthcare-ops-analytics.

All paths, CMS dataset IDs, measure ID lists, and constants live here.
Every required directory is created on import so no other module needs
to call mkdir manually.
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Project identity
# ---------------------------------------------------------------------------
PROJECT_TITLE: str = "New York Hospital Operations Analytics"
PROJECT_SUBTITLE: str = "ED Throughput, Readmissions & Patient Experience"

# ---------------------------------------------------------------------------
# Root paths
# ---------------------------------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parent

DATA_RAW: Path       = PROJECT_ROOT / "data" / "raw"
DATA_PROCESSED: Path = PROJECT_ROOT / "data" / "processed"
IMAGES: Path         = PROJECT_ROOT / "images"
NOTEBOOKS: Path      = PROJECT_ROOT / "notebooks"

# Ensure all runtime directories exist on import
for _d in (DATA_RAW, DATA_PROCESSED, IMAGES, NOTEBOOKS):
    _d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# CMS API
# ---------------------------------------------------------------------------
CMS_API_BASE: str = "https://data.cms.gov/provider-data/api/1/datastore/query"
CMS_PAGE_SIZE: int = 2_000          # rows per API page (max reliable: 2000)
CMS_REQUEST_DELAY: float = 0.05    # seconds between pages (be polite to CMS)
CMS_TIMEOUT: int = 30               # seconds per request

# CMS Hospital Compare dataset IDs (confirmed live 2026-05-27)
DATASET_HOSPITAL_GENERAL: str = "xubh-q36u"   # 5,432 US hospitals
DATASET_TIMELY_CARE: str      = "yv7e-xc69"   # 138,173 rows (long format)
DATASET_READMISSIONS: str     = "632h-zaca"   # 67,088 rows (long format)
DATASET_HCAHPS: str           = "dgck-syfz"   # 325,856 rows (long format)

# ---------------------------------------------------------------------------
# State filter
# ---------------------------------------------------------------------------
TARGET_STATE: str = "NY"   # filter applied in data_agent.py

# ---------------------------------------------------------------------------
# Raw parquet paths  (full US data — gitignored)
# ---------------------------------------------------------------------------
RAW_HOSPITAL_GENERAL: Path = DATA_RAW / "hospital_general.parquet"
RAW_TIMELY_CARE: Path      = DATA_RAW / "timely_care.parquet"
RAW_READMISSIONS: Path     = DATA_RAW / "readmissions.parquet"
RAW_HCAHPS: Path           = DATA_RAW / "hcahps.parquet"

# ---------------------------------------------------------------------------
# Processed parquet paths  (NY-filtered — gitignored)
# ---------------------------------------------------------------------------
PROCESSED_HOSPITALS: Path    = DATA_PROCESSED / "hospitals.parquet"
PROCESSED_ED_MEASURES: Path  = DATA_PROCESSED / "ed_measures.parquet"
PROCESSED_READMISSIONS: Path = DATA_PROCESSED / "readmissions.parquet"
PROCESSED_SATISFACTION: Path = DATA_PROCESSED / "satisfaction.parquet"

# ---------------------------------------------------------------------------
# Measure ID subsets to extract from CMS long-format tables
# ---------------------------------------------------------------------------

# Timely & Effective Care — Emergency Department condition
ED_MEASURE_IDS: list[str] = [
    "OP_18b",   # Median time ED arrival → departure (discharged patients), minutes
    "OP_22",    # Patients who left without being seen, %
    "EDV",      # Emergency department volume (categorical: low/medium/high/very high)
]

# Unplanned Hospital Visits / Readmissions
READMISSION_MEASURE_IDS: list[str] = [
    "READM_30_AMI",       # Heart attack 30-day readmission rate, %
    "READM_30_HF",        # Heart failure 30-day readmission rate, %
    "READM_30_PN",        # Pneumonia 30-day readmission rate, %
    "READM_30_COPD",      # COPD 30-day readmission rate, %
    "Hybrid_HWR",         # Hospital-wide all-cause 30-day readmission
    "READM_30_HIP_KNEE",  # Hip/knee replacement 30-day readmission rate, %
]

# HCAHPS Patient Experience — linear mean scores + summary star rating
HCAHPS_MEASURE_IDS: list[str] = [
    "H_COMP_1_LINEAR_SCORE",     # Nurse communication (0–100)
    "H_COMP_2_LINEAR_SCORE",     # Doctor communication (0–100)
    "H_COMP_5_LINEAR_SCORE",     # Medication communication (0–100)
    "H_CLEAN_LINEAR_SCORE",      # Cleanliness (0–100)
    "H_QUIET_LINEAR_SCORE",      # Quietness at night (0–100)
    "H_HSP_RATING_LINEAR_SCORE", # Overall hospital rating (0–100)
    "H_RECMND_LINEAR_SCORE",     # Would recommend (0–100)
    "H_STAR_RATING",             # Summary star rating (1–5)
]

# ---------------------------------------------------------------------------
# CMS national comparison labels  (exact strings returned by the API)
# ---------------------------------------------------------------------------
COMPARE_BETTER: str = "Better than the National Average"
COMPARE_SAME: str   = "No Different Than the National Average"
COMPARE_WORSE: str  = "Worse than the National Average"
COMPARE_NA: str     = "Not Available"

# ---------------------------------------------------------------------------
# Synthetic fallback parameters
# ---------------------------------------------------------------------------
SYNTHETIC_N_HOSPITALS: int = 200
SYNTHETIC_SEED: int        = 42
