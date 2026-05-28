# FINDINGS.md
## New York Hospital Operations Analytics
### ED Throughput, Readmissions & Patient Experience

---

## ⚠️ Data Transparency Note

**All numerical findings below are derived from synthetic fallback data** generated
by `DataAgent._synthetic_fallback()` because the real CMS Hospital Compare datasets
have not yet been downloaded to this environment. The synthetic generator was
calibrated to match published NY-state distributions (rates, missing proportions,
ownership mix), so the findings illustrate the shape and magnitude of real patterns —
but they must not be cited as conclusions about specific NY hospitals.

To reproduce this analysis on real CMS data:

```bash
python setup_data.py          # downloads ~536,000 rows from data.cms.gov
python data_agent.py          # builds NY-filtered wide tables
```

All six SQL queries, the EDA notebook, and the static charts will then rerun
without code changes and reflect actual hospital performance.

---

## Executive Summary

This analysis applies a reproducible analytics pipeline to CMS Hospital Compare
data for New York State hospitals, examining three performance domains simultaneously:
emergency department throughput, 30-day readmission rates, and patient experience
(HCAHPS). Using an in-memory SQLite query layer and a composite scoring model, the
pipeline identifies **which hospitals underperform across multiple dimensions at once**
— the highest-priority improvement targets for state regulators and payers.

Key findings from the current dataset (200 synthetic NY hospitals):

| Metric | Value |
|---|---|
| Hospitals analysed | 200 (synthetic, NY-calibrated) |
| ED facilities with wait-time data | 128 / 152 (84%) |
| Median ED wait time (OP_18b) | 180 minutes |
| Mean hospital-wide readmission rate | 15.3% |
| Mean HCAHPS star rating | 2.71 / 5.0 |
| Hospitals flagged as dual failures | 23 / 98 with complete data (23.5%) |
| Hospitals with full data coverage | 137 / 200 (68.5%) |

Five findings follow, each with evidence, business interpretation, and a
recommendation for a hospital operations or quality improvement leader.

---

## Finding 1 — Emergency Department Wait Times Vary Widely and Are Not Fully Explained by Volume

**Finding**

Median ED arrival-to-departure time (OP_18b) ranges from **60 to 296 minutes**
across NY facilities, a nearly fivefold spread. The majority of hospitals (63.3%)
fall in the "average" band (150–250 minutes), while 9 hospitals (7.0%) exceed
250 minutes — the threshold associated with elevated diversion risk and adverse
patient experience.

**Evidence** *(synthetic data — methodology illustration)*

```
OP_18b wait time: n=128, mean=177 min, median=180 min, SD=53 min
  Fast   (<150 min):  38 hospitals  (29.7%)
  Average (150–250):  81 hospitals  (63.3%)
  Slow   (>250 min):   9 hospitals   (7.0%)

ED volume (EDV) breakdown:
  Very high:  36 facilities  (avg OP_18b: 184 min)
  High:       51 facilities  (avg OP_18b: 172 min)
  Medium:     42 facilities  (avg OP_18b: 177 min)
  Low:        23 facilities  (avg OP_18b: 177 min)

OP_22 (left without being seen): mean=2.3%, median=2.2%, max=6.7%
```

**Business Interpretation**

The SQL `ed_throughput()` query ranks each hospital within its volume peer group
using `RANK() OVER (PARTITION BY edv_category ORDER BY op_18b_score DESC)`. In
this dataset, wait times differ only modestly across volume tiers (a 12-minute
spread from high to very-high volume), which indicates that volume alone is not a
sufficient explanation for poor throughput — operational processes, staffing models,
and care protocols contribute independently. Hospitals with OP_22 above 2% signal
that wait times have crossed a patient-safety threshold where patients are
self-discharging before being evaluated.

**Recommendation**

Operations leaders should benchmark their facility against volume peers rather than
against the statewide mean. A high-volume ED with a wait time in the bottom quartile
of its peer group (rank 1 in the very-high EDV tier) is performing worse than
equally-busy peers — a gap that cannot be attributed to demand and should trigger
lean process review of triage, bed assignment, and discharge workflows.

---

## Finding 2 — Heart Failure and COPD Drive the Highest Readmission Rates; a Small Number of Hospitals Carry Disproportionate Burden

