#!/usr/bin/env python3
"""Master Refresh Command for LLM & RAG Evaluation Excel Workbooks.

Regenerates both Excel workbooks using the latest saved JSON evaluation results
and checkpoints:
  1. LLM_RAG_Evaluation/reports/Gemma4_e2b_Evaluation_Results.xlsx (10 sheets)
  2. LLM_RAG_Evaluation/reports/Qwen_vs_Gemma_Comparison.xlsx (6 sheets)

Safely reads completed checkpoints even if evaluation is actively running.
Never reruns generation or DeepEval.
Never modifies or overwrites the underlying evaluation results.

Usage:
  backend/.venv/bin/python LLM_RAG_Evaluation/scripts/refresh_excel_reports.py
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# Paths
REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "scripts"
PYTHON_BIN = REPO_ROOT / "backend" / ".venv" / "bin" / "python"
if not PYTHON_BIN.exists():
    PYTHON_BIN = Path(sys.executable)

QWEN_SCRIPT = SCRIPTS_DIR / "generate_excel_report.py"
GEMMA_SCRIPT = SCRIPTS_DIR / "generate_gemma4_e2b_excel.py"
COMPARISON_SCRIPT = SCRIPTS_DIR / "generate_comparison_excel.py"
OUTPUT_DIR = REPO_ROOT / "LLM_RAG_Evaluation" / "reports"


def run_script(script_path: Path, label: str) -> bool:
    print(f"\n[{datetime.now().strftime('%H:%M:%S')}] 🔄 Refreshing {label}...")
    t0 = time.perf_counter()
    res = subprocess.run(
        [str(PYTHON_BIN), str(script_path)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True
    )
    duration = time.perf_counter() - t0
    if res.returncode == 0:
        print(f"  {res.stdout.strip()}")
        print(f"  ✅ Completed {label} in {duration:.2f}s")
        return True
    else:
        print(f"  ❌ Error refreshing {label} (exit code {res.returncode}):")
        print(res.stderr.strip() or res.stdout.strip())
        return False


def main():
    print("=" * 78)
    print("AI Tutor Offline — LLM & RAG Evaluation Report Refresh")
    print(f"Execution Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S IST')}")
    print("=" * 78)

    qwen_ok = run_script(QWEN_SCRIPT, "Qwen 3.5:2B Evaluation Workbook (10 sheets)")
    gemma_ok = run_script(GEMMA_SCRIPT, "Gemma 4:e2b Evaluation Workbook (10 sheets)")
    comp_ok = run_script(COMPARISON_SCRIPT, "Qwen vs. Gemma Comparison Workbook (6 sheets)")

    print("\n" + "=" * 78)
    if qwen_ok and gemma_ok and comp_ok:
        print("🎉 SUCCESS: All Excel evaluation workbooks refreshed successfully!")
        print(f"   1. {OUTPUT_DIR / 'LLM_RAG_Evaluation_Results.xlsx'}")
        print(f"   2. {OUTPUT_DIR / 'Gemma4_e2b_Evaluation_Results.xlsx'}")
        print(f"   3. {OUTPUT_DIR / 'Qwen_vs_Gemma_Comparison.xlsx'}")
    else:
        print("⚠️ Completed with warnings/errors. Please inspect the log above.")
    print("=" * 78)


if __name__ == "__main__":
    main()
