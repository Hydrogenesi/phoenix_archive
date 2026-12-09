import json
import os
from datetime import datetime, timezone

import pytest

from tests import schema_helper  # noqa: F401
import run_artifacts as ra
import validate_summary_counts as vsc
import evaluate_merge_gate as emg

SHA = "4f2a9c1e8b7d6a5f4e3d2c1b0a9f8e7d6c5b4a39"
WHEN = datetime(2026, 12, 7, 8, 0, 0, tzinfo=timezone.utc)


def test_generate_run_id():
    assert ra.generate_run_id(SHA, 2, WHEN) == "20261207T080000Z-4f2a9c1-2"


@pytest.mark.parametrize("sha,attempt", [("abc", 1), (SHA.upper(), 1), (SHA, 0), (SHA, "1")])
def test_generate_run_id_rejects(sha, attempt):
    with pytest.raises(ValueError):
        ra.generate_run_id(sha, attempt, WHEN)


def test_run_dir_is_immutable(tmp_path):
    rid = ra.generate_run_id(SHA, 1, WHEN)
    ra.create_run_dir(tmp_path, rid)
    with pytest.raises(FileExistsError):
        ra.create_run_dir(tmp_path, rid)


def test_artifacts_never_overwritten(tmp_path):
    rd = str(ra.create_run_dir(tmp_path, ra.generate_run_id(SHA, 1, WHEN)))
    ra.write_artifact(tmp_path, rd, "a.json", {"x": 1})
    with pytest.raises(FileExistsError):
        ra.write_artifact(tmp_path, rd, "a.json", {"x": 2})


@pytest.mark.parametrize("name", ["../x", "/abs", "a/../../x", "a\\b"])
def test_write_artifact_rejects_bad_names(tmp_path, name):
    rd = str(ra.create_run_dir(tmp_path, ra.generate_run_id(SHA, 1, WHEN)))
    with pytest.raises(ra.PathViolation):
        ra.write_artifact(tmp_path, rd, name, b"x")


def test_seal_and_verify(tmp_path):
    rid = ra.generate_run_id(SHA, 1, WHEN)
    rd = str(ra.create_run_dir(tmp_path, rid))
    p = ra.write_artifact(tmp_path, rd, "a.txt", "hello")
    mpath, msha = ra.seal_run(tmp_path, rd, rid, [p])
    import stat
    for f in (tmp_path / p, tmp_path / mpath):
        assert f.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) == 0
    assert ra.verify_manifest(tmp_path, rd, mpath, msha, ["a.txt"]) == []
    manifest = json.loads((tmp_path / mpath).read_text())
    assert manifest["artifacts"] == [{"path": p, "sha256": ra.sha256_file(tmp_path / p)}]


@pytest.mark.parametrize("path,code", [
    ("reports/runs/R/a.json", None),
    ("reports/runs/OTHER/a.json", "PATH_OUTSIDE_RUN_DIR"),
    ("reports/a.json", "PATH_OUTSIDE_RUN_DIR"),
    ("reports/runs/R/../OTHER/a", "PATH_TRAVERSAL"),
    ("reports/runs/R/./a", "PATH_TRAVERSAL"),
    ("/reports/runs/R/a", "PATH_ABSOLUTE"),
    ("C:/reports/runs/R/a", "PATH_ABSOLUTE"),
    ("~/a", "PATH_ABSOLUTE"),
    ("reports\\runs\\R\\a", "PATH_INVALID"),
    ("", "PATH_INVALID"),
    (None, "PATH_INVALID"),
])
def test_classify_path(path, code):
    assert ra.classify_path(path, "reports/runs/R") == code


def _summary(**kw):
    d = {"total_tests": 10, "passed": 10, "failed": 0, "p0_total": 2, "p0_passed": 2, "warnings": 0, "coverage_percent": 90}
    d.update(kw)
    return d


@pytest.mark.parametrize("kw,code", [
    ({"passed": 9}, "COUNTS_INCONSISTENT"),
    ({"p0_passed": 3}, "COUNTS_INCONSISTENT"),
    ({"total_tests": 0, "passed": 0}, "NO_TESTS"),
    ({"passed": "10"}, "COUNTS_INVALID"),
    ({"warnings": True}, "COUNTS_INVALID"),
])
def test_summary_counts(kw, code):
    assert code in {c for c, _ in vsc.count_problems(_summary(**kw))}


def test_summary_counts_clean():
    assert vsc.count_problems(_summary(), {"coverage_threshold": 80, "warning_budget": 0, "require_all_p0": True}) == []


def test_cli_end_to_end(run, tmp_path):
    for name, doc in (("provenance_status.json", run.provenance),):
        ra.write_artifact(run.root, run.run_dir, name, doc)
    policy = run.root / "policy.json"
    policy.write_text(json.dumps(run.policy))
    rc = emg.main(["--policy", str(policy), "--run-dir", run.run_dir, "--root", str(run.root)])
    assert rc == 0
    result = json.loads(run.file("merge_gate_result.json").read_text())
    assert result["decision"] == "APPROVED"
    # a recorded decision is never overwritten
    with pytest.raises(FileExistsError):
        emg.main(["--policy", str(policy), "--run-dir", run.run_dir, "--root", str(run.root)])


def test_cli_rejects_bad_run_dir(tmp_path):
    assert emg.main(["--policy", "p.json", "--run-dir", "../etc", "--root", str(tmp_path)]) == 2


@pytest.mark.parametrize("arg", ["../escape.json", "/etc/passwd", "a/../../escape"])
def test_confine_rejects_paths_outside_base(tmp_path, arg):
    with pytest.raises(ra.PathViolation):
        ra.confine(arg, tmp_path)


def test_confine_rejects_symlink_escape(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    base = tmp_path / "base"
    base.mkdir()
    (base / "link").symlink_to(outside)
    with pytest.raises(ra.PathViolation):
        ra.confine("link/x.json", base)


def test_confine_accepts_inside(tmp_path):
    assert ra.confine("a/b.json", tmp_path) == (tmp_path / "a" / "b.json").resolve()
    assert ra.confine(tmp_path / "c.json", tmp_path) == (tmp_path / "c.json").resolve()


def test_cli_refuses_policy_outside_root(run, tmp_path):
    rc = emg.main(["--policy", "/etc/passwd", "--run-dir", run.run_dir, "--root", str(run.root)])
    assert rc == 2


def test_create_run_dir_rejects_symlinked_runs_root(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "repo"
    (root / "reports").mkdir(parents=True)
    (root / "reports" / "runs").symlink_to(outside)
    with pytest.raises(ra.PathViolation):
        ra.create_run_dir(root, ra.generate_run_id(SHA, 1, WHEN))


def test_resolve_artifact_rejects_symlinked_run_dir(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.json").write_text("{}")
    root = tmp_path / "repo"
    (root / "reports" / "runs").mkdir(parents=True)
    (root / "reports" / "runs" / "R").symlink_to(outside)
    with pytest.raises(ra.PathViolation):
        ra.resolve_artifact(root, "reports/runs/R/a.json", "reports/runs/R")


@pytest.mark.parametrize("kw", [{"p0_total": 11, "p0_passed": 2}, {"passed": 1, "failed": 9, "p0_passed": 2}])
def test_summary_p0_must_be_subset(kw):
    assert "COUNTS_INCONSISTENT" in {c for c, _ in vsc.count_problems(_summary(**kw))}