**Finding**

Hospital-wide 30-day readmission (Hybrid HWR) averages 15.3% with a narrow SD of
1.2 pp, suggesting a concentrated distribution. Heart failure (HF) and COPD have
the highest condition-specific rates (22.6% and 20.2% respectively). Five hospitals
(2.5% of the sample) have three or more conditions rated worse than the national
average — a compound-risk profile that places them in the highest-priority
intervention tier.

**Evidence** *(synthetic data — methodology illustration)*

```
Hybrid HWR (hospital-wide): n=148, mean=15.3%, median=15.4%, range=11.9–18.8%
  Q4 (worst quartile): 37 hospitals

Condition-specific readmission rates (mean):
  Heart failure (READM_30_HF)     : 22.6%
  COPD          (READM_30_COPD)   : 20.2%
  Pneumonia     (READM_30_PN)     : 17.1%
  AMI           (READM_30_AMI)    : 15.0%
  Hip/Knee      (READM_30_HIP_KNEE):  4.5%

Condition-level burden (n_conditions_worse):
  0 conditions worse: 103 hospitals (51.5%)
  1 condition worse:   68 hospitals (34.0%)
  2 conditions worse:  24 hospitals (12.0%)
  3+ conditions worse:  5 hospitals  (2.5%)  ← high-burden tier

Facilities with any condition flagged "worse than national avg": ~49%
```

**Business Interpretation**

The `readmission_summary()` query uses `NTILE(4) OVER (ORDER BY hybrid_hwr)` to
assign each hospital a statewide quartile. The quartile-4 group (top 25% highest
readmission rates) contains 37 hospitals that are candidates for CMS Readmissions
Reduction Program (HRRP) penalties. HF and COPD rates consistently exceed AMI —
consistent with clinical literature showing that these conditions have modifiable
readmission drivers (medication adherence, home monitoring, post-discharge follow-up)
that are addressable through care coordination programmes.

**Recommendation**

Quality improvement officers should prioritise the five hospitals with three or more
conditions rated worse than the national average for an immediate care transitions
audit. For the broader quartile-4 group, a 90-day heart failure readmission sprint
— combining 7-day post-discharge follow-up calls, patient education, and remote
monitoring — is a proven lever that addresses the highest-rate condition first.
Pilot performance should be tracked against the `readm_30_hf` column quarterly.

---

## Finding 3 — Quietness and Medication Communication Are Consistent Weak Points; Scores Vary Meaningfully by Ownership Type

**Finding**

Of the seven HCAHPS linear dimensions tracked, **quietness at night** (mean 62.8)
is the only dimension below the 65-point "needs improvement" threshold, and
**medication communication** (mean 66.7) sits in the moderate range. Doctor
communication leads all dimensions at 80.7. Across ownership types, the three
proprietary hospitals in this sample outperform government and non-profit hospitals
on star rating (3.33 vs 2.43–2.83), though the small proprietary sample (n=3) limits
inference.

**Evidence** *(synthetic data — methodology illustration)*

```
HCAHPS dimension scores (mean ± SD, scale 0–100):
  Doctor Communication   : 80.7 ± 7.2   ✓ Strong
  Nurse Communication    : 77.6 ± 9.0   ✓ Strong
  Cleanliness            : 73.2 ± 9.3   ✓ Moderate-high
  Overall Hospital Rating: 72.5 ± 11.0  ✓ Moderate
  Likelihood to Recommend: 72.7 ± 9.4   ✓ Moderate
  Medication Communication: 66.7 ± 9.5  ⚠ Moderate
  Quietness at Night     : 62.8 ± 9.9   ✗ Needs improvement

Star rating distribution (n=133 rated hospitals):
  1 star:  18  (13.5%)
  2 stars: 50  (37.6%)   ← largest group
  3 stars: 35  (26.3%)
  4 stars: 13  ( 9.8%)
  5 stars: 17  (12.8%)

Satisfaction by ownership (avg star rating):
  Proprietary:              3.33  (n=3)
  Government – State:       2.83  (n=18)
  Non-profit – Private:     2.69  (n=86)
  Non-profit – Other:       2.68  (n=19)
  Government – Local:       2.43  (n=7)

47 hospitals (26%) have no HCAHPS star rating reported.
```

