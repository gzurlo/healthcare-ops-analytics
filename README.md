# New York Hospital Operations Analytics
### ED Throughput · 30-Day Readmissions · Patient Experience

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-26%20passed-brightgreen?logo=pytest)
![Data](https://img.shields.io/badge/Data-CMS%20Hospital%20Compare-lightblue)
![Pipeline](https://img.shields.io/badge/Pipeline-ETL%20%2B%20SQL%20%2B%20EDA-orange)
![License](https://img.shields.io/badge/License-MIT-green)

A reproducible analytics pipeline that ingests **CMS Hospital Compare** public
data for all New York State hospitals and answers one central operational question:
**which facilities are simultaneously underperforming on clinical outcomes,
patient experience, and throughput — and what should leadership do about it?**

> **⚠️ Data transparency:** Current outputs use **synthetic fallback data** (200
> NY-calibrated hospitals) because the real CMS datasets have not been downloaded
> to this environment. Run `python setup_data.py` to connect to the live CMS API.
> All code, queries, and charts will rerun unchanged on real data.
> See [Limitations](#limitations--data-transparency) for details.

---

## Business Problem

Hospitals across New York face simultaneous pressure from three directions:

- **CMS Readmissions Reduction Program (HRRP):** Facilities with excess 30-day
  readmission rates for heart failure, AMI, COPD, pneumonia, and hip/knee replacement
  face reimbursement penalties of up to 3%.
- **Value-Based Purchasing (VBP):** Patient satisfaction scores (HCAHPS) directly
  determine bonus or penalty adjustments to base DRG payments.
- **Emergency Department throughput:** Rising median wait times and left-without-being-seen
  rates signal operational dysfunction that affects both patient outcomes and CMS
  quality scores.

These three domains are typically monitored in separate departmental silos. This
project demonstrates an integrated analytics approach that identifies **dual-failure
hospitals** — those simultaneously exceeding the state-average readmission rate and
falling below the state-average satisfaction score — as the highest-priority
improvement targets.

---

## Visual Preview

| ED Wait Time Distribution | Hospital Scorecard |
|---|---|
| ![ED Wait Distribution](images/ed_wait_distribution.png) | ![Scorecard Scatter](images/scorecard_scatter.png) |

| HCAHPS Satisfaction Dimensions | Data Coverage by Hospital Type |
|---|---|
| ![Satisfaction Dimensions](images/satisfaction_dimensions.png) | ![Data Quality Heatmap](images/data_quality_heatmap.png) |

*All six portfolio charts are in [images/](images/).*

---

## Key Business Questions Answered

| # | Question | Answered by |
|---|---|---|
| 1 | Which NY EDs have the longest wait times, and is volume a sufficient explanation? | `ed_throughput()` · `ed_wait_distribution.png` |
| 2 | Which hospitals carry the heaviest 30-day readmission burden? | `readmission_summary()` · `readmission_by_ownership.png` |
| 3 | Which HCAHPS dimensions are NY hospitals most consistently weak on? | `satisfaction_by_ownership()` · `satisfaction_dimensions.png` |
| 4 | Which hospitals underperform on *both* readmissions and satisfaction? | `dual_failure_flag()` · Finding 4 in FINDINGS.md |
| 5 | How do hospitals rank against a composite operational score? | `hospital_scorecard()` · `scorecard_scatter.png` |
| 6 | How complete is CMS data coverage across hospital types? | `data_completeness()` · `data_quality_heatmap.png` |

---

## Key Findings

> Full evidence, business interpretation, and recommendations for each finding
> are in **[FINDINGS.md](FINDINGS.md)**.

All numbers below are from **synthetic fallback data** (200 NY-calibrated hospitals).

| Finding | Metric | Value |
|---|---|---|
| **ED throughput** | Median OP_18b wait time | 180 min (range 60–296 min) |
| | Hospitals in "slow" band (>250 min) | 9 / 128 (7.0%) |
| | OP_22 patients leaving without being seen | Mean 2.3%, max 6.7% |
| **Readmissions** | Mean hospital-wide readmission (HWR) | 15.3% |
| | Highest condition rate | Heart failure: 22.6% |
| | Hospitals with 3+ conditions worse than national avg | 5 / 200 (2.5%) |
| **Satisfaction** | Mean HCAHPS star rating | 2.71 / 5.0 |
| | Lowest dimension | Quietness at night: 62.8 / 100 |
| | Hospitals without a star rating | 47 / 180 (26%) |
| **Dual failure** | Hospitals above-avg readmission AND below-avg satisfaction | **23 / 98 (23.5%)** |
| **Data coverage** | Hospitals with complete data (3 tables) | 137 / 200 (68.5%) |
| | Facilities reporting OP_18b ED wait time | 128 / 200 (64.0%) |

---

## Dataset & Reproducibility

### Data Sources

| Table | CMS Dataset ID | Rows (full US) | Description |
|---|---|---|---|
| Hospital General Info | `xubh-q36u` | ~5,400 | Facility type, ownership, CMS star rating |
| Timely & Effective Care | `yv7e-xc69` | ~138,000 | ED throughput measures (OP_18b, OP_22, EDV) |
| Unplanned Hospital Visits | `632h-zaca` | ~67,000 | 30-day readmission rates by condition |
| HCAHPS Patient Experience | `dgck-syfz` | ~326,000 | Linear scores + summary star ratings |

All data is fetched from the [CMS Provider Data Catalog](https://data.cms.gov/provider-data/)
via paginated JSON API — no authentication or API key required.

### Data Source Priority

```
DataAgent checks sources in order:
  1. data/processed/*.parquet  → cached NY-wide tables (fastest, used by default)
  2. data/raw/*.parquet        → full US CMS data, filtered to NY here
  3. Synthetic fallback        → 200 NY-calibrated hospitals (offline default)
```

`data/raw/` and `data/processed/` are gitignored. Run `python setup_data.py` once
to download the real CMS data (~2–5 minutes). All downstream code runs unchanged.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.10+ |
| Data manipulation | pandas 2.x, NumPy |
| Parquet storage | PyArrow |
| SQL analytics | SQLite (in-memory via `sqlite3`) |
| Visualisation | Matplotlib 3.7+, Seaborn 0.13+ |
| Notebook | Jupyter / nbformat / nbconvert |
| Testing | pytest 7+ |
| Data access | CMS DKAN API (paginated JSON, `urllib`) |

No external database server. No cloud dependencies. No API keys. Runs fully offline
after the one-time CMS download.

---

## Analytics Workflow

```
setup_data.py          ← one-time download of 4 CMS tables → data/raw/*.parquet
      │
      ▼
data_agent.py          ← loads best available source (processed → raw → synthetic)
      │
      ▼
analytics/pipeline.py  ← long-to-wide pivot, type coercion, flag normalisation
      │                   transform_hospitals / transform_ed_measures /
      │                   transform_readmissions / transform_satisfaction
      ▼
data/processed/        ← 4 wide-format parquets cached for reuse
      │
      ├──► analytics/sql_queries.py   ← 6 parameterized queries via SQLite
      │         create_connection()
      │         ed_throughput()         NTILE(4), RANK() OVER PARTITION BY
      │         readmission_summary()   NTILE(4), CASE WHEN burden bands
      │         satisfaction_by_ownership()  GROUP BY, AVG aggregation
      │         hospital_scorecard()    2-level CTE, RANK(), LIMIT ?
      │         data_completeness()     LEFT JOIN presence audit
      │         dual_failure_flag()     CROSS JOIN benchmarks CTE
      │
      ├──► analytics/generate_visuals.py  ← 6 static PNGs → images/
      │
      └──► notebooks/eda_hospitals.ipynb  ← full EDA with embedded outputs
```

---

## SQL Analytics Layer

Six analytical queries in [`analytics/sql_queries.py`](analytics/sql_queries.py),
each returning a pandas DataFrame and demonstrating a distinct SQL pattern:

```python
from data_agent import DataAgent
from analytics.sql_queries import create_connection, dual_failure_flag

conn = create_connection(DataAgent().run())
df   = dual_failure_flag(conn)
print(df[["facility_name", "hybrid_hwr", "h_star_rating", "performance_flag"]].head())
conn.close()
```

| Function | Business question | SQL techniques |
|---|---|---|
| `ed_throughput()` | Which EDs are slowest within their volume peer group? | `NTILE(4)`, `RANK() OVER (PARTITION BY edv_category)`, `CASE WHEN` |
| `readmission_summary()` | Which hospitals have the worst readmission burden? | `NTILE(4)`, `CASE WHEN` burden tiers |
| `satisfaction_by_ownership()` | Does ownership type explain satisfaction gaps? | `GROUP BY`, `AVG` across 7 HCAHPS dimensions |
| `hospital_scorecard(n)` | Top-N hospitals by composite score | 2-level CTE, `RANK() OVER`, parameterized `LIMIT ?` |
| `data_completeness()` | Which hospitals are missing which data sources? | `LEFT JOIN` × 3, `CASE WHEN IS NOT NULL` flags |
| `dual_failure_flag()` | Which hospitals fail both readmissions and satisfaction? | `CROSS JOIN` benchmarks CTE, binary failure flags, 4-category `CASE WHEN` |

**No f-string SQL.** All user-controlled inputs use `params=(int(n),)` with
parameterized `?` placeholders.

---

## EDA Notebook

[`notebooks/eda_hospitals.ipynb`](notebooks/eda_hospitals.ipynb) — 29 cells,
15 code cells, 12 embedded matplotlib figures. Executed with `nbconvert --execute --inplace`.

**Sections:**
1. Project introduction and business context
2. Data loading via `DataAgent` (shows source: processed / raw / synthetic)
3. Hospital landscape — type, ownership, star rating distributions
4. Data quality audit — missing rates across all key measures
5. ED throughput — OP_18b/OP_22 distributions, wait time by volume peer group
6. Readmission analysis — HWR distribution, condition-specific rates, burden bands
7. Patient satisfaction — star rating distribution, HCAHPS dimension scores, ownership comparison
8. Cross-metric analysis — ED wait × satisfaction, readmission burden × satisfaction scatter
9. Hospital scorecard — top-20 composite chart, component breakdown
10. Dual-failure analysis — flag distribution, HWR × star scatter with state-average quadrants
11. Business recommendations

The notebook uses `DataAgent().run()` and requires no code changes when switching
from synthetic fallback to real CMS data.

---

## Testing

```bash
source venv/bin/activate && python -m pytest tests/ -v
# ========================== 26 passed in 0.46s ==========================
```

[`tests/test_healthcare.py`](tests/test_healthcare.py) — 26 tests across 4 classes:

| Class | Tests | Coverage |
|---|---|---|
| `TestDataAgent` | 7 | Required keys, synthetic source routing, `facility_id` string dtype in all 4 tables |
| `TestETLPipeline` | 7 | Wide-format schema, `emergency_services → bool`, no duplicate facilities, flag value set `{better/same/worse/na}`, non-negative counts, star rating in `[1, 5]` |
| `TestSQLQueries` | 6 | All 6 functions return `pd.DataFrame`, column contracts, NTILE quartiles `{1,2,3,4}`, scorecard LIMIT, monotonic rank, composite score `[0, 100]` |
| `TestBusinessRules` | 6 | Non-empty results, completeness band values, row count audit vs hospitals table, dual-failure flag category set |

**Design:** `scope="session"` fixtures — DataAgent runs once per test session.
Two patches force synthetic source and prevent disk writes:

```python
with patch.object(DataAgent, "_raw_exist", return_value=False), \
     patch.object(DataAgent, "_save_processed"):
    result = DataAgent(force_refresh=True).run()
```

Tests run fully **offline** — no network access, no CMS download required.

---

## How to Run

### Prerequisites

```bash
git clone https://github.com/<your-username>/healthcare-ops-analytics
cd healthcare-ops-analytics
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### Quick start (synthetic data — no download needed)

```bash
python data_agent.py              # loads synthetic fallback, caches to data/processed/
python analytics/generate_visuals.py   # writes 6 PNGs to images/
python -m pytest tests/ -v        # 26 tests, all offline
```

### Full run (real CMS data)

```bash
python setup_data.py              # ~2–5 min, downloads ~536K rows from CMS API
python data_agent.py              # rebuilds processed/ from real NY data
jupyter notebook notebooks/eda_hospitals.ipynb   # run all cells
python analytics/generate_visuals.py             # regenerate charts
python -m pytest tests/ -v
```

### Individual SQL queries

```python
from data_agent import DataAgent
from analytics.sql_queries import (
    create_connection, ed_throughput, readmission_summary,
    satisfaction_by_ownership, hospital_scorecard,
    data_completeness, dual_failure_flag,
)

result = DataAgent().run()
conn   = create_connection(result)

df = dual_failure_flag(conn)
print(df[df["performance_flag"] == "dual_failure"]
      [["facility_name", "hybrid_hwr", "h_star_rating"]].head(10))

conn.close()
```

---

## Project Structure

```
healthcare-ops-analytics/
├── config.py                    # Paths, CMS dataset IDs, measure ID lists
├── setup_data.py                # One-time CMS data download (--force, --table)
├── data_agent.py                # Three-tier data loader (processed → raw → synthetic)
│
├── analytics/
│   ├── __init__.py
│   ├── pipeline.py              # ETL: long-to-wide pivot, type coercion, flags
│   ├── sql_queries.py           # 6 analytical SQL queries via in-memory SQLite
│   └── generate_visuals.py      # 6 static PNG charts → images/
│
├── notebooks/
│   └── eda_hospitals.ipynb      # Full EDA, 29 cells, 12 embedded charts
│
├── tests/
│   ├── __init__.py
│   └── test_healthcare.py       # 26 tests, 4 classes, session-scoped fixtures
│
├── images/                      # Static PNG charts (committed)
│   ├── ed_wait_distribution.png
│   ├── readmission_by_ownership.png
│   ├── satisfaction_dimensions.png
│   ├── scorecard_scatter.png
│   ├── data_quality_heatmap.png
│   └── star_rating_distribution.png
│
├── data/
│   ├── raw/                     # gitignored — CMS parquets (~full US)
│   └── processed/               # gitignored — NY-filtered wide parquets
│
├── FINDINGS.md                  # 5 business findings with evidence + recommendations
├── requirements.txt
└── README.md
```

---

## Limitations & Data Transparency

1. **Synthetic data is the current default.** The `DataAgent` generates 200
   NY-calibrated hospitals when no CMS data is present. Numbers reported here
   and in `FINDINGS.md` reflect those synthetic outputs, not real hospital
   performance. Run `python setup_data.py` to use real CMS data.

2. **Cross-metric correlations require real data to interpret.** The synthetic
   generator creates each table independently, so correlations between readmission
   rates and satisfaction scores do not replicate the negative association reported
   in published clinical literature.

3. **Composite scorecard weights are analyst-defined** (satisfaction 40%,
   readmissions 40%, ED efficiency 20%) and not endorsed by CMS. Stakeholder
   input and regression analysis would be required to calibrate weights
   for a production use case.

4. **No risk adjustment.** CMS readmission measures are risk-adjusted in the
   source data; satisfaction and ED measures are not. Cross-type comparisons
   should account for patient case-mix differences.

5. **Single time period.** This is a static snapshot analysis. Trend analysis
   would require stacking multiple CMS quarterly releases.

---

## Findings Summary

Five analytical findings with evidence, business interpretation, and actionable
recommendations for hospital operations and quality improvement leaders.

→ **[Read FINDINGS.md](FINDINGS.md)**

---

*Public data from [CMS Hospital Compare](https://data.cms.gov/provider-data/).
No PHI. No API key required.*
