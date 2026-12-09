"""Build status_checks.json from GitHub Actions job results.

Input is the JSON of the `needs` context (`${{ toJSON(needs) }}`), optionally plus
matrix leg results written by each leg as {"check": ..., "key": ..., "result": ...} files.
GitHub results map: success -> PASS, skipped -> SKIPPED, failure/cancelled/anything else -> FAIL.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

RESULT_MAP = {"success": "PASS", "skipped": "SKIPPED"}


def to_status(result: str) -> str:
    return RESULT_MAP.get(result, "FAIL")


def collect(needs: dict, legs: list[dict]) -> list[dict]:
    checks: dict[str, dict] = {}
    for job, info in sorted(needs.items()):
        checks[job] = {"name": job, "status": to_status((info or {}).get("result", ""))}
    for leg in legs:
        name = leg["check"]
        entry = checks.setdefault(name, {"name": name, "status": "FAIL"})  # a leg with no job result is suspicious
        entry.setdefault("matrix", []).append({"key": str(leg["key"]), "status": to_status(leg.get("result", ""))})
    for c in checks.values():
        if "matrix" in c:
            c["matrix"].sort(key=lambda m: m["key"])
    return list(checks.values())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--needs-json", required=True, help="file containing toJSON(needs)")
    ap.add_argument("--legs-dir", default="", help="directory holding leg-*/<file>.json matrix leg results")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--commit-sha", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args(argv)
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    from governance_schemas import schema_errors
    from run_artifacts import confine
    with open(confine(a.needs_json), encoding="utf-8") as fh:
        needs = json.load(fh)
    legs = []
    legs_dir = confine(a.legs_dir) if a.legs_dir else None
    for path in sorted(legs_dir.glob("leg-*/**/*.json")) if legs_dir else []:
        with open(confine(path, legs_dir), encoding="utf-8") as fh:
            legs.append(json.load(fh))
    doc = {"governance_version": "1.0", "run_id": a.run_id, "commit_sha": a.commit_sha,
           "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "checks": collect(needs, legs)}
    errs = schema_errors("status_checks", doc)
    if errs:
        print("status_checks.json failed its schema:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 1
    with open(confine(a.output), "x", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    for c in doc["checks"]:
        legs = ", ".join(f"{m['key']}={m['status']}" for m in c.get("matrix", []))
        print(f"{c['name']}: {c['status']}" + (f" [{legs}]" if legs else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
