import json

import pytest

from tests import schema_helper  # noqa: F401
import build_validation_summary as bvs
import validate_summary_counts as vsc
import collect_status_checks as csc
import generate_reports as gr
import seal_run
from evaluator import evaluate
from governance_schemas import schema_errors
from run_artifacts import write_artifact

SHA = "4f2a9c1e8b7d6a5f4e3d2c1b0a9f8e7d6c5b4a39"

JUNIT = """<?xml version="1.0"?><testsuites><testsuite>
<testcase classname="tests.governance.test_x" name="a"/>
<testcase classname="tests.governance.test_x" name="b"><failure/></testcase>
<testcase classname="tests.phoenix.test_y" name="c"/>
<testcase classname="tests.phoenix.test_y" name="d"><skipped/></testcase>
<testcase classname="tests.phoenix.test_y" name="e"><error/></testcase>
</testsuite></testsuites>"""


def test_build_validation_summary(tmp_path):
    j = tmp_path / "junit.xml"
    j.write_text(JUNIT)
    c = tmp_path / "cov.json"
    c.write_text(json.dumps({"totals": {"percent_covered": 87.456}}))
    s = bvs.summarize(str(j), str(c), r"^tests\.governance\.", 2)
    assert s == {"total_tests": 4, "passed": 2, "failed": 2, "p0_total": 2, "p0_passed": 1,
                 "warnings": 2, "coverage_percent": 87.46}


def test_skipped_p0_counts_as_incomplete(tmp_path):
    j = tmp_path / "junit.xml"
    j.write_text('''<?xml version="1.0"?><testsuites><testsuite>
<testcase classname="tests.governance.test_x" name="a"/>
<testcase classname="tests.governance.test_x" name="b"><skipped/></testcase>
</testsuite></testsuites>''')
    s = bvs.summarize(str(j), None, r"^tests\.governance\.", 0)
    assert (s["p0_total"], s["p0_passed"], s["failed"]) == (2, 1, 1)
    assert "P0_INCOMPLETE" in {c for c, _ in vsc.count_problems(
        dict(s), {"coverage_threshold": 0, "warning_budget": 0, "require_all_p0": True})}


def test_collect_status_checks_maps_results():
    needs = {"schema-tests": {"result": "success"}, "lint": {"result": "skipped"}, "x": {"result": "cancelled"}}
    legs = [{"check": "integration-suite", "key": "py3.12", "result": "failure"},
            {"check": "integration-suite", "key": "py3.11", "result": "success"}]
    checks = {c["name"]: c for c in csc.collect(needs, legs)}
    assert checks["schema-tests"]["status"] == "PASS"
    assert checks["lint"]["status"] == "SKIPPED"
    assert checks["x"]["status"] == "FAIL"
    assert checks["integration-suite"]["status"] == "FAIL"  # leg without a job result
    assert [m["key"] for m in checks["integration-suite"]["matrix"]] == ["py3.11", "py3.12"]


def test_collect_status_checks_cli(tmp_path):
    n = tmp_path / "needs.json"
    n.write_text(json.dumps({"schema-tests": {"result": "success"}}))
    out = tmp_path / "status.json"
    rid = "20261207T080000Z-4f2a9c1-1"
    assert csc.main(["--needs-json", str(n), "--run-id", rid, "--commit-sha", SHA, "--output", str(out)]) == 0
    assert schema_errors("status_checks", json.loads(out.read_text())) == []


