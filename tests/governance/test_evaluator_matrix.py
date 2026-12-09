"""Evaluator test matrix EV-001 .. EV-030. Each case starts from a fully compliant sealed run."""
import pytest

from evaluator import evaluate, finalize
from governance_schemas import schema_errors


def codes(result):
    return {r["code"] for r in result["reasons"]}


def blocked_with(result, *expected):
    assert result["decision"] == "BLOCKED", result
    assert schema_errors("merge_gate_result", result) == []
    missing = set(expected) - codes(result)
    assert not missing, f"expected {missing}, got {codes(result)}"


def _mutate(run, fn):
    inp = run.inputs()
    fn(inp, run)
    return evaluate(inp)


# --- Happy path ---------------------------------------------------------------------------

def test_ev001_all_controls_pass(run):
    r = evaluate(run.inputs())
    assert r["decision"] == "APPROVED", r["reasons"]
    assert set(r["controls"].values()) == {"PASS"}
    assert schema_errors("merge_gate_result", r) == []


# --- Validation ---------------------------------------------------------------------------

def test_ev002_failed_tests(run):
    def f(i, _): i.summary.update(passed=118, failed=2)
    blocked_with(_mutate(run, f), "TESTS_FAILED")


def test_ev003_coverage_below_threshold(run):
    def f(i, _): i.summary["coverage_percent"] = 79.9
    blocked_with(_mutate(run, f), "COVERAGE_BELOW_THRESHOLD")


def test_ev004_p0_incomplete(run):
    def f(i, _): i.summary["p0_passed"] = 11
    blocked_with(_mutate(run, f), "P0_INCOMPLETE")


def test_ev005_warning_budget_exceeded(run):
    def f(i, _): i.summary["warnings"] = 11
    blocked_with(_mutate(run, f), "WARNING_BUDGET_EXCEEDED")


# --- Artifact -----------------------------------------------------------------------------

def test_ev006_manifest_missing(run):
    run.file("manifest.json").chmod(0o644)
    run.file("manifest.json").unlink()
    blocked_with(evaluate(run.inputs()), "MANIFEST_MISSING")


def test_ev007_manifest_verification_fails(run):
    def f(i, _): i.provenance["manifest"]["sha256"] = "c" * 64
    blocked_with(_mutate(run, f), "MANIFEST_INVALID")


def test_ev007b_required_artifact_not_in_manifest(run):
    def f(i, _): i.policy["required_artifacts"].append("dashboard.html")
    blocked_with(_mutate(run, f), "MANIFEST_INVALID")


def test_ev008_sha_verification_fails(run):
    run.tamper("validation_summary.json", b'{"tampered": true}')
    blocked_with(evaluate(run.inputs()), "SHA_MISMATCH")


# --- Provenance ---------------------------------------------------------------------------

def test_ev009_signature_missing(run):
    def f(i, _): i.provenance["signature"].update(present=False, valid=False, method="none")
    blocked_with(_mutate(run, f), "SIGNATURE_MISSING")


def test_ev010_signature_invalid(run):
    def f(i, _): i.provenance["signature"]["valid"] = False
    blocked_with(_mutate(run, f), "SIGNATURE_INVALID")


def test_ev011_history_validation_fails(run):
    def f(i, _): i.provenance["history_valid"] = False
    blocked_with(_mutate(run, f), "HISTORY_INVALID")


def test_ev012_environment_archive_missing(run):
    def f(i, _): i.provenance["environment_archive"] = None
    blocked_with(_mutate(run, f), "ENVIRONMENT_ARCHIVE_MISSING")


def test_ev012b_environment_archive_file_gone(run):
    run.file("environment.tar.gz").chmod(0o644)
    run.file("environment.tar.gz").unlink()
    blocked_with(evaluate(run.inputs()), "ENVIRONMENT_ARCHIVE_MISSING")


# --- Status checks ------------------------------------------------------------------------

def test_ev013_required_check_missing(run):
    def f(i, _): i.status["checks"] = [c for c in i.status["checks"] if c["name"] != "evaluator-tests"]
    blocked_with(_mutate(run, f), "REQUIRED_CHECK_MISSING")


def test_ev014_required_check_fail(run):
    def f(i, _): i.status["checks"][0]["status"] = "FAIL"
    blocked_with(_mutate(run, f), "REQUIRED_CHECK_FAILED")


def test_ev015_matrix_aggregate_fail(run):
    def f(i, _): i.status["checks"][2]["matrix"][1]["status"] = "FAIL"
    blocked_with(_mutate(run, f), "MATRIX_AGGREGATE_FAIL")


# --- Schema -------------------------------------------------------------------------------

def test_ev016_provenance_schema_invalid(run):
    def f(i, _): i.provenance["unexpected"] = 1
    blocked_with(_mutate(run, f), "SCHEMA_PROVENANCE_INVALID")


def test_ev017_validation_summary_invalid(run):
    def f(i, _): i.summary["coverage_percent"] = "high"
    blocked_with(_mutate(run, f), "SCHEMA_SUMMARY_INVALID")


def test_ev018_status_checks_invalid(run):
    def f(i, _): i.status["checks"][0]["status"] = "pass"
    blocked_with(_mutate(run, f), "SCHEMA_STATUS_CHECKS_INVALID")


def test_ev019_merge_gate_schema_invalid(run):
    good = evaluate(run.inputs())
    bad = dict(good, decision="MAYBE")
    r = finalize(bad)
    assert r["decision"] == "BLOCKED"
    assert "SCHEMA_MERGE_GATE_INVALID" in codes(r)
    assert r["controls"]["schema"] == "FAIL"


