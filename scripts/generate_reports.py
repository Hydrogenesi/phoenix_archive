"""Dashboard, history, trend, badge and provenance report (Phase 5).

Reads ONLY reports/runs/*/merge_gate_result.json (schema-valid ones). Nothing else
feeds the dashboard, so it can never disagree with the gate.
Outputs (into --out, default reports/dashboard/): history.json, trend.json, badge.svg,
dashboard.md, provenance.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from governance_schemas import schema_errors  # noqa: E402
from run_artifacts import confine  # noqa: E402

COLORS = {"APPROVED": "#2e7d32", "BLOCKED": "#c62828", "UNKNOWN": "#757575"}


def load_results(runs_root: Path) -> tuple[list[dict], list[str]]:
    results, rejected = [], []
    for f in sorted(runs_root.glob("*/merge_gate_result.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            rejected.append(f"{f}: not JSON")
            continue
        errs = schema_errors("merge_gate_result", doc)
        if errs or doc["run_id"] != f.parent.name:
            rejected.append(f"{f}: {'; '.join(errs) or 'run_id does not match directory'}")
            continue
        results.append(doc)
    results.sort(key=lambda d: d["evaluated_at"])
    return results, rejected


def history(results):
    return [{k: r[k] for k in ("run_id", "commit_sha", "evaluated_at", "decision", "policy_id", "workflow_url")}
            | {"reason_codes": sorted({x["code"] for x in r["reasons"]})} for r in results]


def trend(results, window: int):
    recent = results[-window:]
    approved = sum(r["decision"] == "APPROVED" for r in recent)
    fails: dict[str, int] = {}
    for r in recent:
        for c, v in r["controls"].items():
            fails[c] = fails.get(c, 0) + (v == "FAIL")
    return {"window": window, "runs": len(recent), "approved": approved,
            "approval_rate": round(approved / len(recent), 4) if recent else None,
            "control_failures": dict(sorted(fails.items()))}


def badge(decision: str) -> str:
    label, value = "merge gate", decision.lower()
    lw, vw = 74, 8 * len(value) + 12
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + vw}" height="20" role="img" aria-label="{label}: {value}">'
            f'<rect width="{lw}" height="20" fill="#555"/><rect x="{lw}" width="{vw}" height="20" fill="{COLORS[decision]}"/>'
            f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
            f'<text x="{lw / 2}" y="14">{label}</text><text x="{lw + vw / 2}" y="14">{escape(value)}</text></g></svg>\n')


def dashboard_md(results, tr, rejected):
    latest = results[-1] if results else None
    lines = ["# Merge gate dashboard", "", "_Generated from merge_gate_result.json files only._", ""]
    if not latest:
        lines += ["No gate results yet."]
    else:
        lines += [f"**Latest:** {latest['decision']} for `{latest['commit_sha'][:7]}` "
                  f"([run]({latest['workflow_url']}), {latest['evaluated_at']})", "",
                  "| Control | Status |", "|---|---|"]
        lines += [f"| {c} | {v} |" for c, v in latest["controls"].items()]
        if latest["reasons"]:
            lines += ["", "**Why blocked**", ""] + [f"- `{r['code']}` ({r['control']}): {r['message']}" for r in latest["reasons"]]
        rate = "n/a" if tr["approval_rate"] is None else f"{tr['approval_rate']:.0%}"
        lines += ["", f"**Trend (last {tr['runs']} runs):** {tr['approved']} approved, approval rate {rate}", "",
                  "| Run | Commit | Decision | Reasons |", "|---|---|---|---|"]
        for r in reversed(results[-20:]):
            lines.append(f"| [{r['run_id']}]({r['workflow_url']}) | `{r['commit_sha'][:7]}` | {r['decision']} | "
                         f"{', '.join(sorted({x['code'] for x in r['reasons']})) or '-'} |")
    if rejected:
        lines += ["", f"**Ignored {len(rejected)} malformed result file(s).**"]
    return "\n".join(lines) + "\n"


def provenance_md(results):
    lines = ["# Provenance report", "", "| Run | Policy | Policy SHA-256 | Provenance | Artifact | Paths |", "|---|---|---|---|---|---|"]
    for r in reversed(results):
        c = r["controls"]
        lines.append(f"| {r['run_id']} | {r['policy_id']} | `{r['policy_sha256'][:12]}` | {c['provenance']} | {c['artifact']} | {c['paths']} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs-root", default="reports/runs")
    ap.add_argument("--out", default="reports/dashboard")
    ap.add_argument("--window", type=int, default=30)
    a = ap.parse_args(argv)
    results, rejected = load_results(confine(a.runs_root))
    out = confine(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tr = trend(results, a.window)
    (out / "history.json").write_text(json.dumps(history(results), indent=2) + "\n")
    (out / "trend.json").write_text(json.dumps(tr, indent=2) + "\n")
    (out / "badge.svg").write_text(badge(results[-1]["decision"] if results else "UNKNOWN"))
    (out / "dashboard.md").write_text(dashboard_md(results, tr, rejected))
    (out / "provenance.md").write_text(provenance_md(results))
    for msg in rejected:
        print(f"ignored: {msg}", file=sys.stderr)
    print(f"{len(results)} result(s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
