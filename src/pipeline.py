"""pipeline.py — run the full OmniRetail pipeline with a single command.

Usage (from the project root):
    python src/pipeline.py

Stages executed in order:
  1. src/ingest.py        — load raw files, clean, build curated tables, write dq_log
  2. src/quality_checks.py — produce DQ report and exceptions.csv
  3. src/reporting.py     — write business_answers.md
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STAGES = [
    ("Ingestion & Cleaning",   ROOT / "src" / "ingest.py"),
    ("Data Quality Report",    ROOT / "src" / "quality_checks.py"),
    ("Business Analytics",     ROOT / "src" / "reporting.py"),
]


def main() -> None:
    for label, script in STAGES:
        print(f"\n{'=' * 52}")
        print(f"  Stage: {label}")
        print(f"{'=' * 52}\n")
        result = subprocess.run([sys.executable, str(script)])
        if result.returncode != 0:
            print(f"\nERROR: {script.name} failed (exit {result.returncode}). Stopping.")
            sys.exit(result.returncode)

    print(f"\n{'=' * 52}")
    print("  Pipeline complete")
    print(f"{'=' * 52}")
    print("  outputs/data_quality_report.md - DQ report")
    print("  outputs/business_answers.md    - Analytics answers")
    print("  outputs/exceptions.csv         - Spec-compliant exception log")
    print("  outputs/curated.sqlite         - Queryable curated database")


if __name__ == "__main__":
    main()