def test_ev019b_approved_with_reasons_is_rejected(run):
    good = evaluate(run.inputs())
    bad = dict(good, reasons=[{"code": "TESTS_FAILED", "control": "validation", "message": "x"}])
    assert finalize(bad)["decision"] == "BLOCKED"


# --- Paths --------------------------------------------------------------------------------

def test_ev020_artifact_outside_run_directory(run):
    def f(i, r): i.provenance["environment_archive"]["path"] = "reports/runs/other-run/environment.tar.gz"
    blocked_with(_mutate(run, f), "PATH_OUTSIDE_RUN_DIR")


def test_ev020b_symlink_escape(run, tmp_path):
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    link = run.file("escape.bin")
    link.symlink_to(outside)
    def f(i, r): i.provenance["environment_archive"]["path"] = f"{r.run_dir}/escape.bin"
    blocked_with(_mutate(run, f), "PATH_OUTSIDE_RUN_DIR")


def test_ev021_path_traversal(run):
    def f(i, r): i.provenance["manifest"]["path"] = f"{r.run_dir}/../../../etc/passwd"
    blocked_with(_mutate(run, f), "PATH_TRAVERSAL")


def test_ev022_absolute_artifact_path(run):
    def f(i, _): i.provenance["environment_archive"]["path"] = "/etc/passwd"
    blocked_with(_mutate(run, f), "PATH_ABSOLUTE")


# --- Contract -----------------------------------------------------------------------------

def test_ev023_governance_version_invalid(run):
    def f(i, _): i.summary["governance_version"] = "9.9"
    blocked_with(_mutate(run, f), "GOVERNANCE_VERSION_INVALID")


def test_ev024_governance_version_missing(run):
    def f(i, _): del i.provenance["governance_version"]
    blocked_with(_mutate(run, f), "GOVERNANCE_VERSION_MISSING")


# --- Metadata -----------------------------------------------------------------------------

def test_ev025_run_id_missing(run):
    def f(i, _): del i.status["run_id"]
    blocked_with(_mutate(run, f), "RUN_ID_MISSING")


def test_ev026_commit_sha_invalid(run):
    def f(i, _): i.provenance["commit_sha"] = "not-a-sha"
    blocked_with(_mutate(run, f), "COMMIT_SHA_INVALID")


def test_ev026b_commit_sha_mismatch(run):
    def f(i, _): i.summary["commit_sha"] = "1" * 40
    blocked_with(_mutate(run, f), "COMMIT_SHA_MISMATCH")


def test_ev027_workflow_url_invalid(run):
    def f(i, _): i.provenance["workflow_url"] = "https://example.com/run/1"
    blocked_with(_mutate(run, f), "WORKFLOW_URL_INVALID")


# --- Aggregation --------------------------------------------------------------------------

def test_ev028_all_checks_pass(run):
    def f(i, _): i.status["checks"].append({"name": "lint", "status": "PASS"})
    r = _mutate(run, f)
    assert r["decision"] == "APPROVED", r["reasons"]
    assert r["controls"]["status_checks"] == "PASS"


def test_ev029_one_check_fail(run):
    def f(i, _): i.status["checks"].append({"name": "lint", "status": "FAIL"})
    blocked_with(_mutate(run, f), "CHECK_FAILED")


def test_ev030_one_check_skipped(run):
    def f(i, _): i.status["checks"][1]["status"] = "SKIPPED"
    blocked_with(_mutate(run, f), "REQUIRED_CHECK_SKIPPED")


# --- Policy drives the decision -----------------------------------------------------------

def test_policy_controls_threshold(run):
    def f(i, _):
        i.summary["coverage_percent"] = 70.0
        i.policy["coverage_threshold"] = 60
    assert _mutate(run, f)["decision"] == "APPROVED"


def test_policy_can_allow_skipped(run):
    def f(i, _):
        i.status["checks"][1]["status"] = "SKIPPED"
        i.policy["skipped_counts_as_pass"] = True
    assert _mutate(run, f)["decision"] == "APPROVED"


def test_policy_change_changes_policy_hash(run):
    a = evaluate(run.inputs())
    def f(i, _): i.policy["warning_budget"] = 5
    assert _mutate(run, f)["policy_sha256"] != a["policy_sha256"]


@pytest.mark.parametrize("missing", ["policy", "provenance", "summary", "status"])
def test_missing_document_blocks(run, missing):
    def f(i, _): setattr(i, missing, None)
    r = _mutate(run, f)
    assert r["decision"] == "BLOCKED"
    assert schema_errors("merge_gate_result", r) == []


def test_signature_valid_without_bundle_blocks(run):
    def f(i, _): del i.provenance["signature"]["bundle_path"]
    blocked_with(_mutate(run, f), "SIGNATURE_MISSING")


def test_schema_invalid_policy_blocks_without_crashing(run):
    def f(i, _):
        i.policy["coverage_threshold"] = "eighty"
        i.policy["warning_budget"] = "ten"
    blocked_with(_mutate(run, f), "SCHEMA_POLICY_INVALID")


@pytest.mark.parametrize("target,mutation", [
    ("summary", lambda d: d.update(governance_version=["1.0"])),
    ("provenance", lambda d: d.update(governance_version={"v": 1})),
    ("status", lambda d: d["checks"].append({"name": ["x"], "status": "PASS"})),
    ("policy", lambda d: d.update(required_checks=[["schema-tests"]])),
])
def test_malformed_fields_block_without_crashing(run, target, mutation):
    def f(i, _): mutation(getattr(i, target))
    r = _mutate(run, f)
    assert r["decision"] == "BLOCKED"
    assert schema_errors("merge_gate_result", r) == []
