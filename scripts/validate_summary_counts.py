"""Cross-field checks for validation_summary.json that JSON Schema cannot express.

Usage: python scripts/validate_summary_counts.py path/to/validation_summary.json [--policy policy.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_artifacts import confine  # noqa: E402


def count_problems(summary: dict, policy: dict | None = None) -> list[tuple[str, str]]:
    """Return (code, message) problems. Policy-dependent checks run only when a policy is given."""
    out: list[tuple[str, str]] = []
    g = summary.get
    ints = all(isinstance(g(k), int) and not isinstance(g(k), bool)
               for k in ("total_tests", "passed", "failed", "p0_total", "p0_passed", "warnings"))
    if not ints:
        return [("COUNTS_INVALID", "count fields must be integers")]
    if g("passed") + g("failed") != g("total_tests"):
        out.append(("COUNTS_INCONSISTENT", f"passed ({g('passed')}) + failed ({g('failed')}) != total_tests ({g('total_tests')})"))
    if g("p0_total") > g("total_tests") or g("p0_passed") > g("passed"):
        out.append(("COUNTS_INCONSISTENT", "P0 counts exceed overall counts "
                    f"(p0_total {g('p0_total')}/total {g('total_tests')}, p0_passed {g('p0_passed')}/passed {g('passed')})"))
    if g("p0_passed") > g("p0_total"):
        out.append(("COUNTS_INCONSISTENT", f"p0_passed ({g('p0_passed')}) > p0_total ({g('p0_total')})"))
    if g("total_tests") == 0:
        out.append(("NO_TESTS", "total_tests is 0"))
    if g("failed") > 0:
        out.append(("TESTS_FAILED", f"{g('failed')} test(s) failed"))
    if policy is not None:
        if policy.get("require_all_p0", True) and g("p0_passed") < g("p0_total"):
            out.append(("P0_INCOMPLETE", f"p0_passed ({g('p0_passed')}) < p0_total ({g('p0_total')})"))
        if g("warnings") > policy.get("warning_budget", 0):
            out.append(("WARNING_BUDGET_EXCEEDED", f"warnings ({g('warnings')}) > budget ({policy.get('warning_budget')})"))
        cov = g("coverage_percent")
        if not isinstance(cov, (int, float)) or isinstance(cov, bool) or cov < policy.get("coverage_threshold", 100):
            out.append(("COVERAGE_BELOW_THRESHOLD", f"coverage ({cov}) < threshold ({policy.get('coverage_threshold')})"))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("summary")
    ap.add_argument("--policy")
    a = ap.parse_args(argv)
    with open(confine(a.summary), encoding="utf-8") as fh:
        summary = json.load(fh)
    policy = None
    if a.policy:
        with open(confine(a.policy), encoding="utf-8") as fh:
            policy = json.load(fh)
    problems = count_problems(summary, policy)
    for code, msg in problems:
        print(f"{code}: {msg}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
