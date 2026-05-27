"""
setup_data.py — One-time download of CMS Hospital Compare data.

Fetches four datasets from data.cms.gov via paginated JSON API and saves
each as a parquet file in data/raw/.  Subsequent runs skip files that
already exist unless --force is passed.

Estimated runtime on first run: 2–5 minutes (325,000+ rows total).
All downstream analysis reads these cached files — you never need to
re-download unless the dataset is updated.

Usage:
    python setup_data.py              # download all missing tables
    python setup_data.py --force      # re-download everything
    python setup_data.py --table hcahps   # download one table only
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import pandas as pd

from config import (
    CMS_API_BASE,
    CMS_PAGE_SIZE,
    CMS_REQUEST_DELAY,
    CMS_TIMEOUT,
    DATASET_HOSPITAL_GENERAL,
    DATASET_TIMELY_CARE,
    DATASET_READMISSIONS,
    DATASET_HCAHPS,
    RAW_HOSPITAL_GENERAL,
    RAW_TIMELY_CARE,
    RAW_READMISSIONS,
    RAW_HCAHPS,
    DATA_RAW,
)

# Ordered list of (short_name, dataset_id, label, output_path)
_DATASETS: list[tuple[str, str, str, Path]] = [
    ("general",     DATASET_HOSPITAL_GENERAL, "Hospital General Info",     RAW_HOSPITAL_GENERAL),
    ("timely_care", DATASET_TIMELY_CARE,      "Timely & Effective Care",   RAW_TIMELY_CARE),
    ("readmissions",DATASET_READMISSIONS,     "Unplanned Hospital Visits", RAW_READMISSIONS),
    ("hcahps",      DATASET_HCAHPS,           "HCAHPS Patient Experience", RAW_HCAHPS),
]


def fetch_dataset(dataset_id: str, label: str) -> pd.DataFrame:
    """Fetch every row from a CMS DKAN dataset via paginated API.

    Parameters
    ----------
    dataset_id:
        CMS dataset identifier, e.g. ``"xubh-q36u"``.
    label:
        Human-readable name printed to the console during download.

    Returns
    -------
    DataFrame containing all rows from the dataset.

    Raises
    ------
    SystemExit
        On network error or malformed JSON (after printing a helpful message).
    """
    base_url = f"{CMS_API_BASE}/{dataset_id}/0"
    all_rows: list[dict] = []
    offset: int = 0
    total: int | None = None

    while True:
        url = f"{base_url}?limit={CMS_PAGE_SIZE}&offset={offset}"

        try:
            with urllib.request.urlopen(url, timeout=CMS_TIMEOUT) as resp:
                payload: dict = json.load(resp)
        except urllib.error.URLError as exc:
            print(f"\n  [ERROR] Network error at offset {offset}: {exc}", file=sys.stderr)
            print("  Check your internet connection and retry.", file=sys.stderr)
            sys.exit(1)
        except json.JSONDecodeError as exc:
            print(f"\n  [ERROR] Unexpected API response at offset {offset}: {exc}", file=sys.stderr)
            sys.exit(1)

        if total is None:
            total = payload.get("count", 0)

        batch: list[dict] = payload.get("results", [])
        if not batch:
            break

        all_rows.extend(batch)
        offset += len(batch)

        pct = 100.0 * len(all_rows) / max(total, 1)
        print(
            f"\r    {label}: {len(all_rows):>7,} / {total:,}  ({pct:5.1f}%)",
            end="",
            flush=True,
        )

        if len(all_rows) >= total:
            break

        time.sleep(CMS_REQUEST_DELAY)

    print()  # newline after inline progress
    return pd.DataFrame(all_rows)


def download_table(short_name: str, dataset_id: str, label: str,
                   out_path: Path, force: bool) -> bool:
    """Download one CMS table and save as parquet.

    Returns True if downloaded, False if skipped.
    """
    if out_path.exists() and not force:
        size_kb = out_path.stat().st_size // 1024
        print(f"  ✓  {label}: already exists ({size_kb:,} KB) — skipping")
        return False

    print(f"  ↓  {label} [{dataset_id}]:")
    t0 = time.perf_counter()
    df = fetch_dataset(dataset_id, label)
    elapsed = time.perf_counter() - t0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_path, index=False)
    size_kb = out_path.stat().st_size // 1024
    print(
        f"    → Saved {len(df):,} rows  |  {size_kb:,} KB  |  {elapsed:.1f}s\n"
    )
    return True


def download_all(force: bool = False, only: str | None = None) -> None:
    """Download all (or one) CMS Hospital Compare tables.

    Parameters
    ----------
    force:
        Re-download even if parquet files already exist.
    only:
        If set, only download the table with this short name
        (general | timely_care | readmissions | hcahps).
    """
    targets = _DATASETS if only is None else [
        ds for ds in _DATASETS if ds[0] == only
    ]
    if not targets:
        valid = [ds[0] for ds in _DATASETS]
        print(f"[ERROR] Unknown table '{only}'.  Valid options: {valid}", file=sys.stderr)
        sys.exit(1)

    print(f"\nCMS Hospital Compare — downloading {len(targets)} table(s) to {DATA_RAW}\n")
    t_start = time.perf_counter()
    n_downloaded = 0

    for short_name, dataset_id, label, out_path in targets:
        if download_table(short_name, dataset_id, label, out_path, force):
            n_downloaded += 1

    total_elapsed = time.perf_counter() - t_start
    print(f"\n{'─' * 55}")
    print(f"  {n_downloaded} table(s) downloaded in {total_elapsed:.1f}s")
    print(f"  Run  python data_agent.py  to build NY-filtered processed tables.")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download CMS Hospital Compare datasets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Tables available via --table:\n"
            "  general      Hospital General Information (~5K rows)\n"
            "  timely_care  Timely & Effective Care (~138K rows)\n"
            "  readmissions Unplanned Hospital Visits (~67K rows)\n"
            "  hcahps       HCAHPS Patient Experience (~326K rows)\n"
        ),
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-download tables even if parquet files already exist.",
    )
    parser.add_argument(
        "--table", metavar="NAME",
        help="Download only one table (general | timely_care | readmissions | hcahps).",
    )
    args = parser.parse_args()
    download_all(force=args.force, only=args.table)


if __name__ == "__main__":
    main()