**Business Interpretation**

The `satisfaction_by_ownership()` SQL query groups HCAHPS scores by ownership type,
revealing structural differences in patient experience. Two dimensions — quietness
and medication communication — stand out as actionable because they have targeted,
evidence-based interventions: noise-reduction protocols (quiet hours, staff training,
signage) and pharmacist-led discharge counselling. Critically, medication
miscommunication is a documented driver of preventable readmissions, especially for
HF and COPD patients — the same conditions identified in Finding 2 — creating a
compounding opportunity: addressing medication communication simultaneously improves
satisfaction scores and reduces readmission risk.

**Recommendation**

Patient experience officers should implement a structured "teach-back" medication
education programme at discharge, targeted first at heart failure and COPD patients.
Quiet hour protocols (lights-out, staff huddle relocation, noise badges for call
buttons) represent low-cost interventions with measurable HCAHPS score impact within
one survey cycle. Both initiatives should be tracked via the `med_comm_score` and
`quietness_score` columns in the satisfaction table.

---

## Finding 4 — Nearly One in Four Fully-Scored Hospitals Qualifies as a Dual Failure on Both Readmissions and Satisfaction

**Finding**

The `dual_failure_flag()` query compares each hospital against the state-average
thresholds for hospital-wide readmission rate (15.4%) and HCAHPS star rating (2.68).
**23 of 98 hospitals with complete data on both dimensions (23.5%) are dual failures**
— above average on readmissions and below average on patient satisfaction simultaneously.
A further 32 are readmission concerns only, and 28 are satisfaction concerns only,
leaving only 15 hospitals (15.3%) fully within benchmark on both metrics.

**Evidence** *(synthetic data — methodology illustration)*

```
State benchmarks (computed from NY sample):
  Mean hospital-wide readmission rate : 15.37%
  Mean HCAHPS star rating             : 2.68

Performance flag distribution (n=98 hospitals with complete data):
  Dual failure         :  23  (23.5%)  ← above-avg readm AND below-avg sat
  Readmission concern  :  32  (32.7%)  ← above-avg readm only
  Satisfaction concern :  28  (28.6%)  ← below-avg sat only
  Within benchmark     :  15  (15.3%)  ← neither flag

Cross-metric Pearson correlations (n=68 hospitals, three-table intersection):
  ED wait time × star rating      : r = −0.015  (negligible in synthetic data)
  HWR readmission × star rating   : r = +0.343  (note: reflects synthetic RNG,
                                                  not a clinical finding)
```

> **Note on correlations:** The positive HWR × star correlation in this synthetic
> dataset is an artifact of independent random generation, not a real clinical
> relationship. With real CMS data, published research consistently shows a negative
> association between readmission rates and patient satisfaction scores.

**Business Interpretation**

The dual-failure construct is the most actionable output of this pipeline because it
surfaces hospitals where two independent CMS reporting streams — one clinical, one
experiential — simultaneously point to underperformance. These facilities cannot
attribute poor scores to measurement noise or demographic mix alone. For state
regulators, dual-failure status is an evidence-based criterion for designating
facilities for targeted quality improvement plans. For payers, it identifies
hospitals where value-based payment adjustments are most likely to be applied.

**Recommendation**

The 23 dual-failure hospitals (with real data) should be prioritised for a joint
quality/experience improvement programme, combining clinical care transitions
redesign (targeting readmissions) with HCAHPS coaching (targeting satisfaction).
The `dual_failure_flag()` query should be re-run quarterly as a performance
dashboard — movement from `dual_failure` to `readmission_concern` or
`satisfaction_concern` is itself a meaningful milestone worth tracking and reporting.

---

## Finding 5 — Significant Data Gaps Exist That Limit System-Wide Quality Accountability

**Finding**

68.5% of hospitals have complete data across all three measure tables (ED, readmissions,
satisfaction). The remaining 31.5% are partial or minimal reporters, and 5 hospitals
appear only in the general information table. Critically, only **64% of hospitals
report ED wait time data**, meaning the ED component of the composite scorecard
is unavailable for 36% of facilities — a gap concentrated in non-acute-care facility
types.