def test_seal_run_cli_full_flow(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    srcs = {}
    for name, body in (("validation_summary.json", "{}"), ("status_checks.json", "{}"), ("environment.tar.gz", "env")):
        p = root / "staging" / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(body)
        srcs[name] = str(p)
    assert seal_run.main(["--root", str(root), "init", "--commit-sha", SHA]) == 0
    rid = capsys.readouterr().out.strip()
    args = ["--root", str(root), "seal", "--run-id", rid]
    for s in srcs.values():
        args += ["--artifact", s]
    assert seal_run.main(args) == 0
    assert seal_run.main(["--root", str(root), "provenance", "--run-id", rid, "--commit-sha", SHA,
                          "--workflow-url", "https://github.com/a/b/actions/runs/1",
                          "--history-valid", "true"]) == 0
    prov = json.loads((root / "reports" / "runs" / rid / "provenance_status.json").read_text())
    assert schema_errors("provenance_status", prov) == []
    assert prov["signature"] == {"present": False, "valid": False, "method": "none"}
    assert prov["environment_archive"]["path"].endswith("/environment.tar.gz")


def test_reports_reflect_gate_results_only(run, tmp_path):
    r1 = evaluate(run.inputs(), evaluated_at="2026-12-07T08:05:00Z")
    write_artifact(run.root, run.run_dir, "merge_gate_result.json", r1)
    # a junk result elsewhere is ignored, not counted
    bad = run.root / "reports" / "runs" / "junk"
    bad.mkdir()
    (bad / "merge_gate_result.json").write_text('{"decision": "APPROVED"}')
    out = tmp_path / "dash"
    assert gr.main(["--runs-root", str(run.root / "reports" / "runs"), "--out", str(out)]) == 0
    hist = json.loads((out / "history.json").read_text())
    assert [h["decision"] for h in hist] == ["APPROVED"]
    assert "approved" in (out / "badge.svg").read_text()
    md = (out / "dashboard.md").read_text()
    assert "Latest:** APPROVED" in md
    assert "Ignored 1 malformed" in md
    assert json.loads((out / "trend.json").read_text())["approval_rate"] == 1.0


def test_badge_blocked():
    assert "#c62828" in gr.badge("BLOCKED")


def test_build_validation_summary_cli(tmp_path):
    j = tmp_path / "junit.xml"
    j.write_text(JUNIT)
    out = tmp_path / "s.json"
    rid = "20261207T080000Z-4f2a9c1-1"
    assert bvs.main(["--junit", str(j), "--run-id", rid, "--commit-sha", SHA, "--output", str(out)]) == 0
    assert schema_errors("validation_summary", json.loads(out.read_text())) == []


def test_validate_summary_counts_cli(tmp_path):
    import validate_summary_counts as vsc
    s = tmp_path / "s.json"
    s.write_text(json.dumps({"total_tests": 3, "passed": 3, "failed": 0, "p0_total": 1, "p0_passed": 1,
                             "warnings": 9, "coverage_percent": 50}))
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"coverage_threshold": 80, "warning_budget": 5, "require_all_p0": True}))
    assert vsc.main([str(s)]) == 0
    assert vsc.main([str(s), "--policy", str(p)]) == 1


def test_build_validation_summary_rejects_xml_entities(tmp_path):
    from defusedxml import EntitiesForbidden
    j = tmp_path / "bomb.xml"
    j.write_text('<?xml version="1.0"?><!DOCTYPE t [<!ENTITY a "aaaa">]><testsuites>&a;</testsuites>')
    with pytest.raises(EntitiesForbidden):
        bvs.summarize(str(j), None, ".", 0)


def test_collect_status_checks_cli_reads_legs_dir(tmp_path):
    n = tmp_path / "needs.json"
    n.write_text(json.dumps({"integration-suite": {"result": "success"}}))
    leg = tmp_path / "inputs" / "leg-integration-suite-3.12" / "legs" / "r.json"
    leg.parent.mkdir(parents=True)
    leg.write_text(json.dumps({"check": "integration-suite", "key": "py3.12", "result": "failure"}))
    out = tmp_path / "status.json"
    rid = "20261207T080000Z-4f2a9c1-1"
    assert csc.main(["--needs-json", str(n), "--legs-dir", "inputs", "--run-id", rid,
                     "--commit-sha", SHA, "--output", str(out)]) == 0
    check = json.loads(out.read_text())["checks"][0]
    assert check["matrix"] == [{"key": "py3.12", "status": "FAIL"}]
