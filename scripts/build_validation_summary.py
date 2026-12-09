"""Build validation_summary.json from a pytest JUnit XML report and a coverage.py JSON report.

P0 tests are those whose classname matches --p0-pattern (default: the governance suite).
Usage:
  python scripts/build_validation_summary.py --junit junit.xml --coverage coverage.json \
      --run-id <id> --commit-sha <sha> --output validation_summary.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from defusedxml import ElementTree as ET  # rejects entity expansion and external entities (XXE)
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_artifacts import confine  # noqa: E402


def summarize(junit_path: str, coverage_path: str | None, p0_pattern: str, warnings: int) -> dict:
    root = ET.parse(confine(junit_path)).getroot()
    cases = root.iter("testcase")
    p0 = re.compile(p0_pattern)
    total = passed = failed = p0_total = p0_passed = 0
    for c in cases:
        is_p0 = bool(p0.search(c.get("classname", "")))
        if c.find("skipped") is not None:
            if is_p0:  # a skipped P0 test is an unmet control: count it, never as passed
                total += 1
                failed += 1
                p0_total += 1
            continue
        ok = c.find("failure") is None and c.find("error") is None
        total += 1
        passed += ok
        failed += not ok
        if is_p0:
            p0_total += 1
            p0_passed += ok
    cov = 0.0
    if coverage_path:
        with open(confine(coverage_path), encoding="utf-8") as fh:
            cov = round(float(json.load(fh)["totals"]["percent_covered"]), 2)
    return {"total_tests": total, "passed": passed, "failed": failed, "p0_total": p0_total,
            "p0_passed": p0_passed, "warnings": warnings, "coverage_percent": cov}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--junit", required=True)
    ap.add_argument("--coverage")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--commit-sha", required=True)
    ap.add_argument("--p0-pattern", default=r"^tests\.governance\.")
    ap.add_argument("--warnings", type=int, default=0)
    ap.add_argument("--output", required=True)
    a = ap.parse_args(argv)
    doc = {"governance_version": "1.0", "run_id": a.run_id, "commit_sha": a.commit_sha,
           "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           **summarize(a.junit, a.coverage, a.p0_pattern, a.warnings)}
    with open(confine(a.output), "x", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    print(json.dumps(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