**Evidence** *(synthetic data — methodology illustration)*

```
Data completeness by hospital (n=200):
  Complete  (3 tables) : 137  (68.5%)
  Partial   (2 tables) :  58  (29.0%)
  Minimal   (0–1 table):   5   (2.5%)

Key measure availability:
  OP_18b ED wait time  : 128 / 200  (64.0%)
  Hybrid HWR           : 148 / 200  (74.0%)
  HCAHPS star rating   : 133 / 200  (66.5%)

Hospitals excluded from composite scorecard (missing sat OR readm): 67 / 200

Heatmap insight (data_quality_heatmap.png):
  Psychiatric hospitals report ED and HCAHPS data less frequently
  than Acute Care or Critical Access types.
```

**Business Interpretation**

The `data_completeness()` LEFT JOIN query preserves all 200 hospitals regardless
of reporting status, enabling a census-complete view of who is and is not in the
measurement system. The 5 "minimal" facilities — present in the CMS general
information file but absent from all measure databases — are invisible to
quality-based payment adjustments. They represent a reporting infrastructure gap
rather than necessarily a performance gap. Partial reporters introduce a selection
bias risk: if hospitals with the worst performance are disproportionately less likely
to report, statewide averages will appear artificially favourable.

**Recommendation**

DOH quality programme staff should identify the 5 minimal-reporting facilities and
the 58 partial reporters by ownership type and geography. EHR incentive programmes,
reporting assistance, and targeted outreach to Critical Access Hospitals (which have
smaller administrative capacity) can improve coverage. From an analytics standpoint,
all queries in this pipeline use `LEFT JOIN` rather than `INNER JOIN` to preserve
the non-reporting facilities and make their absence explicit rather than silently
excluding them from summary statistics.

---

## Limitations

1. **Synthetic data throughout.** All findings in this document were derived from
   200 synthetic hospitals calibrated to approximate NY-state distributions but not
   generated from actual CMS records. No conclusions about specific NY hospitals
   should be drawn.

2. **Cross-metric correlations require real data to interpret.** The HWR × star
   correlation of +0.343 in the synthetic dataset is a random artefact; published
   literature using real CMS data reports the opposite sign.

3. **Composite scorecard is illustrative.** The 40/40/20 weighting for satisfaction,
   readmissions, and ED efficiency is analyst-defined and not endorsed by CMS. A
   real implementation would calibrate weights using published outcome research and
   stakeholder input.

4. **No risk adjustment applied.** CMS readmission measures are risk-adjusted in the
   source data (accounting for patient demographics and comorbidities); however, the
   satisfaction and ED measures are not. Direct comparisons across hospital types
   should account for case mix differences.

5. **Single time period.** This analysis uses a static snapshot. Trend analysis
   (quarter-over-quarter or year-over-year) would be required to distinguish
   structural underperformance from transient variation.

6. **Small ownership subgroups.** The proprietary hospital sample (n=3 in synthetic
   data) is too small for reliable inference. Ownership comparisons should be
   interpreted with caution until replicated on the full CMS dataset.

---

## Next Steps

| Priority | Action | Effort |
|---|---|---|
| 1 | **Download real CMS data** (`python setup_data.py`) and rerun entire pipeline | ~5 min |
| 2 | **Re-examine all findings** against real NY hospital data; update this document | ~2 hr |
| 3 | **Quarterly re-run automation** — schedule `data_agent.py` + `generate_visuals.py` after CMS quarterly refresh | Low |
| 4 | **Risk-stratify the dual-failure cohort** by hospital type, size, and geography to design targeted interventions | Medium |
| 5 | **Extend composite scorecard** with CMS star ratings and mortality measures to produce a more comprehensive quality index | Medium |
| 6 | **Interactive dashboard** — Streamlit app using existing `DataAgent` + `sql_queries` layer (deferred by design) | High |
| 7 | **Longitudinal analysis** — stack multiple CMS release years to measure improvement velocity by hospital | High |

---

*Generated by the Healthcare Operations Analytics pipeline.*
*Queries: `analytics/sql_queries.py` · ETL: `analytics/pipeline.py` · Charts: `images/` · Notebook: `notebooks/eda_hospitals.ipynb`*
