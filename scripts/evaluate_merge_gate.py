"""Evaluate the merge gate for one run directory and write merge_gate_result.json.

Usage:
  python scripts/evaluate_merge_gate.py --policy governance/policy.json --run-dir reports/runs/<run-id>
Exit codes: 0 APPROVED, 1 BLOCKED, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluator import Inputs, evaluate  # noqa: E402
from run_artifacts import PathViolation, classify_path, confine  # noqa: E402

DOCS = ("provenance_status.json", "validation_summary.json", "status_checks.json")


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--policy", required=True)
    ap.add_argument("--run-dir", required=True, help="repo-relative, e.g. reports/runs/<run-id>")
    ap.add_argument("--root", default=".", help="repository root (default: cwd)")
    ap.add_argument("--output", help="where to write the result (default: <run-dir>/merge_gate_result.json)")
    a = ap.parse_args(argv)
    run_dir = a.run_dir.rstrip("/")
    if classify_path(run_dir + "/x", "reports/runs"):
        print(f"run dir must be reports/runs/<run-id>: {run_dir!r}", file=sys.stderr)
        return 2
    try:
        root = confine(a.root)
        policy_path = confine(a.policy, root)
        out = confine(a.output, root) if a.output else confine(f"{run_dir}/merge_gate_result.json", root)
        docs = [_load(confine(f"{run_dir}/{n}", root)) for n in DOCS]
    except PathViolation as exc:
        print(exc, file=sys.stderr)
        return 2
    result = evaluate(Inputs(policy=_load(policy_path), provenance=docs[0], summary=docs[1], status=docs[2], root=root))
    with open(out, "x", encoding="utf-8") as fh:  # never overwrite a recorded decision
        json.dump(result, fh, indent=2)
        fh.write("\n")
    print(f"{result['decision']} ({len(result['reasons'])} reason(s)) -> {out}")
    for r in result["reasons"]:
        print(f"  [{r['control']}] {r['code']}: {r['message']}")
    return 0 if result["decision"] == "APPROVED" else 1


if __name__ == "__main__":
    sys.exit(main())
